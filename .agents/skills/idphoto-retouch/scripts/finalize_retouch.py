#!/usr/bin/env python3
"""
Stage 1 Finalize Script for IDPhoto_Engine (`idphoto-retouch`).
- Uses shared .agents/lib/image_io.py & color_srgb.py (.venv, UTF-8, MAX_IMAGE_PIXELS=None).
- Preserves Nano Banana's native output resolution (NEVER artificially upscales back to huge
  24-45MP camera dimensions; caps long edge gently at --max-edge, default 2400 px, only if larger).
- NEVER CROPS the AI-retouched image:
    * If original (--width, --height) aspect ratio is provided and AI drifted slightly:
      pads uniform top or side studio backdrop at Nano Banana's NATIVE pixel scale without cropping.
    * If shoulders/arms touch side edges: preserves 100% of uncropped native AI frame with warning.
- Saves Baseline JPEG (progressive=False, quality=100, subsampling=0) with sRGB ICC & DPI metadata.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from image_io import cleanup_staging_dir, ensure_venv, init_image_backends, load_image_srgb  # noqa: E402

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
init_image_backends()

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from color_srgb import save_jpeg_srgb  # noqa: E402

DEFAULT_RET_MAX_EDGE = 2400  # Keep Nano Banana native output as-is; only cap if larger than 2400px


def _strip_is_uniform_backdrop(strip: np.ndarray, ref_color: np.ndarray) -> bool:
    if strip.size == 0:
        return False
    arr = strip.astype(np.float32)
    std_max = float(np.max(np.std(arr, axis=(0, 1))))
    diff = np.linalg.norm(arr - ref_color[None, None, :], axis=2)
    p98_diff = float(np.percentile(diff, 98))
    return std_max <= 18.0 and p98_diff <= 32.0


def _pad_top_smooth(img: Image.Image, pad_top: int) -> Image.Image:
    arr = np.asarray(img, dtype=np.uint8)
    h, w, _ = arr.shape
    sample_h = max(4, min(16, h // 40))
    top_profile = arr[:sample_h, :, :].mean(axis=0, dtype=np.float32)
    kernel = max(5, min(31, (w // 40) | 1))
    pad_k = kernel // 2
    padded_prof = np.pad(top_profile, ((pad_k, pad_k), (0, 0)), mode="edge")
    cumsum = np.cumsum(np.vstack([np.zeros((1, 3), dtype=np.float32), padded_prof]), axis=0)
    smooth_prof = (cumsum[kernel:] - cumsum[:-kernel]) / float(kernel)

    mean_color = smooth_prof.mean(axis=0, keepdims=True)
    t = np.linspace(0.0, 1.0, pad_top, dtype=np.float32)[:, None, None]
    top_pad = (1.0 - t) * mean_color[None, :, :] + t * smooth_prof[None, :, :]
    top_pad_u8 = np.clip(np.rint(top_pad), 0, 255).astype(np.uint8)
    return Image.fromarray(np.vstack([top_pad_u8, arr]), mode="RGB")


def _pad_sides_smooth(img: Image.Image, pad_left: int, pad_right: int) -> Image.Image:
    arr = np.asarray(img, dtype=np.uint8)
    h, w, _ = arr.shape
    sample_w = max(4, min(16, w // 40))

    def build_side(edge_strip: np.ndarray, pad_w: int, is_left: bool) -> np.ndarray:
        prof = edge_strip.mean(axis=1, dtype=np.float32)
        kernel = max(5, min(31, (h // 40) | 1))
        pad_k = kernel // 2
        padded_prof = np.pad(prof, ((pad_k, pad_k), (0, 0)), mode="edge")
        cumsum = np.cumsum(np.vstack([np.zeros((1, 3), dtype=np.float32), padded_prof]), axis=0)
        smooth_prof = (cumsum[kernel:] - cumsum[:-kernel]) / float(kernel)
        mean_color = smooth_prof.mean(axis=0, keepdims=True)
        t = (
            np.linspace(0.0, 1.0, pad_w, dtype=np.float32)[None, :, None]
            if is_left
            else np.linspace(1.0, 0.0, pad_w, dtype=np.float32)[None, :, None]
        )
        pad_block = (1.0 - t) * mean_color[:, None, :] + t * smooth_prof[:, None, :]
        return np.clip(np.rint(pad_block), 0, 255).astype(np.uint8)

    parts = []
    if pad_left > 0:
        parts.append(build_side(arr[:, :sample_w, :], pad_left, is_left=True))
    parts.append(arr)
    if pad_right > 0:
        parts.append(build_side(arr[:, w - sample_w :, :], pad_right, is_left=False))
    return Image.fromarray(np.hstack(parts), mode="RGB")


def finalize_native_no_crop(
    img: Image.Image,
    ref_w: int | None,
    ref_h: int | None,
    max_edge: int,
) -> tuple[Image.Image, str, float, str | None]:
    """
    Keep Nano Banana's native pixel scale (NEVER upscale to old camera dimensions!),
    pad smoothly if reference aspect ratio drifted slightly on uniform backdrop,
    and gently cap long edge at `max_edge` only if larger.
    """
    cur_w, cur_h = img.size
    cur_ratio = cur_w / cur_h
    action = "native_ai_resolution"
    drift_pct = 0.0
    warn: str | None = None

    if ref_w and ref_h and ref_w > 0 and ref_h > 0:
        target_ratio = ref_w / ref_h
        drift_pct = round(abs(cur_ratio - target_ratio) / target_ratio * 100.0, 2)

        if abs(cur_ratio - target_ratio) > 0.003:
            arr = np.asarray(img, dtype=np.uint8)
            edge_px = max(6, min(20, min(cur_w, cur_h) // 40))
            tl = arr[:edge_px, :edge_px, :].reshape(-1, 3)
            tr = arr[:edge_px, cur_w - edge_px :, :].reshape(-1, 3)
            ref_color = np.median(np.vstack([tl, tr]), axis=0).astype(np.float32)

            if cur_ratio > target_ratio:
                top_strip = arr[:edge_px, :, :]
                needed_h = round(cur_w / target_ratio)
                pad_top = max(0, needed_h - cur_h)
                if pad_top > 0 and _strip_is_uniform_backdrop(top_strip, ref_color):
                    img = _pad_top_smooth(img, pad_top)
                    action = "native_padded_top_no_crop"
                else:
                    action = "native_preserved_ai_aspect"
                    warn = (
                        f"Ảnh AI lệch tỉ lệ {drift_pct}% và mép trên không đồng nhất; "
                        f"giữ nguyên khung gốc từ Nano Banana ({img.size[0]}×{img.size[1]})."
                    )
            else:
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
                    img = _pad_sides_smooth(img, pad_left, pad_right)
                    action = "native_padded_sides_no_crop"
                else:
                    action = "native_preserved_ai_aspect"
                    warn = (
                        f"Ảnh AI lệch tỉ lệ {drift_pct}% và vai/áo chạm mép biên; "
                        f"giữ nguyên khung gốc từ Nano Banana ({img.size[0]}×{img.size[1]})."
                    )

    # Cap down ONLY if long edge exceeds max_edge (NEVER upscale!)
    fw, fh = img.size
    long_edge = max(fw, fh)
    if max_edge > 0 and long_edge > max_edge:
        scale = max_edge / float(long_edge)
        nw = max(1, round(fw * scale))
        nh = max(1, round(fh * scale))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        action = f"{action}_capped_{max_edge}px"

    return img, action, drift_pct, warn


def _resolve_non_overwriting_path(target_path: Path) -> Path:
    """Return `target_path` if free, otherwise append `_2`, `_3`, ... before suffix."""
    if not target_path.exists():
        return target_path
    idx = 2
    while True:
        candidate = target_path.with_name(f"{target_path.stem}_{idx}{target_path.suffix}")
        if not candidate.exists():
            return candidate
        idx += 1


def main() -> None:
    t0 = time.perf_counter()
    parser = argparse.ArgumentParser(
        description="Finalize Stage 1 retouched image at Nano Banana's native resolution (no upscaling, no cropping)."
    )
    parser.add_argument("--ai-image", default=None, help="Path to AI-retouched image.")
    parser.add_argument("--target-output", default=None, help="Destination path (tengoc_retouch.jpg).")
    parser.add_argument(
        "--cleanup-staging",
        nargs="?",
        const="__ALL__",
        default=None,
        metavar="STAGING_SUBDIR",
        help="Safely delete .tmp_staging (or a job subdir inside .tmp_staging). Can run standalone or after finalize.",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=None,
        help="Optional original width (used ONLY for aspect-ratio anti-crop check, never upscales).",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=None,
        help="Optional original height (used ONLY for aspect-ratio anti-crop check, never upscales).",
    )
    parser.add_argument(
        "--max-edge",
        type=int,
        default=DEFAULT_RET_MAX_EDGE,
        help=f"Max long edge ceiling in px (default: {DEFAULT_RET_MAX_EDGE}; never upscales smaller images).",
    )
    parser.add_argument("--dpi", type=int, default=300, help="DPI metadata to embed (default: 300).")
    parser.add_argument(
        "--quality",
        type=int,
        default=100,
        help="JPEG quality (default: 100; only change if user explicitly requests).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Overwrite target-output if it already exists (default: auto-version _2, _3...).",
    )
    args = parser.parse_args()
    project_root = _SCRIPT_DIR.parents[3]

    if not args.ai_image and not args.target_output:
        if args.cleanup_staging is None:
            parser.error("Cần truyền --ai-image & --target-output, hoặc --cleanup-staging.")
        target = None if args.cleanup_staging == "__ALL__" else args.cleanup_staging
        cleaned = cleanup_staging_dir(target=target, project_root=project_root)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        print(
            json.dumps(
                {"cleaned_staging": cleaned, "elapsed_ms": elapsed_ms},
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if not args.ai_image or not args.target_output:
        parser.error("Cần truyền đủ cả --ai-image và --target-output.")

    ai_path = Path(args.ai_image).expanduser().resolve()
    requested_out_path = Path(args.target_output).expanduser().resolve()
    out_path = requested_out_path if args.overwrite else _resolve_non_overwriting_path(requested_out_path)

    img, icc_warn = load_image_srgb(ai_path)
    if icc_warn:
        print(f"[CẢNH BÁO] {ai_path.name}: {icc_warn}", file=sys.stderr)

    ai_w, ai_h = img.size
    img, framing_action, drift_pct, frame_warn = finalize_native_no_crop(
        img, args.width, args.height, args.max_edge
    )
    if frame_warn:
        print(f"[CẢNH BÁO] {frame_warn}", file=sys.stderr)

    save_jpeg_srgb(img, out_path, dpi=(args.dpi, args.dpi), quality=args.quality)
    cleaned_staging: list[str] = []
    if args.cleanup_staging is not None:
        target = None if args.cleanup_staging == "__ALL__" else args.cleanup_staging
        cleaned_staging = cleanup_staging_dir(target=target, project_root=project_root)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    warnings = [w for w in (icc_warn, frame_warn) if w]
    result = {
        "output_path": str(out_path),
        "auto_versioned": out_path != requested_out_path,
        "ai_input_size": [ai_w, ai_h],
        "final_size": list(img.size),
        "framing_action": framing_action,
        "aspect_drift_pct": drift_pct,
        "framing_drift_warning": drift_pct > 12.0,
        "dpi": [args.dpi, args.dpi],
        "icc_profile": "sRGB",
        "format": "JPEG (Baseline, 4:4:4)",
        "quality": args.quality,
        "file_size_kb": round(out_path.stat().st_size / 1024.0, 1),
        "elapsed_ms": elapsed_ms,
    }
    if cleaned_staging:
        result["cleaned_staging"] = cleaned_staging
    if warnings:
        result["warnings"] = warnings
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
