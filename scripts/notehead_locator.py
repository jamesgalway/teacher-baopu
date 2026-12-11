#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Zero-OMR Pure-Geometry Notehead Locator (Unsplit Elliptical Opening + Hollow Cavity Detection).

Designed to assist lightweight/domestic vision LLMs (Flash/Lite/DeepSeek/MiniMax/Qwen):
1. Detects SOLID noteheads via elliptical morphological opening (~0.55*S kernel) directly on dark ink,
   completely erasing 2px staff lines & 3px stems WITHOUT slicing on-line noteheads in half!
2. Detects HOLLOW noteheads (half/whole notes) via enclosed white oval cavities bordered by dark ink.
3. Computes exact sub-pixel vertical pitch relative to the 5 measured staff lines, plus a simple
   left-side accidental ink hint.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


TREBLE_STEPS: Dict[int, str] = {
    -4: "A3", -3: "B3", -2: "C4", -1: "D4",
    0: "E4", 1: "F4", 2: "G4", 3: "A4", 4: "B4", 5: "C5", 6: "D5", 7: "E5", 8: "F5",
    9: "G5", 10: "A5", 11: "B5", 12: "C6", 13: "D6", 14: "E6", 15: "F6", 16: "G6",
}

BASS_STEPS: Dict[int, str] = {
    -4: "C2", -3: "D2", -2: "E2", -1: "F2",
    0: "G2", 1: "A2", 2: "B2", 3: "C3", 4: "D3", 5: "E3", 6: "F3", 7: "G3", 8: "A3",
    9: "B3", 10: "C4", 11: "D4", 12: "E4", 13: "F4", 14: "G4",
}


def step_to_pitch(step_from_l1: int, clef: str = "treble") -> str:
    table = BASS_STEPS if clef == "bass" else TREBLE_STEPS
    return table.get(step_from_l1, f"step{step_from_l1}")


def y_to_step_float(cy: float, lines_tb: List[float], s: float) -> float:
    """
    Convert y coordinate in patch_gray to continuous diatonic step relative to L1 (bottom line = 0, L5 = 8).
    Uses exact piecewise linear interpolation between the 5 measured staff lines, and linear extrapolation by S outside.
    """
    # lines_tb is [L5, L4, L3, L2, L1] (increasing y)
    l5, l4, l3, l2, l1 = lines_tb
    if cy <= l5:
        return 8.0 + (l5 - cy) / (s * 0.5)
    if cy >= l1:
        return 0.0 - (cy - l1) / (s * 0.5)
    # Piecewise between adjacent staff lines
    pairs = [(l5, l4, 8.0, 6.0), (l4, l3, 6.0, 4.0), (l3, l2, 4.0, 2.0), (l2, l1, 2.0, 0.0)]
    for y_hi, y_lo, st_hi, st_lo in pairs:
        if y_hi <= cy <= y_lo:
            frac = (cy - y_hi) / max(1e-6, (y_lo - y_hi))
            return st_hi - frac * (st_hi - st_lo)
    return 8.0 + (l5 - cy) / (s * 0.5)


def _has_stem_in_band(ink: np.ndarray, x0: int, x1: int, y0: int, y1: int, thresh: float = 0.76) -> bool:
    """Check if any 3px-wide vertical strip inside [x0:x1, y0:y1] is predominantly dark ink (a vertical stem)."""
    h, w = ink.shape
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    if x1 <= x0 or (y1 - y0) < 10:
        return False
    sub = (ink[y0:y1, x0:x1] > 0).astype(np.uint8)
    # 3px horizontal max allows tiny stem slant (1-2px) without breaking stem detection
    if sub.shape[1] >= 3:
        col_max = cv2.dilate(sub, np.ones((1, 3), dtype=np.uint8))
    else:
        col_max = sub
    col_fill = np.mean(col_max, axis=0)
    return bool(np.max(col_fill) >= thresh)


def _check_stems(ink: np.ndarray, cx: float, cy: float, bw: float, bh: float, s: float, min_len_s: float) -> Tuple[bool, bool]:
    """Return (has_stem_up_right, has_stem_down_left) for a candidate notehead."""
    span = int(round(min_len_s * s))
    # Stem up attaches near right edge of notehead; stem down attaches near left edge
    rx0 = int(round(cx + max(0.18 * s, bw * 0.25)))
    rx1 = int(round(cx + bw * 0.5 + 0.35 * s))
    up_right = _has_stem_in_band(ink, rx0, rx1, int(round(cy - span)), int(round(cy)))

    lx0 = int(round(cx - bw * 0.5 - 0.35 * s))
    lx1 = int(round(cx - max(0.18 * s, bw * 0.25)))
    dn_left = _has_stem_in_band(ink, lx0, lx1, int(round(cy)), int(round(cy + span)))
    return up_right, dn_left


