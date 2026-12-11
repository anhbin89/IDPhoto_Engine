#!/usr/bin/env python3
"""
Stage 1.5 Skin Smoothing Script for IDPhoto_Engine (`idphoto_smoothskin`).
- Uses shared .agents/lib/image_io.py & color_srgb.py (.venv, UTF-8, MAX_IMAGE_PIXELS=None).
- Algorithm: Studio Frequency Separation + Halo-Free Fast Guided Filter (He et al.) +
  Adaptive Subject-Calibrated Skin Mask (YCrCb + LAB + HSV) + Feature/Edge Protection Mask
  (keeps eyes, eyelashes, eyebrows, lips, hair strands, glasses, and shirt 100% razor-sharp
  while retaining natural velvety micro-pore texture — zero plastic/waxy look).
- 4 levels:
    * none   (Không — giữ nguyên ảnh retouch)
    * light  (Nhẹ — tự nhiên, giữ ~72% vân da, hợp hộ chiếu/visa)
    * medium (Vừa — mịn êm cân bằng giữa Nhẹ và Mạnh, giữ ~60% vân da tự nhiên)
    * strong (Mạnh — chuẩn studio mịn màng trắng hồng tự nhiên, giữ ~48% vân da, mắt/tóc sắc nét 100%)
- Two modes:
    * --mode preview : Generates a 2x2 close-up face+neck comparison grid of all 4 levels
                       so the user can inspect real skin texture and choose.
    * --mode apply   : Applies the chosen level (light/medium/strong) to a single file
                       (`tengoc_retouch_smoothskin.jpg`) or folder (`TenFolder_retouch_smoothskin/`)
                       at exact original (W, H), DPI, Baseline JPEG (quality=100, subsampling=0, sRGB ICC).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import dataclass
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

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from color_srgb import (  # noqa: E402
    WHITE,
    convert_to_srgb_rgb,
    save_jpeg_srgb,
)


@dataclass(frozen=True)
class SmoothPreset:
    key: str
    label_vi: str
    eps_primary: float
    eps_secondary: float
    blend: float
    tex_keep: float
    spike_clip: float
    second_pass: bool


PRESETS: dict[str, SmoothPreset] = {
    "light": SmoothPreset(
        key="light",
        label_vi="1. NHẸ (Light)",
        eps_primary=0.0045,
        eps_secondary=0.006,
        blend=0.42,
        tex_keep=0.72,
        spike_clip=0.065,
        second_pass=False,
    ),
    "medium": SmoothPreset(
        key="medium",
        label_vi="2. VỪA (Medium)",
        eps_primary=0.0080,
        eps_secondary=0.0115,
        blend=0.55,
        tex_keep=0.60,
        spike_clip=0.055,
        second_pass=True,
    ),
    "strong": SmoothPreset(
        key="strong",
        label_vi="3. MẠNH (Strong)",
        eps_primary=0.012,
        eps_secondary=0.018,
        blend=0.68,
        tex_keep=0.48,
        spike_clip=0.045,
        second_pass=True,
    ),
}

LEVEL_ALIASES: dict[str, str] = {
    "none": "none",
    "ko": "none",
    "khong": "none",
    "không": "none",
    "0": "none",
    "light": "light",
    "nhe": "light",
    "nhẹ": "light",
    "1": "light",
    "medium": "medium",
    "vua": "medium",
    "vừa": "medium",
    "2": "medium",
    "strong": "strong",
    "manh": "strong",
    "mạnh": "strong",
    "3": "strong",
}


def normalize_level(raw: str) -> str:
    key = raw.strip().lower()
    if key in LEVEL_ALIASES:
        return LEVEL_ALIASES[key]
    raise ValueError(
        f"Mức làm mịn không hợp lệ: '{raw}'. Chọn một trong: none (không), light (nhẹ), medium (vừa), strong (mạnh)."
    )


def _load_cascade(filename: str) -> cv2.CascadeClassifier | None:
    path = Path(cv2.data.haarcascades) / filename
    if not path.exists():
        return None
    clf = cv2.CascadeClassifier(str(path))
    return clf if not clf.empty() else None


_FACE_CLF_DEFAULT = _load_cascade("haarcascade_frontalface_default.xml")
_FACE_CLF_ALT2 = _load_cascade("haarcascade_frontalface_alt2.xml")
_EYE_CLF_DEFAULT = _load_cascade("haarcascade_eye.xml")
_EYE_CLF_GLASSES = _load_cascade("haarcascade_eye_tree_eyeglasses.xml")


def detect_face_and_eyes(
    rgb: np.ndarray,
) -> tuple[tuple[int, int, int, int] | None, list[tuple[int, int, int, int]]]:
    """Detect primary frontal face box (x, y, w, h) and eye boxes in original image coordinates."""
    h, w = rgb.shape[:2]
    max_side = max(h, w)
    scale = 900.0 / max_side if max_side > 900 else 1.0
    small = (
        cv2.resize(rgb, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
        if scale < 1.0
        else rgb
    )
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    gray = cv2.equalizeHist(gray)

    min_face = max(36, round(min(gray.shape[:2]) * 0.12))
    faces = []
    for clf in (_FACE_CLF_ALT2, _FACE_CLF_DEFAULT):
        if clf is None:
            continue
        det = clf.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(min_face, min_face),
        )
        if len(det) > 0:
            faces = list(det)
            break

    if not faces:
        return None, []

    # Choose the largest centered face
    sh, sw = gray.shape[:2]
    best = max(
        faces,
        key=lambda b: (b[2] * b[3]) * (1.0 - 0.35 * abs(((b[0] + b[2] * 0.5) / sw) - 0.5)),
    )
    fx, fy, fw, fh = [int(round(v / scale)) for v in best]
    fx = max(0, min(w - 1, fx))
    fy = max(0, min(h - 1, fy))
    fw = max(1, min(w - fx, fw))
    fh = max(1, min(h - fy, fh))

    # Detect eyes in upper half of face
    eyes: list[tuple[int, int, int, int]] = []
    bx, by, bw, bh = [int(v) for v in best]
    upper_roi = gray[by : by + int(bh * 0.60), bx : bx + bw]
    if upper_roi.size > 0:
        min_eye = max(10, int(bw * 0.10))
        max_eye = max(min_eye + 4, int(bw * 0.42))
        for eclf in (_EYE_CLF_DEFAULT, _EYE_CLF_GLASSES):
            if eclf is None:
                continue
            edet = eclf.detectMultiScale(
                upper_roi,
                scaleFactor=1.08,
                minNeighbors=4,
                minSize=(min_eye, min_eye),
                maxSize=(max_eye, max_eye),
            )
            if len(edet) >= 1:
                for ex, ey, ew, eh in edet:
                    eyes.append(
                        (
                            int(round((bx + ex) / scale)),
                            int(round((by + ey) / scale)),
                            int(round(ew / scale)),
                            int(round(eh / scale)),
                        )
                    )
                break

    return (fx, fy, fw, fh), eyes


def fast_guided_filter(
    guide_rgb: np.ndarray,
    src_rgb: np.ndarray,
    radius: int,
    eps: float,
    subsample: int = 2,
) -> np.ndarray:
    """
    Fast Guided Filter (He et al.) operating per-channel on float32 [0..1] RGB images.
    Completely halo-free across high-contrast boundaries (hair, eyebrows, glasses, shirt collar).
    """
    h, w = src_rgb.shape[:2]
    r = max(1, int(radius))
    s = max(1, int(subsample))
    if min(h, w) < 256:
        s = 1

    if s > 1:
        sh, sw = max(8, h // s), max(8, w // s)
        guide_s = cv2.resize(guide_rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        src_s = cv2.resize(src_rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        r_s = max(1, round(r / s))
    else:
        guide_s = guide_rgb
        src_s = src_rgb
        r_s = r

    ksize = (2 * r_s + 1, 2 * r_s + 1)
    mean_i = cv2.boxFilter(guide_s, -1, ksize, borderType=cv2.BORDER_REFLECT)
    mean_p = cv2.boxFilter(src_s, -1, ksize, borderType=cv2.BORDER_REFLECT)
    corr_ip = cv2.boxFilter(guide_s * src_s, -1, ksize, borderType=cv2.BORDER_REFLECT)
    corr_ii = cv2.boxFilter(guide_s * guide_s, -1, ksize, borderType=cv2.BORDER_REFLECT)

    var_i = np.maximum(corr_ii - mean_i * mean_i, 0.0)
    cov_ip = corr_ip - mean_i * mean_p
    a = cov_ip / (var_i + eps)
    b = mean_p - a * mean_i

    mean_a = cv2.boxFilter(a, -1, ksize, borderType=cv2.BORDER_REFLECT)
    mean_b = cv2.boxFilter(b, -1, ksize, borderType=cv2.BORDER_REFLECT)

    if s > 1:
        mean_a = cv2.resize(mean_a, (w, h), interpolation=cv2.INTER_LINEAR)
        mean_b = cv2.resize(mean_b, (w, h), interpolation=cv2.INTER_LINEAR)

    return np.clip(mean_a * guide_rgb + mean_b, 0.0, 1.0)


def build_skin_protection_mask(
    rgb: np.ndarray,
    face_box: tuple[int, int, int, int] | None,
    eyes: list[tuple[int, int, int, int]],
    ref_size: float,
) -> np.ndarray:
    """
    Build a soft float32 [0..1] skin mask covering face & neck skin while strictly protecting:
    - Backdrop (#fafafa, #04a5d3, etc.) and clothing
    - Eyes, eyelashes, eyebrows, nostrils, lip contour, teeth
    - Hair strands and high-contrast structural edges (jawline, glasses rims, collar)
    """
    h, w = rgb.shape[:2]

    # Work at a clean processing resolution for mask computation, then upsample smoothly
    max_side = max(h, w)
    m_scale = 1000.0 / max_side if max_side > 1000 else 1.0
    mw, mh = max(16, round(w * m_scale)), max(16, round(h * m_scale))
    rgb_m = cv2.resize(rgb, (mw, mh), interpolation=cv2.INTER_AREA) if m_scale < 1.0 else rgb

    # 1. Color-space skin likelihood (YCrCb + HSV + LAB)
    ycrcb = cv2.cvtColor(rgb_m, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    hsv = cv2.cvtColor(rgb_m, cv2.COLOR_RGB2HSV).astype(np.float32)
    lab = cv2.cvtColor(rgb_m, cv2.COLOR_RGB2LAB).astype(np.float32)

    y_ch, cr_ch, cb_ch = ycrcb[:, :, 0], ycrcb[:, :, 1], ycrcb[:, :, 2]
    h_ch, s_ch, v_ch = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    # Broad inclusive skin prior (supports very fair rosy-ivory studio skin through deep skin tones)
    skin_broad = (
        (y_ch >= 55.0)
        & (cr_ch >= 131.0)
        & (cr_ch <= 178.0)
        & (cb_ch >= 76.0)
        & (cb_ch <= 131.0)
        & ((h_ch <= 28.0) | (h_ch >= 162.0))
        & (s_ch >= 10.0)
        & (s_ch <= 190.0)
        & (v_ch >= 55.0)
    ).astype(np.float32)

    # Subject-adaptive skin likelihood calibrated from cheeks & forehead if face is detected
    if face_box is not None:
        fx, fy, fw, fh = [v * m_scale for v in face_box]
        samples_cr, samples_cb, samples_a, samples_b = [], [], [], []
        # Forehead, left cheek, right cheek normalized patches inside face box
        patch_specs = [
            (0.32, 0.14, 0.68, 0.27),  # forehead
            (0.16, 0.46, 0.36, 0.64),  # left cheek
            (0.64, 0.46, 0.84, 0.64),  # right cheek
        ]
        for x1r, y1r, x2r, y2r in patch_specs:
            px1 = max(0, min(mw - 1, int(round(fx + fw * x1r))))
            py1 = max(0, min(mh - 1, int(round(fy + fh * y1r))))
            px2 = max(px1 + 1, min(mw, int(round(fx + fw * x2r))))
            py2 = max(py1 + 1, min(mh, int(round(fy + fh * y2r))))
            sub_y = y_ch[py1:py2, px1:px2]
            sub_cr = cr_ch[py1:py2, px1:px2]
            sub_cb = cb_ch[py1:py2, px1:px2]
            sub_a = lab[py1:py2, px1:px2, 1]
            sub_b = lab[py1:py2, px1:px2, 2]
            valid = (sub_y > 70.0) & (sub_cr > 128.0) & (sub_cb < 134.0)
            if np.count_nonzero(valid) > 12:
                samples_cr.append(sub_cr[valid])
                samples_cb.append(sub_cb[valid])
                samples_a.append(sub_a[valid])
                samples_b.append(sub_b[valid])

        if samples_cr:
            cr_med = float(np.median(np.concatenate(samples_cr)))
            cb_med = float(np.median(np.concatenate(samples_cb)))
            a_med = float(np.median(np.concatenate(samples_a)))
            b_med = float(np.median(np.concatenate(samples_b)))

            d_ycrcb = ((cr_ch - cr_med) / 14.5) ** 2 + ((cb_ch - cb_med) / 13.5) ** 2
            d_lab = ((lab[:, :, 1] - a_med) / 11.5) ** 2 + ((lab[:, :, 2] - b_med) / 13.5) ** 2
            adaptive_prob = np.exp(-0.5 * (0.55 * d_ycrcb + 0.45 * d_lab))
            # Reject neutral near-white studio backdrop (#fafafa) and pure blue backdrop (#04a5d3)
            not_neutral_bg = np.clip((s_ch - 8.0) / 10.0, 0.0, 1.0)
            skin_prob = np.maximum(skin_broad * 0.85, adaptive_prob * not_neutral_bg)
        else:
            skin_prob = skin_broad

        # Spatial ROI covering face + extended neck/upper-chest skin (prevents touching distant background/arms)
        roi = np.zeros((mh, mw), dtype=np.float32)
        fcx = int(round(fx + fw * 0.5))
        fcy = int(round(fy + fh * 0.50))
        cv2.ellipse(roi, (fcx, fcy), (max(4, int(fw * 0.62)), max(4, int(fh * 0.72))), 0, 0, 360, 1.0, -1)
        # Neck & upper collarbone ellipse below chin
        neck_cy = int(round(fy + fh * 1.18))
        cv2.ellipse(
            roi,
            (fcx, neck_cy),
            (max(4, int(fw * 0.56)), max(4, int(fh * 0.52))),
            0,
            0,
            360,
            1.0,
            -1,
        )
        k_roi = max(5, (int(round(fw * 0.20)) | 1))
        roi = cv2.GaussianBlur(roi, (k_roi, k_roi), 0)
        mask = skin_prob * roi
    else:
        mask = skin_broad

    # Morphological cleanup (close tiny pore holes, reject stray background speckles)
    k_morph = max(3, (int(round(ref_size * m_scale * 0.014)) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_morph, k_morph))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

    # 2. Strict Feature Protection (Eyes, Eyebrows, Lips)
    if face_box is not None:
        fx, fy, fw, fh = [v * m_scale for v in face_box]
        protect = np.zeros((mh, mw), dtype=np.float32)

        if eyes:
            for ex, ey, ew, eh in eyes:
                ecx = int(round((ex + ew * 0.5) * m_scale))
                ecy = int(round((ey + eh * 0.5) * m_scale))
                erx = max(4, int(round(ew * 0.62 * m_scale)))
                ery = max(4, int(round(eh * 0.68 * m_scale)))
                cv2.ellipse(protect, (ecx, ecy), (erx, ery), 0, 0, 360, 1.0, -1)
                # Protect eyebrow right above each detected eye
                brow_y = int(round((ey - eh * 0.28) * m_scale))
                cv2.ellipse(protect, (ecx, brow_y), (int(erx * 1.15), max(3, int(ery * 0.45))), 0, 0, 360, 0.92, -1)
        else:
            # Anatomical eye+eyebrow band fallback
            for rx_off in (0.31, 0.69):
                ecx = int(round(fx + fw * rx_off))
                ecy = int(round(fy + fh * 0.36))
                cv2.ellipse(protect, (ecx, ecy), (max(4, int(fw * 0.16)), max(4, int(fh * 0.11))), 0, 0, 360, 0.95, -1)

        # Protect lips/mouth region (keep lip edges & teeth crisp)
        mouth_cx = int(round(fx + fw * 0.50))
        mouth_cy = int(round(fy + fh * 0.76))
        cv2.ellipse(
            protect,
            (mouth_cx, mouth_cy),
            (max(4, int(fw * 0.21)), max(3, int(fh * 0.085))),
            0,
            0,
            360,
            0.90,
            -1,
        )

        # Protect nostrils lightly
        nose_cx = int(round(fx + fw * 0.50))
        nose_cy = int(round(fy + fh * 0.61))
        cv2.ellipse(
            protect,
            (nose_cx, nose_cy),
            (max(3, int(fw * 0.11)), max(2, int(fh * 0.045))),
            0,
            0,
            360,
            0.55,
            -1,
        )

        k_prot = max(5, (int(round(fw * 0.08)) | 1))
        protect = cv2.GaussianBlur(protect, (k_prot, k_prot), 0)
        mask = mask * (1.0 - np.clip(protect, 0.0, 1.0))

    # 3. Structural Edge Protection (keeps hair strands, glasses rims, eyelashes, collar sharp)
    gray_f = cv2.cvtColor(rgb_m, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    gx = cv2.Scharr(gray_f, cv2.CV_32F, 1, 0)
    gy = cv2.Scharr(gray_f, cv2.CV_32F, 0, 1)
    grad = np.sqrt(gx * gx + gy * gy) / 16.0
    # Smooth gradient slightly and attenuate mask on strong structural edges
    grad_blur = cv2.GaussianBlur(grad, (5, 5), 0)
    edge_protect = np.clip((grad_blur - 0.032) / 0.075, 0.0, 1.0)
    mask = mask * (1.0 - 0.85 * edge_protect)

    # Final soft feathering for invisible transitions
    k_feath = max(5, (int(round(ref_size * m_scale * 0.025)) | 1))
    mask = cv2.GaussianBlur(mask, (k_feath, k_feath), 0)
    mask = np.clip(mask, 0.0, 1.0)

    if m_scale < 1.0:
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_LINEAR)
    return mask


def apply_smooth_skin_rgb(
    rgb: np.ndarray,
    level: str,
    face_box: tuple[int, int, int, int] | None = None,
    eyes: list[tuple[int, int, int, int]] | None = None,
    precomputed_mask: np.ndarray | None = None,
    ref_size_override: float | None = None,
) -> np.ndarray:
    """Apply calibrated Frequency Separation + Fast Guided Filter skin smoothing to RGB uint8 array."""
    if level == "none":
        return rgb.copy()
    preset = PRESETS[level]
    h, w = rgb.shape[:2]

    if face_box is None and precomputed_mask is None:
        face_box, eyes = detect_face_and_eyes(rgb)
    if eyes is None:
        eyes = []

    if ref_size_override is not None:
        ref_size = float(ref_size_override)
    elif face_box is not None:
        ref_size = float(face_box[2])
    else:
        ref_size = float(min(h, w) * 0.35)

    mask = (
        precomputed_mask
        if precomputed_mask is not None
        else build_skin_protection_mask(rgb, face_box, eyes, ref_size)
    )

    img_f = rgb.astype(np.float32) / 255.0

    # Scale-invariant filter radii normalized to face width
    r_tex = max(2, min(14, round(ref_size * 0.0085)))
    r_low = max(6, min(52, round(ref_size * 0.034)))
    sub_fast = 4 if max(h, w) >= 2600 else (2 if max(h, w) >= 1100 else 1)

    # 1. Frequency Separation: split fine pore micro-texture from base tone
    low_base = fast_guided_filter(img_f, img_f, radius=r_tex, eps=0.0018, subsample=1 if r_tex <= 5 else 2)
    high_tex = img_f - low_base

    # 2. Smooth Low-Frequency skin tones (edge-preserving, halo-free)
    low_smooth = fast_guided_filter(img_f, low_base, radius=r_low, eps=preset.eps_primary, subsample=sub_fast)
    if preset.second_pass:
        r_wide = max(r_low + 2, min(72, round(r_low * 1.45)))
        low_wide = fast_guided_filter(img_f, low_smooth, radius=r_wide, eps=preset.eps_secondary, subsample=sub_fast)
        low_smooth = 0.55 * low_smooth + 0.45 * low_wide

    # 3. Soft-clip harsh high-frequency spikes (rough bumps/pores) while retaining fine velvety micro-grain
    sc = preset.spike_clip
    high_soft = sc * np.tanh(high_tex / sc)
    reconstructed = np.clip(low_smooth + preset.tex_keep * high_soft, 0.0, 1.0)

    # 4. Blend strictly inside protected skin mask
    alpha = (mask * preset.blend)[:, :, None]
    blended = img_f * (1.0 - alpha) + reconstructed * alpha
    return np.clip(np.rint(blended * 255.0), 0, 255).astype(np.uint8)


def _load_preview_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def build_preview_grid(
    img_path: Path,
    preview_out: Path,
) -> dict:
    """
    Generate a crisp 2x2 face+neck close-up comparison grid:
      [0. KHÔNG (Gốc Retouch)] | [1. NHẸ (Light)]
      [2. VỪA (Medium)]        | [3. MẠNH (Strong)]
    """
    raw_img, icc_bytes, _, _ = load_image_raw_with_meta(img_path)
    srgb_img, warn = convert_to_srgb_rgb(raw_img, icc_bytes=icc_bytes, alpha_bg_color=WHITE)
    rgb = np.asarray(srgb_img, dtype=np.uint8)
    h, w = rgb.shape[:2]

    face_box, eyes = detect_face_and_eyes(rgb)
    if face_box is not None:
        fx, fy, fw, fh = face_box
        ref_size = float(fw)
        # Close-up crop showing forehead, full face, eyes, cheeks, chin & neck clearly
        crop_w = int(round(fw * 1.95))
        crop_h = int(round(fh * 2.15))
        cx = fx + fw // 2
        cy = fy + int(round(fh * 0.62))
        x1 = max(0, cx - crop_w // 2)
        y1 = max(0, cy - crop_h // 2)
        x2 = min(w, x1 + crop_w)
        y2 = min(h, y1 + crop_h)
        x1 = max(0, x2 - crop_w)
        y1 = max(0, y2 - crop_h)
    else:
        ref_size = float(min(h, w) * 0.35)
        x1, y1 = int(w * 0.15), int(h * 0.05)
        x2, y2 = int(w * 0.85), int(h * 0.78)

    # Expand ROI slightly around crop so filter boundaries are 100% identical to full-image run
    pad = max(32, round(ref_size * 0.12))
    rx1, ry1 = max(0, x1 - pad), max(0, y1 - pad)
    rx2, ry2 = min(w, x2 + pad), min(h, y2 + pad)
    roi_rgb = rgb[ry1:ry2, rx1:rx2]

    roi_face = (
        (face_box[0] - rx1, face_box[1] - ry1, face_box[2], face_box[3])
        if face_box is not None
        else None
    )
    roi_eyes = [(ex - rx1, ey - ry1, ew, eh) for (ex, ey, ew, eh) in eyes]
    roi_mask = build_skin_protection_mask(roi_rgb, roi_face, roi_eyes, ref_size)

    # Crop offsets inside ROI
    ox1, oy1 = x1 - rx1, y1 - ry1
    ox2, oy2 = x2 - rx1, y2 - ry1

    tile_specs = [
        ("none", "0. KHÔNG (Gốc Retouch)"),
        ("light", PRESETS["light"].label_vi),
        ("medium", PRESETS["medium"].label_vi),
        ("strong", PRESETS["strong"].label_vi),
    ]

    # Target each tile nicely around ~720px wide for sharp pore inspection
    crop_actual_w = max(1, ox2 - ox1)
    crop_actual_h = max(1, oy2 - oy1)
    tile_w = 720
    tile_h = max(420, min(920, round(tile_w * crop_actual_h / crop_actual_w)))
    banner_h = 54
    gap = 12

    font = _load_preview_font(26)
    tiles: list[Image.Image] = []

    for lvl, label in tile_specs:
        processed_roi = apply_smooth_skin_rgb(
            roi_rgb,
            level=lvl,
            face_box=roi_face,
            eyes=roi_eyes,
            precomputed_mask=roi_mask,
            ref_size_override=ref_size,
        )
        cropped = processed_roi[oy1:oy2, ox1:ox2]
        pil_tile = Image.fromarray(cropped, mode="RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)

        # Draw crisp top label banner
        canvas_tile = Image.new("RGB", (tile_w, tile_h + banner_h), (34, 38, 46))
        canvas_tile.paste(pil_tile, (0, banner_h))
        draw = ImageDraw.Draw(canvas_tile)
        accent = {
            "none": (160, 170, 185),
            "light": (88, 200, 145),
            "medium": (72, 175, 255),
            "strong": (255, 165, 90),
        }[lvl]
        draw.rectangle([(0, 0), (10, banner_h)], fill=accent)
        draw.text((22, 12), label, fill=(250, 250, 250), font=font)
        tiles.append(canvas_tile)

    full_tile_h = tile_h + banner_h
    grid_w = tile_w * 2 + gap * 3
    grid_h = full_tile_h * 2 + gap * 3
    grid = Image.new("RGB", (grid_w, grid_h), (204, 204, 204))
    positions = [
        (gap, gap),
        (tile_w + gap * 2, gap),
        (gap, full_tile_h + gap * 2),
        (tile_w + gap * 2, full_tile_h + gap * 2),
    ]
    for tile, pos in zip(tiles, positions):
        grid.paste(tile, pos)

    save_jpeg_srgb(grid, preview_out, dpi=(150, 150), quality=95)
    res = {
        "mode": "preview",
        "sample_image": str(img_path),
        "preview_path": str(preview_out),
        "preview_size": [grid_w, grid_h],
        "face_detected": face_box is not None,
        "eyes_detected": len(eyes),
    }
    if warn:
        res["warning"] = warn
    return res


def compute_smoothskin_output(input_root: Path, file_path: Path) -> Path:
    if input_root.is_file():
        return file_path.parent / f"{file_path.stem}_smoothskin.jpg"
    out_folder = input_root.parent / f"{input_root.name}_smoothskin"
    rel = file_path.relative_to(input_root)
    return out_folder / rel.parent / f"{file_path.stem}_smoothskin.jpg"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stage 1.5 Studio Skin Smoothing (Frequency Separation + Guided Filter + Skin Mask)."
    )
    parser.add_argument("--input", required=True, help="Stage 1 retouched image file or folder.")
    parser.add_argument(
        "--mode",
        choices=["preview", "apply"],
        default="preview",
        help="'preview' generates a 2x2 close-up comparison grid; 'apply' saves *_smoothskin.jpg output(s).",
    )
    parser.add_argument(
        "--level",
        type=str,
        default="medium",
        help="Smoothing level for --mode apply: none (không), light (nhẹ), medium (vừa), strong (mạnh).",
    )
    parser.add_argument(
        "--preview-out",
        type=str,
        default=None,
        help="Destination path for 2x2 preview JPEG (required for --mode preview).",
    )
    parser.add_argument(
        "--sample-index",
        type=int,
        default=1,
        help="1-based index of sample image to preview when input is a folder (default: 1).",
    )
    parser.add_argument(
        "--quality",
        type=int,
        default=100,
        help="JPEG quality for --mode apply (default: 100; only change if user explicitly requests).",
    )
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    images = collect_images_recursive(input_path)

    if args.mode == "preview":
        if not args.preview_out:
            raise ValueError("--preview-out is required when --mode preview is used.")
        preview_out = Path(args.preview_out).expanduser().resolve()
        idx = max(1, min(len(images), args.sample_index)) - 1
        sample_img = images[idx]
        info = build_preview_grid(sample_img, preview_out)
        info["input_path"] = str(input_path)
        info["input_type"] = "file" if input_path.is_file() else "folder"
        info["total_images"] = len(images)
        info["sample_index"] = idx + 1
        info["target_output_if_applied"] = (
            str(compute_smoothskin_output(input_path, sample_img))
            if input_path.is_file()
            else str(input_path.parent / f"{input_path.name}_smoothskin")
        )
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return

    level = normalize_level(args.level)
    if level == "none":
        result = {
            "mode": "apply",
            "level": "none",
            "skipped": True,
            "active_source_for_crop": str(input_path),
            "message": "Đã chọn mức Không — giữ nguyên ảnh retouch gốc cho bước Crop & Print Sheet.",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    outputs = []
    warnings = []
    for img_path in images:
        raw_img, icc_bytes, dpi, _ = load_image_raw_with_meta(img_path)
        srgb_img, warn = convert_to_srgb_rgb(raw_img, icc_bytes=icc_bytes, alpha_bg_color=WHITE)
        if warn:
            msg = f"{img_path.name}: {warn}"
            warnings.append(msg)
            print(f"[CẢNH BÁO] {msg}", file=sys.stderr)

        rgb = np.asarray(srgb_img, dtype=np.uint8)
        face_box, eyes = detect_face_and_eyes(rgb)
        smoothed_rgb = apply_smooth_skin_rgb(rgb, level=level, face_box=face_box, eyes=eyes)
        out_img = Image.fromarray(smoothed_rgb, mode="RGB")

        out_path = compute_smoothskin_output(input_path, img_path)
        save_jpeg_srgb(out_img, out_path, dpi=dpi, quality=args.quality)

        entry = {
            "source": str(img_path),
            "output": str(out_path),
            "level": level,
            "pixels": list(out_img.size),
            "dpi": [dpi[0], dpi[1]],
            "icc_profile": "sRGB",
            "format": "JPEG (Baseline, 4:4:4)",
            "quality": args.quality,
            "face_detected": face_box is not None,
            "file_size_bytes": out_path.stat().st_size,
        }
        if warn:
            entry["warning"] = warn
        outputs.append(entry)

    output_root = (
        outputs[0]["output"]
        if input_path.is_file()
        else str(input_path.parent / f"{input_path.name}_smoothskin")
    )
    result = {
        "mode": "apply",
        "level": level,
        "skipped": False,
        "count": len(outputs),
        "output_root": output_root,
        "active_source_for_crop": output_root,
        "warnings": warnings,
        "outputs": outputs,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
