"""
Thread-safe OpenCV YuNet face+landmark detector (with Haar & silhouette fallbacks),
CIELAB studio backdrop analyzer, and local CV quality checks (blur, yaw, overexposure)
for Stage 2 (`idphoto-crop`).
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

_SCRIPT_DIR = Path(__file__).resolve().parent
YUNET_MODEL_PATH = _SCRIPT_DIR.parent / "models" / "face_detection_yunet_2023mar.onnx"

BLUR_WARN_THRESHOLD = 45.0
YAW_WARN_THRESHOLD = 0.28
OVEREXPOSED_WARN_PCT = 15.0

_THREAD_LOCAL = threading.local()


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
    quality_metrics: Dict[str, Optional[float]] = field(default_factory=dict)
    quality_warnings: List[str] = field(default_factory=list)


def _get_yunet_detector():
    """Return a thread-local OpenCV YuNet FaceDetectorYN instance."""
    if getattr(_THREAD_LOCAL, "yunet_loaded", False):
        return getattr(_THREAD_LOCAL, "yunet_detector", None)
    _THREAD_LOCAL.yunet_loaded = True
    _THREAD_LOCAL.yunet_detector = None
    if not hasattr(cv2, "FaceDetectorYN") or not YUNET_MODEL_PATH.is_file():
        return None
    try:
        _THREAD_LOCAL.yunet_detector = cv2.FaceDetectorYN.create(
            str(YUNET_MODEL_PATH),
            "",
            (320, 320),
            score_threshold=0.55,
            nms_threshold=0.3,
            top_k=5000,
        )
    except Exception:
        _THREAD_LOCAL.yunet_detector = None
    return _THREAD_LOCAL.yunet_detector


def _load_cascade(filename: str) -> Optional[cv2.CascadeClassifier]:
    path = Path(cv2.data.haarcascades) / filename
    if not path.exists():
        return None
    clf = cv2.CascadeClassifier(str(path))
    return clf if not clf.empty() else None


def _get_haar_cascades() -> Tuple[
    Optional[cv2.CascadeClassifier],
    Optional[cv2.CascadeClassifier],
    Optional[cv2.CascadeClassifier],
    Optional[cv2.CascadeClassifier],
]:
    """Return thread-local Haar cascade classifiers for safe concurrent batch processing."""
    cached = getattr(_THREAD_LOCAL, "haar_cascades", None)
    if cached is not None:
        return cached
    cascades = (
        _load_cascade("haarcascade_frontalface_alt2.xml"),
        _load_cascade("haarcascade_frontalface_default.xml"),
        _load_cascade("haarcascade_eye.xml"),
        _load_cascade("haarcascade_eye_tree_eyeglasses.xml"),
    )
    _THREAD_LOCAL.haar_cascades = cascades
    return cascades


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


def compute_quality_checks(
    small_rgb: np.ndarray,
    face_box: Optional[Tuple[float, float, float, float]],
    yaw_asymmetry: Optional[float],
) -> Tuple[Dict[str, Optional[float]], List[str]]:
    """
    Run 3 fast zero-token local CV quality checks on the portrait:
    1. Sharpness (`blur_score`): Laplacian variance on face ROI resized to 256px width.
    2. Horizontal yaw (`yaw_asymmetry`): nose offset from eye midpoint relative to half eye-span.
    3. Overexposure (`overexposed_pct`): % of inner face pixels where R, G, B are all >= 252.
    """
    sh, sw = small_rgb.shape[:2]
    if face_box is not None:
        fx, fy, fw, fh = face_box
        x1 = max(0, int(round(fx)))
        y1 = max(0, int(round(fy)))
        x2 = min(sw, int(round(fx + fw)))
        y2 = min(sh, int(round(fy + fh)))
        ix1 = max(0, int(round(fx + 0.15 * fw)))
        iy1 = max(0, int(round(fy + 0.15 * fh)))
        ix2 = min(sw, int(round(fx + 0.85 * fw)))
        iy2 = min(sh, int(round(fy + 0.85 * fh)))
    else:
        x1, y1, x2, y2 = int(sw * 0.25), int(sh * 0.15), int(sw * 0.75), int(sh * 0.65)
        ix1, iy1, ix2, iy2 = x1, y1, x2, y2

    roi = small_rgb[y1:y2, x1:x2]
    inner_roi = small_rgb[iy1:iy2, ix1:ix2]

    blur_score: Optional[float] = None
    overexposed_pct: Optional[float] = None
    warnings: List[str] = []

    if roi.size > 0 and roi.shape[1] >= 16 and roi.shape[0] >= 16:
        gray_roi = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        target_w = 256
        target_h = max(16, int(round(gray_roi.shape[0] * (target_w / float(gray_roi.shape[1])))))
        norm_gray = cv2.resize(
            gray_roi,
            (target_w, target_h),
            interpolation=cv2.INTER_AREA if gray_roi.shape[1] > target_w else cv2.INTER_LINEAR,
        )
        blur_score = round(float(cv2.Laplacian(norm_gray, cv2.CV_64F).var()), 1)
        if blur_score < BLUR_WARN_THRESHOLD:
            warnings.append(
                f"Ảnh nguồn có dấu hiệu mờ/out nét (sharpness={blur_score}); nên dùng ảnh gốc nét hơn."
            )

    if inner_roi.size > 0:
        blown = np.all(inner_roi >= 252, axis=2)
        overexposed_pct = round(float(np.mean(blown) * 100.0), 1)
        if overexposed_pct >= OVEREXPOSED_WARN_PCT:
            warnings.append(
                f"Vùng mặt có dấu hiệu cháy sáng mạnh ({overexposed_pct}% pixel chạm ngưỡng 255); "
                "nên giảm sáng trước khi in."
            )

    yaw_val = round(float(yaw_asymmetry), 3) if yaw_asymmetry is not None else None
    if yaw_val is not None and yaw_val > YAW_WARN_THRESHOLD:
        warnings.append(
            f"Khuôn mặt có dấu hiệu xoay nghiêng ngang (yaw={yaw_val}); "
            "hồ sơ hộ chiếu/visa yêu cầu nhìn thẳng chính diện."
        )

    metrics: Dict[str, Optional[float]] = {
        "blur_score": blur_score,
        "yaw_asymmetry": yaw_val,
        "overexposed_pct": overexposed_pct,
    }
    return metrics, warnings


def detect_portrait_landmarks(img: Image.Image) -> PortraitLandmarks:
    """
    Fast thread-safe local portrait detector (< 60ms):
    - Primary: OpenCV YuNet (`FaceDetectorYN`) for accurate face box, paired eye landmarks,
      exact roll angle, yaw estimate, and mouth-eye chin projection.
    - Fallback: Haar cascades if YuNet is unavailable or detects 0 faces.
    - Foreground mask in CIELAB refines exact hair crown (`head_top`) and ear-to-ear head width (`head_w_norm`).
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
    yaw_asymmetry: Optional[float] = None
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
            yaw_asymmetry = abs(nose_x - mid_eye_x) / max(1.0, 0.5 * abs(re_xy[0] - le_xy[0]))
            eyes_count = 2

            mouth_y = 0.5 * (lm_y + rm_y)
            chin_proj = mouth_y + 0.85 * max(4.0, mouth_y - eye_y_s)
            chin_raw = 0.65 * (fy + fh) + 0.35 * chin_proj
            chin_y_s = min(float(sh - 1), max(fy + 0.94 * fh, min(fy + 1.12 * fh, chin_raw)))
            face_found = True

    # 1B. Fallback detector: Haar cascades
    if not face_found:
        face_alt2, face_default, eye_default, eye_glasses = _get_haar_cascades()
        detector_used = "haar"
        gray = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2GRAY)
        gray_eq = cv2.equalizeHist(gray)

        min_face = max(36, round(min(sh, sw) * 0.12))
        faces = []
        for clf in (face_alt2, face_default):
            if clf is None:
                continue
            det = clf.detectMultiScale(gray_eq, scaleFactor=1.08, minNeighbors=5, minSize=(min_face, min_face))
            if len(det) > 0:
                faces = list(det)
                break

        if not faces:
            q_metrics, q_warns = compute_quality_checks(small_rgb, face_box=None, yaw_asymmetry=None)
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
                    quality_metrics=q_metrics,
                    quality_warnings=q_warns,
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
                quality_metrics=q_metrics,
                quality_warnings=q_warns,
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
            for eclf in (eye_default, eye_glasses):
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
    head_top_s = max(0.0, fy - 0.28 * fh)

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

    q_metrics, q_warns = compute_quality_checks(
        small_rgb, face_box=(fx, fy, fw, fh), yaw_asymmetry=yaw_asymmetry
    )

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
        quality_metrics=q_metrics,
        quality_warnings=q_warns,
    )


def sample_edge_color(img: Image.Image) -> Tuple[int, int, int]:
    """Sample median color from upper studio corners for rotation/padding fill."""
    rgb = np.asarray(img, dtype=np.uint8)
    bg_rgb, _, _ = analyze_backdrop(rgb)
    return bg_rgb
