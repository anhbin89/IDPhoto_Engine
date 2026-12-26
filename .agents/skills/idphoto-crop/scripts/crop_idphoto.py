#!/usr/bin/env python3
"""
Stage 2 Local Auto-Crop & 3-Preview Script for IDPhoto_Engine (`idphoto-crop`).
- Uses shared .agents/lib/image_io.py & color_srgb.py (.venv, UTF-8, MAX_IMAGE_PIXELS=None).
- Blazing-fast 100% local OpenCV portrait landmark detection (< 0.5s/photo):
    * Detects face, paired eyes (auto roll-straightening to 0.0 deg), exact hair top,
      chin bottom, and ear-to-ear head width using Haar cascades + LAB studio backdrop analysis.
    * Supports manual overrides (--center-x, --head-top, --chin-y, --left-eye, --right-eye,
      --rotate-deg, --box) whenever fine manual adjustment is desired.
- Supported ID photo sizes & exact DPI specs:
    * 4x6_hc  -> 4.0 x 6.0 cm @ 600 DPI (945 x 1417 px) — Hộ chiếu Việt Nam:
                 2D head+face area default 75% (3 previews: 75% / 70% / 65%),
                 eye line at 2:3 (40% from top = 24mm top / 36mm bottom),
                 white backdrop #ffffff rendered by Nano Banana in Stage 1
                 (no script backdrop pixel alteration; warns clearly if backdrop is colored).
    * 5x5     -> 5.08 x 5.08 cm @ 300 DPI (600 x 600 px) — US Visa
    * 3.5x4.5 -> 3.50 x 4.50 cm @ 600 DPI (827 x 1063 px) — EU / Schengen Visa
                 (34.5mm head / 3.0mm top margin)
    * 2x3     -> 2.00 x 3.00 cm @ 900 DPI (709 x 1063 px)
    * 3x4, 4x6, custom RxC -> 600 DPI
- Two fast local modes:
    * --mode preview : Renders a single horizontal 1x3 comparison strip (3 framing options)
                       for ANY requested size (e.g. 75% | 70% | 65% for 4x6_hc) in < 0.5s.
    * --mode crop    : Exports clean print-ready Baseline JPEG (progressive=False, quality=100,
                       subsampling=0, sRGB ICC, exact DPI) in < 0.3s.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from image_io import (  # noqa: E402
    collect_images_recursive,
    ensure_venv,
    init_image_backends,
    load_image_srgb,
    pad_borders_smooth,
    plan_directory_outputs,
    resolve_non_overwriting_path,
    resolve_sibling_output_dir,
)

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
init_image_backends()

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from color_srgb import save_jpeg_srgb  # noqa: E402

# Built-in size definitions:
# token -> (width_cm, height_cm, default_dpi, default_head_ratio, default_top_margin, mode)
PRESET_SIZES: Dict[str, Tuple[float, float, int, float, float, str]] = {
    "2x3": (2.0, 3.0, 900, 0.56, 0.11, "head_ratio"),
    "3x4": (3.0, 4.0, 600, 0.56, 0.11, "head_ratio"),
    "4x6": (4.0, 6.0, 600, 0.54, 0.10, "head_ratio"),
    # Hộ chiếu Việt Nam 4x6 @ 600 DPI (945x1417 px): 2D head+face area 75% (preview 75/70/65%), eye line 2:3 (40% top)
    "4x6_hc": (4.0, 6.0, 600, 0.75, 0.04, "vn_passport_2d"),
    # EU / Schengen Visa (Visafoto standard): 34.5 mm head height, 3.0 mm top margin on 45.0 mm height
    "3.5x4.5": (3.5, 4.5, 600, 34.5 / 45.0, 3.0 / 45.0, "head_ratio"),
    # US Visa (travel.state.gov + Visafoto): 2x2 in @ 300 DPI (600x600 px), head 1.29 in (64.5%), eyes 1.18 in from bottom (59%)
    "5x5": (5.08, 5.08, 300, 1.29 / 2.0, 0.08, "us_visa_5x5"),
    # Canada Passport (IRCC + vi.visafoto.com/ca-passport-photo): 50x70 mm @ 600 DPI (1181x1654 px),
    # head 35.0 mm (valid IRCC 31-36 mm), eyes 39.0 mm from bottom (55.7%), <= 4 MB
    "5x7_ca": (5.0, 7.0, 600, 35.0 / 70.0, 0.14, "ca_passport_5x7"),
}

SIZE_ALIASES: Dict[str, str] = {
    "4x6_hc": "4x6_hc",
    "4x6hc": "4x6_hc",
    "4x6_hochieu": "4x6_hc",
    "4x6hochieu": "4x6_hc",
    "hochieu": "4x6_hc",
    "hochieu_vn": "4x6_hc",
    "hochieuvn": "4x6_hc",
    "vn_passport": "4x6_hc",
    "passport_vn": "4x6_hc",
    "5x5": "5x5",
    "2x2": "5x5",
    "us_visa": "5x5",
    "visa_my": "5x5",
    "5x5_us": "5x5",
    "5x7_ca": "5x7_ca",
    "5x7ca": "5x7_ca",
    "50x70": "5x7_ca",
    "50x70mm": "5x7_ca",
    "50x70_ca": "5x7_ca",
    "hochieu_ca": "5x7_ca",
    "hochieuca": "5x7_ca",
    "hochieu_canada": "5x7_ca",
    "canada_passport": "5x7_ca",
    "ca_passport": "5x7_ca",
    "passport_ca": "5x7_ca",
    "passport_canada": "5x7_ca",
}

US_VISA_MAX_BYTES = 238_000  # Safe margin under DS-160 / DV 240 KB limit (both SI 240kB & IEC 240KiB)
CA_PASSPORT_MAX_BYTES = 4_000_000  # Safe margin under Visafoto / IRCC 4096 KB limit
CROP_CACHE_DIR = Path(tempfile.gettempdir()) / "idphoto_engine_crop_cache"
YUNET_MODEL_PATH = _SCRIPT_DIR.parent / "models" / "face_detection_yunet_2023mar.onnx"


def _compute_crop_cache_key(
    img_path: Path,
    size_label: str,
    dpi: int,
    variant_id: int,
    allow_pad: bool,
) -> str:
    st = img_path.stat()
    script_mtime = Path(__file__).stat().st_mtime_ns
    raw = (
        f"{img_path}|{st.st_mtime_ns}|{st.st_size}|{script_mtime}|"
        f"{size_label}|{dpi}|v{variant_id}|pad={int(allow_pad)}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _prune_crop_cache(max_entries: int = 36) -> None:
    try:
        if not CROP_CACHE_DIR.exists():
            return
        files = sorted(CROP_CACHE_DIR.glob("*"), key=lambda p: p.stat().st_mtime)
        if len(files) > max_entries:
            for old in files[: len(files) - max_entries]:
                try:
                    old.unlink()
                except Exception:
                    pass
    except Exception:
        pass


@dataclass
class PortraitLandmarks:
    face_detected: bool
    eyes_detected: int
    center_x: float          # normalized 0..1
    head_top: float          # normalized 0..1 (top of hair)
    chin_y: float            # normalized 0..1 (bottom of chin)
    eye_y: float             # normalized 0..1 (vertical eye line)
    head_w_norm: float       # normalized width of head incl. ears/side hair (fraction of img_w)
    left_eye: Optional[Tuple[float, float]]   # normalized (x, y)
    right_eye: Optional[Tuple[float, float]]  # normalized (x, y)
    roll_deg: float          # suggested CCW rotation angle to level eyes
    backdrop_rgb: Tuple[int, int, int]
    backdrop_uniform: bool
    backdrop_is_white: bool
    detector_used: str = "haar"


_YUNET_LOADED = False
_YUNET_DETECTOR = None


def _get_yunet_detector():
    """Lazily load OpenCV YuNet face+landmark detector (`face_detection_yunet_2023mar.onnx`)."""
    global _YUNET_LOADED, _YUNET_DETECTOR
    if _YUNET_LOADED:
        return _YUNET_DETECTOR
    _YUNET_LOADED = True
    if not hasattr(cv2, "FaceDetectorYN") or not YUNET_MODEL_PATH.is_file():
        return None
    try:
        _YUNET_DETECTOR = cv2.FaceDetectorYN.create(
            str(YUNET_MODEL_PATH),
            "",
            (320, 320),
            score_threshold=0.55,
            nms_threshold=0.3,
            top_k=5000,
        )
    except Exception:
        _YUNET_DETECTOR = None
    return _YUNET_DETECTOR


def _load_cascade(filename: str) -> Optional[cv2.CascadeClassifier]:
    path = Path(cv2.data.haarcascades) / filename
    if not path.exists():
        return None
    clf = cv2.CascadeClassifier(str(path))
    return clf if not clf.empty() else None


_FACE_CLF_ALT2 = _load_cascade("haarcascade_frontalface_alt2.xml")
_FACE_CLF_DEFAULT = _load_cascade("haarcascade_frontalface_default.xml")
_EYE_CLF_DEFAULT = _load_cascade("haarcascade_eye.xml")
_EYE_CLF_GLASSES = _load_cascade("haarcascade_eye_tree_eyeglasses.xml")


def parse_size_spec(token: str, dpi_override: Optional[int] = None) -> dict:
    clean = token.strip().lower().replace("cm", "").replace("×", "x").replace(" ", "")
    if clean in SIZE_ALIASES:
        clean = SIZE_ALIASES[clean]

    if clean in PRESET_SIZES:
        w_cm, h_cm, default_dpi, def_head, def_top, framing_mode = PRESET_SIZES[clean]
        dpi = dpi_override if dpi_override else default_dpi
        label = clean
    else:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", clean)
        if not m:
            raise ValueError(
                f"Invalid size '{token}'. Use presets (2x3, 3x4, 4x6, 4x6_hc, 3.5x4.5, 5x5, 5x7_ca) or custom RxC in cm."
            )
        w_cm = float(m.group(1))
        h_cm = float(m.group(2))
        if w_cm <= 0 or h_cm <= 0:
            raise ValueError(f"Size dimensions must be positive: '{token}'")
        dpi = dpi_override if dpi_override else 600
        def_head = 0.56
        def_top = 0.11
        framing_mode = "head_ratio"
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
        "framing_mode": framing_mode,
    }


def get_size_variants(spec: dict) -> List[dict]:
    """
    Return the 3 framing variants for a size (used by --mode preview and --variant 1|2|3):
    - 4x6_hc (VN Passport): 75% (default) | 70% | 65% (2D head+face area)
    - All other presets: 1. Mặc định (Chuẩn) | 2. -10% (×0.90) | 3. +10% (×1.10)
      with automatic safety clamping inside official visa tolerances for 5x5 (US) & 3.5x4.5 (EU).
    """
    lbl = spec["label"]
    if lbl == "4x6_hc":
        return [
            {"id": 1, "name": "1. 75% (Mặc định)", "face_area": 0.75, "eye_ratio_top": 0.40},
            {"id": 2, "name": "2. 70%", "face_area": 0.70, "eye_ratio_top": 0.40},
            {"id": 3, "name": "3. 65%", "face_area": 0.65, "eye_ratio_top": 0.40},
        ]
    if lbl == "5x5":
        # Visafoto + travel.state.gov: default 1.29 in (64.5%), eyes 1.18 in from bottom (59.0%)
        # Valid US head band: 1.00 - 1.375 in (50% - 68.75%); clamp +10% cleanly at 1.37 in (68.5%)
        h_def = 1.29 / 2.0  # 0.645
        h_minus = round(h_def * 0.90, 4)  # 0.5805 (1.16 in)
        h_plus = min(round(h_def * 1.10, 4), 0.685)  # 0.685 (1.37 in — 100% compliant)
        eye_bot = 1.18 / 2.0  # 0.590
        return [
            {
                "id": 1,
                "name": "1. Mặc định 1.29in (64.5%)",
                "head_ratio": h_def,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 2,
                "name": f"2. -10% {h_minus*2.0:.2f}in ({h_minus*100:.1f}%)",
                "head_ratio": h_minus,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 3,
                "name": f"3. +10% {h_plus*2.0:.2f}in ({h_plus*100:.1f}%)",
                "head_ratio": h_plus,
                "eye_from_bottom": eye_bot,
            },
        ]
    if lbl == "3.5x4.5":
        # EU Schengen valid head band: 32.0 - 36.0 mm on 45.0 mm frame
        h_def_mm = 34.5
        h_minus_mm = max(round(h_def_mm * 0.90, 1), 32.0)  # 32.0 mm (clamped inside EU min)
        h_plus_mm = min(round(h_def_mm * 1.10, 1), 36.0)  # 36.0 mm (clamped inside EU max)
        return [
            {
                "id": 1,
                "name": "1. Mặc định 34.5mm (76.7%)",
                "head_ratio": h_def_mm / 45.0,
                "top_margin": 3.0 / 45.0,
            },
            {
                "id": 2,
                "name": f"2. -10% {h_minus_mm:.1f}mm ({h_minus_mm/45.0*100:.1f}%)",
                "head_ratio": h_minus_mm / 45.0,
                "top_margin": 3.8 / 45.0,
            },
            {
                "id": 3,
                "name": f"3. +10% {h_plus_mm:.1f}mm ({h_plus_mm/45.0*100:.1f}%)",
                "head_ratio": h_plus_mm / 45.0,
                "top_margin": 2.5 / 45.0,
            },
        ]
    if lbl == "5x7_ca":
        # IRCC + vi.visafoto.com/ca-passport-photo: 50x70 mm @ 600 DPI, eyes 39.0 mm from bottom (55.7%)
        # Valid IRCC head height: 31.0 - 36.0 mm (44.3% - 51.4%)
        eye_bot = 39.0 / 70.0
        return [
            {
                "id": 1,
                "name": "1. Mặc định 35.0mm (50.0%)",
                "head_ratio": 35.0 / 70.0,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 2,
                "name": "2. Thoáng 32.5mm (46.4%)",
                "head_ratio": 32.5 / 70.0,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 3,
                "name": "3. Cận 36.0mm (51.4%)",
                "head_ratio": 36.0 / 70.0,
                "eye_from_bottom": eye_bot,
            },
        ]

    base_h = spec["default_head_ratio"]
    base_t = spec["default_top_margin"]
    h_minus = round(base_h * 0.90, 4)
    h_plus = min(0.84, round(base_h * 1.10, 4))
    t_minus = min(0.20, round(base_t + 0.015, 4))
    t_plus = max(0.05, round(base_t - 0.015, 4))
    return [
        {
            "id": 1,
            "name": f"1. Mặc định ({round(base_h*100)}%)",
            "head_ratio": base_h,
            "top_margin": base_t,
        },
        {
            "id": 2,
            "name": f"2. -10% ({h_minus*100:.1f}%)",
            "head_ratio": h_minus,
            "top_margin": t_minus,
        },
        {
            "id": 3,
            "name": f"3. +10% ({h_plus*100:.1f}%)",
            "head_ratio": h_plus,
            "top_margin": t_plus,
        },
    ]


def parse_point(pt_str: str) -> Tuple[float, float]:
    parts = [float(x.strip()) for x in pt_str.split(",")]
    if len(parts) != 2:
        raise ValueError(f"Expected x,y pair, got: '{pt_str}'")
    return (parts[0], parts[1])


def normalize_face_area_arg(val: Optional[float]) -> Optional[float]:
    if val is None:
        return None
    if val > 1.0:
        val = val / 100.0
    if not (0.30 <= val <= 0.92):
        raise ValueError(f"--face-area must be between 0.30 and 0.92 (or 30..92%), got {val}")
    return float(val)


def analyze_backdrop(rgb: np.ndarray) -> Tuple[Tuple[int, int, int], bool, bool]:
    """Sample upper studio corners to check backdrop color, uniformity, and near-white compliance."""
    h, w = rgb.shape[:2]
    bw = max(8, min(32, w // 25))
    bh = max(8, min(32, h // 25))
    patches = [
        rgb[:bh, :bw, :].reshape(-1, 3),
        rgb[:bh, w - bw :, :].reshape(-1, 3),
        rgb[: max(4, bh // 2), w // 3 : 2 * w // 3, :].reshape(-1, 3),
    ]
    corners = np.vstack(patches[:2]).astype(np.float32)
    med = np.median(corners, axis=0)
    std_max = float(np.max(np.std(corners, axis=0)))
    bg_rgb = (int(round(med[0])), int(round(med[1])), int(round(med[2])))
    is_uniform = std_max <= 18.0
    is_white = (min(bg_rgb) >= 225) and ((max(bg_rgb) - min(bg_rgb)) <= 20)
    return bg_rgb, is_uniform, is_white


def detect_portrait_landmarks(img: Image.Image) -> PortraitLandmarks:
    """
    Fast local portrait detector (< 60ms):
    - Primary: OpenCV YuNet (`FaceDetectorYN`) for accurate face box, paired eye landmarks,
      exact roll angle, and mouth-eye chin projection (handles eyeglasses & slight tilts cleanly).
    - Fallback: Haar cascades if YuNet is unavailable or detects 0 faces.
    - Foreground mask in CIELAB (tighter white threshold for silver/light hair on #ffffff)
      refines exact hair crown (`head_top`) and ear-to-ear head width (`head_w_norm`).
    """
    rgb = np.asarray(img, dtype=np.uint8)
    h, w = rgb.shape[:2]
    bg_rgb, bg_uniform, bg_is_white = analyze_backdrop(rgb)

    max_side = max(h, w)
    scale = 800.0 / max_side if max_side > 800 else 1.0
    sw, sh = max(16, round(w * scale)), max(16, round(h * scale))
    small_rgb = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA) if scale < 1.0 else rgb

    # Foreground mask against studio backdrop (in CIELAB)
    lab_small = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    ref_lab = cv2.cvtColor(np.uint8([[list(bg_rgb)]]), cv2.COLOR_RGB2LAB).astype(np.float32)[0, 0]
    delta_e = np.linalg.norm(lab_small - ref_lab[None, None, :], axis=2)
    if bg_is_white:
        # Lower ΔE threshold + OpenCV L channel check (0..255) preserves silver/light hair on #ffffff
        fg_mask = ((delta_e > 7.5) | (lab_small[:, :, 0] < 244.0)).astype(np.uint8)
    else:
        fg_mask = (delta_e > (10.5 if bg_uniform else 16.0)).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, k)
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, k)

    detector_used = "yunet"
    fx = fy = fw = fh = 0.0
    eye_y_s = center_x_s = chin_y_s = 0.0
    left_eye_pt: Optional[Tuple[float, float]] = None
    right_eye_pt: Optional[Tuple[float, float]] = None
    roll_deg = 0.0
    eyes_count = 0
    face_found = False

    # 1A. Primary detector: YuNet (face box + 5 keypoints: eyes, nose, mouth corners)
    yunet = _get_yunet_detector()
    if yunet is not None:
        try:
            small_bgr = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2BGR)
            yunet.setInputSize((sw, sh))
            _, y_faces = yunet.detect(small_bgr)
        except Exception:
            y_faces = None

        if y_faces is not None and len(y_faces) > 0:
            best_y = max(
                y_faces,
                key=lambda d: (
                    max(1.0, float(d[2]) * float(d[3]))
                    * float(d[14])
                    * (1.0 - 0.35 * abs(((float(d[0]) + 0.5 * float(d[2])) / sw) - 0.5))
                ),
            )
            fx, fy, fw, fh = [float(v) for v in best_y[:4]]
            e1 = (float(best_y[4]), float(best_y[5]))
            e2 = (float(best_y[6]), float(best_y[7]))
            le_xy, re_xy = (e1, e2) if e1[0] <= e2[0] else (e2, e1)
            nose_x = float(best_y[8])
            lm_y = float(best_y[11])
            rm_y = float(best_y[13])

            left_eye_pt = (le_xy[0] / sw, le_xy[1] / sh)
            right_eye_pt = (re_xy[0] / sw, re_xy[1] / sh)
            eye_y_s = 0.5 * (le_xy[1] + re_xy[1])
            mid_eye_x = 0.5 * (le_xy[0] + re_xy[0])
            center_x_s = 0.75 * mid_eye_x + 0.25 * nose_x
            ang = math.degrees(math.atan2(re_xy[1] - le_xy[1], re_xy[0] - le_xy[0]))
            roll_deg = round(ang, 2) if 0.35 <= abs(ang) <= 12.0 else 0.0
            eyes_count = 2

            mouth_y = 0.5 * (lm_y + rm_y)
            chin_proj = mouth_y + 0.85 * max(4.0, mouth_y - eye_y_s)
            chin_raw = 0.65 * (fy + fh) + 0.35 * chin_proj
            chin_y_s = min(float(sh - 1), max(fy + 0.94 * fh, min(fy + 1.12 * fh, chin_raw)))
            face_found = True

    # 1B. Fallback detector: Haar cascades
    if not face_found:
        detector_used = "haar"
        gray = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2GRAY)
        gray_eq = cv2.equalizeHist(gray)

        min_face = max(36, round(min(sh, sw) * 0.12))
        faces = []
        for clf in (_FACE_CLF_ALT2, _FACE_CLF_DEFAULT):
            if clf is None:
                continue
            det = clf.detectMultiScale(gray_eq, scaleFactor=1.08, minNeighbors=5, minSize=(min_face, min_face))
            if len(det) > 0:
                faces = list(det)
                break

        if not faces:
            if bg_uniform and np.count_nonzero(fg_mask) > 0.05 * sw * sh:
                ys, xs = np.where(fg_mask > 0)
                top_y = int(np.min(ys))
                est_head_h = max(int(sh * 0.28), min(int(sh * 0.50), int((sh - top_y) * 0.48)))
                chin_y_f = min(sh - 1, top_y + est_head_h)
                head_band = fg_mask[top_y : min(sh, top_y + int(est_head_h * 0.85)), :]
                _, hxs = np.where(head_band > 0)
                if len(hxs) > 20:
                    hl = float(np.percentile(hxs, 3))
                    hr = float(np.percentile(hxs, 97))
                    cx_s = 0.5 * (hl + hr)
                    hw_s = max(est_head_h * 0.65, hr - hl)
                else:
                    cx_s = sw * 0.5
                    hw_s = est_head_h * 0.76
                return PortraitLandmarks(
                    face_detected=False,
                    eyes_detected=0,
                    center_x=cx_s / sw,
                    head_top=top_y / sh,
                    chin_y=chin_y_f / sh,
                    eye_y=(top_y + 0.48 * est_head_h) / sh,
                    head_w_norm=hw_s / sw,
                    left_eye=None,
                    right_eye=None,
                    roll_deg=0.0,
                    backdrop_rgb=bg_rgb,
                    backdrop_uniform=bg_uniform,
                    backdrop_is_white=bg_is_white,
                    detector_used="silhouette_fallback",
                )

            return PortraitLandmarks(
                face_detected=False,
                eyes_detected=0,
                center_x=0.50,
                head_top=0.14,
                chin_y=0.58,
                eye_y=0.35,
                head_w_norm=0.36,
                left_eye=None,
                right_eye=None,
                roll_deg=0.0,
                backdrop_rgb=bg_rgb,
                backdrop_uniform=bg_uniform,
                backdrop_is_white=bg_is_white,
                detector_used="center_fallback",
            )

        best = max(
            faces,
            key=lambda b: (b[2] * b[3]) * (1.0 - 0.35 * abs(((b[0] + b[2] * 0.5) / sw) - 0.5)),
        )
        fx, fy, fw, fh = [float(v) for v in best]
        face_cx = fx + 0.5 * fw

        eye_y1 = max(0, int(round(fy + 0.14 * fh)))
        eye_y2 = min(sh, int(round(fy + 0.56 * fh)))
        eye_x1 = max(0, int(round(fx)))
        eye_x2 = min(sw, int(round(fx + fw)))
        eye_roi = gray_eq[eye_y1:eye_y2, eye_x1:eye_x2]

        cand_eyes: List[Tuple[float, float, float, float]] = []
        if eye_roi.size > 0:
            min_e = max(8, int(fw * 0.10))
            max_e = max(min_e + 4, int(fw * 0.38))
            for eclf in (_EYE_CLF_DEFAULT, _EYE_CLF_GLASSES):
                if eclf is None:
                    continue
                edet = eclf.detectMultiScale(
                    eye_roi, scaleFactor=1.06, minNeighbors=4, minSize=(min_e, min_e), maxSize=(max_e, max_e)
                )
                if len(edet) >= 2:
                    for ex, ey, ew, eh in edet:
                        cand_eyes.append((eye_x1 + ex + 0.5 * ew, eye_y1 + ey + 0.5 * eh, float(ew), float(eh)))
                    break

        left_candidates = [e for e in cand_eyes if e[0] < face_cx - 0.06 * fw]
        right_candidates = [e for e in cand_eyes if e[0] > face_cx + 0.06 * fw]

        best_pair = None
        best_score = -1e9
        for le in left_candidates:
            for re_ in right_candidates:
                dx = re_[0] - le[0]
                dy = abs(re_[1] - le[1])
                if dx < 0.24 * fw or dx > 0.72 * fw:
                    continue
                if dy > 0.18 * fh:
                    continue
                mid_x = 0.5 * (le[0] + re_[0])
                mid_y = 0.5 * (le[1] + re_[1])
                sym_err = abs(mid_x - face_cx) / fw
                y_err = abs(mid_y - (fy + 0.38 * fh)) / fh
                size_sim = abs(le[2] - re_[2]) / max(le[2], re_[2])
                score = -2.0 * sym_err - 1.5 * y_err - 1.0 * size_sim - 1.5 * (dy / fh)
                if score > best_score:
                    best_score = score
                    best_pair = (le, re_)

        if best_pair is not None:
            le, re_ = best_pair
            left_eye_pt = (le[0] / sw, le[1] / sh)
            right_eye_pt = (re_[0] / sw, re_[1] / sh)
            eye_y_s = 0.5 * (le[1] + re_[1])
            center_x_s = 0.5 * (le[0] + re_[0])
            ang = math.degrees(math.atan2(re_[1] - le[1], re_[0] - le[0]))
            roll_deg = round(ang, 2) if 0.35 <= abs(ang) <= 12.0 else 0.0
            eyes_count = 2
        else:
            eye_y_s = fy + 0.39 * fh
            center_x_s = face_cx
            eyes_count = min(1, len(cand_eyes))

        chin_y_s = min(float(sh - 1), fy + 1.11 * fh)

    # 3. Exact hair top (`head_top_s`) from foreground mask above forehead
    min_top_s = max(0, int(round(fy - 0.55 * fh)))
    max_top_s = max(min_top_s + 1, int(round(fy - 0.06 * fh)))
    hx1 = max(0, int(round(center_x_s - 0.45 * fw)))
    hx2 = min(sw, int(round(center_x_s + 0.45 * fw)))
    head_top_s = max(0.0, fy - 0.28 * fh)  # anatomical default

    if bg_uniform and hx2 > hx1:
        strip = fg_mask[min_top_s : int(round(fy + 0.15 * fh)), hx1:hx2]
        row_coverage = strip.mean(axis=1)
        forehead_idx = strip.shape[0] - 1
        found_top = None
        for r_idx in range(forehead_idx, -1, -1):
            if row_coverage[r_idx] < 0.05:
                low_check = max(0, r_idx - 2)
                if np.all(row_coverage[low_check : r_idx + 1] < 0.05):
                    found_top = min_top_s + r_idx + 1
                    break
        if found_top is None and row_coverage[0] >= 0.05:
            found_top = min_top_s
        if found_top is not None:
            head_top_s = float(max(min_top_s, min(max_top_s, found_top)))

    # 4. Ear-to-ear / side-hair horizontal width (`head_w_s`) for accurate 2D head+face area
    head_w_s = fw * 1.12
    if bg_uniform:
        ey_band_y1 = max(0, int(round(eye_y_s - 0.18 * fh)))
        ey_band_y2 = min(sh, int(round(eye_y_s + 0.34 * fh)))
        ex_search_1 = max(0, int(round(center_x_s - 0.85 * fw)))
        ex_search_2 = min(sw, int(round(center_x_s + 0.85 * fw)))
        if ey_band_y2 > ey_band_y1 and ex_search_2 > ex_search_1:
            band = fg_mask[ey_band_y1:ey_band_y2, ex_search_1:ex_search_2]
            col_cov = band.mean(axis=0)
            active_cols = np.where(col_cov > 0.18)[0]
            if len(active_cols) >= max(10, int(fw * 0.7)):
                hl = ex_search_1 + float(active_cols[0])
                hr = ex_search_1 + float(active_cols[-1])
                measured_w = hr - hl
                head_w_s = max(fw * 1.02, min(fw * 1.32, measured_w))
                if eyes_count < 2:
                    center_x_s = 0.65 * center_x_s + 0.35 * (0.5 * (hl + hr))

    return PortraitLandmarks(
        face_detected=True,
        eyes_detected=eyes_count,
        center_x=float(np.clip(center_x_s / sw, 0.05, 0.95)),
        head_top=float(np.clip(head_top_s / sh, 0.0, 0.80)),
        chin_y=float(np.clip(chin_y_s / sh, 0.15, 0.99)),
        eye_y=float(np.clip(eye_y_s / sh, 0.05, 0.90)),
        head_w_norm=float(np.clip(head_w_s / sw, 0.10, 0.95)),
        left_eye=left_eye_pt,
        right_eye=right_eye_pt,
        roll_deg=roll_deg,
        backdrop_rgb=bg_rgb,
        backdrop_uniform=bg_uniform,
        backdrop_is_white=bg_is_white,
        detector_used=detector_used,
    )


def sample_edge_color(img: Image.Image) -> Tuple[int, int, int]:
    """Sample median color from upper studio corners for rotation/padding fill."""
    rgb = np.asarray(img, dtype=np.uint8)
    bg_rgb, _, _ = analyze_backdrop(rgb)
    return bg_rgb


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
    (`W_head * H_head / (W_crop * H_crop) == target_face_area`) and 2:3 eye-line rule
    (`eye_y` at 40% from top = 24mm top / 36mm bottom).
    Guards against clipping either ear or top of hair.
    """
    head_h = max(10.0, (chin_y - head_top) * img_h)
    head_w = max(10.0, head_w_norm * img_w)
    head_area = head_w * head_h

    # Exact 2D area equation: crop_w * crop_h = head_area / target_face_area, crop_w = crop_h * target_ratio
    crop_h = math.sqrt(head_area / (target_face_area * target_ratio))
    crop_w = crop_h * target_ratio

    # Ear-protection guard: never slice ears (require at least 4% total width margin beyond head+ears)
    min_crop_w = head_w * 1.04
    ear_guard_applied = False
    if crop_w < min_crop_w:
        crop_w = min_crop_w
        crop_h = crop_w / target_ratio
        ear_guard_applied = True

    # Eye-line 2:3 anchor: eye_y sits at 40% from top -> top_dist : bottom_dist = 2 : 3
    top = eye_y * img_h - eye_ratio_top * crop_h

    # Hair-top protection guard: keep at least 4.0% (~2.4mm) clean white margin above hair crown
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
        "eye_top_to_bottom_ratio": eye_ratio_val,  # target 0.67 (2/3)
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
    """
    Compute exact U.S. Visa 2x2 inch (5.08x5.08 cm) square crop box anchored by:
    - Head height (`chin_y - head_top`) = `head_ratio * crop_h` (default 1.29 in = 64.5%, valid 1.00-1.375 in)
    - Eye height measured FROM BOTTOM = `eye_from_bottom * crop_h` (default 1.18 in = 59.0%, valid 1.125-1.375 in)
    Guards against clipping hair crown while keeping eye height strictly inside the U.S. valid band [56.25%-68.75%].
    """
    head_h = max(10.0, (chin_y - head_top) * img_h)
    crop_h = head_h / head_ratio
    crop_w = crop_h  # Strict 1:1 square

    # Target eye line at eye_from_bottom (59% from bottom = 41% from top)
    top = eye_y * img_h - (1.0 - eye_from_bottom) * crop_h

    # Ensure at least 3.5% (~0.07 in / 1.8mm) white headroom above top of hair
    min_headroom = 0.035 * crop_h
    if head_top * img_h - top < min_headroom:
        top = head_top * img_h - min_headroom

    # Clamp top so eye height from bottom stays inside official US valid band [56.5% .. 68.5%]
    # eye_from_bottom_actual = 1 - (eye_y*img_h - top)/crop_h = (top + crop_h - eye_y*img_h)/crop_h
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
    """
    Compute exact Canada Passport 50x70 mm (5:7) crop box per IRCC & vi.visafoto.com/ca-passport-photo:
    - Head height (`chin_y - head_top`) = `head_ratio * crop_h` (default 35.0 mm = 50.0%; IRCC valid 31-36 mm)
    - Eye height measured FROM BOTTOM = `eye_from_bottom * crop_h` (default 39.0 mm = 55.7%)
    Enforces >= 4.0 mm headroom above hair crown and keeps eye line within [35.0..42.0 mm] from bottom.
    """
    target_ratio = 5.0 / 7.0
    head_h = max(10.0, (chin_y - head_top) * img_h)
    crop_h = head_h / head_ratio
    crop_w = crop_h * target_ratio

    top = eye_y * img_h - (1.0 - eye_from_bottom) * crop_h

    min_headroom = (4.0 / 70.0) * crop_h
    if head_top * img_h - top < min_headroom:
        top = head_top * img_h - min_headroom

    # Keep eye height from bottom within [35.0mm (50.0%) .. 42.0mm (60.0%)]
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
    (or --allow-pad is set), smoothly extend backdrop gradients via `pad_borders_smooth`
    instead of flat single-color fill.
    Never fakes padding on bottom edge (where shirt/torso sits) unless explicitly allowed.
    Returns `(cropped_img, was_padded, bottom_overflow_warning, effective_box)`.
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


def _load_preview_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    win_fonts = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/SFNS.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        str(win_fonts / "segoeuib.ttf"),
        str(win_fonts / "segoeui.ttf"),
        str(win_fonts / "arialbd.ttf"),
        str(win_fonts / "arial.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def draw_dashed_hline(
    draw: ImageDraw.ImageDraw,
    y: int,
    width: int,
    color: Tuple[int, int, int],
    dash: int = 10,
    gap: int = 8,
    line_w: int = 2,
) -> None:
    x = 0
    while x < width:
        draw.line([(x, y), (min(width, x + dash), y)], fill=color, width=line_w)
        x += dash + gap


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
    """Crop & resize one variant for a given size spec. Returns `(resized_img, overflow, was_padded, metrics)`."""
    img_w, img_h = img.size
    target_ratio = spec["width_px"] / spec["height_px"]
    metrics: dict = {}

    if spec["framing_mode"] == "vn_passport_2d" and explicit_box is None:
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
    elif spec["framing_mode"] == "us_visa_5x5" and explicit_box is None:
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
    elif spec["framing_mode"] == "ca_passport_5x7" and explicit_box is None:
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
    eff_h = max(1.0, eff_box[3] - eff_box[1])
    metrics["actual_top_hair_ratio"] = round((landmarks.head_top * img_h - eff_t) / eff_h, 4)
    metrics["actual_eye_top_ratio"] = round((landmarks.eye_y * img_h - eff_t) / eff_h, 4)
    metrics["actual_chin_top_ratio"] = round((landmarks.chin_y * img_h - eff_t) / eff_h, 4)
    if spec["framing_mode"] == "us_visa_5x5":
        metrics["top_hair_ratio"] = metrics["actual_top_hair_ratio"]
        metrics["eye_top_ratio"] = metrics["actual_eye_top_ratio"]
        metrics["chin_top_ratio"] = metrics["actual_chin_top_ratio"]
    elif spec["framing_mode"] == "ca_passport_5x7":
        metrics["top_hair_ratio"] = metrics["actual_top_hair_ratio"]
        metrics["eye_top_ratio"] = metrics["actual_eye_top_ratio"]
        metrics["chin_top_ratio"] = metrics["actual_chin_top_ratio"]
        head_mm = (metrics["actual_chin_top_ratio"] - metrics["actual_top_hair_ratio"]) * 70.0
        eye_bot_mm = (1.0 - metrics["actual_eye_top_ratio"]) * 70.0
        top_mm = metrics["actual_top_hair_ratio"] * 70.0
        metrics["head_height_mm"] = round(head_mm, 1)
        metrics["head_height_pct"] = round((head_mm / 70.0) * 100.0, 1)
        metrics["eye_from_bottom_mm"] = round(eye_bot_mm, 1)
        metrics["eye_from_bottom_pct"] = round((eye_bot_mm / 70.0) * 100.0, 1)
        metrics["top_margin_mm"] = round(top_mm, 1)
        metrics["target_head_mm"] = round(head_mm, 1)
        metrics["target_top_margin_mm"] = round(top_mm, 1)
        metrics["ca_compliant"] = (31.0 <= head_mm <= 36.5) and (top_mm >= 3.0)
    elif spec["framing_mode"] == "vn_passport_2d":
        eye_top_mm = round(metrics["actual_eye_top_ratio"] * 60.0, 1)
        metrics["eye_top_mm"] = eye_top_mm
        metrics["eye_bottom_mm"] = round(60.0 - eye_top_mm, 1)
        metrics["top_margin_mm"] = round(metrics["actual_top_hair_ratio"] * 60.0, 1)
    else:
        h_mm = spec["height_cm"] * 10.0
        metrics["actual_top_margin_mm"] = round(metrics["actual_top_hair_ratio"] * h_mm, 1)
        metrics["actual_head_mm"] = round(
            (metrics["actual_chin_top_ratio"] - metrics["actual_top_hair_ratio"]) * h_mm, 1
        )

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


def build_1x3_preview_strip(
    img: Image.Image,
    landmarks: PortraitLandmarks,
    spec: dict,
    preview_out: Path,
    allow_pad: bool,
    show_guides: bool = True,
    precache_ctx: Optional[dict] = None,
) -> dict:
    """
    Render a crisp, lightweight 1x3 horizontal comparison strip for instant inline chat display,
    while pre-caching all 3 print-ready variant JPEGs so the subsequent --mode crop finishes in ~20ms!
    """
    variants = get_size_variants(spec)
    tile_h = 540
    tile_w = max(260, round(tile_h * (spec["width_px"] / spec["height_px"])))
    banner_h = 66
    gap = 12

    font_title = _load_preview_font(19)
    font_sub = _load_preview_font(14)
    accents = [(72, 175, 255), (88, 200, 145), (255, 165, 90)]

    tiles: List[Image.Image] = []
    variant_summaries = []

    if precache_ctx is not None:
        CROP_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    for var, accent in zip(variants, accents):
        if precache_ctx is not None:
            # Render at exact print-ready target resolution once, pre-save to cache, then downscale for tile
            full_img, overflow, was_padded, metrics = render_single_variant(
                img=img,
                landmarks=landmarks,
                spec=spec,
                variant=var,
                allow_pad=allow_pad,
                explicit_box=None,
                head_ratio_override=None,
                top_margin_override=None,
                face_area_override=None,
                output_size_override=None,
            )
            ckey = _compute_crop_cache_key(
                img_path=precache_ctx["img_path"],
                size_label=spec["label"],
                dpi=spec["dpi"],
                variant_id=var["id"],
                allow_pad=allow_pad,
            )
            c_jpg = CROP_CACHE_DIR / f"{ckey}.jpg"
            c_meta = CROP_CACHE_DIR / f"{ckey}.json"
            max_cap_bytes = (
                US_VISA_MAX_BYTES
                if spec["framing_mode"] == "us_visa_5x5"
                else (CA_PASSPORT_MAX_BYTES if spec["framing_mode"] == "ca_passport_5x7" else None)
            )
            used_q, fsize_bytes, cap_applied = save_jpeg_with_optional_us_cap(
                full_img,
                c_jpg,
                dpi=(spec["dpi"], spec["dpi"]),
                explicit_quality=None,
                max_bytes=max_cap_bytes,
            )
            cached_entry = {
                "source": str(precache_ctx["img_path"]),
                "size_label": spec["label"],
                "variant_used": var["name"],
                "cm": [spec["width_cm"], spec["height_cm"]],
                "pixels": [spec["width_px"], spec["height_px"]],
                "dpi": [spec["dpi"], spec["dpi"]],
                "icc_profile": "sRGB",
                "format": "JPEG (Baseline, 4:4:4)",
                "quality": used_q,
                "size_cap_applied": cap_applied,
                "ds160_240kb_cap_applied": bool(cap_applied and spec["framing_mode"] == "us_visa_5x5"),
                "face_detected": landmarks.face_detected,
                "eyes_detected": landmarks.eyes_detected,
                "detector_used": landmarks.detector_used,
                "rotation_deg": precache_ctx["applied_rot"],
                "framing_warning": overflow,
                "was_padded": was_padded,
                "file_size_bytes": fsize_bytes,
                "file_size_kb": round(fsize_bytes / 1024.0, 1),
                "cached_from_preview": True,
                **metrics,
            }
            if spec["framing_mode"] == "vn_passport_2d":
                cached_entry["vn_passport_backdrop"] = precache_ctx["vn_meta"]
            if precache_ctx["f_warns"]:
                cached_entry["warnings"] = list(precache_ctx["f_warns"])
            if metrics.get("upscale_warning"):
                u_msg = (
                    f"Ảnh nguồn độ phân giải thấp cho cỡ {spec['label']} "
                    f"(phóng to {metrics['upscale_factor']}x) — nên dùng ảnh gốc sắc nét hơn hoặc chụp gần hơn."
                )
                cached_entry.setdefault("warnings", []).append(u_msg)
            c_meta.write_text(json.dumps(cached_entry, ensure_ascii=False), encoding="utf-8")

            tile_img = full_img.resize((tile_w, tile_h), Image.Resampling.BILINEAR)
        else:
            tile_img, overflow, was_padded, metrics = render_single_variant(
                img=img,
                landmarks=landmarks,
                spec=spec,
                variant=var,
                allow_pad=allow_pad,
                explicit_box=None,
                head_ratio_override=None,
                top_margin_override=None,
                face_area_override=None,
                output_size_override=(tile_w, tile_h),
            )

        if show_guides:
            draw_g = ImageDraw.Draw(tile_img)
            # Subtle centerline + key biometric guide
            cx = tile_w // 2
            draw_g.line([(cx, 0), (cx, tile_h)], fill=(215, 90, 195), width=1)
            if spec["framing_mode"] == "vn_passport_2d":
                y_eye = round(metrics["actual_eye_top_ratio"] * tile_h)
                draw_dashed_hline(draw_g, y_eye, tile_w, (0, 155, 215), dash=10, gap=8, line_w=2)
                tag_txt = f"Mắt {metrics['eye_top_mm']:.0f}/{metrics['eye_bottom_mm']:.0f}mm"
                y_tag = max(4, y_eye - 24)
                draw_g.rectangle([(6, y_tag - 2), (168, y_tag + 20)], fill=(255, 255, 255))
                draw_g.text((10, y_tag), tag_txt, fill=(0, 115, 175), font=font_sub)
            elif spec["label"] == "3.5x4.5":
                y_top = round(metrics["actual_top_hair_ratio"] * tile_h)
                y_chin = round(metrics["actual_chin_top_ratio"] * tile_h)
                draw_dashed_hline(draw_g, y_top, tile_w, (0, 165, 70), dash=8, gap=6, line_w=2)
                draw_dashed_hline(draw_g, y_chin, tile_w, (0, 165, 70), dash=8, gap=6, line_w=2)
            elif spec["framing_mode"] == "us_visa_5x5":
                # Official Visafoto / travel.state.gov green lines (top hair, eye from bottom, chin) + cyan valid eye band
                y_eye_hi = round(0.3125 * tile_h)  # 68.75% from bottom
                y_eye_lo = round(0.4375 * tile_h)  # 56.25% from bottom
                draw_dashed_hline(draw_g, y_eye_hi, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)
                draw_dashed_hline(draw_g, y_eye_lo, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)

                y_top_h = round(metrics["actual_top_hair_ratio"] * tile_h)
                y_eye_a = round(metrics["actual_eye_top_ratio"] * tile_h)
                y_chin_a = round(metrics["actual_chin_top_ratio"] * tile_h)
                draw_g.line([(0, y_top_h), (tile_w, y_top_h)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_eye_a), (tile_w, y_eye_a)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_chin_a), (tile_w, y_chin_a)], fill=(0, 165, 70), width=2)

                tag_txt = f"Mắt đáy {metrics['eye_from_bottom_in']:.2f}in"
                y_tag = max(4, y_eye_a - 24)
                draw_g.rectangle([(6, y_tag - 2), (168, y_tag + 20)], fill=(255, 255, 255))
                draw_g.text((10, y_tag), tag_txt, fill=(0, 130, 55), font=font_sub)
            elif spec["framing_mode"] == "ca_passport_5x7":
                # IRCC / Visafoto green lines (top hair, eye 39mm from bottom, chin) + cyan target eye band (35-42mm)
                y_eye_hi = round((1.0 - 42.0 / 70.0) * tile_h)
                y_eye_lo = round((1.0 - 35.0 / 70.0) * tile_h)
                draw_dashed_hline(draw_g, y_eye_hi, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)
                draw_dashed_hline(draw_g, y_eye_lo, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)

                y_top_h = round(metrics["actual_top_hair_ratio"] * tile_h)
                y_eye_a = round(metrics["actual_eye_top_ratio"] * tile_h)
                y_chin_a = round(metrics["actual_chin_top_ratio"] * tile_h)
                draw_g.line([(0, y_top_h), (tile_w, y_top_h)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_eye_a), (tile_w, y_eye_a)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_chin_a), (tile_w, y_chin_a)], fill=(0, 165, 70), width=2)

                tag_txt = f"Mắt đáy {metrics['eye_from_bottom_mm']:.1f}mm"
                y_tag = max(4, y_eye_a - 24)
                draw_g.rectangle([(6, y_tag - 2), (176, y_tag + 20)], fill=(255, 255, 255))
                draw_g.text((10, y_tag), tag_txt, fill=(0, 130, 55), font=font_sub)

        canvas_tile = Image.new("RGB", (tile_w, tile_h + banner_h), (34, 38, 46))
        canvas_tile.paste(tile_img, (0, banner_h))
        draw_b = ImageDraw.Draw(canvas_tile)
        draw_b.rectangle([(0, 0), (8, banner_h)], fill=accent)
        draw_b.text((16, 8), var["name"], fill=(252, 252, 252), font=font_title)

        if spec["framing_mode"] == "vn_passport_2d":
            sub_txt = (
                f"Mặt: {metrics['actual_face_area_pct']}% | Mắt: {metrics['eye_top_mm']}/{metrics['eye_bottom_mm']}mm"
            )
        elif spec["framing_mode"] == "us_visa_5x5":
            sub_txt = (
                f"Đầu: {metrics['head_height_in']:.2f}in ({metrics['head_height_pct']}%) | "
                f"Mắt đáy: {metrics['eye_from_bottom_in']:.2f}in"
            )
        elif spec["framing_mode"] == "ca_passport_5x7":
            sub_txt = (
                f"Đầu: {metrics['head_height_mm']:.1f}mm ({metrics['head_height_pct']:.1f}%) | "
                f"Mắt đáy: {metrics['eye_from_bottom_mm']:.1f}mm"
            )
        else:
            sub_txt = f"Đầu: {metrics['target_head_mm']}mm | Lề trên: {metrics['target_top_margin_mm']}mm"
        draw_b.text((16, 38), sub_txt, fill=(195, 205, 218), font=font_sub)

        tiles.append(canvas_tile)
        variant_summaries.append(
            {
                "variant_id": var["id"],
                "name": var["name"],
                "framing_warning": overflow,
                "was_padded": was_padded,
                **metrics,
            }
        )

    full_tile_h = tile_h + banner_h
    grid_w = tile_w * 3 + gap * 4
    grid_h = full_tile_h + gap * 2
    grid = Image.new("RGB", (grid_w, grid_h), (204, 204, 204))
    for i, tile in enumerate(tiles):
        grid.paste(tile, (gap + i * (tile_w + gap), gap))

    save_jpeg_srgb(grid, preview_out, dpi=(150, 150), quality=88)
    _prune_crop_cache()
    return {
        "size_label": spec["label"],
        "preview_path": str(preview_out),
        "preview_size": [grid_w, grid_h],
        "variants": variant_summaries,
    }


