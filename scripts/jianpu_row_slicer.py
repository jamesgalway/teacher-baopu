#!/usr/bin/env python3
"""
Zero-OMR Row Slicer for Chinese Numbered Musical Notation (简谱 Jianpu).

Pure 2D image geometry (PyMuPDF + OpenCV + NumPy + Pillow):
1. Renders PDF page (or loads a photo/image) at high DPI (default 450).
2. Gently deskews scanned/photographed Jianpu sheets.
3. Splits the page into crisp horizontal music-row strips with generous vertical padding
   so octave dots above (e.g. 1̇ / 1̈) and rhythm underlines / low dots below (=== / 1̣)
   are NEVER clipped.
4. Optionally splits wide rows horizontally into 2 overlapping halves for dense traditional
   Chinese music (民乐) scores so every grace note, bow mark, and accidental stays huge.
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


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\segoeui.ttf",
    ):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_pages(input_path: Path, dpi: int, pages: List[int] | None) -> List[Tuple[int, np.ndarray]]:
    ext = input_path.suffix.lower()
    out: List[Tuple[int, np.ndarray]] = []
    if ext == ".pdf":
        doc = fitz.open(str(input_path))
        indices = pages if pages else list(range(1, len(doc) + 1))
        for pno in indices:
            if 1 <= pno <= len(doc):
                pix = doc[pno - 1].get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), colorspace=fitz.csGRAY, alpha=False)
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
                out.append((pno, arr))
        doc.close()
    else:
        arr = np.array(Image.open(str(input_path)).convert("L"), dtype=np.uint8)
        out.append((1, arr))
    return out


def deskew_gray(gray: np.ndarray) -> Tuple[np.ndarray, float]:
    h, w = gray.shape
    dark = (gray < 185).astype(np.uint8) * 255
    edges = cv2.Canny(dark, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720.0, threshold=max(80, w // 18), minLineLength=max(100, w // 12), maxLineGap=12)
    if lines is None:
        return gray, 0.0
    angles = []
    for x1, y1, x2, y2 in lines[:, 0, :]:
        if abs(x2 - x1) < 80:
            continue
        ang = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
        if -4.5 <= ang <= 4.5:
            angles.append(ang)
    if len(angles) < 4:
        return gray, 0.0
    med = float(np.median(angles))
    if abs(med) < 0.15:
        return gray, 0.0
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), med, 1.0)
    rotated = cv2.warpAffine(gray, mat, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    return rotated, med


def detect_jianpu_rows(gray: np.ndarray) -> List[Tuple[int, int]]:
    """
    Detect horizontal ink bands (title/header + each Jianpu music line + lyrics) by merging
    closely spaced sub-bands (octave dots above, rhythm underlines and lyrics directly below).
    """
    h, w = gray.shape
    local_dark = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 41, 14)
    global_dark = (gray < 200).astype(np.uint8) * 255
    dark = cv2.bitwise_or(global_dark, local_dark)

    # Ignore extreme outer 3% margins (scanner borders / page numbers)
    x0, x1 = int(w * 0.03), int(w * 0.97)
    row_ink = np.sum(dark[:, x0:x1] > 0, axis=1)
    min_ink = max(12, int((x1 - x0) * 0.004))
    active = row_ink >= min_ink

    # Raw contiguous vertical segments
    raw_segs: List[Tuple[int, int]] = []
    in_seg = False
    seg_s = 0
    for y in range(h):
        if active[y] and not in_seg:
            seg_s = y
            in_seg = True
        elif not active[y] and in_seg:
            if y - seg_s >= max(4, int(h * 0.001)):
                raw_segs.append((seg_s, y - 1))
            in_seg = False
    if in_seg:
        raw_segs.append((seg_s, h - 1))

    if not raw_segs:
        return []

    # Merge sub-elements belonging to the same Jianpu row (octave dots, slurs, underlines)
    # Typical gap between dots/underlines and main digits is <= 0.9% of page height;
    # gap between separate Jianpu rows is typically >= 1.8% of page height.
    merge_gap = max(14, int(round(h * 0.011)))
    merged: List[Tuple[int, int]] = [raw_segs[0]]
    for y0, y1 in raw_segs[1:]:
        py0, py1 = merged[-1]
        if y0 - py1 <= merge_gap:
            merged[-1] = (py0, y1)
        else:
            merged.append((y0, y1))

    # Filter out tiny stray noise slivers (< 0.4% page height)
    min_band_h = max(16, int(round(h * 0.004)))
    return [(y0, y1) for (y0, y1) in merged if (y1 - y0 + 1) >= min_band_h]


def add_banner(patch_gray: np.ndarray, title: str) -> Image.Image:
    rgb = Image.fromarray(patch_gray).convert("RGB")
    banner_h = 42
    canvas = Image.new("RGB", (rgb.width, rgb.height + banner_h), (245, 248, 252))
    canvas.paste(rgb, (0, banner_h))
    draw = ImageDraw.Draw(canvas)
    draw.line([(0, banner_h - 1), (canvas.width, banner_h - 1)], fill=(190, 200, 215), width=2)
    font = load_font(22)
    draw.text((14, 9), title, fill=(20, 35, 60), font=font)
    return canvas


def process_jianpu(
    input_path: Path,
    out_dir: Path,
    *,
    dpi: int = 450,
    pages: List[int] | None = None,
    split_halves: bool = True,
) -> Dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered = render_pages(input_path, dpi=dpi, pages=pages)
    manifest: Dict = {
        "input": str(input_path),
        "notation": "jianpu",
        "dpi": dpi,
        "split_halves": split_halves,
        "pages": [],
    }

    for pno, raw_gray in rendered:
        gray, skew = deskew_gray(raw_gray)
        h, w = gray.shape
        rows = detect_jianpu_rows(gray)

        # Save numbered overview image
        ov = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
        for idx, (y0, y1) in enumerate(rows, start=1):
            cv2.rectangle(ov, (int(w * 0.02), y0), (int(w * 0.98), y1), (0, 120, 255), 3)
            cv2.putText(ov, f"R{idx}", (10, max(35, y0 + 30)), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (220, 20, 40), 3)
        scale = min(1.0, 1400.0 / w)
        ov_small = cv2.resize(ov, (int(w * scale), int(h * scale)))
        ov_path = out_dir / f"page{pno:02d}_overview.png"
        Image.fromarray(ov_small).save(str(ov_path))

        pad_y = max(24, int(round(h * 0.008)))
        x_left = max(0, int(round(w * 0.02)))
        x_right = min(w, int(round(w * 0.98)))
        mid_x = (x_left + x_right) // 2
        overlap_x = int(round((x_right - x_left) * 0.06))

        rows_meta = []
        for idx, (y0, y1) in enumerate(rows, start=1):
            cy0 = max(0, y0 - pad_y)
            cy1 = min(h, y1 + pad_y)
            full_patch = gray[cy0:cy1, x_left:x_right]
            row_files = []
            if split_halves and (x_right - x_left) >= 1200 and (y1 - y0) >= int(h * 0.015):
                left_patch = gray[cy0:cy1, x_left : min(x_right, mid_x + overlap_x)]
                right_patch = gray[cy0:cy1, max(x_left, mid_x - overlap_x) : x_right]
                p_l = out_dir / f"p{pno:02d}_row{idx:02d}_left.png"
                p_r = out_dir / f"p{pno:02d}_row{idx:02d}_right.png"
                add_banner(left_patch, f"Jianpu P{pno} Row {idx} (Left Half)").save(str(p_l))
                add_banner(right_patch, f"Jianpu P{pno} Row {idx} (Right Half)").save(str(p_r))
                row_files.extend([str(p_l), str(p_r)])
            else:
                p_full = out_dir / f"p{pno:02d}_row{idx:02d}.png"
                add_banner(full_patch, f"Jianpu P{pno} Row {idx}").save(str(p_full))
                row_files.append(str(p_full))

            rows_meta.append(
                {
                    "row": idx,
                    "y_range": [cy0, cy1],
                    "files": row_files,
                }
            )

        manifest["pages"].append(
            {
                "page": pno,
                "width": w,
                "height": h,
                "skew_corrected_deg": round(skew, 3),
                "row_count": len(rows),
                "overview": str(ov_path),
                "rows": rows_meta,
            }
        )

    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Zero-OMR Row Slicer for Jianpu (简谱) PDFs and photos")
    parser.add_argument("input", type=Path, help="Input Jianpu PDF or image file")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory")
    parser.add_argument("--dpi", type=int, default=450, help="PDF render DPI (default: 450)")
    parser.add_argument("--pages", type=str, default="", help="Comma-separated 1-based pages, e.g. 1,2")
    parser.add_argument("--no-split", action="store_true", help="Do not split wide rows into left/right halves")
    args = parser.parse_args()

    pages = [int(x.strip()) for x in args.pages.split(",") if x.strip()] if args.pages else None
    manifest = process_jianpu(
        input_path=args.input,
        out_dir=args.out_dir,
        dpi=args.dpi,
        pages=pages,
        split_halves=not args.no_split,
    )
    for p in manifest["pages"]:
        print(f"Page {p['page']}: {p['width']}x{p['height']} skew={p['skew_corrected_deg']}deg rows={p['row_count']}")


if __name__ == "__main__":
    main()
