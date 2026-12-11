#!/usr/bin/env python3
"""
Stage 1 Prep Script for IDPhoto_Engine.
- Accepts a single image file or a directory of images (recursively skipping hidden/system junk).
- Uses shared .agents/lib/image_io.py & color_srgb.py (.venv, UTF-8, MAX_IMAGE_PIXELS=None).
- Decodes PSD/PSB/HEIC/TIFF/PNG/JPG/WebP/BMP/GIF and applies EXIF orientation.
- Normalizes any input color space to sRGB (RGB 8-bit) using Relative Colorimetric + BPC.
- Saves clean sRGB staging copies (Baseline JPEG, quality=100, subsampling=0, sRGB ICC)
  without modifying original files.
- Emits manifest.json with exact original dimensions, DPI, and sibling output paths.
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

from image_io import (  # noqa: E402
    collect_images_recursive,
    ensure_venv,
    init_image_backends,
    load_image_raw_with_meta,
)

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
init_image_backends()

from color_srgb import (  # noqa: E402
    WHITE,
    convert_to_srgb_rgb,
    describe_icc_profile,
    save_jpeg_srgb,
)


def compute_target_output(input_root: Path, file_path: Path) -> Path:
    if input_root.is_file():
        return file_path.parent / f"{file_path.stem}_retouch.jpg"
    out_folder = input_root.parent / f"{input_root.name}_retouch"
    rel = file_path.relative_to(input_root)
    return out_folder / rel.parent / f"{file_path.stem}_retouch.jpg"


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare ID photo(s) in sRGB for Stage 1 retouching.")
    parser.add_argument("--input", required=True, help="Path to input image file or folder.")
    parser.add_argument("--work-dir", required=True, help="Temporary working directory for sRGB staging.")
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    work_dir = Path(args.work_dir).expanduser().resolve()
    staged_dir = work_dir / "staged_srgb"
    ai_dir = work_dir / "ai_outputs"
    staged_dir.mkdir(parents=True, exist_ok=True)
    ai_dir.mkdir(parents=True, exist_ok=True)

    images = collect_images_recursive(input_path)

    entries = []
    warnings = []
    for idx, img_path in enumerate(images, start=1):
        raw_img, icc_bytes, dpi, _ = load_image_raw_with_meta(img_path)
        src_profile = describe_icc_profile(icc_bytes)
        srgb_img, warn = convert_to_srgb_rgb(raw_img, icc_bytes=icc_bytes, alpha_bg_color=WHITE)
        if warn:
            msg = f"{img_path.name}: {warn}"
            warnings.append(msg)
            print(f"[CẢNH BÁO] {msg}", file=sys.stderr)

        width, height = srgb_img.size
        staged_name = f"{idx:03d}_{img_path.stem}_srgb.jpg"
        staged_path = staged_dir / staged_name
        save_jpeg_srgb(srgb_img, staged_path, dpi=dpi, quality=100)

        target_output = compute_target_output(input_path, img_path)
        entry = {
            "index": idx,
            "original_path": str(img_path),
            "staged_srgb_path": str(staged_path),
            "target_output_path": str(target_output),
            "width": width,
            "height": height,
            "dpi": [dpi[0], dpi[1]],
            "source_profile": src_profile,
        }
        if warn:
            entry["warning"] = warn
        entries.append(entry)

    manifest = {
        "input_path": str(input_path),
        "input_type": "file" if input_path.is_file() else "folder",
        "output_root": (
            str(entries[0]["target_output_path"])
            if input_path.is_file()
            else str(input_path.parent / f"{input_path.name}_retouch")
        ),
        "count": len(entries),
        "warnings": warnings,
        "items": entries,
    }

    manifest_path = work_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(json.dumps({"manifest_path": str(manifest_path), **manifest}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
