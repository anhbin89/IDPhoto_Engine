"""
Framing geometry, roll straightening, smooth-border crop, post-clamp biometric
metric recalculation, and capped Baseline JPEG export for Stage 2 (`idphoto-crop`).
"""

from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image

from color_srgb import save_jpeg_srgb
from crop_detector import PortraitLandmarks, sample_edge_color
from crop_specs import US_VISA_MAX_BYTES
from image_io import pad_borders_smooth


def rotate_point_ccw_screen(
    px: float, py: float, cx: float, cy: float, angle_deg: float
) -> Tuple[float, float]:
    theta = math.radians(angle_deg)
    u = px - cx
    v = py - cy
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    return (cx + u * cos_t + v * sin_t, cy - u * sin_t + v * cos_t)


def apply_roll_straightening(
    img: Image.Image,
    left_eye: Optional[Tuple[float, float]],
    right_eye: Optional[Tuple[float, float]],
    rotate_deg: Optional[float],
    center_x: float,
    head_top: float,
    chin_y: float,
    eye_y: float,
) -> Tuple[Image.Image, float, float, float, float, float]:
    """Rotate image so eye line is strictly horizontal, transforming landmarks consistently."""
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
            ang = math.degrees(math.atan2(dy, dx))
            if 0.30 <= abs(ang) <= 15.0:
                angle = ang

    if abs(angle) < 0.05:
        return img, 0.0, center_x, head_top, chin_y, eye_y

    bg_color = sample_edge_color(img)
    rotated = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=bg_color)
    cx0, cy0 = img_w / 2.0, img_h / 2.0

    ht_x, ht_y = rotate_point_ccw_screen(center_x * img_w, head_top * img_h, cx0, cy0, angle)
    ch_x, ch_y = rotate_point_ccw_screen(center_x * img_w, chin_y * img_h, cx0, cy0, angle)
    ey_x, ey_y = rotate_point_ccw_screen(center_x * img_w, eye_y * img_h, cx0, cy0, angle)

    new_center_x = ((ht_x + ch_x + ey_x) / 3.0) / img_w
    new_head_top = ht_y / img_h
    new_chin_y = ch_y / img_h
    new_eye_y = ey_y / img_h
    return rotated, round(angle, 2), new_center_x, new_head_top, new_chin_y, new_eye_y


def compute_crop_box_vn_passport(
    img_w: int,
    img_h: int,
    target_ratio: float,
    center_x: float,
    head_top: float,
    chin_y: float,
    eye_y: float,
    head_w_norm: float,
    target_face_area: float,
    eye_ratio_top: float = 0.40,
) -> Tuple[float, float, float, float, bool, dict]:
    """
    Compute exact 4x6 Vietnamese Passport crop box using true 2D head+face area ratio
    (`W_head * H_head / (W_crop * H_crop) == target_face_area`) and 2:3 eye-line rule.
    """
    head_h = max(10.0, (chin_y - head_top) * img_h)
    head_w = max(10.0, head_w_norm * img_w)
    head_area = head_w * head_h

    crop_h = math.sqrt(head_area / (target_face_area * target_ratio))
    crop_w = crop_h * target_ratio

    min_crop_w = head_w * 1.04
    ear_guard_applied = False
    if crop_w < min_crop_w:
        crop_w = min_crop_w
        crop_h = crop_w / target_ratio
        ear_guard_applied = True

    top = eye_y * img_h - eye_ratio_top * crop_h

    min_headroom = 0.040 * crop_h
    hair_guard_applied = False
    if head_top * img_h - top < min_headroom:
        top = head_top * img_h - min_headroom
        hair_guard_applied = True

    bottom = top + crop_h
    left = center_x * img_w - crop_w / 2.0
    right = left + crop_w

    overflow = left < -1 or top < -1 or right > img_w + 1 or bottom > img_h + 1
    actual_area_pct = round((head_area / (crop_w * crop_h)) * 100.0, 1)
    eye_top_mm = round(((eye_y * img_h - top) / crop_h) * 60.0, 1)
    eye_bot_mm = round(60.0 - eye_top_mm, 1)
    eye_ratio_val = round(eye_top_mm / max(1.0, eye_bot_mm), 2)

    metrics = {
        "target_face_area_pct": round(target_face_area * 100.0, 1),
        "actual_face_area_pct": actual_area_pct,
        "eye_top_mm": eye_top_mm,
        "eye_bottom_mm": eye_bot_mm,
        "eye_top_to_bottom_ratio": eye_ratio_val,
        "head_height_mm": round((head_h / crop_h) * 60.0, 1),
        "top_margin_mm": round(((head_top * img_h - top) / crop_h) * 60.0, 1),
        "ear_guard_applied": ear_guard_applied,
        "hair_guard_applied": hair_guard_applied,
    }
    return left, top, right, bottom, overflow, metrics