def _find_stem_geometry(
    ink: np.ndarray, cx: float, cy: float, bw: float, bh: float, s: float
) -> Tuple[str, int, int]:
    """
    Find exact stem direction ('up'|'down'|'none'), stem x-coordinate, and stem tip y-coordinate.
    """
    h, w = ink.shape
    span = int(round(1.50 * s))

    def best_col_in_band(x0: int, x1: int, y0: int, y1: int) -> Tuple[float, int]:
        x0, x1 = max(0, x0), min(w, x1)
        y0, y1 = max(0, y0), min(h, y1)
        if x1 <= x0 or (y1 - y0) < 10:
            return 0.0, int(round(cx))
        sub = (ink[y0:y1, x0:x1] > 0).astype(np.uint8)
        col_max = cv2.dilate(sub, np.ones((1, 3), dtype=np.uint8)) if sub.shape[1] >= 3 else sub
        fills = np.mean(col_max, axis=0)
        best_idx = int(np.argmax(fills))
        return float(fills[best_idx]), x0 + best_idx

    rx0 = int(round(cx + max(0.18 * s, bw * 0.25)))
    rx1 = int(round(cx + bw * 0.5 + 0.35 * s))
    up_score, up_x = best_col_in_band(rx0, rx1, int(round(cy - span)), int(round(cy)))

    lx0 = int(round(cx - bw * 0.5 - 0.35 * s))
    lx1 = int(round(cx - max(0.18 * s, bw * 0.25)))
    dn_score, dn_x = best_col_in_band(lx0, lx1, int(round(cy)), int(round(cy + span)))

    if up_score < 0.72 and dn_score < 0.72:
        return "none", int(round(cx)), int(round(cy))

    if up_score >= dn_score:
        direction = "up"
        sx = up_x
        y = int(round(cy))
        white_run = 0
        tip = y
        while y > 1:
            x0_s, x1_s = max(0, sx - 3), min(w, sx + 4)
            strip = ink[y, x0_s:x1_s]
            nz = np.where(strip > 0)[0]
            if nz.size > 0:
                tip = y
                white_run = 0
                # Gently track tiny stem slant (<=1px/step) so long 5-7*S stems never fall off-column
                if nz.size <= 4:
                    new_sx = int(round(x0_s + float(np.mean(nz))))
                    if abs(new_sx - sx) <= 2:
                        sx = new_sx
            else:
                white_run += 1
                if white_run >= max(5, int(round(0.24 * s))):
                    break
            y -= 1
        return direction, sx, tip
    else:
        direction = "down"
        sx = dn_x
        y = int(round(cy))
        white_run = 0
        tip = y
        while y < h - 2:
            x0_s, x1_s = max(0, sx - 3), min(w, sx + 4)
            strip = ink[y, x0_s:x1_s]
            nz = np.where(strip > 0)[0]
            if nz.size > 0:
                tip = y
                white_run = 0
                if nz.size <= 4:
                    new_sx = int(round(x0_s + float(np.mean(nz))))
                    if abs(new_sx - sx) <= 2:
                        sx = new_sx
            else:
                white_run += 1
                if white_run >= max(5, int(round(0.24 * s))):
                    break
            y += 1
        return direction, sx, tip


def _count_beam_bands(thick_horiz: np.ndarray, x0: int, x1: int, y0: int, y1: int, s: float) -> int:
    """Count distinct horizontal beam bands inside a vertical strip beside a stem tip."""
    h, w = thick_horiz.shape
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return 0
    sub = thick_horiz[y0:y1, x0:x1] > 0
    row_active = np.mean(sub, axis=1) >= 0.55
    bands = 0
    in_run = False
    run_len = 0
    min_h = max(3, int(round(0.16 * s)))
    double_h = max(16, int(round(1.05 * s)))
    for v in row_active:
        if v:
            in_run = True
            run_len += 1
        else:
            if in_run and run_len >= min_h:
                bands += 2 if run_len >= double_h else 1
            in_run = False
            run_len = 0
    if in_run and run_len >= min_h:
        bands += 2 if run_len >= double_h else 1
    return min(3, bands)


def _detect_augmentation_dot(
    ink_no_staff: np.ndarray, cx: float, cy: float, bw: float, s: float
) -> bool:
    """Detect an isolated round augmentation dot strictly to the right of a notehead (never staccato above/below)."""
    h, w = ink_no_staff.shape
    dx0 = int(round(cx + bw * 0.45 + 0.12 * s))
    dx1 = min(w, int(round(cx + bw * 0.55 + 1.15 * s)))
    dy0 = max(0, int(round(cy - 0.65 * s)))
    dy1 = min(h, int(round(cy + 0.45 * s)))
    if dx1 - dx0 < 4 or dy1 - dy0 < 4:
        return False
    # Expand crop slightly so stems/noteheads touching the ROI border can be identified cleanly
    pad = max(4, int(round(0.25 * s)))
    rx0, rx1 = max(0, dx0 - pad), min(w, dx1 + pad)
    ry0, ry1 = max(0, dy0 - pad), min(h, dy1 + pad)
    sub = ink_no_staff[ry0:ry1, rx0:rx1]
    n_c, _, stats, cents = cv2.connectedComponentsWithStats(sub, connectivity=8)
    for i in range(1, n_c):
        x, y, cbw, cbh, area = stats[i]
        ccx = rx0 + float(cents[i][0])
        ccy = ry0 + float(cents[i][1])
        if not (dx0 <= ccx <= dx1 and dy0 <= ccy <= dy1):
            continue
        if not (0.14 * s <= cbw <= 0.42 * s and 0.14 * s <= cbh <= 0.42 * s):
            continue
        aspect = cbw / max(1.0, float(cbh))
        if not (0.65 <= aspect <= 1.50):
            continue
        fill = area / max(1.0, float(cbw * cbh))
        if fill >= 0.50:
            return True
    return False


def _classify_accidental_glyph(sub_mask: np.ndarray, ay: int, ah: int, cy: float, s: float) -> str:
    """
    Conservative pure-geometry topological classifier for sharp (#), flat (b), and natural (n).
    Returns '?' whenever a glyph is ambiguous/touched by a slur or ledger line so lightweight models
    inspect inside the magenta box instead of blindly trusting a wrong guess!
    """
    h, w = sub_mask.shape
    if h < 10 or w < 5:
        return "?"
    above = max(1.0, cy - float(ay))
    below = max(1.0, float(ay + ah) - cy)
    tr_ink = float(np.mean(sub_mask[: max(1, int(0.32 * h)), int(0.55 * w) :] > 0))
    left_col_max = float(np.max(np.mean(sub_mask[:, : max(1, int(0.42 * w))] > 0, axis=0)))
    right_col_max = float(np.max(np.mean(sub_mask[:, int(0.55 * w) :] > 0, axis=0)))

    # 1. High-confidence Flat (b): strongly top-heavy, tall left stem, empty top-right, moderate width
    if (above / below) >= 1.85 and left_col_max >= 0.72 and tr_ink < 0.08 and right_col_max < 0.42 and w >= 0.72 * s:
        return "b"

    # 2. High-confidence Natural (n) vs Sharp (#):
    tr_corner = float(np.mean(sub_mask[: max(1, int(0.24 * h)), int(0.60 * w) :] > 0))
    bl_corner = float(np.mean(sub_mask[int(0.76 * h) :, : max(1, int(0.40 * w))] > 0))
    if tr_corner < 0.12 and bl_corner < 0.12 and left_col_max >= 0.55 and right_col_max >= 0.55:
        return "n"
    if tr_corner >= 0.15 and bl_corner >= 0.15 and left_col_max >= 0.68 and right_col_max >= 0.68 and w >= 0.78 * s:
        return "#"
    return "?"