def save_verify_grid(
    resized: Image.Image,
    spec: dict,
    metrics: dict,
    grid_out_path: Path,
) -> None:
    """Optional millimeter verification ruler overlay (--verify-grid)."""
    overlay = resized.copy()
    draw = ImageDraw.Draw(overlay)
    w, h = overlay.size
    h_mm = spec["height_cm"] * 10.0
    w_mm = spec["width_cm"] * 10.0
    px_per_mm_y = h / h_mm

    for mm in range(1, int(math.floor(h_mm)) + 1):
        y = round(mm * px_per_mm_y)
        is_major = mm % 5 == 0
        tick_len = 22 if is_major else 10
        color = (120, 120, 120) if is_major else (170, 170, 170)
        draw.line([(0, y), (tick_len, y)], fill=color, width=2 if is_major else 1)
        draw.line([(w - tick_len, y), (w, y)], fill=color, width=2 if is_major else 1)
        if is_major:
            draw.text((tick_len + 4, max(0, y - 6)), f"{mm}mm", fill=(90, 90, 90))

    cx = round(w / 2.0)
    draw.line([(cx, 0), (cx, h)], fill=(220, 0, 180), width=2)
    draw.text((cx + 6, 8), f"CENTER {w_mm/2:.1f}mm", fill=(200, 0, 160))

    if spec["framing_mode"] == "vn_passport_2d":
        y_eye = round(0.40 * h)
        draw_dashed_hline(draw, y_eye, w, (0, 140, 220), line_w=3)
        draw.text((32, max(2, y_eye - 16)), "EYE 2:3 (24.0mm / 36.0mm)", fill=(0, 110, 190))
    else:
        top_mm = metrics.get("target_top_margin_mm", 4.0)
        head_mm = metrics.get("target_head_mm", 34.0)
        chin_mm = top_mm + head_mm
        y_top = round(top_mm * px_per_mm_y)
        y_chin = round(chin_mm * px_per_mm_y)
        draw.line([(0, y_top), (w, y_top)], fill=(0, 180, 0), width=3)
        draw.text((32, max(2, y_top - 16)), f"TOP HAIR {top_mm:.1f}mm", fill=(0, 140, 0))
        draw.line([(0, y_chin), (w, y_chin)], fill=(0, 180, 0), width=3)
        draw.text((32, min(h - 18, y_chin + 4)), f"CHIN {chin_mm:.1f}mm (head {head_mm:.1f}mm)", fill=(0, 140, 0))
        if spec["framing_mode"] == "ca_passport_5x7" and "actual_eye_top_ratio" in metrics:
            y_eye = round(metrics["actual_eye_top_ratio"] * h)
            eye_bot_mm = metrics.get("eye_from_bottom_mm", 39.0)
            draw_dashed_hline(draw, y_eye, w, (0, 140, 220), line_w=3)
            draw.text((32, max(2, y_eye - 16)), f"EYE {eye_bot_mm:.1f}mm FROM BOTTOM", fill=(0, 110, 190))

    save_jpeg_srgb(overlay, grid_out_path, dpi=(spec["dpi"], spec["dpi"]), quality=92)