def compute_crop_box_us_visa(
    img_w: int,
    img_h: int,
    center_x: float,
    head_top: float,
    chin_y: float,
    eye_y: float,
    head_ratio: float,
    eye_from_bottom: float = 0.590,
) -> Tuple[float, float, float, float, bool, dict]:
    """Compute exact U.S. Visa 2x2 inch (5.08x5.08 cm) square crop box."""
    head_h = max(10.0, (chin_y - head_top) * img_h)
    crop_h = head_h / head_ratio
    crop_w = crop_h

    top = eye_y * img_h - (1.0 - eye_from_bottom) * crop_h

    min_headroom = 0.035 * crop_h
    if head_top * img_h - top < min_headroom:
        top = head_top * img_h - min_headroom

    min_top_for_eye = eye_y * img_h - (1.0 - 0.565) * crop_h
    max_top_for_eye = eye_y * img_h - (1.0 - 0.685) * crop_h
    top = max(min_top_for_eye, min(max_top_for_eye, top))

    bottom = top + crop_h
    left = center_x * img_w - crop_w / 2.0
    right = left + crop_w

    overflow = left < -1 or top < -1 or right > img_w + 1 or bottom > img_h + 1
    actual_head_pct = (head_h / crop_h) * 100.0
    actual_head_in = (head_h / crop_h) * 2.0
    actual_top_margin_ratio = (head_top * img_h - top) / crop_h
    actual_chin_from_top_ratio = (chin_y * img_h - top) / crop_h
    actual_eye_from_top_ratio = (eye_y * img_h - top) / crop_h
    actual_eye_from_bottom_ratio = 1.0 - actual_eye_from_top_ratio
    actual_eye_from_bottom_in = actual_eye_from_bottom_ratio * 2.0

    us_compliant = (
        (50.0 <= actual_head_pct <= 69.0)
        and (56.0 <= actual_eye_from_bottom_ratio * 100.0 <= 69.0)
        and (actual_top_margin_ratio >= 0.02)
    )

    metrics = {
        "head_height_in": round(actual_head_in, 2),
        "head_height_pct": round(actual_head_pct, 1),
        "eye_from_bottom_in": round(actual_eye_from_bottom_in, 2),
        "eye_from_bottom_pct": round(actual_eye_from_bottom_ratio * 100.0, 1),
        "top_margin_in": round(actual_top_margin_ratio * 2.0, 2),
        "target_head_mm": round(actual_head_in * 25.4, 1),
        "target_top_margin_mm": round(actual_top_margin_ratio * 50.8, 1),
        "top_hair_ratio": round(actual_top_margin_ratio, 4),
        "eye_top_ratio": round(actual_eye_from_top_ratio, 4),
        "chin_top_ratio": round(actual_chin_from_top_ratio, 4),
        "us_compliant": us_compliant,
    }
    return left, top, right, bottom, overflow, metrics


