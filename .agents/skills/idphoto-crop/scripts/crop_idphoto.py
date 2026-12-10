#!/usr/bin/env python3
"""
Stage 2 Crop Script for IDPhoto_Engine.
- Crops Stage 1 retouched image(s) (single file or folder) to one or multiple ID photo sizes in cm.
- Enforces exact DPI & biometric framing rules:
    * 5x5     -> 5.08 x 5.08 cm @ 300 DPI (600 x 600 px) — US Visa
    * 3.5x4.5 -> 3.50 x 4.50 cm @ 600 DPI (827 x 1063 px) — EU / Schengen Visa (Visafoto standard:
                 head height 34.5 mm [76.67%], top margin 3.0 mm [6.67%])
    * 2x3, 3x4, 4x6, custom RxC -> 600 DPI
- Supports eye-level roll straightening (--left-eye / --right-eye or --rotate-deg).
- Supports temporary biometric verification grid overlay (--verify-grid) for exact mm visual check.
- Ensures sRGB ICC profile, JPEG quality=100, subsampling=0 (4:4:4).
"""

import argparse
import io
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageCms, ImageDraw, ImageOps

MACOS_SRGB_PROFILE = "/System/Library/ColorSync/Profiles/sRGB Profile.icc"

SUPPORTED_EXTS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
}

# Built-in size definitions:
# token -> (width_cm, height_cm, default_dpi, default_head_ratio, default_top_margin)
PRESET_SIZES: Dict[str, Tuple[float, float, int, float, float]] = {
    "2x3": (2.0, 3.0, 600, 0.56, 0.11),
    "3x4": (3.0, 4.0, 600, 0.56, 0.11),
    "4x6": (4.0, 6.0, 600, 0.54, 0.10),
    # EU / Schengen Visa (Visafoto standard): 34.5 mm head height, 3.0 mm top margin on 45.0 mm height
    "3.5x4.5": (3.5, 4.5, 600, 34.5 / 45.0, 3.0 / 45.0),
    # US Visa (2x2 inch @ 300 DPI): ~60% head height, ~10% top margin
    "5x5": (5.08, 5.08, 300, 0.60, 0.10),
}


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


def parse_size_spec(token: str, dpi_override: Optional[int] = None) -> dict:
    clean = token.strip().lower().replace("cm", "").replace("×", "x").replace(" ", "")
    if clean in PRESET_SIZES:
        w_cm, h_cm, default_dpi, def_head, def_top = PRESET_SIZES[clean]
        dpi = dpi_override if dpi_override else default_dpi
        label = clean
    else:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", clean)
        if not m:
            raise ValueError(
                f"Invalid size '{token}'. Use presets (2x3, 3x4, 4x6, 3.5x4.5, 5x5) or custom RxC in cm (e.g. 3.3x4.8)."
            )
        w_cm = float(m.group(1))
        h_cm = float(m.group(2))
        if w_cm <= 0 or h_cm <= 0:
            raise ValueError(f"Size dimensions must be positive: '{token}'")
        dpi = dpi_override if dpi_override else 600
        def_head = 0.56
        def_top = 0.11
        label = clean

    w_px = round(w_cm / 2.54 * dpi)
    h_px = round(h_cm / 2.54 * dpi)
    return {
        "label": label,
        "width_cm": w_cm,
        "height_cm": h_cm,
        "dpi": dpi,
        "width_px": w_px,
        "height_px": h_px,
        "default_head_ratio": def_head,
        "default_top_margin": def_top,
    }


def parse_point(pt_str: str) -> Tuple[float, float]:
    parts = [float(x.strip()) for x in pt_str.split(",")]
    if len(parts) != 2:
        raise ValueError(f"Expected x,y pair, got: '{pt_str}'")
    return (parts[0], parts[1])