def save_jpeg_with_optional_us_cap(
    img: Image.Image,
    out_path: Path,
    dpi: Tuple[int, int],
    explicit_quality: Optional[int],
    enforce_us_240kb_cap: bool = False,
    max_bytes: Optional[int] = None,
) -> Tuple[int, int, bool]:
    """
    Save Baseline JPEG (subsampling=0, progressive=False, sRGB ICC).
    - Default quality=100 for all sizes.
    - When `max_bytes` (or legacy `enforce_us_240kb_cap`) is set and user did not override --quality:
      keeps quality=100 whenever file size <= limit; only gently steps down quality in memory
      (preserving Baseline JPEG + 4:4:4 subsampling + sRGB ICC) and writes disk ONCE.
    Returns `(used_quality, file_size_bytes, cap_applied)`.
    """
    from color_srgb import SRGB_ICC_BYTES

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if explicit_quality is not None:
        save_jpeg_srgb(img, out_path, dpi=dpi, quality=explicit_quality)
        return explicit_quality, out_path.stat().st_size, False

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
        return 100, len(data_100), False

    # Gently step down quality with 4:4:4 first (covers 99.9% of real studio portraits at q=95..99)
    best_q = 100
    best_data = data_100
    for q in (99, 98, 97, 96, 95, 94, 92, 90, 88, 85, 82, 78, 74):
        cand = encode_bytes(q, subsampling=0)
        best_q, best_data = q, cand
        if len(cand) <= limit_bytes:
            out_path.write_bytes(cand)
            return q, len(cand), True

    # Extreme worst-case high-entropy fallback: try 4:2:0 subsampling (2) to strictly honor size cap
    for q in (92, 88, 84, 80, 75):
        cand = encode_bytes(q, subsampling=2)
        best_q, best_data = q, cand
        if len(cand) <= limit_bytes:
            out_path.write_bytes(cand)
            return q, len(cand), True

    out_path.write_bytes(best_data)
    return best_q, len(best_data), True


