#!/usr/bin/env python3
"""
Stage 1 Fast Prep Script for IDPhoto_Engine (`idphoto-retouch`).
- Accepts a single image file or a directory of images (skipping hidden/system junk).
- Smart fast-path for speed (< 5ms when optimal, ~0.2s even for 24-45MP):
    1. Zero-Decode Bypass: If input is already `.jpg/.jpeg/.jfif`, `<= 2 MB`, upright EXIF
       (Orientation=1), `RGB` mode, AND already `sRGB` (or untagged RGB `<= 2 MB`),
       copies bytes directly to staging (`shutil.copy2`) without re-encoding or ICC transform!
    2. Smart Resize + sRGB Convert: Only decodes/converts when:
       - Color space is non-sRGB (Display P3, Adobe RGB, CMYK, Grayscale, RGBA...), OR
       - File size `> 2 MB` (including untagged `> 2 MB`), OR
       - Format is non-JPEG (.heic, .png, .psd, .webp, .tif...), OR
       - EXIF orientation != 1.
       Whenever file size `> 2 MB` and long edge `> --max-edge` (default `2048 px`, optimal
       native ceiling for Nano Banana), resizes down to `2048 px` FIRST (making ICC transform
       and subagent upload up to 10x faster) and embeds sRGB ICC.
- Never modifies original files.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from image_io import (  # noqa: E402
    ORIENTATION_TAG,
    collect_images_recursive,
    ensure_venv,
    init_image_backends,
    load_image_raw_with_meta,
    prune_stale_staging,
    valid_dpi,
)

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
init_image_backends()

from PIL import Image  # noqa: E402
from color_srgb import (  # noqa: E402
    WHITE,
    convert_to_srgb_rgb,
    describe_icc_profile,
    extract_icc_profile,
    is_standard_srgb_icc,
    save_jpeg_srgb,
)

TWO_MB_BYTES = 2 * 1024 * 1024
JPEG_FAST_EXTS = {".jpg", ".jpeg", ".jfif"}
DEFAULT_AI_MAX_EDGE = 2048  # Optimal native resolution ceiling for Nano Banana


def compute_target_output(input_root: Path, file_path: Path) -> Path:
    if input_root.is_file():
        return file_path.parent / f"{file_path.stem}_retouch.jpg"
    out_folder = input_root.parent / f"{input_root.name}_retouch"
    rel = file_path.relative_to(input_root)
    return out_folder / rel.parent / f"{file_path.stem}_retouch.jpg"


def try_inspect_fast_bypass_jpeg(
    img_path: Path,
    file_size: int,
) -> tuple[bool, tuple[int, int], tuple[int, int], str]:
    """
    Header-only check (no pixel decode!) to see if a <= 2MB JPEG can be copied straight to staging:
    - Must be <= 2 MB, `.jpg/.jpeg/.jfif`, mode == 'RGB', EXIF orientation == 1
    - ICC is either already standard sRGB OR missing/untagged (since file <= 2 MB).
    Returns `(can_bypass, (w, h), dpi, profile_desc)`.
    """
    if file_size > TWO_MB_BYTES or img_path.suffix.lower() not in JPEG_FAST_EXTS:
        return False, (0, 0), (300, 300), ""
    try:
        with Image.open(img_path) as opened:
            if opened.format != "JPEG" or opened.mode != "RGB":
                return False, (0, 0), (300, 300), ""
            orientation = 1
            try:
                exif = opened.getexif()
                if exif:
                    orientation = int(exif.get(ORIENTATION_TAG, 1) or 1)
            except Exception:
                orientation = 1
            if orientation != 1:
                return False, (0, 0), (300, 300), ""

            icc_bytes = extract_icc_profile(opened)
            dpi = valid_dpi(opened.info.get("dpi"))
            w, h = opened.size
            if icc_bytes is None:
                return True, (w, h), dpi, "Untagged <=2MB (fast-bypass as sRGB)"
            if is_standard_srgb_icc(icc_bytes):
                return True, (w, h), dpi, describe_icc_profile(icc_bytes)
    except Exception:
        return False, (0, 0), (300, 300), ""
    return False, (0, 0), (300, 300), ""


def main() -> None:
    t0 = time.perf_counter()
    parser = argparse.ArgumentParser(description="Fast sRGB & <=2MB staging prep for Stage 1 retouching.")
    parser.add_argument("--input", required=True, help="Path to input image file or folder.")
    parser.add_argument("--work-dir", required=True, help="Temporary working directory for staging.")
    parser.add_argument(
        "--max-edge",
        type=int,
        default=DEFAULT_AI_MAX_EDGE,
        help=f"Max long edge in px when resizing files > 2MB for Nano Banana (default: {DEFAULT_AI_MAX_EDGE}).",
    )
    parser.add_argument(
        "--stale-hours",
        type=float,
        default=24.0,
        help="Auto-prune stale jobs inside .tmp_staging older than N hours (default: 24; <=0 to disable).",
    )
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    work_dir = Path(args.work_dir).expanduser().resolve()
    pruned_staging = prune_stale_staging(
        max_age_hours=args.stale_hours,
        exclude=work_dir,
        project_root=_SCRIPT_DIR.parents[3],
    )
    staged_dir = work_dir / "staged_srgb"
    staged_dir.mkdir(parents=True, exist_ok=True)

    images = collect_images_recursive(input_path)
    entries = []
    warnings = []

    for idx, img_path in enumerate(images, start=1):
        file_size = img_path.stat().st_size
        staged_name = f"{idx:03d}_{img_path.stem}_srgb.jpg"
        staged_path = staged_dir / staged_name
        target_output = compute_target_output(input_path, img_path)

        can_bypass, orig_size, dpi, prof_desc = try_inspect_fast_bypass_jpeg(img_path, file_size)
        if can_bypass:
            shutil.copy2(img_path, staged_path)
            orig_w, orig_h = orig_size
            entries.append(
                {
                    "index": idx,
                    "original_path": str(img_path),
                    "staged_srgb_path": str(staged_path),
                    "target_output_path": str(target_output),
                    "width": orig_w,
                    "height": orig_h,
                    "staged_width": orig_w,
                    "staged_height": orig_h,
                    "dpi": [dpi[0], dpi[1]],
                    "source_profile": prof_desc,
                    "fast_bypass_copy": True,
                    "resized_for_ai": False,
                    "staged_size_kb": round(staged_path.stat().st_size / 1024.0, 1),
                }
            )
            continue

        # Decode + EXIF transpose
        raw_img, icc_bytes, dpi, _ = load_image_raw_with_meta(img_path)
        orig_w, orig_h = raw_img.size
        src_profile = describe_icc_profile(icc_bytes)

        # Resize FIRST if file > 2MB and exceeds Nano Banana optimal max_edge (10x faster ICC transform!)
        working_img = raw_img
        resized_for_ai = False
        long_edge = max(orig_w, orig_h)
        if file_size > TWO_MB_BYTES and args.max_edge > 0 and long_edge > args.max_edge:
            scale = args.max_edge / float(long_edge)
            new_w = max(1, round(orig_w * scale))
            new_h = max(1, round(orig_h * scale))
            working_img = raw_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            resized_for_ai = True

        # Convert to sRGB (skips profileToProfile automatically if already standard sRGB or untagged RGB!)
        srgb_img, warn = convert_to_srgb_rgb(working_img, icc_bytes=icc_bytes, alpha_bg_color=WHITE)
        if warn:
            msg = f"{img_path.name}: {warn}"
            warnings.append(msg)
            print(f"[CẢNH BÁO] {msg}", file=sys.stderr)

        staged_w, staged_h = srgb_img.size
        # Use quality=95 when resized from >2MB so staged working file stays compact (<1.2MB) for fast AI upload
        stage_q = 95 if file_size > TWO_MB_BYTES else 100
        save_jpeg_srgb(srgb_img, staged_path, dpi=dpi, quality=stage_q)

        entry = {
            "index": idx,
            "original_path": str(img_path),
            "staged_srgb_path": str(staged_path),
            "target_output_path": str(target_output),
            "width": orig_w,
            "height": orig_h,
            "staged_width": staged_w,
            "staged_height": staged_h,
            "dpi": [dpi[0], dpi[1]],
            "source_profile": src_profile,
            "fast_bypass_copy": False,
            "resized_for_ai": resized_for_ai,
            "staged_size_kb": round(staged_path.stat().st_size / 1024.0, 1),
        }
        if warn:
            entry["warning"] = warn
        entries.append(entry)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    manifest = {
        "input_path": str(input_path),
        "input_type": "file" if input_path.is_file() else "folder",
        "output_root": (
            str(entries[0]["target_output_path"])
            if input_path.is_file()
            else str(input_path.parent / f"{input_path.name}_retouch")
        ),
        "count": len(entries),
        "elapsed_ms": elapsed_ms,
        "warnings": warnings,
        "items": entries,
    }

    if pruned_staging:
        manifest["pruned_stale_staging"] = pruned_staging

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