def _build_symbols_only_mask(
    ink: np.ndarray,
    thick_horiz: np.ndarray,
    heads_with_stems: List[Dict],
    lines_tb: List[float],
    s: float,
) -> np.ndarray:
    """
    Erase thin horizontal staff lines (without breaking vertical strokes of #/b/n/rests!),
    detected noteheads, detected stems, thick beams, and full-height barlines.
    Leaves clean intact accidentals and rests!
    """
    ph, pw = ink.shape
    # Erase ALL thin horizontal staff-line pixels at the 5 known staff-line y positions
    # where no taller vertical stroke (>=0.20*S) passes through — kills short staff stubs cleanly
    # while keeping every #, b, natural, stem, and rest 100% vertically unbroken!
    vert_strokes = cv2.morphologyEx(
        ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(5, int(round(0.20 * s)))))
    )
    staff_band = np.zeros_like(ink)
    half_t = max(2, int(round(0.11 * s)))
    for yl in lines_tb:
        r0 = max(0, int(round(yl)) - half_t)
        r1 = min(ph, int(round(yl)) + half_t + 1)
        staff_band[r0:r1, :] = 255
    staff_only = cv2.subtract(cv2.bitwise_and(ink, staff_band), vert_strokes)
    sym = cv2.subtract(ink, staff_only)

    # Erase ONLY real wide beams (bw >= 1.55*S) — NEVER erase sharp (#) crossbars (~0.7*S) or half/whole rests (~1.1*S)!
    n_b, lab_b, stats_b, _ = cv2.connectedComponentsWithStats(thick_horiz, connectivity=8)
    real_beams = np.zeros_like(thick_horiz)
    for bi in range(1, n_b):
        if stats_b[bi, cv2.CC_STAT_WIDTH] >= int(round(1.55 * s)):
            real_beams[lab_b == bi] = 255
    beam_mask = cv2.dilate(real_beams, np.ones((5, 5), dtype=np.uint8), iterations=1)
    sym = cv2.subtract(sym, beam_mask)

    # Erase full-height vertical barlines spanning L5..L1
    y5, y1 = int(round(lines_tb[0])), int(round(lines_tb[4]))
    band = (ink[max(0, y5) : min(ph, y1 + 1), :] > 0).astype(np.uint8)
    col_fill = np.mean(band, axis=0) if band.size > 0 else np.zeros(pw)
    bar_cols = np.where(col_fill >= 0.85)[0]
    for bx in bar_cols:
        # Only erase narrow vertical column (not a notehead)
        sym[max(0, y5 - 4) : min(ph, y1 + 5), max(0, bx - 3) : min(pw, bx + 4)] = 0

    # Erase all detected noteheads (plus ledger stubs attached directly to them) and stems
    for h in heads_with_stems:
        cx, cy, bw, bh = h["cx"], h["cy"], h["bw"], h["bh"]
        pad_x = max(3, int(round(0.14 * s)))
        pad_y = max(3, int(round(0.14 * s)))
        cv2.rectangle(
            sym,
            (max(0, cx - bw // 2 - pad_x), max(0, cy - bh // 2 - pad_y)),
            (min(pw - 1, cx + bw // 2 + pad_x), min(ph - 1, cy + bh // 2 + pad_y)),
            0,
            thickness=-1,
        )
        # Erase short ledger lines horizontally protruding directly through high/low noteheads
        if cy < y5 - 0.3 * s or cy > y1 + 0.3 * s:
            cv2.rectangle(
                sym,
                (max(0, cx - bw // 2 - int(0.32 * s)), max(0, cy - int(0.15 * s))),
                (min(pw - 1, cx + bw // 2 + int(0.32 * s)), min(ph - 1, cy + int(0.15 * s))),
                0,
                thickness=-1,
            )
        # Erase attached stem
        sdir = h.get("stem_dir", "none")
        if sdir in ("up", "down"):
            sx = h["stem_x"]
            sy0 = min(cy, h["stem_tip_y"])
            sy1 = max(cy, h["stem_tip_y"])
            sw = max(3, int(round(0.14 * s)))
            sym[max(0, sy0 - 2) : min(ph, sy1 + 3), max(0, sx - sw) : min(pw, sx + sw + 1)] = 0
            # For small grace notes, also erase their tiny flag extending right of stem tip
            if h["kind"] == "small" and sdir == "up":
                sym[max(0, sy0 - 4) : min(ph, sy0 + int(1.1 * s)), max(0, sx) : min(pw, sx + int(0.85 * s))] = 0

    return sym


def _detect_rests_in_symbols(
    sym_after_acc: np.ndarray,
    heads: List[Dict],
    lines_tb: List[float],
    s: float,
    x_min_margin: int,
) -> List[Dict]:
    """Detect whole, half, quarter, and eighth rests from the cleaned symbols-only mask."""
    ph, pw = sym_after_acc.shape
    y_l5, y_l4, y_l3, y_l2, y_l1 = lines_tb
    # Seal tiny 1px breaks vertically in rests
    closed = cv2.dilate(sym_after_acc, np.ones((3, 1), dtype=np.uint8), iterations=1)
    n_c, _, stats, cents = cv2.connectedComponentsWithStats(closed, connectivity=8)

    rests: List[Dict] = []
    for i in range(1, n_c):
        x, y, bw, bh, area = stats[i]
        cx, cy = float(cents[i][0]), float(cents[i][1])
        if cx < x_min_margin or cx > pw - int(0.6 * s):
            continue
        # Must sit inside the main 5-line staff zone
        if not (y_l5 - 0.5 * s <= cy <= y_l1 + 0.5 * s):
            continue
        # Must NOT overlap horizontally+vertically with any detected notehead
        if any(abs(cx - h["cx"]) < 0.72 * s and abs(cy - h["cy"]) < 0.90 * s for h in heads):
            continue
        fill = area / max(1.0, float(bw * bh))

        # 1. Half / Whole rest rectangle sitting on L3 or hanging under L4
        # A whole rest only belongs in an otherwise empty bar; a half rest sits cleanly on L3 with crisp rectangular fill >= 0.78
        if 0.80 * s <= bw <= 1.65 * s and 0.32 * s <= bh <= 0.78 * s and fill >= 0.78:
            if y_l4 - 0.12 * s <= cy <= y_l3 + 0.12 * s:
                dist_l4 = abs(cy - (y_l4 + 0.25 * s))
                dist_l3 = abs(cy - (y_l3 - 0.25 * s))
                if len(heads) == 0:
                    rests.append({"kind": "rest", "rest_type": "whole", "cx": int(round(cx)), "cy": int(round(cy)), "bw": int(bw), "bh": int(bh)})
                    continue
                # Non-empty bar: only accept a genuine half rest sitting cleanly on L3 (not a short beam/slur fragment under L4!)
                if dist_l3 < dist_l4 and not any(abs(cx - h["cx"]) < 1.35 * s for h in heads):
                    rests.append({"kind": "rest", "rest_type": "half", "cx": int(round(cx)), "cy": int(round(cy)), "bw": int(bw), "bh": int(bh)})
                    continue

        # 2. Quarter rest (tall S-zigzag centered on L3, height ~2.1..3.7*S)
        if 0.55 * s <= bw <= 1.65 * s and 2.10 * s <= bh <= 3.70 * s and abs(cy - y_l3) <= 0.85 * s and area >= 0.55 * s * s:
            if bw >= 0.58 * s and fill <= 0.68:
                rests.append({"kind": "rest", "rest_type": "quarter", "cx": int(round(cx)), "cy": int(round(cy)), "bw": int(bw), "bh": int(bh)})
                continue

        # 3. Eighth rest (medium symbol ~1.25..2.25*S tall, sitting around L2..L4)
        if 0.48 * s <= bw <= 1.55 * s and 1.25 * s <= bh <= 2.25 * s and (y_l4 - 0.2 * s <= cy <= y_l2 + 0.35 * s):
            if area >= 0.28 * s * s and fill <= 0.62:
                if not any(abs(cx - h["cx"]) < 0.90 * s for h in heads):
                    rests.append({"kind": "rest", "rest_type": "eighth", "cx": int(round(cx)), "cy": int(round(cy)), "bw": int(bw), "bh": int(bh)})
                    continue

    rests.sort(key=lambda r: r["cx"])
    return rests


def locate_noteheads_in_patch(
    patch_gray: np.ndarray,
    lines_tb: List[float],
    s: float,
    clef: str = "treble",
    x_min_margin: int = 0,
) -> List[Dict]:
    """
    Locate solid and hollow noteheads inside a staff crop patch (grayscale, 0=black, 255=white).
    lines_tb: [y_L5, y_L4, y_L3, y_L2, y_L1] relative to patch_gray.
    Returns list of dicts sorted left-to-right by cx.
    """
    ph, pw = patch_gray.shape
    y_l5, y_l1 = lines_tb[0], lines_tb[4]
    # Clamp strictly to realistic treble/bass pitch band (step -4 .. +16) so neighboring systems never bleed in
    y_min = max(0, int(round(y_l5 - 4.1 * s)))
    y_max = min(ph, int(round(y_l1 + 2.2 * s)))

    ink = (patch_gray < 175).astype(np.uint8) * 255

    # --- 1. Detect HOLLOW noteheads (closed white oval cavities with dark rim) ---
    # Seal tiny 1-2px scan hairline breaks in hollow note rims before finding enclosed white holes
    ink_sealed = cv2.dilate(ink, np.ones((3, 3), dtype=np.uint8), iterations=1)
    white = cv2.bitwise_not(ink_sealed)
    n_w, lab_w, stats_w, cents_w = cv2.connectedComponentsWithStats(white, connectivity=4)

    # First collect raw valid oval/crescent cavities (including ledger-bisected halves)
    raw_cavities: List[Dict] = []
    for i in range(1, n_w):
        x, y, bw, bh, area = stats_w[i]
        if x <= 2 or y <= 2 or (x + bw) >= pw - 2 or (y + bh) >= ph - 2:
            continue
        cx, cy = float(cents_w[i][0]), float(cents_w[i][1])
        if cx < x_min_margin or not (y_min <= cy <= y_max):
            continue
        # Interior hole of a half/whole notehead (or one crescent if bisected by a ledger/staff line)
        if not (0.20 * s <= bh <= 0.85 * s and 0.42 * s <= bw <= 1.25 * s):
            continue
        if area < 0.08 * s * s or area > 0.85 * s * s:
            continue
        aspect = bw / max(1.0, float(bh))
        if not (0.95 <= aspect <= 3.2):
            continue
        # Reject crisp axis-aligned rectangular spaces trapped between staff lines + stems/barlines
        rect_fill = area / max(1.0, float(bw * bh))
        if rect_fill > 0.82 and bh >= 0.55 * s:
            continue

        # Verify thick black rim surrounds the white hole
        rim_pad = max(3, int(round(0.28 * s)))
        ry0, ry1 = max(0, y - rim_pad), min(ph, y + bh + rim_pad)
        rx0, rx1 = max(0, x - rim_pad), min(pw, x + bw + rim_pad)
        sub_hole = (lab_w[ry0:ry1, rx0:rx1] == i).astype(np.uint8) * 255
        dil = cv2.dilate(sub_hole, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rim_pad + 1, 2 * rim_pad + 1)))
        rim = cv2.subtract(dil, sub_hole)
        rim_pixels = int(np.sum(rim > 0))
        if rim_pixels <= 0:
            continue
        dark_on_rim = int(np.sum((ink[ry0:ry1, rx0:rx1] > 0) & (rim > 0)))
        if (dark_on_rim / rim_pixels) < 0.54:
            continue
        raw_cavities.append({"x": x, "y": y, "bw": bw, "bh": bh, "cx": cx, "cy": cy, "area": area, "rect_fill": rect_fill})

    # Merge vertically paired crescents (when a staff/ledger line bisects a single hollow notehead in two)
    used_cav = [False] * len(raw_cavities)
    merged_cavities: List[Dict] = []
    for idx_a, ca in enumerate(raw_cavities):
        if used_cav[idx_a]:
            continue
        used_cav[idx_a] = True
        pair = [ca]
        for idx_b in range(idx_a + 1, len(raw_cavities)):
            if used_cav[idx_b]:
                continue
            cb = raw_cavities[idx_b]
            if abs(ca["cx"] - cb["cx"]) <= 0.62 * s and 0.20 * s <= abs(ca["cy"] - cb["cy"]) <= 0.85 * s:
                used_cav[idx_b] = True
                pair.append(cb)
                break
        if len(pair) == 2:
            x0 = min(p["x"] for p in pair)
            y0 = min(p["y"] for p in pair)
            x1 = max(p["x"] + p["bw"] for p in pair)
            y1 = max(p["y"] + p["bh"] for p in pair)
            merged_cavities.append(
                {
                    "cx": 0.5 * (x0 + x1),
                    "cy": 0.5 * (y0 + y1),
                    "bw": x1 - x0,
                    "bh": y1 - y0,
                    "rect_fill": min(p["rect_fill"] for p in pair),
                }
            )
        else:
            # Keep single cavity if big enough to be a full hollow hole (not a tiny crescent noise)
            if ca["bh"] >= 0.28 * s and ca["area"] >= 0.11 * s * s:
                merged_cavities.append(ca)

    hollow_heads: List[Dict] = []
    for hc in merged_cavities:
        cx, cy = hc["cx"], hc["cy"]
        est_bw = hc["bw"] + 0.38 * s
        est_bh = hc["bh"] + 0.38 * s
        if est_bw > 1.58 * s or est_bh > 1.35 * s:
            continue
        # Check for tall vertical strokes on left and right sides
        up_r, dn_l = _check_stems(ink, cx, cy, est_bw, est_bh, s, min_len_s=1.65)
        # Reject spaces trapped between TWO vertical strokes (barline+stem, or two adjacent stems above/below a beam)
        lx0, lx1 = int(cx - est_bw * 0.55 - 0.35 * s), int(cx - est_bw * 0.20)
        rx0, rx1 = int(cx + est_bw * 0.20), int(cx + est_bw * 0.55 + 0.35 * s)
        left_up = _has_stem_in_band(ink, lx0, lx1, int(cy - 1.5 * s), int(cy + 0.1 * s), thresh=0.72)
        right_up = _has_stem_in_band(ink, rx0, rx1, int(cy - 1.5 * s), int(cy + 0.1 * s), thresh=0.72)
        left_dn = _has_stem_in_band(ink, lx0, lx1, int(cy - 0.1 * s), int(cy + 1.5 * s), thresh=0.72)
        right_dn = _has_stem_in_band(ink, rx0, rx1, int(cy - 0.1 * s), int(cy + 1.5 * s), thresh=0.72)
        if (left_up and right_up) or (left_dn and right_dn) or (left_up and right_dn) or (left_dn and right_up):
            continue
        # Half note has a stem on one side; whole note has no stem, wider oval, clean grid alignment
        has_stem = up_r or dn_l
        st_f = y_to_step_float(cy, lines_tb, s)
        grid_err = abs(st_f - round(st_f))
        if not has_stem:
            # Whole note criteria: wide oval (>=1.10*S), NOT narrow 'tr'/'p' loop, clean step alignment
            if est_bw < 1.10 * s or (hc["bw"] / max(1.0, float(hc["bh"]))) < 1.15 or grid_err > 0.26:
                continue
        hollow_heads.append(
            {
                "cx": int(round(cx)),
                "cy": int(round(cy)),
                "bw": int(round(est_bw)),
                "bh": int(round(est_bh)),
                "kind": "hollow",
                "step_float": st_f,
            }
        )

    # --- 2. Detect SOLID noteheads via UNSPLIT elliptical morphological opening ---
    # Kernel ~0.56*S x 0.50*S erases 2px staff lines, 3px stems, and thin 16th beams,
    # while leaving every solid notehead (even ON a staff line!) 100% unbroken!
    kw = max(5, int(round(0.56 * s)))
    kh = max(5, int(round(0.50 * s)))
    if kw % 2 == 0:
        kw += 1
    if kh % 2 == 0:
        kh += 1
    ell = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kw, kh))
    opened = cv2.morphologyEx(ink, cv2.MORPH_OPEN, ell)

    n_s, lab_s, stats_s, cents_s = cv2.connectedComponentsWithStats(opened, connectivity=8)
    solid_heads: List[Dict] = []
    for i in range(1, n_s):
        x, y, bw, bh, area = stats_s[i]
        cx, cy = float(cents_s[i][0]), float(cents_s[i][1])
        if cx < x_min_margin or not (y_min <= cy <= y_max):
            continue
        # Real full-size solid noteheads measure ~0.95..1.52*S wide and ~0.85..1.48*S tall (aspect ~0.78..1.38)
        # This cleanly rejects key-sig sharps (bh~0.58*S), double beams (bw~1.8..2.2*S, bh~0.7*S), and rests!
        if not (0.82 * s <= bh <= 1.50 * s and 0.92 * s <= bw <= 1.55 * s):
            continue
        aspect = bw / max(1.0, float(bh))
        if not (0.75 <= aspect <= 1.42):
            continue
        fill = area / max(1.0, float(bw * bh))
        if fill < 0.54 or area < 0.50 * s * s:
            continue
        # Every solid notehead in Western notation MUST have a vertical stem!
        up_r, dn_l = _check_stems(ink, cx, cy, bw, bh, s, min_len_s=1.50)
        if not (up_r or dn_l):
            continue
        solid_heads.append(
            {
                "cx": int(round(cx)),
                "cy": int(round(cy)),
                "bw": int(bw),
                "bh": int(bh),
                "kind": "solid",
                "step_float": y_to_step_float(cy, lines_tb, s),
            }
        )

    # --- 3. Merge solid + hollow (drop false hollow spaces wedged directly beside a solid notehead + barline) ---
    merged: List[Dict] = list(solid_heads)
    for hh in hollow_heads:
        # Reject a hollow candidate overlapping or squeezed right against a solid notehead at the same pitch
        too_close_solid = any(
            abs(hh["cx"] - sh["cx"]) < 1.05 * s and abs(hh["cy"] - sh["cy"]) < 0.55 * s
            for sh in solid_heads
        )
        if not too_close_solid:
            merged.append(hh)

    # Prepare staff-line-free ink (used for grace-vs-rest check and accidental left-mark hint)
    horiz_lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, int(2.2 * s)), 1)))
    ink_no_staff = cv2.subtract(ink, horiz_lines)

    # --- 4. Detect small grace-note ovals (~0.50..0.85*S) that ALWAYS have an attached vertical grace stem ---
    gkw = max(3, int(round(0.40 * s)))
    gkh = max(3, int(round(0.38 * s)))
    if gkw % 2 == 0:
        gkw += 1
    if gkh % 2 == 0:
        gkh += 1
    g_open = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (gkw, gkh)))
    n_g, _, stats_g, cents_g = cv2.connectedComponentsWithStats(g_open, connectivity=8)
    for i in range(1, n_g):
        x, y, bw, bh, area = stats_g[i]
        cx, cy = float(cents_g[i][0]), float(cents_g[i][1])
        if cx < x_min_margin or not (y_min <= cy <= y_max):
            continue
        if not (0.50 * s <= bh <= 0.88 * s and 0.50 * s <= bw <= 0.92 * s):
            continue
        aspect = bw / max(1.0, float(bh))
        if not (0.78 <= aspect <= 1.38):
            continue
        fill = area / max(1.0, float(bw * bh))
        if fill < 0.56:
            continue
        if any(abs(cx - mh["cx"]) < 0.72 * s and abs(cy - mh["cy"]) < 0.72 * s for mh in merged):
            continue
        # Grace notes ALWAYS have a vertical grace stem (~1.1*S+)
        up_r, dn_l = _check_stems(ink, cx, cy, bw, bh, s, min_len_s=1.05)
        if not (up_r or dn_l):
            continue
        # Reject quarter-rest bottom curls: a quarter rest has a thick dark zig-zag body DIRECTLY above cx
        # (whereas a real grace note has clean white space directly above its center, with only a thin stem at the edge)
        if up_r and not dn_l:
            ab_y0 = max(0, int(round(cy - 1.35 * s)))
            ab_y1 = max(0, int(round(cy - 0.55 * s)))
            ab_x0 = max(0, int(round(cx - 0.22 * s)))
            ab_x1 = min(pw, int(round(cx + 0.22 * s)))
            if ab_y1 > ab_y0 and ab_x1 > ab_x0:
                center_above_ink = float(np.mean(ink_no_staff[ab_y0:ab_y1, ab_x0:ab_x1] > 0))
                if center_above_ink > 0.38:
                    continue
        merged.append(
            {
                "cx": int(round(cx)),
                "cy": int(round(cy)),
                "bw": int(bw),
                "bh": int(bh),
                "kind": "small",
                "step_float": y_to_step_float(cy, lines_tb, s),
            }
        )

    # Sort left-to-right and enrich with pitch name, grid error, and left-accidental hint
    merged.sort(key=lambda d: (d["cx"], d["cy"]))

    # Prepare beam mask DIRECTLY from `ink` (NOT `ink_no_staff`, which erases horizontal beams!):
    # Keep ONLY real wide beams (width >= 1.50*S) for beam counting so isolated quarter notes near
    # slurs/rests never get false beam hits! Unbeamed single eighth flags are detected separately below.
    thick_horiz = cv2.morphologyEx(
        ink,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (max(9, int(round(0.42 * s))), max(5, int(round(0.18 * s))))),
    )
    n_b0, lab_b0, stats_b0, _ = cv2.connectedComponentsWithStats(thick_horiz, connectivity=8)
    real_beams_mask = np.zeros_like(thick_horiz)
    for bi in range(1, n_b0):
        if stats_b0[bi, cv2.CC_STAT_WIDTH] >= int(round(1.50 * s)):
            real_beams_mask[lab_b0 == bi] = 255

    # First pass: compute stem geometry, beam/flag count, and augmentation dots for every detected notehead
    pre_results: List[Dict] = []
    for idx, h_item in enumerate(merged, start=1):
        st_f = h_item["step_float"]
        st_i = int(round(st_f))
        pitch = step_to_pitch(st_i, clef=clef)
        grid_err = round(abs(st_f - st_i), 2)
        cx, cy = h_item["cx"], h_item["cy"]
        kind = h_item["kind"]

        stem_dir, stem_x, stem_tip_y = _find_stem_geometry(ink, cx, cy, h_item["bw"], h_item["bh"], s)
        beam_count = 0
        if kind == "solid" and stem_dir in ("up", "down"):
            if stem_dir == "up":
                by0 = max(0, stem_tip_y - int(round(0.14 * s)))
                by1 = min(int(round(cy - 0.72 * s)), stem_tip_y + int(round(1.60 * s)))
            else:
                by0 = max(int(round(cy + 0.72 * s)), stem_tip_y - int(round(1.60 * s)))
                by1 = min(ph, stem_tip_y + int(round(0.14 * s)))
            b_left = _count_beam_bands(real_beams_mask, stem_x - int(round(0.58 * s)), stem_x - int(round(0.16 * s)), by0, by1, s)
            b_right = _count_beam_bands(real_beams_mask, stem_x + int(round(0.16 * s)), stem_x + int(round(0.58 * s)), by0, by1, s)
            beam_count = max(b_left, b_right)
            # If this stem IS connected to a real wide beam (>=1), re-count with full `thick_horiz`
            # so short 16th secondary beam stubs (e.g. dotted-eighth + 16th) are accurately counted as 2!
            if beam_count >= 1:
                tl = _count_beam_bands(thick_horiz, stem_x - int(round(0.58 * s)), stem_x - int(round(0.16 * s)), by0, by1, s)
                tr = _count_beam_bands(thick_horiz, stem_x + int(round(0.16 * s)), stem_x + int(round(0.58 * s)), by0, by1, s)
                beam_count = max(beam_count, tl, tr)
            # If no wide beam connects this stem, check for an unbeamed single curved eighth flag
            # extending strictly to the RIGHT of the stem tip (e.g., isolated eighth note before a rest!)
            if beam_count == 0 and by1 > by0:
                fx0 = min(pw, stem_x + max(3, int(round(0.14 * s))))
                fx1 = min(pw, stem_x + int(round(0.95 * s)))
                if stem_dir == "up":
                    fy0 = max(0, stem_tip_y)
                    fy1 = min(int(round(cy - 0.45 * s)), stem_tip_y + int(round(1.85 * s)))
                else:
                    fy0 = max(int(round(cy + 0.45 * s)), stem_tip_y - int(round(1.85 * s)))
                    fy1 = min(ph, stem_tip_y + 2)
                if fx1 > fx0 + 4 and fy1 > fy0 + int(round(0.75 * s)):
                    f_sub = ink_no_staff[fy0:fy1, fx0:fx1]
                    # A true curved eighth flag sweeps both horizontally (>=0.38*S) and vertically (>=0.85*S)
                    # strictly on the right of the stem with solid dark curve pixels (not a flat 0.2*S slur!)
                    row_has = np.any(f_sub > 0, axis=1)
                    col_has = np.any(f_sub > 0, axis=0)
                    v_span = int(np.sum(row_has))
                    h_span = int(np.sum(col_has))
                    f_area = int(np.sum(f_sub > 0))
                    # Ensure left side of stem tip is clean (a slur passing through stem would appear on both sides)
                    lx0_f = max(0, stem_x - int(round(0.65 * s)))
                    lx1_f = max(0, stem_x - max(3, int(round(0.14 * s))))
                    l_ink = int(np.sum(ink_no_staff[fy0:fy1, lx0_f:lx1_f] > 0)) if lx1_f > lx0_f else 0
                    if v_span >= int(round(0.95 * s)) and h_span >= int(round(0.38 * s)) and f_area >= int(round(0.16 * s * s)) and l_ink < int(round(0.10 * s * s)):
                        beam_count = 1

        has_dot = _detect_augmentation_dot(ink_no_staff, cx, cy, h_item["bw"], s) if kind != "small" else False

        if kind == "small":
            rhythm_hint = "grace"
        elif kind == "hollow":
            rhythm_hint = ("half." if has_dot else "half") if stem_dir != "none" else "whole"
        else:
            base_r = {0: "quarter", 1: "eighth", 2: "16th", 3: "32nd"}.get(beam_count, "16th")
            rhythm_hint = f"{base_r}." if has_dot else base_r

        pre_results.append(
            {
                "id": idx,
                "cx": cx,
                "cy": cy,
                "bw": h_item["bw"],
                "bh": h_item["bh"],
                "kind": kind,
                "pitch": pitch,
                "step_float": round(st_f, 2),
                "grid_err": grid_err,
                "stem_dir": stem_dir,
                "stem_x": stem_x,
                "stem_tip_y": stem_tip_y,
                "beam_count": beam_count,
                "has_dot": has_dot,
                "rhythm_hint": rhythm_hint,
                "acc_hint": None,
                "acc_box": None,
                "left_mark_hint": False,
            }
        )

    # Second pass: build clean symbols-only mask (staff lines, noteheads, stems, wide beams, barlines erased!)
    # Detect REAL accidental glyphs (# / b / natural) inside the tight left ROI right before each notehead.
    # Cropping the tight ROI cleanly separates accidentals even when a slur arc touches the top of a sharp!
    sym_mask = _build_symbols_only_mask(ink, thick_horiz, pre_results, lines_tb, s)
    sym_after_acc = sym_mask.copy()

    for idx_h, h in enumerate(pre_results):
        cx, cy, bw = h["cx"], h["cy"], h["bw"]
        prev_h = pre_results[idx_h - 1] if idx_h > 0 else None
        gx0 = max(x_min_margin, int(round(cx - 2.15 * s)))
        if prev_h is not None:
            # When consecutive notes sit on different vertical pitch rows (e.g. ascending 3rd A4->C#5),
            # a squeezed sharp can slightly overhang prev_cx (prev notehead is already erased on its own row!)
            if abs(cy - prev_h["cy"]) >= 0.75 * s:
                gx0 = max(gx0, int(round(prev_h["cx"] - 0.15 * s)))
            else:
                gx0 = max(gx0, int(round(prev_h["cx"] + 0.15 * s)))
        gx1 = int(round(cx - bw * 0.42))
        if gx1 - gx0 < max(8, int(round(0.32 * s))):
            continue
        gy0 = max(0, int(round(cy - 1.85 * s)))
        gy1 = min(ph, int(round(cy + 1.50 * s)))
        if gy1 - gy0 < int(round(1.2 * s)):
            continue

        roi = sym_after_acc[gy0:gy1, gx0:gx1]
        # Keep only vertical-capable strokes inside ROI (3px horizontal dilation handles slightly slanted Breitkopf sharps!)
        roi_33 = cv2.dilate(roi, np.ones((3, 3), dtype=np.uint8), iterations=1)
        v_open = cv2.morphologyEx(roi_33, cv2.MORPH_OPEN, np.ones((max(5, int(round(0.32 * s))), 1), dtype=np.uint8))
        col_spans = np.sum(roi_33 > 0, axis=0)
        if col_spans.size == 0 or int(np.max(col_spans)) < int(round(0.95 * s)):
            continue
        if int(np.sum(v_open > 0)) < int(round(0.16 * s * s)):
            continue

        # Find tight bounding box of the accidental symbol inside ROI (using 3x1 vertical seal only, no horizontal bloat)
        roi_d = cv2.dilate(roi, np.ones((3, 1), dtype=np.uint8), iterations=1)
        n_r, lab_r, stats_r, cents_r = cv2.connectedComponentsWithStats(roi_d, connectivity=8)
        valid_boxes = []
        for ri in range(1, n_r):
            rx, ry, rw, rh, rarea = stats_r[ri]
            if rarea < 0.08 * s * s or rh < 0.45 * s:
                continue
            # Must sit near notehead vertical band (not a stray dot way up at top of ROI)
            if (gy0 + ry) > cy + 0.55 * s or (gy0 + ry + rh) < cy - 0.65 * s:
                continue
            valid_boxes.append((rx, ry, rw, rh, rarea))
        if not valid_boxes:
            continue
        rx0 = min(b[0] for b in valid_boxes)
        ry0 = min(b[1] for b in valid_boxes)
        rx1 = max(b[0] + b[2] for b in valid_boxes)
        ry1 = max(b[1] + b[3] for b in valid_boxes)
        aw, ah = rx1 - rx0, ry1 - ry0
        tot_area = sum(b[4] for b in valid_boxes)
        if not (1.10 * s <= ah <= 3.30 * s and 0.28 * s <= aw <= 1.50 * s and tot_area >= 0.20 * s * s):
            continue
        # Confirm it spans the notehead's pitch row
        ax, ay = gx0 + rx0, gy0 + ry0
        if ay > cy + 0.45 * s or (ay + ah) < cy - 0.55 * s:
            continue

        sub_acc = sym_after_acc[ay : ay + ah, ax : ax + aw]
        acc_kind = _classify_accidental_glyph(sub_acc, ay, ah, float(cy), s)
        h["acc_hint"] = acc_kind
        h["acc_box"] = [int(ax), int(ay), int(aw), int(ah)]
        h["left_mark_hint"] = True
        # Erase detected accidental from sym_after_acc so it is never mistaken for a rest
        cv2.rectangle(
            sym_after_acc,
            (max(0, ax - 2), max(0, ay - 2)),
            (min(pw - 1, ax + aw + 2), min(ph - 1, ay + ah + 2)),
            0,
            -1,
        )

    # Third pass: detect rests from remaining clean symbols and interleave with noteheads left-to-right!
    rests = _detect_rests_in_symbols(sym_after_acc, pre_results, lines_tb, s, x_min_margin=x_min_margin)
    for r in rests:
        pre_results.append(
            {
                "id": 0,
                "cx": r["cx"],
                "cy": r["cy"],
                "bw": r["bw"],
                "bh": r["bh"],
                "kind": "rest",
                "pitch": f"REST:{r['rest_type']}",
                "rest_type": r["rest_type"],
                "step_float": 4.0,
                "grid_err": 0.0,
                "stem_dir": "none",
                "beam_count": 0,
                "has_dot": False,
                "rhythm_hint": r["rest_type"],
                "acc_hint": None,
                "acc_box": None,
                "left_mark_hint": False,
            }
        )

    pre_results.sort(key=lambda d: (d["cx"], d["cy"]))
    for new_id, item in enumerate(pre_results, start=1):
        item["id"] = new_id
        # Drop internal stem_x/stem_tip_y before returning compact JSON metadata
        item.pop("stem_x", None)
        item.pop("stem_tip_y", None)
    return pre_results