def sample_edge_color(img: Image.Image) -> Tuple[int, int, int]:
    """Sample average color from upper border points for subtle rotation/padding fill."""
    w, h = img.size
    pts = [
        (min(5, w - 1), min(5, h - 1)),
        (max(0, w - 6), min(5, h - 1)),
        (w // 2, min(5, h - 1)),
        (min(5, w - 1), h // 4),
        (max(0, w - 6), h // 4),
    ]
    pixels = [img.getpixel(pt) for pt in pts]
    r = round(sum(p[0] for p in pixels) / len(pixels))
    g = round(sum(p[1] for p in pixels) / len(pixels))
    b = round(sum(p[2] for p in pixels) / len(pixels))
    return (r, g, b)


def rotate_point_ccw_screen(
    px: float, py: float, cx: float, cy: float, angle_deg: float
) -> Tuple[float, float]:
    """Transform pixel point (px, py) under Pillow Image.rotate(angle_deg) (CCW in screen coords)."""
    theta = math.radians(angle_deg)
    u = px - cx
    v = py - cy
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    u_new = u * cos_t + v * sin_t
    v_new = -u * sin_t + v * cos_t
    return (cx + u_new, cy + v_new)


def apply_roll_straightening(
    img: Image.Image,
    left_eye: Optional[Tuple[float, float]],
    right_eye: Optional[Tuple[float, float]],
    rotate_deg: Optional[float],
    center_x: float,
    head_top: Optional[float],
    chin_y: Optional[float],
) -> Tuple[Image.Image, float, float, Optional[float], Optional[float]]:
    """Optionally rotate image so eye line is strictly horizontal, transforming landmarks consistently."""
    img_w, img_h = img.size
    angle = 0.0

    if rotate_deg is not None:
        angle = float(rotate_deg)
    elif left_eye is not None and right_eye is not None:
        lx, ly = left_eye
        rx, ry = right_eye
        if max(abs(lx), abs(ly), abs(rx), abs(ry)) <= 1.0:
            lx, ly = lx * img_w, ly * img_h
            rx, ry = rx * img_w, ry * img_h
        dx = rx - lx
        dy = ry - ly
        if abs(dx) > 1e-3:
            angle = math.degrees(math.atan2(dy, dx))

    if abs(angle) < 0.05:
        return img, 0.0, center_x, head_top, chin_y

    bg_color = sample_edge_color(img)
    rotated = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=bg_color)
    cx0, cy0 = img_w / 2.0, img_h / 2.0

    # Transform normalized landmarks into rotated coordinate frame
    new_center_x = center_x
    new_head_top = head_top
    new_chin_y = chin_y

    if head_top is not None and chin_y is not None:
        ht_x, ht_y = rotate_point_ccw_screen(center_x * img_w, head_top * img_h, cx0, cy0, angle)
        ch_x, ch_y = rotate_point_ccw_screen(center_x * img_w, chin_y * img_h, cx0, cy0, angle)
        new_center_x = ((ht_x + ch_x) / 2.0) / img_w
        new_head_top = ht_y / img_h
        new_chin_y = ch_y / img_h
    elif left_eye is not None and right_eye is not None:
        lx, ly = left_eye
        rx, ry = right_eye
        if max(abs(lx), abs(ly), abs(rx), abs(ry)) <= 1.0:
            lx, ly = lx * img_w, ly * img_h
            rx, ry = rx * img_w, ry * img_h
        mid_x, _ = rotate_point_ccw_screen((lx + rx) / 2.0, (ly + ry) / 2.0, cx0, cy0, angle)
        new_center_x = mid_x / img_w

    return rotated, round(angle, 2), new_center_x, new_head_top, new_chin_y


def compute_crop_box(
    img_w: int,
    img_h: int,
    target_ratio: float,
    center_x: float,
    head_top: Optional[float],
    chin_y: Optional[float],
    head_ratio: float,
    top_margin_ratio: float,
    explicit_box: Optional[Tuple[float, float, float, float]],
) -> Tuple[float, float, float, float, bool]:
    """Compute crop box (left, top, right, bottom) in pixel space and whether overflow occurred."""
    if explicit_box is not None:
        x1, y1, x2, y2 = explicit_box
        if max(abs(x1), abs(y1), abs(x2), abs(y2)) <= 1.0:
            left, top, right, bottom = x1 * img_w, y1 * img_h, x2 * img_w, y2 * img_h
        else:
            left, top, right, bottom = x1, y1, x2, y2
        cx = (left + right) / 2.0
        cy = (top + bottom) / 2.0
        bw = right - left
        bh = bottom - top
        if bw / bh > target_ratio:
            bw = bh * target_ratio
        else:
            bh = bw / target_ratio
        left, right = cx - bw / 2.0, cx + bw / 2.0
        top, bottom = cy - bh / 2.0, cy + bh / 2.0
    elif head_top is not None and chin_y is not None and chin_y > head_top:
        head_h = (chin_y - head_top) * img_h
        crop_h = head_h / head_ratio
        crop_w = crop_h * target_ratio
        top = head_top * img_h - top_margin_ratio * crop_h
        bottom = top + crop_h
        left = center_x * img_w - crop_w / 2.0
        right = left + crop_w
    else:
        img_ratio = img_w / img_h
        if img_ratio > target_ratio:
            crop_h = float(img_h)
            crop_w = crop_h * target_ratio
            top = 0.0
            bottom = crop_h
            left = max(0.0, min(img_w - crop_w, center_x * img_w - crop_w / 2.0))
            right = left + crop_w
        else:
            crop_w = float(img_w)
            crop_h = crop_w / target_ratio
            left = 0.0
            right = crop_w
            top = max(0.0, min(img_h - crop_h, (img_h - crop_h) * 0.25))
            bottom = top + crop_h

    overflow = left < -1 or top < -1 or right > img_w + 1 or bottom > img_h + 1
    return left, top, right, bottom, overflow


def clamp_box_preserving_ratio(
    left: float,
    top: float,
    right: float,
    bottom: float,
    img_w: int,
    img_h: int,
    target_ratio: float,
) -> Tuple[int, int, int, int]:
    """Shift and, if necessary, shrink box proportionally so it fits strictly inside [0..img_w, 0..img_h]."""
    bw = right - left
    bh = bottom - top

    if bw > img_w:
        scale = img_w / bw
        cx = (left + right) / 2.0
        cy = (top + bottom) / 2.0
        bw *= scale
        bh *= scale
        left, right = cx - bw / 2.0, cx + bw / 2.0
        top, bottom = cy - bh / 2.0, cy + bh / 2.0

    if bh > img_h:
        scale = img_h / bh
        cx = (left + right) / 2.0
        cy = (top + bottom) / 2.0
        bw *= scale
        bh *= scale
        left, right = cx - bw / 2.0, cx + bw / 2.0
        top, bottom = cy - bh / 2.0, cy + bh / 2.0

    if left < 0:
        right -= left
        left = 0.0
    if right > img_w:
        left -= right - img_w
        right = float(img_w)
    if top < 0:
        bottom -= top
        top = 0.0
    if bottom > img_h:
        top -= bottom - img_h
        bottom = float(img_h)

    return (
        max(0, round(left)),
        max(0, round(top)),
        min(img_w, round(right)),
        min(img_h, round(bottom)),
    )


def crop_with_optional_pad(
    img: Image.Image,
    left: float,
    top: float,
    right: float,
    bottom: float,
    allow_pad: bool,
    target_ratio: float,
) -> Tuple[Image.Image, bool]:
    img_w, img_h = img.size
    if not allow_pad:
        box = clamp_box_preserving_ratio(left, top, right, bottom, img_w, img_h, target_ratio)
        return img.crop(box), False

    pad_l = max(0, round(-left))
    pad_t = max(0, round(-top))
    pad_r = max(0, round(right - img_w))
    pad_b = max(0, round(bottom - img_h))
    if pad_l == 0 and pad_t == 0 and pad_r == 0 and pad_b == 0:
        box = (round(left), round(top), round(right), round(bottom))
        return img.crop(box), False

    bg_color = sample_edge_color(img)
    canvas = Image.new("RGB", (img_w + pad_l + pad_r, img_h + pad_t + pad_b), bg_color)
    canvas.paste(img, (pad_l, pad_t))
    box = (
        round(left + pad_l),
        round(top + pad_t),
        round(right + pad_l),
        round(bottom + pad_t),
    )
    return canvas.crop(box), True


def draw_dashed_hline(draw: ImageDraw.ImageDraw, y: int, width: int, color: Tuple[int, int, int], dash: int = 12, gap: int = 8, line_w: int = 2) -> None:
    x = 0
    while x < width:
        draw.line([(x, y), (min(width, x + dash), y)], fill=color, width=line_w)
        x += dash + gap


def save_verify_grid(
    resized: Image.Image,
    spec: dict,
    head_ratio: float,
    top_margin_ratio: float,
    grid_out_path: Path,
) -> None:
    """Save a temporary biometric ruler & guideline overlay for exact millimeter inspection."""
    overlay = resized.copy()
    draw = ImageDraw.Draw(overlay)
    w, h = overlay.size
    h_mm = spec["height_cm"] * 10.0
    w_mm = spec["width_cm"] * 10.0
    px_per_mm_y = h / h_mm

    # Millimeter ticks on left and right margins
    for mm in range(1, int(math.floor(h_mm)) + 1):
        y = round(mm * px_per_mm_y)
        is_major = (mm % 5 == 0)
        tick_len = 22 if is_major else 10
        color = (120, 120, 120) if is_major else (170, 170, 170)
        draw.line([(0, y), (tick_len, y)], fill=color, width=2 if is_major else 1)
        draw.line([(w - tick_len, y), (w, y)], fill=color, width=2 if is_major else 1)
        if is_major:
            draw.text((tick_len + 4, max(0, y - 6)), f"{mm}mm", fill=(90, 90, 90))

    # Vertical centerline (50% width)
    cx = round(w / 2.0)
    draw.line([(cx, 0), (cx, h)], fill=(220, 0, 180), width=2)
    draw.text((cx + 6, 8), f"CENTER {w_mm/2:.1f}mm", fill=(200, 0, 160))

    # Target top-of-hair line & chin line
    top_mm = top_margin_ratio * h_mm
    head_mm = head_ratio * h_mm
    chin_mm = top_mm + head_mm
    y_top = round(top_mm * px_per_mm_y)
    y_chin = round(chin_mm * px_per_mm_y)

    draw.line([(0, y_top), (w, y_top)], fill=(0, 180, 0), width=3)
    draw.text((32, max(2, y_top - 16)), f"TOP HAIR {top_mm:.1f}mm", fill=(0, 140, 0))

    draw.line([(0, y_chin), (w, y_chin)], fill=(0, 180, 0), width=3)
    draw.text((32, min(h - 18, y_chin + 4)), f"CHIN {chin_mm:.1f}mm (head {head_mm:.1f}mm)", fill=(0, 140, 0))

    # Preset-specific biometric tolerance bands
    if spec["label"] == "3.5x4.5":
        # Schengen valid head height band: 32mm to 36mm measured from top_mm
        y_min = round((top_mm + 32.0) * px_per_mm_y)
        y_max = round((top_mm + 36.0) * px_per_mm_y)
        draw_dashed_hline(draw, y_min, w, (0, 140, 220))
        draw.text((w - 150, max(2, y_min - 15)), "EU min 32mm", fill=(0, 110, 190))
        draw_dashed_hline(draw, y_max, w, (0, 140, 220))
        draw.text((w - 150, min(h - 16, y_max + 4)), "EU max 36mm", fill=(0, 110, 190))
    elif spec["label"] == "5x5":
        # US Visa eye height band: 56% to 69% from bottom (31% to 44% from top)
        y_eye_hi = round(0.31 * h)
        y_eye_lo = round(0.44 * h)
        draw_dashed_hline(draw, y_eye_hi, w, (0, 140, 220))
        draw_dashed_hline(draw, y_eye_lo, w, (0, 140, 220))
        draw.text((w - 145, max(2, y_eye_hi - 15)), "US eye band", fill=(0, 110, 190))

    grid_out_path.parent.mkdir(parents=True, exist_ok=True)
    overlay.save(grid_out_path, format="JPEG", quality=92)


def resolve_output_path(
    input_root: Path,
    file_path: Path,
    size_label: str,
    output_dir_override: Optional[Path],
) -> Path:
    stem = file_path.stem
    out_name = f"{stem}_{size_label}.jpg"

    if output_dir_override is not None:
        return output_dir_override / out_name

    if input_root.is_file():
        return file_path.parent / out_name

    out_folder = input_root.parent / f"{input_root.name}_{size_label}"
    rel = file_path.relative_to(input_root)
    return out_folder / rel.parent / out_name


def collect_images(input_path: Path) -> List[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_EXTS:
            raise ValueError(f"Unsupported file extension: {input_path.suffix}")
        return [input_path]
    if input_path.is_dir():
        files = [
            p
            for p in sorted(input_path.rglob("*"))
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in SUPPORTED_EXTS
        ]
        if not files:
            raise ValueError(f"No supported images found in folder: {input_path}")
        return files
    raise FileNotFoundError(f"Input path does not exist: {input_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Crop ID photo(s) to exact cm & DPI specs.")
    parser.add_argument("--input", required=True, help="Stage 1 retouched image file or folder.")
    parser.add_argument(
        "--sizes",
        nargs="+",
        required=True,
        help="One or more sizes: 2x3, 3x4, 4x6, 3.5x4.5, 5x5, or custom RxC in cm.",
    )
    parser.add_argument("--dpi", type=int, default=None, help="Optional DPI override.")
    parser.add_argument("--center-x", type=float, default=0.50, help="Normalized face center X (0..1).")
    parser.add_argument("--head-top", type=float, default=None, help="Normalized top-of-hair Y (0..1).")
    parser.add_argument("--chin-y", type=float, default=None, help="Normalized bottom-of-chin Y (0..1).")
    parser.add_argument("--head-ratio", type=float, default=None, help="Target head height / crop height ratio.")
    parser.add_argument(
        "--top-margin-ratio",
        type=float,
        default=None,
        help="Target headroom above hair / crop height ratio.",
    )
    parser.add_argument(
        "--left-eye",
        type=str,
        default=None,
        help="Optional viewer-left eye coordinate x,y (normalized 0..1 or pixels) for roll straightening.",
    )
    parser.add_argument(
        "--right-eye",
        type=str,
        default=None,
        help="Optional viewer-right eye coordinate x,y (normalized 0..1 or pixels) for roll straightening.",
    )
    parser.add_argument(
        "--rotate-deg",
        type=float,
        default=None,
        help="Optional manual CCW rotation angle in degrees before cropping.",
    )
    parser.add_argument(
        "--box",
        type=str,
        default=None,
        help="Optional explicit crop box x1,y1,x2,y2 (normalized 0..1 or pixels).",
    )
    parser.add_argument(
        "--allow-pad",
        action="store_true",
        help="Pad edge color if desired framing exceeds tight source borders.",
    )
    parser.add_argument(
        "--verify-grid",
        type=str,
        default=None,
        help="Optional directory (or file path for single crop) to save temporary millimeter verification grid overlay.",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=None,
        help="Optional explicit output directory (useful when running per-file framing for a batch folder).",
    )
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    output_dir_override = Path(args.output_dir).expanduser().resolve() if args.output_dir else None
    verify_grid_target = Path(args.verify_grid).expanduser().resolve() if args.verify_grid else None

    raw_tokens: List[str] = []
    for item in args.sizes:
        raw_tokens.extend([t for t in item.split(",") if t.strip()])
    size_specs = [parse_size_spec(tok, args.dpi) for tok in raw_tokens]

    explicit_box = None
    if args.box:
        parts = [float(x.strip()) for x in args.box.split(",")]
        if len(parts) != 4:
            raise ValueError("--box must have 4 comma-separated numbers: x1,y1,x2,y2")
        explicit_box = (parts[0], parts[1], parts[2], parts[3])

    left_eye = parse_point(args.left_eye) if args.left_eye else None
    right_eye = parse_point(args.right_eye) if args.right_eye else None

    srgb_bytes = get_srgb_profile_bytes()
    images = collect_images(input_path)
    results = []

    for img_path in images:
        img = Image.open(img_path)
        img = ImageOps.exif_transpose(img)
        img = ensure_srgb(img, srgb_bytes)

        img, applied_rot, eff_cx, eff_ht, eff_cy = apply_roll_straightening(
            img=img,
            left_eye=left_eye,
            right_eye=right_eye,
            rotate_deg=args.rotate_deg,
            center_x=args.center_x,
            head_top=args.head_top,
            chin_y=args.chin_y,
        )
        img_w, img_h = img.size

        for spec in size_specs:
            target_ratio = spec["width_px"] / spec["height_px"]
            h_ratio = args.head_ratio if args.head_ratio is not None else spec["default_head_ratio"]
            t_margin = (
                args.top_margin_ratio
                if args.top_margin_ratio is not None
                else spec["default_top_margin"]
            )

            left, top, right, bottom, overflow = compute_crop_box(
                img_w=img_w,
                img_h=img_h,
                target_ratio=target_ratio,
                center_x=eff_cx,
                head_top=eff_ht,
                chin_y=eff_cy,
                head_ratio=h_ratio,
                top_margin_ratio=t_margin,
                explicit_box=explicit_box,
            )

            cropped, was_padded = crop_with_optional_pad(
                img, left, top, right, bottom, args.allow_pad, target_ratio
            )
            resized = cropped.resize((spec["width_px"], spec["height_px"]), Image.Resampling.LANCZOS)

            out_path = resolve_output_path(input_path, img_path, spec["label"], output_dir_override)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            resized.save(
                out_path,
                format="JPEG",
                quality=100,
                subsampling=0,
                icc_profile=srgb_bytes,
                dpi=(spec["dpi"], spec["dpi"]),
            )

            grid_saved: Optional[str] = None
            if verify_grid_target is not None:
                if verify_grid_target.suffix.lower() in {".jpg", ".jpeg", ".png"} and len(images) == 1 and len(size_specs) == 1:
                    grid_path = verify_grid_target
                else:
                    grid_path = verify_grid_target / f"{img_path.stem}_{spec['label']}_grid.jpg"
                save_verify_grid(resized, spec, h_ratio, t_margin, grid_path)
                grid_saved = str(grid_path)

            v = Image.open(out_path)
            v_icc = v.info.get("icc_profile")
            v_desc = (
                ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(v_icc))).strip()
                if v_icc
                else "None"
            )
            entry = {
                "source": str(img_path),
                "output": str(out_path),
                "size_label": spec["label"],
                "cm": [spec["width_cm"], spec["height_cm"]],
                "pixels": list(v.size),
                "dpi": [round(float(x)) for x in v.info.get("dpi", (spec["dpi"], spec["dpi"]))],
                "icc_profile": v_desc,
                "rotation_deg": applied_rot,
                "target_head_mm": round(h_ratio * spec["height_cm"] * 10.0, 2),
                "target_top_margin_mm": round(t_margin * spec["height_cm"] * 10.0, 2),
                "framing_warning": overflow,
                "was_padded": was_padded,
                "file_size_bytes": out_path.stat().st_size,
            }
            if grid_saved:
                entry["verify_grid"] = grid_saved
            results.append(entry)

    print(json.dumps({"count": len(results), "outputs": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
