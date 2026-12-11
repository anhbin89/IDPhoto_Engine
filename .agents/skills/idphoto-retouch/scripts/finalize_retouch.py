#!/usr/bin/env python3
"""
Stage 1 Finalize Script for IDPhoto_Engine.
- Uses shared .agents/lib/image_io.py & color_srgb.py (.venv, UTF-8, MAX_IMAGE_PIXELS=None).
- Normalizes AI-retouched image to sRGB (Relative Colorimetric + BPC) and matches it cleanly
  back to the EXACT original (W, H) without stretching.
- Saves Baseline JPEG (progressive=False, quality=100, subsampling=0) with sRGB ICC & DPI metadata.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from image_io import ensure_venv, init_image_backends, load_image_srgb  # noqa: E402

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
init_image_backends()

from PIL import Image  # noqa: E402
from color_srgb import save_jpeg_srgb  # noqa: E402


def match_exact_dimensions(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Match exact target (W, H) without distortion using minimal center-fit + Lanczos."""
    cur_w, cur_h = img.size
    if cur_w == target_w and cur_h == target_h:
        return img

    cur_ratio = cur_w / cur_h
    target_ratio = target_w / target_h

    # If aspect ratio drifted slightly, center-crop minimally before resizing so face is never stretched
    if abs(cur_ratio - target_ratio) > 0.002:
        if cur_ratio > target_ratio:
            new_w = round(cur_h * target_ratio)
            left = (cur_w - new_w) // 2
            img = img.crop((left, 0, left + new_w, cur_h))
        else:
            new_h = round(cur_w / target_ratio)
            top = (cur_h - new_h) // 2
            img = img.crop((0, top, cur_w, top + new_h))

    return img.resize((target_w, target_h), Image.Resampling.LANCZOS)


def main() -> None:
    parser = argparse.ArgumentParser(description="Finalize Stage 1 retouched image at original dimensions.")
    parser.add_argument("--ai-image", required=True, help="Path to AI-retouched image.")
    parser.add_argument("--target-output", required=True, help="Destination path (tengoc_retouch.jpg).")
    parser.add_argument("--width", type=int, required=True, help="Exact original width in pixels.")
    parser.add_argument("--height", type=int, required=True, help="Exact original height in pixels.")
    parser.add_argument("--dpi", type=int, default=300, help="DPI metadata to embed (default: 300).")
    parser.add_argument(
        "--quality",
        type=int,
        default=100,
        help="JPEG quality (default: 100; only change if user explicitly requests).",
    )
    args = parser.parse_args()

    ai_path = Path(args.ai_image).expanduser().resolve()
    out_path = Path(args.target_output).expanduser().resolve()

    img, warn = load_image_srgb(ai_path)
    if warn:
        print(f"[CẢNH BÁO] {ai_path.name}: {warn}", file=sys.stderr)

    ai_w, ai_h = img.size
    img = match_exact_dimensions(img, args.width, args.height)

    save_jpeg_srgb(img, out_path, dpi=(args.dpi, args.dpi), quality=args.quality)

    result = {
        "output_path": str(out_path),
        "ai_input_size": [ai_w, ai_h],
        "final_size": list(img.size),
        "dpi": [args.dpi, args.dpi],
        "icc_profile": "sRGB",
        "format": "JPEG (Baseline, 4:4:4)",
        "quality": args.quality,
        "file_size_bytes": out_path.stat().st_size,
    }
    if warn:
        result["warning"] = warn
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