def compute_crop_box_ca_passport(
    img_w: int,
    img_h: int,
    center_x: float,
    head_top: float,
    chin_y: float,
    eye_y: float,
    head_ratio: float,
    eye_from_bottom: float = 39.0 / 70.0,
) -> Tuple[float, float, float, float, bool, dict]:
    """Compute exact Canada Passport 50x70 mm (5:7) crop box per IRCC."""
    target_ratio = 5.0 / 7.0
    head_h = max(10.0, (chin_y - head_top) * img_h)
    crop_h = head_h / head_ratio
    crop_w = crop_h * target_ratio

    top = eye_y * img_h - (1.0 - eye_from_bottom) * crop_h

    min_headroom = (4.0 / 70.0) * crop_h
    if head_top * img_h - top < min_headroom:
        top = head_top * img_h - min_headroom

    min_top_for_eye = eye_y * img_h - (1.0 - 35.0 / 70.0) * crop_h
    max_top_for_eye = eye_y * img_h - (1.0 - 42.0 / 70.0) * crop_h
    top = max(min_top_for_eye, min(max_top_for_eye, top))

    bottom = top + crop_h
    left = center_x * img_w - crop_w / 2.0
    right = left + crop_w

    overflow = left < -1 or top < -1 or right > img_w + 1 or bottom > img_h + 1
    actual_head_mm = (head_h / crop_h) * 70.0
    actual_head_pct = (head_h / crop_h) * 100.0
    actual_top_margin_ratio = (head_top * img_h - top) / crop_h
    actual_eye_from_top_ratio = (eye_y * img_h - top) / crop_h
    actual_chin_from_top_ratio = (chin_y * img_h - top) / crop_h
    actual_eye_from_bottom_ratio = 1.0 - actual_eye_from_top_ratio
    actual_eye_from_bottom_mm = actual_eye_from_bottom_ratio * 70.0
    actual_top_margin_mm = actual_top_margin_ratio * 70.0

    ca_compliant = (31.0 <= actual_head_mm <= 36.5) and (actual_top_margin_mm >= 3.0)

    metrics = {
        "head_height_mm": round(actual_head_mm, 1),
        "head_height_pct": round(actual_head_pct, 1),
        "eye_from_bottom_mm": round(actual_eye_from_bottom_mm, 1),
        "eye_from_bottom_pct": round(actual_eye_from_bottom_ratio * 100.0, 1),
        "top_margin_mm": round(actual_top_margin_mm, 1),
        "target_head_mm": round(actual_head_mm, 1),
        "target_top_margin_mm": round(actual_top_margin_mm, 1),
        "top_hair_ratio": round(actual_top_margin_ratio, 4),
        "eye_top_ratio": round(actual_eye_from_top_ratio, 4),
        "chin_top_ratio": round(actual_chin_from_top_ratio, 4),
        "ca_compliant": ca_compliant,
    }
    return left, top, right, bottom, overflow, metrics


def compute_crop_box_standard(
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
) -> Tuple[int, int, int, int]:
    bw = right - left
    bh = bottom - top

    if bw > img_w:
        scale = img_w / bw
        cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
        bw *= scale
        bh *= scale
        left, right = cx - bw / 2.0, cx + bw / 2.0
        top, bottom = cy - bh / 2.0, cy + bh / 2.0

    if bh > img_h:
        scale = img_h / bh
        cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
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


def crop_with_smart_pad(
    img: Image.Image,
    left: float,
    top: float,
    right: float,
    bottom: float,
    allow_pad: bool,
    backdrop_uniform: bool,
) -> Tuple[Image.Image, bool, bool, Tuple[float, float, float, float]]:
    """
    Crop image; if top/left/right slightly overflows on a clean uniform studio backdrop
    (or --allow-pad is set), smoothly extend backdrop gradients via `pad_borders_smooth`.
    """
    img_w, img_h = img.size
    pad_l = max(0, round(-left))
    pad_t = max(0, round(-top))
    pad_r = max(0, round(right - img_w))
    pad_b = max(0, round(bottom - img_h))

    if pad_l == 0 and pad_t == 0 and pad_r == 0 and pad_b == 0:
        eff_box = (float(round(left)), float(round(top)), float(round(right)), float(round(bottom)))
        return img.crop((int(eff_box[0]), int(eff_box[1]), int(eff_box[2]), int(eff_box[3]))), False, False, eff_box

    can_pad_top_sides = (allow_pad or backdrop_uniform) and (pad_b == 0 or allow_pad)
    if not can_pad_top_sides:
        box = clamp_box_preserving_ratio(left, top, right, bottom, img_w, img_h)
        eff_box = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
        return img.crop(box), False, (pad_b > 2), eff_box

    canvas = pad_borders_smooth(img, pad_left=pad_l, pad_top=pad_t, pad_right=pad_r, pad_bottom=pad_b)
    box = (
        round(left + pad_l),
        round(top + pad_t),
        round(right + pad_l),
        round(bottom + pad_t),
    )
    eff_box = (float(left), float(top), float(right), float(bottom))
    return canvas.crop(box), True, (pad_b > 2), eff_box


