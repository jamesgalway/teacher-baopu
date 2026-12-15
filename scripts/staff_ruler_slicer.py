#!/usr/bin/env python3
"""
Zero-OMR Color-Coded Staff Ruler & Measure Slicer for Cloud Vision LLMs.

Pure 2D image geometry (OpenCV + NumPy + Pillow + PyMuPDF):
1. Renders PDF page (or loads a photo/image) at high DPI.
2. Detects horizontal 5-line staves via horizontal morphological projection.
3. Splits each system into tight 2-measure (or configurable) visual chunks at barlines.
4. Overlays a crisp Color-Coded Pitch Ruler (L1..L5 + ledger lines + staggered L/R labels)
   using multiply blending so all black music ink stays 100% untouched and sharp.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont


# Staff pitch definitions indexed by diatonic step relative to L1 (bottom line = 0)
# Even steps = lines (0=L1, 2=L2, 4=L3, 6=L4, 8=L5, 10=+1, 12=+2, 14=+3, -2=-1, -4=-2)
# Odd steps = spaces (1=S1, 3=S2, 5=S3, 7=S4, 9=above L5, 11=between +1/+2, -1=below L1, ...)
CLEF_LABELS: Dict[str, Dict[int, str]] = {
    "treble": {
        -4: "A3 (-2)",
        -3: "B3",
        -2: "C4 (-1)",
        -1: "D4",
        0: "E4 (L1)",
        1: "F4",
        2: "G4 (L2)",
        3: "A4",
        4: "B4 (L3)",
        5: "C5",
        6: "D5 (L4)",
        7: "E5",
        8: "F5 (L5)",
        9: "G5",
        10: "A5 (+1)",
        11: "B5",
        12: "C6 (+2)",
        13: "D6",
        14: "E6 (+3)",
        15: "F6",
        16: "G6 (+4)",
    },
    "bass": {
        -4: "C2 (-2)",
        -3: "D2",
        -2: "E2 (-1)",
        -1: "F2",
        0: "G2 (L1)",
        1: "A2",
        2: "B2 (L2)",
        3: "C3",
        4: "D3 (L3)",
        5: "E3",
        6: "F3 (L4)",
        7: "G3",
        8: "A3 (L5)",
        9: "B3",
        10: "C4 (+1)",
        11: "D4",
        12: "E4 (+2)",
        13: "F4",
        14: "G4 (+3)",
    },
    "generic": {
        -4: "-2",
        -3: "-1.5",
        -2: "-1",
        -1: "S0",
        0: "L1",
        1: "S1",
        2: "L2",
        3: "S2",
        4: "L3",
        5: "S3",
        6: "L4",
        7: "S4",
        8: "L5",
        9: "S5",
        10: "+1",
        11: "+1.5",
        12: "+2",
        13: "+2.5",
        14: "+3",
    },
}

# Distinct high-contrast colors (RGB) for lines (even steps)
LINE_COLORS: Dict[int, Tuple[int, int, int]] = {
    0: (230, 30, 60),     # L1: RED
    2: (245, 130, 20),    # L2: ORANGE
    4: (20, 165, 50),     # L3: GREEN
    6: (0, 110, 255),     # L4: BLUE
    8: (155, 40, 220),    # L5: PURPLE
    10: (0, 175, 200),    # +1 ledger: CYAN
    12: (235, 30, 140),   # +2 ledger: PINK/MAGENTA
    14: (180, 120, 0),    # +3 ledger: GOLD/BROWN
    16: (110, 110, 110),  # +4 ledger: GRAY
    -2: (0, 175, 200),    # -1 ledger: CYAN
    -4: (235, 30, 140),   # -2 ledger: PINK/MAGENTA
}


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_input_pages(input_path: Path, dpi: int, pages: List[int] | None) -> List[Tuple[int, np.ndarray]]:
    ext = input_path.suffix.lower()
    result: List[Tuple[int, np.ndarray]] = []
    if ext == ".pdf":
        doc = fitz.open(str(input_path))
        page_indices = pages if pages else list(range(1, len(doc) + 1))
        for pno in page_indices:
            if pno < 1 or pno > len(doc):
                continue
            page = doc[pno - 1]
            mat = fitz.Matrix(dpi / 72.0, dpi / 72.0)
            pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
            result.append((pno, arr.copy()))
        doc.close()
    else:
        img = Image.open(str(input_path)).convert("L")
        result.append((1, np.array(img, dtype=np.uint8)))
    return result


def deskew_if_needed(gray: np.ndarray) -> Tuple[np.ndarray, float]:
    """Estimate tiny page skew from long horizontal lines (for scanned/photo scores)."""
    h, w = gray.shape
    dark = (gray < 180).astype(np.uint8) * 255
    edges = cv2.Canny(dark, 50, 150)
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 720.0,
        threshold=max(120, w // 12),
        minLineLength=max(150, w // 8),
        maxLineGap=15,
    )
    if lines is None:
        return gray, 0.0
    angles = []
    for l in lines[:, 0, :]:
        x1, y1, x2, y2 = l
        dx = x2 - x1
        dy = y2 - y1
        if abs(dx) < 100:
            continue
        ang = np.degrees(np.arctan2(dy, dx))
        if -5.0 <= ang <= 5.0:
            angles.append(ang)
    if len(angles) < 5:
        return gray, 0.0
    med = float(np.median(angles))
    if abs(med) < 0.12:
        return gray, 0.0
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, med, 1.0)
    rotated = cv2.warpAffine(gray, mat, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    return rotated, med


def detect_staves(gray: np.ndarray) -> List[Dict]:
    """
    Pure 2D geometric 5-line staff detector robust to book scans and slight page curvature.
    Uses local adaptive thresholding + short horizontal morphological opening + 3-band tracking.
    """
    h, w = gray.shape
    # Combine global dark mask with adaptive local threshold for uneven scan/photo lighting
    global_dark = (gray < 200).astype(np.uint8) * 255
    local_dark = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 41, 14
    )
    dark = cv2.bitwise_or(global_dark, local_dark)

    # Short horizontal kernel (~55-65px at 450dpi) resists 0.5-1.5 deg curvature/tilt
    # First dilate vertically by 2px so slightly sloped 1-2px lines remain horizontally continuous
    dark_v = cv2.dilate(dark, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 2)))
    k_len = max(28, w // 60)
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k_len, 1))
    horiz = cv2.morphologyEx(dark_v, cv2.MORPH_OPEN, h_kernel)

    # Project horizontal ink ONLY over a narrow central band [0.35w .. 0.65w]
    # so even a 0.5-1.5 deg page tilt or book-spine curve NEVER smears 5 lines together!
    band_x0 = int(w * 0.35)
    band_x1 = int(w * 0.65)
    band_w = max(1, band_x1 - band_x0)
    row_counts = np.sum(horiz[:, band_x0:band_x1] > 0, axis=1).astype(np.float64)
    if np.max(row_counts) <= 0:
        return []
    row_smooth = np.convolve(row_counts, np.ones(3) / 3.0, mode="same")
    thresh = max(band_w * 0.38, np.max(row_smooth) * 0.35)
    active_rows = np.where(row_smooth >= thresh)[0]

    # Group contiguous active y rows into single line centroids (and track [start, end] span)
    line_ys: List[float] = []
    line_spans: List[int] = []
    line_ranges: List[Tuple[int, int]] = []
    if len(active_rows) > 0:
        start = int(active_rows[0])
        prev = int(active_rows[0])
        for r in active_rows[1:]:
            ri = int(r)
            if ri <= prev + 3:
                prev = ri
            else:
                weights = row_counts[start : prev + 1]
                ys = np.arange(start, prev + 1, dtype=np.float64)
                wsum = float(np.sum(weights))
                line_ys.append(float(np.sum(ys * weights) / wsum) if wsum > 0 else float(0.5 * (start + prev)))
                line_spans.append(prev - start + 1)
                line_ranges.append((start, prev))
                start = ri
                prev = ri
        weights = row_counts[start : prev + 1]
        ys = np.arange(start, prev + 1, dtype=np.float64)
        wsum = float(np.sum(weights))
        line_ys.append(float(np.sum(ys * weights) / wsum) if wsum > 0 else float(0.5 * (start + prev)))
        line_spans.append(prev - start + 1)
        line_ranges.append((start, prev))

    # Helper to score how truly a candidate y spans left/mid/right as a real thin staff line
    bands = [
        (int(w * 0.12), int(w * 0.38)),
        (int(w * 0.38), int(w * 0.62)),
        (int(w * 0.62), int(w * 0.88)),
    ]

    def _score_y_line(yc: float, med_s: float, span_px: int = 4) -> float:
        pad_y = max(4, int(round(0.35 * med_s)))
        r0 = max(0, int(round(yc)) - pad_y)
        r1 = min(h, int(round(yc)) + pad_y + 1)
        band_covs: List[float] = []
        for bx0, bx1 in bands:
            bw = max(1, bx1 - bx0)
            rc = np.sum(horiz[r0:r1, bx0:bx1] > 0, axis=1)
            band_covs.append(float(np.max(rc)) / bw if len(rc) > 0 else 0.0)
        score = float(np.mean(band_covs)) + 1.5 * float(np.min(band_covs))
        if span_px > max(7, int(round(med_s * 0.32))):
            score *= 0.35
        return score

    # Estimate page-dominant staff space S from thin-line gaps
    thin_ys = [y for y, sp in zip(line_ys, line_spans) if sp <= max(10, int(h * 0.003))]
    cand_gaps = [thin_ys[k + 1] - thin_ys[k] for k in range(len(thin_ys) - 1) if 8.0 <= (thin_ys[k + 1] - thin_ys[k]) <= h * 0.03]
    page_med_s: Optional[float] = float(np.median(cand_gaps)) if len(cand_gaps) >= 4 else None

    # Find 5-line arithmetic progressions in line_ys (immune to intruding mid-staff beams
    # and to a single outer line merged into a thick 32nd-note triple beam!)
    def _match_y(target_y: float, tol: float) -> Optional[Tuple[int, float, int]]:
        best_idx = None
        best_err = tol + 1.0
        for idx_c, (yc, sp, (y0_r, y1_r)) in enumerate(zip(line_ys, line_spans, line_ranges)):
            err = abs(yc - target_y)
            if err <= tol and err < best_err:
                best_err = err
                best_idx = idx_c
        if best_idx is not None:
            return best_idx, line_ys[best_idx], line_spans[best_idx]
        # Fallback: target_y falls inside a thick beam block that absorbed that staff line
        for idx_c, (yc, sp, (y0_r, y1_r)) in enumerate(zip(line_ys, line_spans, line_ranges)):
            if sp >= 14 and (y0_r - tol * 0.5) <= target_y <= (y1_r + tol * 0.5):
                return idx_c, target_y, 5
        return None

    staves: List[Dict] = []
    used_y_min = -1e9
    i = 0
    while i < len(line_ys):
        y_start = line_ys[i]
        if y_start < used_y_min:
            i += 1
            continue

        # Try candidate spacings S from nearby forward points (or page_med_s)
        trial_ss: List[float] = []
        for j in range(i + 1, min(len(line_ys), i + 5)):
            g = line_ys[j] - y_start
            if 6.0 <= g <= h * 0.04:
                trial_ss.append(g)
        if page_med_s is not None and not any(abs(s - page_med_s) <= page_med_s * 0.2 for s in trial_ss):
            trial_ss.append(page_med_s)

        best_run: Optional[Tuple[List[float], List[int], float]] = None
        for s_try in trial_ss:
            tol = max(3.0, s_try * 0.24)
            # Expand backward by 1 line in case L5 was absorbed by a thick beam right above y_start!
            chain_ys = [y_start]
            chain_spans = [line_spans[i]]
            prev_m = _match_y(y_start - s_try, tol)
            if prev_m is not None and (y_start - s_try) >= used_y_min:
                chain_ys.insert(0, prev_m[1])
                chain_spans.insert(0, prev_m[2])
            # Expand forward along exact arithmetic grid y_start + k*s_try
            step_k = 1
            cur_s = s_try
            while step_k <= 7:
                tgt = chain_ys[-1] + cur_s
                m_hit = _match_y(tgt, tol)
                if m_hit is None:
                    break
                chain_ys.append(m_hit[1])
                chain_spans.append(m_hit[2])
                if len(chain_ys) >= 2:
                    cur_s = float(np.median([chain_ys[k + 1] - chain_ys[k] for k in range(len(chain_ys) - 1)]))
                step_k += 1

            if len(chain_ys) >= 5:
                # Pick highest-scoring 5-line window inside chain (rejects beam at L5-S or L1+S)
                scores = [_score_y_line(yc, cur_s, sp) for yc, sp in zip(chain_ys, chain_spans)]
                for off in range(0, len(chain_ys) - 4):
                    win_ys = chain_ys[off : off + 5]
                    win_gaps = [win_ys[k + 1] - win_ys[k] for k in range(4)]
                    if not all(abs(g - cur_s) <= tol for g in win_gaps):
                        continue
                    ws = float(sum(scores[off : off + 5]))
                    if best_run is None or ws > best_run[2]:
                        best_run = (win_ys, chain_spans[off : off + 5], ws)

        if best_run is not None:
            group = best_run[0]
            gaps = [group[k + 1] - group[k] for k in range(4)]
            med_s = float(np.median(gaps))
            y_top = group[0]   # L5
            y_bot = group[4]   # L1
            y0 = max(0, int(round(y_top - 4)))
            y1 = min(h, int(round(y_bot + 5)))
            col_counts = np.sum(horiz[y0:y1, :] > 0, axis=0)
            staff_cols = np.where(col_counts >= 3)[0]
            if len(staff_cols) > 0:
                x_left = int(staff_cols[0])
                x_right = int(staff_cols[-1])
            else:
                x_left, x_right = 0, w - 1

            staves.append(
                {
                    "index": len(staves) + 1,
                    "lines_top_to_bottom": group,  # [L5, L4, L3, L2, L1]
                    "space": med_s,
                    "y_l5": group[0],
                    "y_l1": group[4],
                    "x_left": x_left,
                    "x_right": x_right,
                }
            )
            used_y_min = y_bot + med_s * 1.4
            while i < len(line_ys) and line_ys[i] < used_y_min:
                i += 1
        else:
            i += 1
    return staves


def refine_local_staff_lines(patch_gray: np.ndarray, approx_lines_rel: List[float], approx_s: float) -> Tuple[np.ndarray, List[float]]:
    """
    Re-locks the 5 staff lines locally inside a cropped 1-2 measure chunk.
    Only micro-rotates when all 5 lines agree tightly on the same small slope (rejects note beams).
    """
    ph, pw = patch_gray.shape
    dark = (patch_gray < 200).astype(np.uint8) * 255
    # Require long horizontal runs so diagonal beams or noteheads never bias line centroids
    k_len = max(45, pw // 6)
    horiz = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k_len, 1)))

    # Estimate local micro-tilt only if >=4 staff lines agree tightly (std < 1.2px)
    mid = pw // 2
    dy_samples: List[float] = []
    for y_est in approx_lines_rel:
        r0 = max(0, int(round(y_est - 0.30 * approx_s)))
        r1 = min(ph, int(round(y_est + 0.30 * approx_s)) + 1)
        if r1 <= r0:
            continue
        ys = np.arange(r0, r1, dtype=np.float64)
        left_w = np.sum(horiz[r0:r1, :mid] > 0, axis=1).astype(np.float64)
        right_w = np.sum(horiz[r0:r1, mid:] > 0, axis=1).astype(np.float64)
        if np.sum(left_w) > 30 and np.sum(right_w) > 30:
            yl = float(np.sum(ys * left_w) / np.sum(left_w))
            yr = float(np.sum(ys * right_w) / np.sum(right_w))
            dy_samples.append(yr - yl)

    work_gray = patch_gray
    if len(dy_samples) >= 4 and float(np.std(dy_samples)) < 1.2:
        med_dy = float(np.median(dy_samples))
        # In image coords (y down), positive med_dy means right side is lower -> rotate CCW (+angle)
        angle = float(np.degrees(np.arctan2(med_dy, pw * 0.5)))
        if 0.10 <= abs(angle) <= 1.8:
            mat = cv2.getRotationMatrix2D((pw / 2.0, ph / 2.0), angle, 1.0)
            work_gray = cv2.warpAffine(patch_gray, mat, (pw, ph), flags=cv2.INTER_CUBIC, borderValue=255)
            dark = (work_gray < 200).astype(np.uint8) * 255
            horiz = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k_len, 1)))

    # Refine each of the 5 staff line y-positions directly on the locally-level patch
    refined: List[float] = []
    for y_est in approx_lines_rel:
        r0 = max(0, int(round(y_est - 0.32 * approx_s)))
        r1 = min(ph, int(round(y_est + 0.32 * approx_s)) + 1)
        if r1 <= r0:
            refined.append(y_est)
            continue
        w_row = np.sum(horiz[r0:r1, :] > 0, axis=1).astype(np.float64)
        if np.sum(w_row) > 30:
            ys = np.arange(r0, r1, dtype=np.float64)
            refined.append(float(np.sum(ys * w_row) / np.sum(w_row)))
        else:
            refined.append(y_est)

    # Sanity check spacing consistency; keep refined only if monotonic & regular
    gaps = [refined[k + 1] - refined[k] for k in range(4)]
    if all(0.80 * approx_s <= g <= 1.20 * approx_s for g in gaps):
        return work_gray, refined
    return work_gray, approx_lines_rel


def detect_barlines(gray: np.ndarray, staff: Dict) -> List[int]:
    """
    Pure vertical-span barline detector inside a single 5-line staff.
    Rejects note stems by checking for adjacent solid notehead blobs in interior spaces.
    """
    h, w = gray.shape
    y5 = int(round(staff["y_l5"]))
    y1 = int(round(staff["y_l1"]))
    s = staff["space"]
    staff_h = max(1, y1 - y5)
    x_left = staff["x_left"]
    x_right = staff["x_right"]

    skip_left = int(x_left + 2.8 * staff_h)
    dark_mask = (gray < 190).astype(np.uint8)
    band = dark_mask[max(0, y5) : min(h, y1 + 1), :]
    fill_ratio = np.mean(band, axis=0)

    above_y0 = max(0, int(round(y5 - 0.85 * s)))
    above_y1 = max(0, int(round(y5 - 0.25 * s)))
    below_y0 = min(h, int(round(y1 + 0.25 * s)))
    below_y1 = min(h, int(round(y1 + 0.85 * s)))

    # Interior space bands (strictly between staff lines) to test for adjacent notehead blobs
    lines_tb = staff["lines_top_to_bottom"]
    space_bands = []
    for k in range(4):
        sy0 = int(round(lines_tb[k] + 0.22 * s))
        sy1 = int(round(lines_tb[k + 1] - 0.22 * s))
        if sy1 > sy0:
            space_bands.append((sy0, sy1))

    candidates: List[int] = []
    nh_w = max(5, int(round(0.45 * s)))
    for x in range(skip_left, x_right - int(0.4 * staff_h)):
        if fill_ratio[x] < 0.86:
            continue
        above_ink = float(np.mean(dark_mask[above_y0:above_y1, x])) if above_y1 > above_y0 else 0.0
        below_ink = float(np.mean(dark_mask[below_y0:below_y1, x])) if below_y1 > below_y0 else 0.0
        if above_ink > 0.72 and below_ink > 0.72:
            continue
        # Reject note stems: check if a solid notehead sits right next to x in any space or on any line
        left_sl = dark_mask[max(0, y5 - int(0.5 * s)) : min(h, y1 + int(0.5 * s)), max(0, x - nh_w - 2) : max(0, x - 2)]
        right_sl = dark_mask[max(0, y5 - int(0.5 * s)) : min(h, y1 + int(0.5 * s)), min(w, x + 3) : min(w, x + nh_w + 3)]
        # A notehead attached to a stem produces a ~0.5*s tall band with >65% dark fill on one side
        has_notehead = False
        win = max(4, int(round(0.55 * s)))
        for sl in (left_sl, right_sl):
            if sl.shape[1] >= 3 and sl.shape[0] >= win:
                row_fill = np.mean(sl, axis=1)
                conv = np.convolve(row_fill, np.ones(win) / win, mode="valid")
                if len(conv) > 0 and float(np.max(conv)) > 0.65:
                    has_notehead = True
                    break
        if has_notehead:
            continue
        candidates.append(x)

    merged: List[int] = []
    if candidates:
        cluster = [candidates[0]]
        for x in candidates[1:]:
            if x <= cluster[-1] + int(0.45 * staff_h):
                cluster.append(x)
            else:
                merged.append(int(round(np.mean(cluster))))
                cluster = [x]
        merged.append(int(round(np.mean(cluster))))

    clean_bars: List[int] = [x_left]
    for bx in merged:
        if bx - clean_bars[-1] >= int(1.35 * staff_h) and (x_right - bx) >= int(0.85 * staff_h):
            clean_bars.append(bx)
    clean_bars.append(x_right)
    return clean_bars


def draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    x0: int,
    x1: int,
    y: int,
    color: Tuple[int, int, int],
    width: int = 2,
    dash: int = 12,
    gap: int = 10,
) -> None:
    x = x0
    while x < x1:
        xe = min(x1, x + dash)
        draw.line([(x, y), (xe, y)], fill=color, width=width)
        x += dash + gap


def render_chunk_with_ruler(
    gray: np.ndarray,
    staff: Dict,
    x0: int,
    x1: int,
    clef: str,
    title_text: str,
    pad_above_spaces: float = 5.2,
    pad_below_spaces: float = 4.2,
    annotate_heads: bool = False,
    measure_bounds_x: List[Tuple[int, int, bool]] | None = None,
) -> Tuple[Image.Image, List[Dict]]:
    """
    Crops [x0..x1] of a staff and draws the Color-Coded Pitch Ruler using multiply blending
    so black notation ink stays 100% sharp and unaltered on top of the colored line guides.
    When annotate_heads=True, also runs pure-geometry notehead localization per measure and
    draws numbered pitch tags in a clean top strip without obscuring notation ink.
    Returns (final_img, per_measure_heads_list).
    """
    h, w = gray.shape
    s = staff["space"]
    y_l5 = staff["y_l5"]
    y_l1 = staff["y_l1"]

    crop_y0 = max(0, int(round(y_l5 - pad_above_spaces * s)))
    crop_y1 = min(h, int(round(y_l1 + pad_below_spaces * s)))
    crop_x0 = max(0, x0)
    crop_x1 = min(w, x1)

    patch_gray = gray[crop_y0:crop_y1, crop_x0:crop_x1]
    approx_rel = [y - crop_y0 for y in staff["lines_top_to_bottom"]]
    patch_gray, refined_rel = refine_local_staff_lines(patch_gray, approx_rel, s)
    ph, pw = patch_gray.shape

    left_margin = max(175, int(round(5.6 * s)))
    right_margin = max(175, int(round(5.6 * s)))
    # Reserve extra clean top header space when drawing numbered notehead tags
    top_margin = max(108, int(round(3.5 * s))) if annotate_heads else max(54, int(round(1.9 * s)))
    bot_margin = 16

    out_w = left_margin + pw + right_margin
    out_h = top_margin + ph + bot_margin

    # Build white overlay canvas for colored guide lines
    overlay = Image.new("RGB", (out_w, out_h), (255, 255, 255))
    draw = ImageDraw.Draw(overlay)

    # Compute exact y position in output image for every diatonic step (0 = L1, 8 = L5)
    # Use locally refined staff line positions for 0,2,4,6,8 and linear extrapolation by local S for ledger lines
    lines_bot_to_top = list(reversed(refined_rel))  # [L1, L2, L3, L4, L5] relative to patch_gray
    local_s = float(np.median([refined_rel[k + 1] - refined_rel[k] for k in range(4)]))

    def step_to_y(step: int) -> float:
        if step in (0, 2, 4, 6, 8):
            rel_y = lines_bot_to_top[step // 2]
        elif step in (1, 3, 5, 7):
            rel_y = 0.5 * (lines_bot_to_top[step // 2] + lines_bot_to_top[step // 2 + 1])
        elif step > 8:
            rel_y = lines_bot_to_top[4] - (step - 8) * (local_s * 0.5)
        else:
            rel_y = lines_bot_to_top[0] + (-step) * (local_s * 0.5)
        return rel_y + top_margin

    # Draw colored horizontal guide lines across the music patch
    stripe_w = max(3, int(round(0.15 * s)))
    ledger_w = max(2, int(round(0.10 * s)))
    labels_map = CLEF_LABELS.get(clef, CLEF_LABELS["treble"])

    min_step = -4
    max_step = 16

    # 1) Draw colored lines on overlay FIRST (so multiply blend keeps original black ink pure black!)
    for step in range(min_step, max_step + 1):
        y = int(round(step_to_y(step)))
        if y < top_margin + 4 or y > out_h - bot_margin - 4:
            continue
        if step % 2 == 0 and step in LINE_COLORS:
            col = LINE_COLORS[step]
            if 0 <= step <= 8:
                # Solid vivid line spanning from inside left margin across entire patch to right margin
                draw.line(
                    [(left_margin - 12, y), (left_margin + pw + 12, y)],
                    fill=col,
                    width=stripe_w,
                )
            else:
                # Dashed ledger reference line across entire patch
                draw_dashed_line(
                    draw,
                    left_margin - 10,
                    left_margin + pw + 10,
                    y,
                    col,
                    width=ledger_w,
                    dash=max(10, int(0.45 * s)),
                    gap=max(8, int(0.35 * s)),
                )

    # Multiply-blend original grayscale music ink onto the overlay patch region!
    ov_arr = np.array(overlay, dtype=np.float32)
    ink_norm = (patch_gray.astype(np.float32) / 255.0)[:, :, None]
    # Strengthen black ink slightly while leaving white = 1.0
    ink_norm = np.clip((ink_norm - 0.10) / 0.85, 0.0, 1.0)
    patch_region = ov_arr[top_margin : top_margin + ph, left_margin : left_margin + pw, :]
    blended = patch_region * ink_norm

    # Draw a crisp 2px semi-transparent colored thread ON TOP of black ink at each line center
    # so even chubby vintage scanned noteheads clearly show whether a line bisects their 50% center vs edges!
    for step in range(min_step, max_step + 1):
        if step % 2 != 0 or step not in LINE_COLORS:
            continue
        y_rel = int(round(step_to_y(step))) - top_margin
        if y_rel < 2 or y_rel >= ph - 2:
            continue
        col = np.array(LINE_COLORS[step], dtype=np.float32)
        alpha = 0.58 if 0 <= step <= 8 else 0.45
        if 0 <= step <= 8:
            blended[y_rel : y_rel + 2, :, :] = (1.0 - alpha) * blended[y_rel : y_rel + 2, :, :] + alpha * col
        else:
            # Dashed thread for ledger lines
            dash_len = max(10, int(0.45 * s))
            gap_len = max(8, int(0.35 * s))
            x_cur = 0
            while x_cur < pw:
                x_end = min(pw, x_cur + dash_len)
                blended[y_rel : y_rel + 2, x_cur:x_end, :] = (
                    (1.0 - alpha) * blended[y_rel : y_rel + 2, x_cur:x_end, :] + alpha * col
                )
                x_cur += dash_len + gap_len

    ov_arr[top_margin : top_margin + ph, left_margin : left_margin + pw, :] = blended
    final_img = Image.fromarray(np.clip(ov_arr, 0, 255).astype(np.uint8))
    fdraw = ImageDraw.Draw(final_img)

    # Draw crisp top legend bar
    legend_h = max(48, int(round(1.6 * s)))
    fdraw.rectangle([(0, 0), (out_w, legend_h)], fill=(245, 247, 250))
    fdraw.line([(0, legend_h), (out_w, legend_h)], fill=(210, 215, 225), width=2)
    title_font = load_font(max(16, int(round(0.62 * s))))
    fdraw.text((14, max(8, (legend_h - 24) // 2)), title_text, fill=(25, 25, 35), font=title_font)

    # Draw staggered Left & Right pitch ruler labels (Lines in outer column, Spaces in inner column)
    line_font = load_font(max(15, int(round(0.58 * s))))
    space_font = load_font(max(14, int(round(0.52 * s))))

    for step in range(min_step, max_step + 1):
        label = labels_map.get(step)
        if not label:
            continue
        y = int(round(step_to_y(step)))
        if y < top_margin + 8 or y > out_h - bot_margin - 8:
            continue

        if step % 2 == 0:
            col = LINE_COLORS.get(step, (60, 60, 60))
            bbox = fdraw.textbbox((0, 0), label, font=line_font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            # Left outer label + connector tick
            lx = 10
            fdraw.text((lx, y - th // 2 - 2), label, fill=col, font=line_font)
            fdraw.line([(lx + tw + 5, y), (left_margin - 12, y)], fill=col, width=2)
            # Right outer label + connector tick
            rx = out_w - tw - 10
            fdraw.text((rx, y - th // 2 - 2), label, fill=col, font=line_font)
            fdraw.line([(left_margin + pw + 12, y), (rx - 5, y)], fill=col, width=2)
        else:
            # Space label in inner column (dark neutral color + tiny bracket tick)
            scol = (45, 45, 55)
            bbox = fdraw.textbbox((0, 0), label, font=space_font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            lx = left_margin - tw - 18
            fdraw.text((lx, y - th // 2 - 2), label, fill=scol, font=space_font)
            fdraw.line([(left_margin - 14, y), (left_margin - 2, y)], fill=(120, 120, 130), width=2)
            rx = left_margin + pw + 18
            fdraw.text((rx, y - th // 2 - 2), label, fill=scol, font=space_font)
            fdraw.line([(left_margin + pw + 2, y), (left_margin + pw + 14, y)], fill=(120, 120, 130), width=2)

    detected_bars_heads: List[Dict] = []
    if annotate_heads and clef in ("treble", "bass"):
        from notehead_locator import draw_notehead_annotations, locate_noteheads_in_patch

        all_heads_for_draw: List[Dict] = []
        if measure_bounds_x:
            global_id = 0
            for local_b_idx, (mx0, mx1, is_sys_first) in enumerate(measure_bounds_x, start=1):
                sub_x0 = max(0, mx0 - crop_x0 - int(0.40 * s))
                sub_x1 = min(pw, mx1 - crop_x0 + int(0.40 * s))
                if sub_x1 - sub_x0 < int(1.5 * s):
                    detected_bars_heads.append({"local_bar": local_b_idx, "heads": []})
                    continue
                sub_patch = patch_gray[:, sub_x0:sub_x1]
                xmin = int(4.4 * s) if is_sys_first else int(0.50 * s)
                bar_heads = locate_noteheads_in_patch(sub_patch, refined_rel, s, clef=clef, x_min_margin=xmin)
                mapped_heads: List[Dict] = []
                for bh in bar_heads:
                    global_id += 1
                    item = dict(bh)
                    item["id"] = global_id
                    item["local_id"] = bh["id"]
                    item["cx"] = bh["cx"] + sub_x0
                    if item.get("acc_box"):
                        ax, ay, aw, ah = item["acc_box"]
                        item["acc_box"] = [ax + sub_x0, ay, aw, ah]
                    mapped_heads.append(item)
                    all_heads_for_draw.append(item)
                detected_bars_heads.append({"local_bar": local_b_idx, "heads": mapped_heads})
        else:
            heads = locate_noteheads_in_patch(patch_gray, refined_rel, local_s, clef=clef, x_min_margin=int(0.5 * local_s))
            all_heads_for_draw = heads
            detected_bars_heads.append({"local_bar": 1, "heads": heads})

        if all_heads_for_draw:
            # Place numbered tags cleanly in the strip between legend_h and top_margin
            final_img = draw_notehead_annotations(
                final_img,
                all_heads_for_draw,
                left_margin=left_margin,
                top_margin=top_margin,
                s=local_s,
                tag_strip_y=legend_h + 4,
            )

    return final_img, detected_bars_heads


def process_score(
    input_path: Path,
    out_dir: Path,
    dpi: int = 500,
    clef: str = "treble",
    measures_per_chunk: int = 2,
    pages: List[int] | None = None,
    systems_filter: List[int] | None = None,
    annotate_heads: bool = False,
) -> Dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered_pages = render_input_pages(input_path, dpi=dpi, pages=pages)
    manifest: Dict = {
        "input": str(input_path),
        "dpi": dpi,
        "clef": clef,
        "measures_per_chunk": measures_per_chunk,
        "annotate_heads": annotate_heads,
        "pages": [],
    }

    legend_map = {
        "treble": "RED=L1(E4)  ORG=L2(G4)  GRN=L3(B4)  BLU=L4(D5)  PUR=L5(F5)  |  CYN=+1(A5)/-1(C4)  PNK=+2(C6)",
        "bass": "RED=L1(G2)  ORG=L2(B2)  GRN=L3(D3)  BLU=L4(F3)  PUR=L5(A3)  |  CYN=+1(C4)/-1(E2)",
        "generic": "RED=L1  ORG=L2  GRN=L3  BLU=L4  PUR=L5  |  CYN=+1/-1  PNK=+2/-2",
    }
    legend = legend_map.get(clef, legend_map["treble"])

    for pno, raw_gray in rendered_pages:
        gray, skew_deg = deskew_if_needed(raw_gray)
        staves = detect_staves(gray)
        page_info = {
            "page": pno,
            "width": int(gray.shape[1]),
            "height": int(gray.shape[0]),
            "skew_corrected_deg": round(skew_deg, 3),
            "staff_count": len(staves),
            "staves": [],
        }

        # Save an annotated page overview (small downscaled preview showing system numbers)
        overview = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
        for st in staves:
            cv2.rectangle(
                overview,
                (st["x_left"], int(st["y_l5"] - st["space"])),
                (st["x_right"], int(st["y_l1"] + st["space"])),
                (0, 120, 255),
                4,
            )
            cv2.putText(
                overview,
                f"Sys {st['index']}",
                (max(10, st["x_left"] - 140), int(st["y_l5"] + 2 * st["space"])),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.6,
                (220, 20, 40),
                4,
            )
        scale = min(1.0, 1400.0 / overview.shape[1])
        ov_small = cv2.resize(overview, (int(overview.shape[1] * scale), int(overview.shape[0] * scale)))
        ov_path = out_dir / f"page{pno:02d}_overview.png"
        Image.fromarray(ov_small).save(str(ov_path))
        page_info["overview"] = str(ov_path)

        for st in staves:
            sidx = st["index"]
            if systems_filter and sidx not in systems_filter:
                continue

            bars = detect_barlines(gray, st)
            n_measures = max(1, len(bars) - 1)
            pad_x = int(round(0.9 * st["space"]))
            chunks_meta = []

            st_clef = ("treble" if (sidx % 2 == 1) else "bass") if clef == "piano" else clef
            st_legend = legend_map.get(st_clef, legend_map["treble"])

            # Always save a left-header crop for System 1 (clef/key/time signature check)
            if sidx == 1:
                hdr_x1 = min(st["x_right"], st["x_left"] + int(round(16 * st["space"])))
                hdr_img, _ = render_chunk_with_ruler(
                    gray,
                    st,
                    max(0, st["x_left"] - pad_x),
                    hdr_x1,
                    clef=st_clef,
                    title_text=f"P{pno} Sys1 HEADER | {st_legend}",
                    annotate_heads=False,
                )
                hdr_path = out_dir / f"p{pno:02d}_sys{sidx:02d}_header.png"
                hdr_img.save(str(hdr_path))

            # Slice into chunks of `measures_per_chunk` measures
            c_idx = 0
            for m_start in range(0, n_measures, measures_per_chunk):
                m_end = min(n_measures, m_start + measures_per_chunk)
                c_idx += 1
                bx0 = max(0, bars[m_start] - pad_x)
                bx1 = min(gray.shape[1], bars[m_end] + pad_x)
                m_bounds = [
                    (bars[bi], bars[bi + 1], bi == 0)
                    for bi in range(m_start, m_end)
                ]
                title = f"P{pno} Sys{sidx} Chunk{c_idx} (bars {m_start+1}-{m_end}/{n_measures}) | {st_legend}"
                chunk_img, bar_heads = render_chunk_with_ruler(
                    gray,
                    st,
                    bx0,
                    bx1,
                    clef=st_clef,
                    title_text=title,
                    annotate_heads=annotate_heads,
                    measure_bounds_x=m_bounds,
                )
                out_name = f"p{pno:02d}_sys{sidx:02d}_c{c_idx:02d}.png"
                out_path = out_dir / out_name
                chunk_img.save(str(out_path))
                chunk_entry = {
                    "chunk": c_idx,
                    "bar_range": [m_start + 1, m_end],
                    "x_range": [bx0, bx1],
                    "width": chunk_img.width,
                    "height": chunk_img.height,
                    "file": str(out_path),
                }
                if annotate_heads:
                    chunk_entry["detected_bars_heads"] = bar_heads
                chunks_meta.append(chunk_entry)

            page_info["staves"].append(
                {
                    "system": sidx,
                    "space_px": round(st["space"], 2),
                    "detected_bars": n_measures,
                    "bar_xs": bars,
                    "chunks": chunks_meta,
                }
            )
        manifest["pages"].append(page_info)

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    if annotate_heads:
        summary_lines = [
            "# Pre-Measured Geometric Notehead, Accidental, Rest & Rhythm Candidate Table (V2.6)",
            "# Format: #id:Pitch(kind, rhythm_hint)[ACC:#/b/n] or #id:REST(rest_type)",
            "# IMPORTANT: NEVER delete a boxed notehead just to force beat sums; verify every [ACC:...] magenta box and rest against the image!",
            "",
        ]
        for p in manifest["pages"]:
            summary_lines.append(f"=== Page {p['page']} (staves={p['staff_count']}) ===")
            for st in p["staves"]:
                summary_lines.append(f"  Sys {st['system']} (bars={st['detected_bars']}):")
                for ch in st["chunks"]:
                    summary_lines.append(f"    Chunk {ch['chunk']} ({Path(ch['file']).name}, bars {ch['bar_range'][0]}-{ch['bar_range'][1]}):")
                    for b_ent in ch.get("detected_bars_heads", []):
                        hs = b_ent.get("heads", [])
                        if not hs:
                            summary_lines.append(f"      bar {b_ent['local_bar']}: [0 symbols -> check whole rest]")
                        else:
                            toks = []
                            for h in hs:
                                if h.get("kind") == "rest":
                                    toks.append(f"#{h['id']}:REST({h.get('rest_type','?')})")
                                else:
                                    acc_h = h.get("acc_hint")
                                    acc_tag = f"[ACC:{acc_h}]" if acc_h else ""
                                    toks.append(f"#{h['id']}:{h['pitch']}({h['kind'][0]},{h.get('rhythm_hint','?')}){acc_tag}")
                            summary_lines.append(f"      bar {b_ent['local_bar']}: " + " ".join(toks))
        (out_dir / "candidates_summary.txt").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Zero-OMR Color-Coded Staff Ruler & Measure Slicer")
    parser.add_argument("input", type=Path, help="Input PDF or image file")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for ruler-annotated slices")
    parser.add_argument("--dpi", type=int, default=500, help="PDF render DPI (default: 500)")
    parser.add_argument("--clef", choices=["treble", "bass", "piano", "generic"], default="treble")
    parser.add_argument("--measures-per-chunk", type=int, default=2, help="Measures per slice (default: 2)")
    parser.add_argument("--pages", type=str, default="", help="Comma-separated 1-based pages, e.g. 1,2")
    parser.add_argument("--systems", type=str, default="", help="Comma-separated 1-based system indices, e.g. 8,9,10")
    parser.add_argument(
        "--annotate-heads",
        action="store_true",
        help="Run pure-geometry notehead locator and overlay numbered pitch tags for lightweight/cloud models",
    )
    args = parser.parse_args()

    pages = [int(x.strip()) for x in args.pages.split(",") if x.strip()] if args.pages else None
    systems = [int(x.strip()) for x in args.systems.split(",") if x.strip()] if args.systems else None

    manifest = process_score(
        input_path=args.input,
        out_dir=args.out_dir,
        dpi=args.dpi,
        clef=args.clef,
        measures_per_chunk=args.measures_per_chunk,
        pages=pages,
        systems_filter=systems,
        annotate_heads=args.annotate_heads,
    )
    for p in manifest["pages"]:
        print(f"Page {p['page']}: {p['width']}x{p['height']} skew={p['skew_corrected_deg']}deg staves={p['staff_count']}")
        for st in p["staves"]:
            print(f"  Sys {st['system']}: space={st['space_px']}px, detected_bars={st['detected_bars']}, chunks={len(st['chunks'])}")


if __name__ == "__main__":
    main()
