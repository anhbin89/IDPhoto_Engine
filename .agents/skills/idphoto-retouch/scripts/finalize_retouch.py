#!/usr/bin/env python3
"""
Stage 1 Finalize Script for IDPhoto_Engine.
- Takes an AI-retouched image and matches it cleanly back to the EXACT original (W, H)
  without stretching (center-fits aspect ratio if minor drift exists, then Lanczos resizes).
- Converts to sRGB and embeds sRGB ICC profile.
- Saves JPEG with quality=100, subsampling=0 (4:4:4) and preserves DPI metadata.
"""

import argparse
import io
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

MACOS_SRGB_PROFILE = "/System/Library/ColorSync/Profiles/sRGB Profile.icc"


def get_srgb_profile_bytes() -> bytes:
    if os.path.exists(MACOS_SRGB_PROFILE):
        with open(MACOS_SRGB_PROFILE, "rb") as f:
            return f.read()
    profile = ImageCms.createProfile("sRGB")
    return ImageCms.ImageCmsProfile(profile).tobytes()


def ensure_srgb(img: Image.Image, srgb_bytes: bytes) -> Image.Image:
    icc_bytes = img.info.get("icc_profile")
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(bg, rgba).convert("RGB")
    dst_prof = ImageCms.ImageCmsProfile(io.BytesIO(srgb_bytes))
    if icc_bytes:
        try:
            src_prof = ImageCms.ImageCmsProfile(io.BytesIO(icc_bytes))
            desc = (ImageCms.getProfileDescription(src_prof) or "").lower()
            if "srgb" in desc and img.mode == "RGB":
                return img
            if img.mode not in ("RGB", "CMYK", "L", "LAB"):
                img = img.convert("RGB")
            return ImageCms.profileToProfile(
                img,
                src_prof,
                dst_prof,
                renderingIntent=ImageCms.Intent.PERCEPTUAL,
                outputMode="RGB",
            )
        except Exception:
            pass
    return img.convert("RGB")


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
    args = parser.parse_args()

    ai_path = Path(args.ai_image).expanduser().resolve()
    out_path = Path(args.target_output).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    srgb_bytes = get_srgb_profile_bytes()

    img = Image.open(ai_path)
    img = ImageOps.exif_transpose(img)
    ai_w, ai_h = img.size
    img = ensure_srgb(img, srgb_bytes)
    img = match_exact_dimensions(img, args.width, args.height)

    img.save(
        out_path,
        format="JPEG",
        quality=100,
        subsampling=0,
        icc_profile=srgb_bytes,
        dpi=(args.dpi, args.dpi),
    )

    # Verify written file
    verify = Image.open(out_path)
    v_icc = verify.info.get("icc_profile")
    v_desc = (
        ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(v_icc))).strip()
        if v_icc
        else "None"
    )
    result = {
        "output_path": str(out_path),
        "ai_input_size": [ai_w, ai_h],
        "final_size": list(verify.size),
        "dpi": list(verify.info.get("dpi", (args.dpi, args.dpi))),
        "icc_profile": v_desc,
        "format": verify.format,
        "file_size_bytes": out_path.stat().st_size,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