def render_single_variant(
    img: Image.Image,
    landmarks: PortraitLandmarks,
    spec: dict,
    variant: dict,
    allow_pad: bool,
    explicit_box: Optional[Tuple[float, float, float, float]],
    head_ratio_override: Optional[float],
    top_margin_override: Optional[float],
    face_area_override: Optional[float],
    output_size_override: Optional[Tuple[int, int]] = None,
) -> Tuple[Image.Image, bool, bool, dict]:
    """Crop & resize one variant for a given size spec, recalculating actual post-clamp metrics."""
    img_w, img_h = img.size
    target_ratio = spec["width_px"] / spec["height_px"]
    mode = spec["framing_mode"]
    metrics: dict = {}

    if mode in ("vn_passport_2d", "vn_passport_online") and explicit_box is None:
        f_area = face_area_override if face_area_override is not None else variant["face_area"]
        eye_top = variant.get("eye_ratio_top", 0.40)
        left, top, right, bottom, overflow, metrics = compute_crop_box_vn_passport(
            img_w=img_w,
            img_h=img_h,
            target_ratio=target_ratio,
            center_x=landmarks.center_x,
            head_top=landmarks.head_top,
            chin_y=landmarks.chin_y,
            eye_y=landmarks.eye_y,
            head_w_norm=landmarks.head_w_norm,
            target_face_area=f_area,
            eye_ratio_top=eye_top,
        )
    elif mode == "us_visa_5x5" and explicit_box is None:
        h_ratio = head_ratio_override if head_ratio_override is not None else variant["head_ratio"]
        eye_bot = variant.get("eye_from_bottom", 0.590)
        left, top, right, bottom, overflow, metrics = compute_crop_box_us_visa(
            img_w=img_w,
            img_h=img_h,
            center_x=landmarks.center_x,
            head_top=landmarks.head_top,
            chin_y=landmarks.chin_y,
            eye_y=landmarks.eye_y,
            head_ratio=h_ratio,
            eye_from_bottom=eye_bot,
        )
    elif mode == "ca_passport_5x7" and explicit_box is None:
        h_ratio = head_ratio_override if head_ratio_override is not None else variant["head_ratio"]
        eye_bot = variant.get("eye_from_bottom", 39.0 / 70.0)
        left, top, right, bottom, overflow, metrics = compute_crop_box_ca_passport(
            img_w=img_w,
            img_h=img_h,
            center_x=landmarks.center_x,
            head_top=landmarks.head_top,
            chin_y=landmarks.chin_y,
            eye_y=landmarks.eye_y,
            head_ratio=h_ratio,
            eye_from_bottom=eye_bot,
        )
    else:
        h_ratio = head_ratio_override if head_ratio_override is not None else variant["head_ratio"]
        t_margin = top_margin_override if top_margin_override is not None else variant["top_margin"]
        left, top, right, bottom, overflow = compute_crop_box_standard(
            img_w=img_w,
            img_h=img_h,
            target_ratio=target_ratio,
            center_x=landmarks.center_x,
            head_top=landmarks.head_top,
            chin_y=landmarks.chin_y,
            head_ratio=h_ratio,
            top_margin_ratio=t_margin,
            explicit_box=explicit_box,
        )
        metrics = {
            "target_head_mm": round(h_ratio * spec["height_cm"] * 10.0, 2),
            "target_top_margin_mm": round(t_margin * spec["height_cm"] * 10.0, 2),
        }

    cropped, was_padded, bot_warn, eff_box = crop_with_smart_pad(
        img=img,
        left=left,
        top=top,
        right=right,
        bottom=bottom,
        allow_pad=allow_pad,
        backdrop_uniform=landmarks.backdrop_uniform,
    )
    eff_t = eff_box[1]
    eff_w = max(1.0, eff_box[2] - eff_box[0])
    eff_h = max(1.0, eff_box[3] - eff_box[1])

    actual_top_r = (landmarks.head_top * img_h - eff_t) / eff_h
    actual_eye_r = (landmarks.eye_y * img_h - eff_t) / eff_h
    actual_chin_r = (landmarks.chin_y * img_h - eff_t) / eff_h

    metrics["actual_top_hair_ratio"] = round(actual_top_r, 4)
    metrics["actual_eye_top_ratio"] = round(actual_eye_r, 4)
    metrics["actual_chin_top_ratio"] = round(actual_chin_r, 4)

    if mode == "us_visa_5x5":
        head_pct = (actual_chin_r - actual_top_r) * 100.0
        head_in = (actual_chin_r - actual_top_r) * 2.0
        eye_bot_r = 1.0 - actual_eye_r
        eye_bot_in = eye_bot_r * 2.0
        top_in = actual_top_r * 2.0
        metrics["top_hair_ratio"] = metrics["actual_top_hair_ratio"]
        metrics["eye_top_ratio"] = metrics["actual_eye_top_ratio"]
        metrics["chin_top_ratio"] = metrics["actual_chin_top_ratio"]
        metrics["head_height_in"] = round(head_in, 2)
        metrics["head_height_pct"] = round(head_pct, 1)
        metrics["eye_from_bottom_in"] = round(eye_bot_in, 2)
        metrics["eye_from_bottom_pct"] = round(eye_bot_r * 100.0, 1)
        metrics["top_margin_in"] = round(top_in, 2)
        metrics["target_head_mm"] = round(head_in * 25.4, 1)
        metrics["target_top_margin_mm"] = round(top_in * 25.4, 1)
        metrics["us_compliant"] = (
            (50.0 <= head_pct <= 69.0)
            and (56.0 <= eye_bot_r * 100.0 <= 69.0)
            and (actual_top_r >= 0.02)
        )
    elif mode == "ca_passport_5x7":
        metrics["top_hair_ratio"] = metrics["actual_top_hair_ratio"]
        metrics["eye_top_ratio"] = metrics["actual_eye_top_ratio"]
        metrics["chin_top_ratio"] = metrics["actual_chin_top_ratio"]
        head_mm = (actual_chin_r - actual_top_r) * 70.0
        eye_bot_mm = (1.0 - actual_eye_r) * 70.0
        top_mm = actual_top_r * 70.0
        metrics["head_height_mm"] = round(head_mm, 1)
        metrics["head_height_pct"] = round((head_mm / 70.0) * 100.0, 1)
        metrics["eye_from_bottom_mm"] = round(eye_bot_mm, 1)
        metrics["eye_from_bottom_pct"] = round((eye_bot_mm / 70.0) * 100.0, 1)
        metrics["top_margin_mm"] = round(top_mm, 1)
        metrics["target_head_mm"] = round(head_mm, 1)
        metrics["target_top_margin_mm"] = round(top_mm, 1)
        metrics["ca_compliant"] = (31.0 <= head_mm <= 36.5) and (top_mm >= 3.0)
    elif mode in ("vn_passport_2d", "vn_passport_online"):
        head_h_px = max(10.0, (landmarks.chin_y - landmarks.head_top) * img_h)
        head_w_px = max(10.0, landmarks.head_w_norm * img_w)
        eye_top_mm = round(actual_eye_r * 60.0, 1)
        eye_bot_mm = round(60.0 - eye_top_mm, 1)
        metrics["eye_top_mm"] = eye_top_mm
        metrics["eye_bottom_mm"] = eye_bot_mm
        metrics["eye_top_to_bottom_ratio"] = round(eye_top_mm / max(1.0, eye_bot_mm), 2)
        metrics["top_margin_mm"] = round(actual_top_r * 60.0, 1)
        metrics["head_height_mm"] = round((actual_chin_r - actual_top_r) * 60.0, 1)
        metrics["actual_face_area_pct"] = round(((head_w_px * head_h_px) / (eff_w * eff_h)) * 100.0, 1)
    else:
        h_mm = spec["height_cm"] * 10.0
        actual_top_mm = round(actual_top_r * h_mm, 1)
        actual_head_mm = round((actual_chin_r - actual_top_r) * h_mm, 1)
        metrics["actual_top_margin_mm"] = actual_top_mm
        metrics["actual_head_mm"] = actual_head_mm
        if mode == "cn_visa":
            metrics["cn_compliant"] = (28.0 <= actual_head_mm <= 33.5) and (2.5 <= actual_top_mm <= 5.5)
        elif mode == "jp_visa":
            metrics["jp_compliant"] = (32.0 <= actual_head_mm <= 36.5) and (1.8 <= actual_top_mm <= 6.5)
        elif spec["label"] == "3.5x4.5":
            metrics["eu_compliant"] = (32.0 <= actual_head_mm <= 36.5) and (2.0 <= actual_top_mm <= 4.8)

    target_out_size = output_size_override if output_size_override is not None else (spec["width_px"], spec["height_px"])
    upscale_factor = round(
        max(
            spec["width_px"] / max(1, cropped.size[0]),
            spec["height_px"] / max(1, cropped.size[1]),
        ),
        2,
    )
    metrics["raw_crop_px"] = [cropped.size[0], cropped.size[1]]
    metrics["upscale_factor"] = upscale_factor
    metrics["upscale_warning"] = upscale_factor > 1.5
    resized = cropped.resize(target_out_size, Image.Resampling.LANCZOS)
    return resized, (overflow and not was_padded) or bot_warn, was_padded, metrics