def _build_crop_output_map(
    input_root: Path,
    images: List[Path],
    size_label: str,
    output_dir_override: Optional[Path],
    overwrite: bool,
) -> Dict[Path, Path]:
    """
    Lập bản đồ đường dẫn đầu ra cho 1 kích thước crop:
    - File đơn: `<stem>_<size>.jpg`, tự tăng `_2`, `_3` nếu `overwrite=False`.
    - Folder: tự tạo thư mục ngang hàng `<folder>_<size>[_2]/` khi `overwrite=False`,
      và dùng `plan_directory_outputs` từng thư mục con để chống đụng tên trùng stem khác đuôi.
    """
    if input_root.is_file():
        p = images[0]
        target_dir = output_dir_override if output_dir_override is not None else p.parent
        candidate = target_dir / f"{p.stem}_{size_label}.jpg"
        return {p: candidate if overwrite else resolve_non_overwriting_path(candidate)}

    if output_dir_override is not None:
        out_folder = output_dir_override
    elif overwrite:
        out_folder = input_root.parent / f"{input_root.name}_{size_label}"
    else:
        out_folder = resolve_sibling_output_dir(input_root, size_label)

    by_dir: Dict[Path, List[Path]] = defaultdict(list)
    for p in images:
        by_dir[p.parent].append(p)

    out_map: Dict[Path, Path] = {}
    for parent_dir, group in by_dir.items():
        rel_dir = parent_dir.relative_to(input_root)
        for src_path, planned_name in plan_directory_outputs(group):
            planned_stem = Path(planned_name).stem
            out_map[src_path] = out_folder / rel_dir / f"{planned_stem}_{size_label}.jpg"
    return out_map