def _load_tag_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def draw_notehead_annotations(
    img: Image.Image,
    heads: List[Dict],
    left_margin: int,
    top_margin: int,
    s: float,
    tag_strip_y: int | None = None,
) -> Image.Image:
    """Draws subtle bounding boxes and numbered pitch tags in a clean top strip (never covering accidentals/beams)."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    font = _load_tag_font(max(13, int(round(0.46 * s))))

    base_y = tag_strip_y if tag_strip_y is not None else (top_margin + 4)
    # Alternate 2 vertical label rows inside the top strip so dense 16th-note tags never collide!
    row_ys = [base_y, base_y + max(20, int(round(0.76 * s)))]
    for idx, h in enumerate(heads):
        cx = left_margin + h["cx"]
        cy = top_margin + h["cy"]
        bw = h["bw"]
        bh = h["bh"]
        kind = h["kind"]
        if kind == "rest":
            col = (125, 45, 190)
        elif kind == "hollow":
            col = (0, 150, 180)
        elif kind == "small":
            col = (180, 90, 0)
        else:
            col = (0, 145, 55)
        draw.rectangle([cx - bw // 2 - 2, cy - bh // 2 - 2, cx + bw // 2 + 2, cy + bh // 2 + 2], outline=col, width=2)

        # Highlight detected accidental symbol right on the score with a crisp magenta box!
        acc_box = h.get("acc_box")
        acc_hint = h.get("acc_hint")
        if acc_box:
            ax, ay, aw, ah = acc_box
            draw.rectangle(
                [left_margin + ax - 2, top_margin + ay - 2, left_margin + ax + aw + 2, top_margin + ay + ah + 2],
                outline=(220, 0, 140),
                width=2,
            )

        if kind == "rest":
            tag = f"{h['id']}:R({h.get('rest_type','?')[:1]})"
        else:
            acc_str = acc_hint if acc_hint in ("#", "b", "n") else ("!" if acc_hint else "")
            p_txt = h["pitch"]
            if acc_str in ("#", "b", "n") and len(p_txt) >= 2:
                p_txt = p_txt[0] + acc_str + p_txt[1:]
            tag = f"{h['id']}:{p_txt}"
            if kind == "hollow":
                tag += "(o)"
            elif kind == "small":
                tag += "(s)"
            elif acc_str == "!":
                tag += "[ACC]"

        ly = row_ys[idx % 2]
        bbox = draw.textbbox((0, 0), tag, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = max(left_margin + 2, cx - tw // 2)
        draw.rectangle([tx - 2, ly - 1, tx + tw + 2, ly + th + 2], fill=(255, 255, 240), outline=col, width=1)
        draw.text((tx, ly), tag, fill=col, font=font)
        # Subtle vertical tick from tag down toward notehead top
        draw.line([(cx, ly + th + 2), (cx, max(ly + th + 2, cy - bh // 2 - 3))], fill=col, width=1)
    return out


if __name__ == "__main__":
    # Quick standalone test on Mozart K.313 Page 1 Systems 3-6
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from staff_ruler_slicer import render_input_pages, deskew_if_needed, detect_staves, detect_barlines, refine_local_staff_lines

    pdf = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    _, raw = render_input_pages(pdf, dpi=450, pages=[1])[0]
    gray, _ = deskew_if_needed(raw)
    staves = detect_staves(gray)
    for sys_no in [3, 4, 5, 6]:
        st = staves[sys_no - 1]
        bars = detect_barlines(gray, st)
        s = st["space"]
        print(f"\n=== Sys {sys_no} (bars={len(bars)-1}, s={s:.1f}px) ===")
        for b_idx in range(len(bars) - 1):
            bx0 = max(0, bars[b_idx] - int(0.4 * s))
            bx1 = min(gray.shape[1], bars[b_idx + 1] + int(0.4 * s))
            y0 = max(0, int(round(st["y_l5"] - 5.2 * s)))
            y1 = min(gray.shape[0], int(round(st["y_l1"] + 4.2 * s)))
            patch = gray[y0:y1, bx0:bx1]
            approx_rel = [y - y0 for y in st["lines_top_to_bottom"]]
            patch, refined = refine_local_staff_lines(patch, approx_rel, s)
            # Skip clef+keysig on first measure of each system (~4.2*S from left edge)
            xmin = int(4.4 * s) if b_idx == 0 else int(0.5 * s)
            heads = locate_noteheads_in_patch(patch, refined, s, clef="treble", x_min_margin=xmin)
            seq = " ".join(
                f"{h['pitch']}{'(o)' if h['kind']=='hollow' else ('(s)' if h['kind']=='small' else '')}{'*' if h['left_mark_hint'] else ''}"
                for h in heads
            )
            print(f"  bar {b_idx+1}: [{len(heads)}] {seq}")