def save_jpeg_with_optional_us_cap(
    img: Image.Image,
    out_path: Path,
    dpi: Tuple[int, int],
    explicit_quality: Optional[int],
    enforce_us_240kb_cap: bool = False,
    max_bytes: Optional[int] = None,
) -> Tuple[int, int, bool, int]:
    """
    Save Baseline JPEG (progressive=False, sRGB ICC).
    - Default quality=100, subsampling=0 (4:4:4) for all sizes.
    - When `max_bytes` (or legacy `enforce_us_240kb_cap`) is set and user did not override --quality:
      keeps quality=100 whenever file size <= limit; gently steps down quality in memory
      (4:4:4 first, then 4:2:0 extreme fallback) and writes disk ONCE.
    Returns `(used_quality, file_size_bytes, cap_applied, used_subsampling)`.
    """
    from color_srgb import SRGB_ICC_BYTES

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if explicit_quality is not None:
        save_jpeg_srgb(img, out_path, dpi=dpi, quality=explicit_quality)
        return explicit_quality, out_path.stat().st_size, False, 0

    limit_bytes = max_bytes if max_bytes is not None else (US_VISA_MAX_BYTES if enforce_us_240kb_cap else None)

    def encode_bytes(q: int, subsampling: int = 0) -> bytes:
        buf = io.BytesIO()
        img.save(
            buf,
            format="JPEG",
            quality=q,
            subsampling=subsampling,
            progressive=False,
            dpi=(int(dpi[0]), int(dpi[1])),
            icc_profile=SRGB_ICC_BYTES,
        )
        return buf.getvalue()

    data_100 = encode_bytes(100, subsampling=0)
    if limit_bytes is None or len(data_100) <= limit_bytes:
        out_path.write_bytes(data_100)
        return 100, len(data_100), False, 0

    best_q = 100
    best_sub = 0
    best_data = data_100
    for q in (99, 98, 97, 96, 95, 94, 92, 90, 88, 85, 82, 78, 74):
        cand = encode_bytes(q, subsampling=0)
        best_q, best_sub, best_data = q, 0, cand
        if len(cand) <= limit_bytes:
            out_path.write_bytes(cand)
            return q, len(cand), True, 0

    for q in (92, 88, 84, 80, 75):
        cand = encode_bytes(q, subsampling=2)
        best_q, best_sub, best_data = q, 2, cand
        if len(cand) <= limit_bytes:
            out_path.write_bytes(cand)
            return q, len(cand), True, 2

    out_path.write_bytes(best_data)
    return best_q, len(best_data), True, best_sub
