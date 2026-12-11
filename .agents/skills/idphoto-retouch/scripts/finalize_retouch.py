#!/usr/bin/env python3
"""
Stage 1 Finalize Script for IDPhoto_Engine.
- Uses shared .agents/lib/image_io.py & color_srgb.py (.venv, UTF-8, MAX_IMAGE_PIXELS=None).
- Normalizes AI-retouched image to sRGB (Relative Colorimetric + BPC).
- NEVER CROPS the AI-retouched image:
    * If aspect ratio matches original (within 0.2%): exact Lanczos resize to (W, H).
    * If wider/shorter than original and top border is uniform backdrop: smoothly pads TOP
      backdrop upward (anchoring shirt flush at bottom) to reach exact (W, H) without cropping.
    * If narrower/taller than original and full left/right borders are uniform backdrop: smoothly
      pads LEFT & RIGHT equally to reach exact (W, H) without cropping.
    * Otherwise (e.g., shoulders/arms touch side edges or non-uniform edge): preserves 100% of
      the uncropped AI frame scaled proportionally to original resolution and emits a warning.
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

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from color_srgb import save_jpeg_srgb  # noqa: E402


def _strip_is_uniform_backdrop(strip: np.ndarray, ref_color: np.ndarray) -> bool:
    """Return True if an edge strip is clean uniform studio backdrop (no hair/shoulders/arms)."""
    if strip.size == 0:
        return False
    arr = strip.astype(np.float32)
    std_max = float(np.max(np.std(arr, axis=(0, 1))))
    # Also check 98th percentile color deviation from upper-corner studio backdrop reference
    diff = np.linalg.norm(arr - ref_color[None, None, :], axis=2)
    p98_diff = float(np.percentile(diff, 98))
    return std_max <= 18.0 and p98_diff <= 32.0


def _pad_top_smooth(img: Image.Image, pad_top: int) -> Image.Image:
    """Extend top studio backdrop upward seamlessly using smoothed top-edge gradient."""
    arr = np.asarray(img, dtype=np.uint8)
    h, w, _ = arr.shape
    sample_h = max(4, min(16, h // 40))
    top_profile = arr[:sample_h, :, :].mean(axis=0, dtype=np.float32)  # (W, 3)
    # Smooth horizontal profile gently to avoid vertical streaks
    kernel = max(5, min(31, (w // 40) | 1))
    pad_k = kernel // 2
    padded_prof = np.pad(top_profile, ((pad_k, pad_k), (0, 0)), mode="edge")
    cumsum = np.cumsum(np.vstack([np.zeros((1, 3), dtype=np.float32), padded_prof]), axis=0)
    smooth_prof = (cumsum[kernel:] - cumsum[:-kernel]) / float(kernel)

    # Blend smoothly from exact top row into smooth backdrop mean toward top edge
    mean_color = smooth_prof.mean(axis=0, keepdims=True)  # (1, 3)
    t = np.linspace(0.0, 1.0, pad_top, dtype=np.float32)[:, None, None]  # 0 at very top -> 1 at seam
    top_pad = (1.0 - t) * mean_color[None, :, :] + t * smooth_prof[None, :, :]
    top_pad_u8 = np.clip(np.rint(top_pad), 0, 255).astype(np.uint8)
    out = np.vstack([top_pad_u8, arr])
    return Image.fromarray(out, mode="RGB")


def _pad_sides_smooth(img: Image.Image, pad_left: int, pad_right: int) -> Image.Image:
    """Extend left & right studio backdrop seamlessly using smoothed vertical edge profiles."""
    arr = np.asarray(img, dtype=np.uint8)
    h, w, _ = arr.shape
    sample_w = max(4, min(16, w // 40))

    def build_side(edge_strip: np.ndarray, pad_w: int, is_left: bool) -> np.ndarray:
        prof = edge_strip.mean(axis=1, dtype=np.float32)  # (H, 3)
        kernel = max(5, min(31, (h // 40) | 1))
        pad_k = kernel // 2
        padded_prof = np.pad(prof, ((pad_k, pad_k), (0, 0)), mode="edge")
        cumsum = np.cumsum(np.vstack([np.zeros((1, 3), dtype=np.float32), padded_prof]), axis=0)
        smooth_prof = (cumsum[kernel:] - cumsum[:-kernel]) / float(kernel)
        mean_color = smooth_prof.mean(axis=0, keepdims=True)
        if is_left:
            t = np.linspace(0.0, 1.0, pad_w, dtype=np.float32)[None, :, None]
        else:
            t = np.linspace(1.0, 0.0, pad_w, dtype=np.float32)[None, :, None]
        pad_block = (1.0 - t) * mean_color[:, None, :] + t * smooth_prof[:, None, :]
        return np.clip(np.rint(pad_block), 0, 255).astype(np.uint8)

    parts = []
    if pad_left > 0:
        parts.append(build_side(arr[:, :sample_w, :], pad_left, is_left=True))
    parts.append(arr)
    if pad_right > 0:
        parts.append(build_side(arr[:, w - sample_w :, :], pad_right, is_left=False))
    return Image.fromarray(np.hstack(parts), mode="RGB")


def match_dimensions_no_crop(
    img: Image.Image,
    target_w: int,
    target_h: int,
) -> tuple[Image.Image, str, float, str | None]:
    """
    Match target (W, H) WITHOUT EVER CROPPING the subject.
    Returns `(final_img, framing_action, drift_pct, warning_msg)`.
    """
    cur_w, cur_h = img.size
    cur_ratio = cur_w / cur_h
    target_ratio = target_w / target_h
    drift_pct = round(abs(cur_ratio - target_ratio) / target_ratio * 100.0, 2)

    if cur_w == target_w and cur_h == target_h:
        return img, "exact_match", 0.0, None

    if abs(cur_ratio - target_ratio) <= 0.002:
        resized = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
        return resized, "exact_resize", drift_pct, None

    arr = np.asarray(img, dtype=np.uint8)
    edge_px = max(6, min(20, min(cur_w, cur_h) // 40))
    # Reference studio backdrop color from top-left & top-right upper corners
    tl = arr[:edge_px, :edge_px, :].reshape(-1, 3)
    tr = arr[:edge_px, cur_w - edge_px :, :].reshape(-1, 3)
    ref_color = np.median(np.vstack([tl, tr]), axis=0).astype(np.float32)

    if cur_ratio > target_ratio:
        # AI image is wider/shorter than original -> need extra height (pad TOP only, shirt stays anchored)
        top_strip = arr[:edge_px, :, :]
        needed_h = round(cur_w / target_ratio)
        pad_top = max(0, needed_h - cur_h)
        if pad_top > 0 and _strip_is_uniform_backdrop(top_strip, ref_color):
            padded = _pad_top_smooth(img, pad_top)
            resized = padded.resize((target_w, target_h), Image.Resampling.LANCZOS)
            warn = (
                f"Ảnh AI lệch tỉ lệ {drift_pct}% (ngắn hơn ảnh gốc); đã tự mở rộng nền phía trên "
                f"+{pad_top}px để khớp đúng {target_w}×{target_h} mà KHÔNG cắt xén khung hình."
            )
            return resized, "padded_top_no_crop", drift_pct, warn

        # Top edge is non-uniform (e.g. hair touches top) -> preserve full uncropped AI frame
        out_w = target_w
        out_h = max(1, round(target_w / cur_ratio))
        resized = img.resize((out_w, out_h), Image.Resampling.LANCZOS)
        warn = (
            f"Ảnh AI lệch tỉ lệ {drift_pct}% và mép trên không đồng nhất; "
            f"đã giữ nguyên toàn bộ khung hình AI ({out_w}×{out_h}) thay vì cắt xén."
        )
        return resized, "preserved_ai_aspect_no_crop", drift_pct, warn

    # cur_ratio < target_ratio: AI image is narrower/taller -> need extra width (pad LEFT/RIGHT)
    left_strip = arr[:, :edge_px, :]
    right_strip = arr[:, cur_w - edge_px :, :]
    needed_w = round(cur_h * target_ratio)
    pad_total = max(0, needed_w - cur_w)
    if (
        pad_total > 0
        and _strip_is_uniform_backdrop(left_strip, ref_color)
        and _strip_is_uniform_backdrop(right_strip, ref_color)
    ):
        pad_left = pad_total // 2
        pad_right = pad_total - pad_left
        padded = _pad_sides_smooth(img, pad_left, pad_right)
        resized = padded.resize((target_w, target_h), Image.Resampling.LANCZOS)
        warn = (
            f"Ảnh AI lệch tỉ lệ {drift_pct}% (hẹp hơn ảnh gốc); đã tự mở rộng nền trái/phải "
            f"(+{pad_left}/+{pad_right}px) để khớp đúng {target_w}×{target_h} mà KHÔNG cắt xén."
        )
        return resized, "padded_sides_no_crop", drift_pct, warn

    # Shoulders/arms touch side edges -> NEVER crop head/chest and NEVER add severed-arm side padding
    out_h = target_h
    out_w = max(1, round(target_h * cur_ratio))
    resized = img.resize((out_w, out_h), Image.Resampling.LANCZOS)
    warn = (
        f"Ảnh AI lệch tỉ lệ {drift_pct}% (hẹp hơn ảnh gốc) và vùng vai/áo chạm mép biên; "
        f"đã giữ nguyên 100% khung hình AI ({out_w}×{out_h}) thay vì cắt đầu/vai."
    )
    return resized, "preserved_ai_aspect_no_crop", drift_pct, warn


def main() -> None:
    parser = argparse.ArgumentParser(description="Finalize Stage 1 retouched image without cropping.")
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

    img, icc_warn = load_image_srgb(ai_path)
    if icc_warn:
        print(f"[CẢNH BÁO] {ai_path.name}: {icc_warn}", file=sys.stderr)

    ai_w, ai_h = img.size
    img, framing_action, drift_pct, frame_warn = match_dimensions_no_crop(img, args.width, args.height)
    if frame_warn:
        print(f"[CẢNH BÁO] {frame_warn}", file=sys.stderr)

    save_jpeg_srgb(img, out_path, dpi=(args.dpi, args.dpi), quality=args.quality)

    warnings = [w for w in (icc_warn, frame_warn) if w]
    result = {
        "output_path": str(out_path),
        "ai_input_size": [ai_w, ai_h],
        "target_original_size": [args.width, args.height],
        "final_size": list(img.size),
        "framing_action": framing_action,
        "aspect_drift_pct": drift_pct,
        "framing_drift_warning": drift_pct > 12.0,
        "dpi": [args.dpi, args.dpi],
        "icc_profile": "sRGB",
        "format": "JPEG (Baseline, 4:4:4)",
        "quality": args.quality,
        "file_size_bytes": out_path.stat().st_size,
    }
    if warnings:
        result["warnings"] = warnings
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