def main() -> None:
    t0 = time.perf_counter()
    parser = argparse.ArgumentParser(description="Local Fast Auto-Crop & 3-Preview Script for IDPhoto_Engine.")
    parser.add_argument("--input", required=True, help="Stage 1/1.5 image file or folder.")
    parser.add_argument(
        "--sizes",
        nargs="+",
        required=True,
        help="One or more sizes: 2x3, 3x4, 4x6, 4x6_hc (VN Passport), 3.5x4.5, 5x5, 5x7_ca (CA Passport), or custom RxC.",
    )
    parser.add_argument(
        "--mode",
        choices=["crop", "preview"],
        default="crop",
        help="'preview' outputs fast 1x3 framing options strip; 'crop' exports clean print-ready JPEG(s).",
    )
    parser.add_argument(
        "--preview-out",
        type=str,
        default=None,
        help="Output file path (for 1 size) or directory (for multiple sizes) when --mode preview.",
    )
    parser.add_argument(
        "--variant",
        type=int,
        choices=[1, 2, 3],
        default=1,
        help="Variant index from 1x3 preview to export in --mode crop (1=default, 2, 3).",
    )
    parser.add_argument(
        "--face-area",
        type=float,
        default=None,
        help="Optional 2D face area ratio for 4x6_hc (e.g. 0.75, 0.70, 0.65 or 75, 70, 65).",
    )
    parser.add_argument("--dpi", type=int, default=None, help="Optional DPI override.")
    parser.add_argument(
        "--quality",
        type=int,
        default=None,
        help="Optional JPEG quality override (default: 100; 5x5 auto-caps <=240KB only if needed).",
    )
    parser.add_argument("--sample-index", type=int, default=1, help="1-based sample index for folder preview.")
    parser.add_argument("--no-guides", action="store_true", help="Hide guide lines on preview images.")
    parser.add_argument(
        "--no-white-normalize",
        "--no-pure-white",
        dest="no_pure_white",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Overwrite existing output file/folder (default: auto-version _2, _3...).",
    )

    # Optional manual landmark overrides (when omitted, fast local OpenCV auto-detection is used!)
    parser.add_argument("--center-x", type=float, default=None, help="Override normalized face center X (0..1).")
    parser.add_argument("--head-top", type=float, default=None, help="Override normalized top-of-hair Y (0..1).")
    parser.add_argument("--chin-y", type=float, default=None, help="Override normalized bottom-of-chin Y (0..1).")
    parser.add_argument("--eye-y", type=float, default=None, help="Override normalized eye-line Y (0..1).")
    parser.add_argument("--head-ratio", type=float, default=None, help="Override head height / crop height ratio.")
    parser.add_argument("--top-margin-ratio", type=float, default=None, help="Override top margin / crop height ratio.")
    parser.add_argument("--left-eye", type=str, default=None, help="Override viewer-left eye x,y.")
    parser.add_argument("--right-eye", type=str, default=None, help="Override viewer-right eye x,y.")
    parser.add_argument("--rotate-deg", type=float, default=None, help="Override manual CCW rotation in degrees.")
    parser.add_argument("--box", type=str, default=None, help="Explicit crop box x1,y1,x2,y2.")
    parser.add_argument("--allow-pad", action="store_true", help="Allow padding on tight source borders.")
    parser.add_argument("--verify-grid", type=str, default=None, help="Optional dir/file for millimeter grid overlay.")
    parser.add_argument("--output-dir", type=str, default=None, help="Optional explicit output directory.")
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    output_dir_override = Path(args.output_dir).expanduser().resolve() if args.output_dir else None
    verify_grid_target = Path(args.verify_grid).expanduser().resolve() if args.verify_grid else None

    raw_tokens: List[str] = []
    for item in args.sizes:
        raw_tokens.extend([t for t in item.split(",") if t.strip()])
    size_specs = [parse_size_spec(tok, args.dpi) for tok in raw_tokens]
    face_area_override = normalize_face_area_arg(args.face_area)

    explicit_box = None
    if args.box:
        parts = [float(x.strip()) for x in args.box.split(",")]
        if len(parts) != 4:
            raise ValueError("--box must have 4 comma-separated numbers: x1,y1,x2,y2")
        explicit_box = (parts[0], parts[1], parts[2], parts[3])

    manual_left_eye = parse_point(args.left_eye) if args.left_eye else None
    manual_right_eye = parse_point(args.right_eye) if args.right_eye else None

    images = collect_images_recursive(input_path)
    has_vn_passport = any(s["framing_mode"] == "vn_passport_2d" for s in size_specs)
    has_us_visa = any(s["framing_mode"] == "us_visa_5x5" for s in size_specs)
    has_ca_passport = any(s["framing_mode"] == "ca_passport_5x7" for s in size_specs)

    def prepare_image_and_landmarks(img_path: Path) -> Tuple[Image.Image, PortraitLandmarks, float, List[str], dict]:
        img, warn = load_image_srgb(img_path)
        file_warnings: List[str] = []
        if warn:
            file_warnings.append(warn)
            print(f"[CẢNH BÁO] {img_path.name}: {warn}", file=sys.stderr)

        # Cap huge direct camera originals (>4000px) before rotation to avoid wasting RAM/CPU on 45-60MP
        if max(img.size) > 4000:
            scale = 4000.0 / float(max(img.size))
            nw = max(1, round(img.size[0] * scale))
            nh = max(1, round(img.size[1] * scale))
            img = img.resize((nw, nh), Image.Resampling.LANCZOS)

        lm = detect_portrait_landmarks(img)

        # Apply any explicit user overrides on top of local auto-detected landmarks
        if args.center_x is not None:
            lm.center_x = args.center_x
        if args.head_top is not None:
            lm.head_top = args.head_top
        if args.chin_y is not None:
            lm.chin_y = args.chin_y
        if args.eye_y is not None:
            lm.eye_y = args.eye_y
        elif args.head_top is not None and args.chin_y is not None and lm.eyes_detected < 2:
            lm.eye_y = args.head_top + 0.48 * (args.chin_y - args.head_top)

        eff_left_eye = manual_left_eye if manual_left_eye is not None else lm.left_eye
        eff_right_eye = manual_right_eye if manual_right_eye is not None else lm.right_eye
        eff_rot = args.rotate_deg if args.rotate_deg is not None else (lm.roll_deg if abs(lm.roll_deg) >= 0.35 else 0.0)

        img_straight, applied_rot, new_cx, new_ht, new_cy, new_ey = apply_roll_straightening(
            img=img,
            left_eye=eff_left_eye,
            right_eye=eff_right_eye,
            rotate_deg=eff_rot,
            center_x=lm.center_x,
            head_top=lm.head_top,
            chin_y=lm.chin_y,
            eye_y=lm.eye_y,
        )
        lm.center_x, lm.head_top, lm.chin_y, lm.eye_y = new_cx, new_ht, new_cy, new_ey

        # Keep 100% original backdrop pixels rendered by Nano Banana in Stage 1 (no script color alteration)
        bg_meta: dict = {
            "backdrop_rgb": list(lm.backdrop_rgb),
            "backdrop_is_white": lm.backdrop_is_white,
            "target_white_hex": "#ffffff",
        }

        if has_vn_passport and not lm.backdrop_is_white:
            w_msg = (
                f"Phông nền ảnh gốc là RGB {list(lm.backdrop_rgb)} (không phải nền trắng #ffffff). "
                "Hộ chiếu Việt Nam yêu cầu phông nền trắng tinh #ffffff — nên chạy lại GĐ1 với phông trắng."
            )
            file_warnings.append(w_msg)
            print(f"[CẢNH BÁO] {img_path.name}: {w_msg}", file=sys.stderr)

        if has_us_visa and not lm.backdrop_is_white:
            w_us = (
                f"Phông nền ảnh gốc là RGB {list(lm.backdrop_rgb)} (không phải nền trắng #ffffff). "
                "Visa Mỹ 5x5 yêu cầu nền trắng #ffffff và không đeo kính."
            )
            file_warnings.append(w_us)
            print(f"[CẢNH BÁO] {img_path.name}: {w_us}", file=sys.stderr)

        if has_ca_passport and not lm.backdrop_is_white:
            w_ca = (
                f"Phông nền ảnh gốc là RGB {list(lm.backdrop_rgb)} (không phải nền trắng #ffffff). "
                "Hộ chiếu Canada 5x7 yêu cầu phông nền trắng tinh #ffffff và ưu tiên áo tối màu/trung tính."
            )
            file_warnings.append(w_ca)
            print(f"[CẢNH BÁO] {img_path.name}: {w_ca}", file=sys.stderr)

        return img_straight, lm, applied_rot, file_warnings, bg_meta

    # --- MODE 1: FAST LOCAL 1x3 PREVIEW ---
    if args.mode == "preview":
        if not args.preview_out:
            raise ValueError("--preview-out is required when --mode preview is used.")
        preview_target = Path(args.preview_out).expanduser().resolve()
        idx = max(1, min(len(images), args.sample_index)) - 1
        sample_path = images[idx]

        img_straight, lm, applied_rot, f_warns, vn_meta = prepare_image_and_landmarks(sample_path)
        precache_ctx = (
            {
                "img_path": sample_path,
                "applied_rot": applied_rot,
                "vn_meta": vn_meta,
                "f_warns": f_warns,
            }
            if input_path.is_file()
            else None
        )
        previews = []
        for spec in size_specs:
            if len(size_specs) == 1 and preview_target.suffix.lower() in {".jpg", ".jpeg", ".png"}:
                p_out = preview_target
            else:
                p_out = preview_target / f"{sample_path.stem}_{spec['label']}_preview.jpg"
            p_info = build_1x3_preview_strip(
                img=img_straight,
                landmarks=lm,
                spec=spec,
                preview_out=p_out,
                allow_pad=args.allow_pad,
                show_guides=not args.no_guides,
                precache_ctx=precache_ctx,
            )
            previews.append(p_info)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        out_payload = {
            "mode": "preview",
            "sample_image": str(sample_path),
            "total_images": len(images),
            "face_detected": lm.face_detected,
            "eyes_detected": lm.eyes_detected,
            "detector_used": lm.detector_used,
            "rotation_deg": applied_rot,
            "landmarks": {
                "center_x": round(lm.center_x, 4),
                "head_top": round(lm.head_top, 4),
                "chin_y": round(lm.chin_y, 4),
                "eye_y": round(lm.eye_y, 4),
                "head_w_norm": round(lm.head_w_norm, 4),
            },
            "vn_passport_backdrop": vn_meta if vn_meta else None,
            "warnings": f_warns,
            "elapsed_ms": elapsed_ms,
            "previews": previews,
        }
        print(json.dumps(out_payload, ensure_ascii=False, indent=2))
        return

    # --- MODE 2: FAST LOCAL CROP EXPORT (with instant ~5ms preview-cache hit!) ---
    results = []
    all_warnings: List[str] = []
    output_maps = {
        spec["label"]: _build_crop_output_map(
            input_root=input_path,
            images=images,
            size_label=spec["label"],
            output_dir_override=output_dir_override,
            overwrite=args.overwrite,
        )
        for spec in size_specs
    }

    has_manual_override = any(
        x is not None
        for x in (
            face_area_override,
            args.quality,
            args.center_x,
            args.head_top,
            args.chin_y,
            args.eye_y,
            args.head_ratio,
            args.top_margin_ratio,
            manual_left_eye,
            manual_right_eye,
            args.rotate_deg,
            explicit_box,
            verify_grid_target,
        )
    )

    if input_path.is_file() and not has_manual_override:
        single_img = images[0]
        cached_hits = []
        for spec in size_specs:
            ckey = _compute_crop_cache_key(
                img_path=single_img,
                size_label=spec["label"],
                dpi=spec["dpi"],
                variant_id=args.variant,
                allow_pad=args.allow_pad,
            )
            c_jpg = CROP_CACHE_DIR / f"{ckey}.jpg"
            c_meta = CROP_CACHE_DIR / f"{ckey}.json"
            if c_jpg.exists() and c_meta.exists():
                cached_hits.append((spec, c_jpg, c_meta))
            else:
                cached_hits = []
                break

        if len(cached_hits) == len(size_specs):
            for spec, c_jpg, c_meta in cached_hits:
                out_path = output_maps[spec["label"]][single_img]
                out_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(c_jpg, out_path)
                entry = json.loads(c_meta.read_text(encoding="utf-8"))
                entry["output"] = str(out_path)
                for w_msg in entry.get("warnings", []):
                    formatted = f"{single_img.name}: {w_msg}"
                    if formatted not in all_warnings:
                        all_warnings.append(formatted)
                results.append(entry)

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            print(
                json.dumps(
                    {
                        "mode": "crop",
                        "cache_hit": True,
                        "count": len(results),
                        "elapsed_ms": elapsed_ms,
                        "warnings": all_warnings,
                        "outputs": results,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return

    for img_path in images:
        img_straight, lm, applied_rot, f_warns, vn_meta = prepare_image_and_landmarks(img_path)
        all_warnings.extend(f"{img_path.name}: {w}" for w in f_warns)

        for spec in size_specs:
            variants = get_size_variants(spec)
            chosen_var = variants[max(0, min(len(variants) - 1, args.variant - 1))]

            resized, overflow, was_padded, metrics = render_single_variant(
                img=img_straight,
                landmarks=lm,
                spec=spec,
                variant=chosen_var,
                allow_pad=args.allow_pad,
                explicit_box=explicit_box,
                head_ratio_override=args.head_ratio,
                top_margin_override=args.top_margin_ratio,
                face_area_override=face_area_override,
            )

            out_path = output_maps[spec["label"]][img_path]
            max_cap_bytes = (
                US_VISA_MAX_BYTES
                if spec["framing_mode"] == "us_visa_5x5"
                else (CA_PASSPORT_MAX_BYTES if spec["framing_mode"] == "ca_passport_5x7" else None)
            )
            used_q, fsize_bytes, cap_applied = save_jpeg_with_optional_us_cap(
                resized,
                out_path,
                dpi=(spec["dpi"], spec["dpi"]),
                explicit_quality=args.quality,
                max_bytes=max_cap_bytes,
            )

            grid_saved: Optional[str] = None
            if verify_grid_target is not None:
                if (
                    verify_grid_target.suffix.lower() in {".jpg", ".jpeg", ".png"}
                    and len(images) == 1
                    and len(size_specs) == 1
                ):
                    grid_path = verify_grid_target
                else:
                    grid_path = verify_grid_target / f"{img_path.stem}_{spec['label']}_grid.jpg"
                save_verify_grid(resized, spec, metrics, grid_path)
                grid_saved = str(grid_path)

            entry = {
                "source": str(img_path),
                "output": str(out_path),
                "size_label": spec["label"],
                "variant_used": chosen_var["name"] if face_area_override is None else f"{round(face_area_override*100)}%",
                "cm": [spec["width_cm"], spec["height_cm"]],
                "pixels": [spec["width_px"], spec["height_px"]],
                "dpi": [spec["dpi"], spec["dpi"]],
                "icc_profile": "sRGB",
                "format": "JPEG (Baseline, 4:4:4)",
                "quality": used_q,
                "size_cap_applied": cap_applied,
                "ds160_240kb_cap_applied": bool(cap_applied and spec["framing_mode"] == "us_visa_5x5"),
                "face_detected": lm.face_detected,
                "eyes_detected": lm.eyes_detected,
                "detector_used": lm.detector_used,
                "rotation_deg": applied_rot,
                "framing_warning": overflow,
                "was_padded": was_padded,
                "file_size_bytes": fsize_bytes,
                "file_size_kb": round(fsize_bytes / 1024.0, 1),
                **metrics,
            }
            if spec["framing_mode"] == "vn_passport_2d":
                entry["vn_passport_backdrop"] = vn_meta
            if grid_saved:
                entry["verify_grid"] = grid_saved
            item_warnings = list(f_warns)
            if metrics.get("upscale_warning"):
                u_msg = (
                    f"Ảnh nguồn độ phân giải thấp cho cỡ {spec['label']} "
                    f"(phóng to {metrics['upscale_factor']}x) — nên dùng ảnh gốc sắc nét hơn hoặc chụp gần hơn."
                )
                item_warnings.append(u_msg)
                all_warnings.append(f"{img_path.name}: {u_msg}")
                print(f"[CẢNH BÁO] {img_path.name}: {u_msg}", file=sys.stderr)
            if item_warnings:
                entry["warnings"] = item_warnings
            results.append(entry)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    print(
        json.dumps(
            {
                "mode": "crop",
                "count": len(results),
                "elapsed_ms": elapsed_ms,
                "warnings": all_warnings,
                "outputs": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
