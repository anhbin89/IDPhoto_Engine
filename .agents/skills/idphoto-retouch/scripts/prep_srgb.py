#!/usr/bin/env python3
"""
Stage 1 Prep Script for IDPhoto_Engine.
- Accepts a single image file or a directory of images.
- Decodes HEIC/HEIF via macOS `sips` if Pillow cannot open directly.
- Applies EXIF orientation.
- Converts non-sRGB images accurately to sRGB ICC profile.
- Saves clean sRGB staging copies without modifying original files.
- Emits manifest.json with exact original dimensions and sibling output paths.
"""

import argparse
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageCms, ImageOps

SUPPORTED_EXTS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
    ".heic",
    ".heif",
}

MACOS_SRGB_PROFILE = "/System/Library/ColorSync/Profiles/sRGB Profile.icc"


def get_srgb_profile_bytes() -> bytes:
    if os.path.exists(MACOS_SRGB_PROFILE):
        with open(MACOS_SRGB_PROFILE, "rb") as f:
            return f.read()
    profile = ImageCms.createProfile("sRGB")
    return ImageCms.ImageCmsProfile(profile).tobytes()


def get_profile_description(icc_bytes: Optional[bytes]) -> str:
    if not icc_bytes:
        return "None (untagged)"
    try:
        prof = ImageCms.ImageCmsProfile(io.BytesIO(icc_bytes))
        desc = ImageCms.getProfileDescription(prof)
        return (desc or "Unknown ICC").strip()
    except Exception:
        return "Unknown ICC"


def is_srgb_profile(desc: str) -> bool:
    low = desc.lower()
    return "srgb" in low


def open_image_with_fallback(path: Path, temp_dir: Path) -> Image.Image:
    try:
        img = Image.open(path)
        img.load()
        return img
    except Exception as first_err:
        if path.suffix.lower() in {".heic", ".heif"} and os.path.exists("/usr/bin/sips"):
            converted = temp_dir / f"{path.stem}_sips_decoded.tiff"
            cmd = ["/usr/bin/sips", "-s", "format", "tiff", str(path), "--out", str(converted)]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and converted.exists():
                img = Image.open(converted)
                img.load()
                return img
        raise RuntimeError(f"Cannot open image {path}: {first_err}") from first_err


def convert_to_srgb(img: Image.Image, srgb_bytes: bytes) -> Tuple[Image.Image, str, bool]:
    """Convert any PIL Image to 8-bit RGB with sRGB color space. Returns (img, source_desc, converted)."""
    icc_bytes = img.info.get("icc_profile")
    source_desc = get_profile_description(icc_bytes)

    # Flatten alpha onto neutral white if RGBA/LA/PA
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, rgba).convert("RGB")
        # Preserve ICC info if present
        if icc_bytes:
            img.info["icc_profile"] = icc_bytes

    dst_prof = ImageCms.ImageCmsProfile(io.BytesIO(srgb_bytes))

    if icc_bytes:
        if is_srgb_profile(source_desc) and img.mode == "RGB":
            return img, source_desc, False
        try:
            src_prof = ImageCms.ImageCmsProfile(io.BytesIO(icc_bytes))
            src_mode = img.mode
            if src_mode not in ("RGB", "CMYK", "L", "LAB"):
                img = img.convert("RGB")
                src_mode = "RGB"
            converted_img = ImageCms.profileToProfile(
                img,
                src_prof,
                dst_prof,
                renderingIntent=ImageCms.Intent.PERCEPTUAL,
                outputMode="RGB",
            )
            return converted_img, source_desc, True
        except Exception:
            rgb = img.convert("RGB")
            return rgb, f"{source_desc} (fallback RGB->sRGB)", True

    # Untagged image: convert mode to RGB and tag as sRGB
    rgb = img.convert("RGB")
    return rgb, source_desc, True


def collect_images(input_path: Path) -> List[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_EXTS:
            raise ValueError(f"Unsupported file extension: {input_path.suffix}")
        return [input_path]
    if input_path.is_dir():
        files = []
        for p in sorted(input_path.rglob("*")):
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in SUPPORTED_EXTS:
                files.append(p)
        if not files:
            raise ValueError(f"No supported images found in folder: {input_path}")
        return files
    raise FileNotFoundError(f"Input path does not exist: {input_path}")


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
    decode_dir = work_dir / "decoded_tmp"
    ai_dir = work_dir / "ai_outputs"
    staged_dir.mkdir(parents=True, exist_ok=True)
    decode_dir.mkdir(parents=True, exist_ok=True)
    ai_dir.mkdir(parents=True, exist_ok=True)

    srgb_bytes = get_srgb_profile_bytes()
    images = collect_images(input_path)

    entries = []
    for idx, img_path in enumerate(images, start=1):
        img = open_image_with_fallback(img_path, decode_dir)
        img = ImageOps.exif_transpose(img)

        dpi_raw = img.info.get("dpi")
        if isinstance(dpi_raw, tuple) and len(dpi_raw) == 2 and dpi_raw[0] > 0:
            dpi = [round(float(dpi_raw[0])), round(float(dpi_raw[1]))]
        else:
            dpi = [300, 300]

        srgb_img, src_profile, was_converted = convert_to_srgb(img, srgb_bytes)
        width, height = srgb_img.size

        staged_name = f"{idx:03d}_{img_path.stem}_srgb.jpg"
        staged_path = staged_dir / staged_name
        srgb_img.save(
            staged_path,
            format="JPEG",
            quality=100,
            subsampling=0,
            icc_profile=srgb_bytes,
            dpi=(dpi[0], dpi[1]),
        )

        target_output = compute_target_output(input_path, img_path)
        entries.append(
            {
                "index": idx,
                "original_path": str(img_path),
                "staged_srgb_path": str(staged_path),
                "target_output_path": str(target_output),
                "width": width,
                "height": height,
                "dpi": dpi,
                "source_profile": src_profile,
                "converted_to_srgb": was_converted,
            }
        )

    manifest = {
        "input_path": str(input_path),
        "input_type": "file" if input_path.is_file() else "folder",
        "output_root": (
            str(entries[0]["target_output_path"])
            if input_path.is_file()
            else str(input_path.parent / f"{input_path.name}_retouch")
        ),
        "count": len(entries),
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
