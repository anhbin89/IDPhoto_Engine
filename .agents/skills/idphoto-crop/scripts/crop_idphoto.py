#!/usr/bin/env python3
"""
Stage 2 Local Auto-Crop & Preview Script for IDPhoto_Engine (`idphoto-crop`).
- Modular internal layout inside `.agents/skills/idphoto-crop/scripts/`:
    * `crop_specs.py`    : Presets, aliases, size caps & white-backdrop rules.
    * `crop_detector.py` : Thread-safe OpenCV YuNet detector (Haar/silhouette fallbacks)
                           + CIELAB backdrop analysis + local CV quality checks (blur/yaw/overexposure).
    * `crop_framing.py`  : Roll straightening, framing math, smooth border padding,
                           post-clamp metric recalculation & capped Baseline JPEG export.
    * `crop_preview.py`  : 1x3 preview strip (with export cache), folder contact sheet & verify grid.
- Supported sizes & exact DPI specs:
    * 2x3        -> 2.00 x 3.00 cm @ 900 DPI (709 x 1063 px)
    * 3x4        -> 3.00 x 4.00 cm @ 600 DPI (709 x 945 px)
    * 4x6        -> 4.00 x 6.00 cm @ 600 DPI (945 x 1417 px)
    * 4x6_hc     -> 4.00 x 6.00 cm @ 600 DPI (945 x 1417 px) — Hộ chiếu VN (2D area 75/70/65%)
    * 4x6_online -> 4.00 x 6.00 cm @ 600 DPI (945 x 1417 px) — Cổng Dịch vụ công VN (<= 500 KB)
    * 3.5x4.5    -> 3.50 x 4.50 cm @ 600 DPI (827 x 1063 px) — EU/Schengen/KR/AU Visa & JP Passport
    * 3.3x4.8    -> 3.30 x 4.80 cm @ 600 DPI (780 x 1134 px) — Visa Trung Quốc
    * 4.5x4.5    -> 4.50 x 4.50 cm @ 600 DPI (1063 x 1063 px) — Visa Nhật Bản
    * 5x5        -> 5.08 x 5.08 cm @ 300 DPI (600 x 600 px) — Visa Mỹ (<= 240 KB)
    * 5x7_ca     -> 5.00 x 7.00 cm @ 600 DPI (1181 x 1654 px) — Hộ chiếu Canada (<= 4 MB)
    * Custom RxC -> 600 DPI
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
for _p in (str(_LIB_DIR), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from image_io import (  # noqa: E402
    collect_images_recursive,
    ensure_venv,
    init_image_backends,
    load_image_srgb,
    plan_directory_outputs,
    resolve_non_overwriting_path,
    resolve_sibling_output_dir,
)

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
init_image_backends()

from PIL import Image  # noqa: E402

from crop_detector import PortraitLandmarks, detect_portrait_landmarks  # noqa: E402
from crop_framing import (  # noqa: E402
    apply_roll_straightening,
    render_single_variant,
    save_jpeg_with_optional_us_cap,
)
from crop_preview import (  # noqa: E402
    CROP_CACHE_DIR,
    build_1x3_preview_strip,
    build_folder_contact_sheet,
    compute_crop_cache_key,
    save_verify_grid,
)
from crop_specs import (  # noqa: E402
    get_size_variants,
    max_bytes_for_spec,
    normalize_face_area_arg,
    parse_point,
    parse_size_spec,
    requires_white_backdrop,
    white_backdrop_warning,
)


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
    parser = argparse.ArgumentParser(description="Local Fast Auto-Crop & Preview Script for IDPhoto_Engine.")
    parser.add_argument("--input", required=True, help="Stage 1/1.5 image file or folder.")
    parser.add_argument(
        "--sizes",
        nargs="+",
        required=True,
        help=(
            "One or more sizes: 2x3, 3x4, 4x6, 4x6_hc, 4x6_online, 3.5x4.5, "
            "3.3x4.8, 4.5x4.5, 5x5, 5x7_ca, or custom RxC."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=["crop", "preview"],
        default="crop",
        help="'preview' outputs fast 1x3 framing options strip (+ contact sheet for folders); 'crop' exports JPEG(s).",
    )
    parser.add_argument(
        "--preview-out",
        type=str,
        default=None,
        help="Output file path (for 1 size) or directory (for multiple sizes) when --mode preview.",
    )
    parser.add_argument(
        "--contact-max",
        type=int,
        default=12,
        help="Max images included in folder contact sheet during --mode preview (default: 12; 0 to disable).",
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
        help="Optional 2D face area ratio for 4x6_hc / 4x6_online (e.g. 0.75, 0.70, 0.65 or 75, 70, 65).",
    )
    parser.add_argument("--dpi", type=int, default=None, help="Optional DPI override.")
    parser.add_argument(
        "--quality",
        type=int,
        default=None,
        help="Optional JPEG quality override (default: 100; 5x5/4x6_online/5x7_ca auto-cap only if needed).",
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

    # Optional manual landmark overrides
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

    images = collect_images_recursive(input_path)
    white_specs = [s for s in size_specs if requires_white_backdrop(s)]

    def prepare_image_and_landmarks(img_path: Path) -> Tuple[Image.Image, PortraitLandmarks, float, List[str], dict]:
        img, warn = load_image_srgb(img_path)
        file_warnings: List[str] = []
        if warn:
            file_warnings.append(warn)
            print(f"[CẢNH BÁO] {img_path.name}: {warn}", file=sys.stderr)

        if max(img.size) > 4000:
            scale = 4000.0 / float(max(img.size))
            nw = max(1, round(img.size[0] * scale))
            nh = max(1, round(img.size[1] * scale))
            img = img.resize((nw, nh), Image.Resampling.LANCZOS)

        lm = detect_portrait_landmarks(img)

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

        # Fix P0: when manual eye coordinates are supplied without --rotate-deg,
        # pass rotate_deg=None so apply_roll_straightening computes the angle from those eyes.
        if args.rotate_deg is not None:
            eff_rot: Optional[float] = args.rotate_deg
        elif manual_left_eye is not None and manual_right_eye is not None:
            eff_rot = None
        else:
            eff_rot = lm.roll_deg if abs(lm.roll_deg) >= 0.35 else 0.0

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

        bg_meta: dict = {
            "backdrop_rgb": list(lm.backdrop_rgb),
            "backdrop_is_white": lm.backdrop_is_white,
            "target_white_hex": "#ffffff",
        }

        if not lm.backdrop_is_white:
            for ws in white_specs:
                w_msg = white_backdrop_warning(ws, list(lm.backdrop_rgb))
                file_warnings.append(w_msg)
                print(f"[CẢNH BÁO] {img_path.name}: {w_msg}", file=sys.stderr)

        for qw in lm.quality_warnings:
            file_warnings.append(qw)
            print(f"[CẢNH BÁO] {img_path.name}: {qw}", file=sys.stderr)

        return img_straight, lm, applied_rot, file_warnings, bg_meta

    # --- MODE 1: FAST LOCAL 1x3 PREVIEW (+ optional folder contact sheet) ---
    if args.mode == "preview":
        if not args.preview_out:
            raise ValueError("--preview-out is required when --mode preview is used.")
        preview_target = Path(args.preview_out).expanduser().resolve()
        idx = max(1, min(len(images), args.sample_index)) - 1
        sample_path = images[idx]

        img_straight, lm, applied_rot, f_warns, vn_meta = prepare_image_and_landmarks(sample_path)
        # Fix P0: never poison the default export cache when manual overrides are active
        precache_ctx = (
            {
                "img_path": sample_path,
                "applied_rot": applied_rot,
                "vn_meta": vn_meta,
                "f_warns": f_warns,
            }
            if input_path.is_file() and not has_manual_override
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
            if input_path.is_dir() and len(images) >= 2 and args.contact_max > 0:
                contact_out = p_out.with_name(f"{p_out.stem}_contact.jpg")
                p_info["contact_sheet"] = build_folder_contact_sheet(
                    images=images,
                    spec=spec,
                    contact_out=contact_out,
                    prepare_fn=prepare_image_and_landmarks,
                    allow_pad=args.allow_pad,
                    contact_max=args.contact_max,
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
            "quality_metrics": lm.quality_metrics,
            "vn_passport_backdrop": vn_meta if vn_meta else None,
            "warnings": f_warns,
            "elapsed_ms": elapsed_ms,
            "previews": previews,
        }
        print(json.dumps(out_payload, ensure_ascii=False, indent=2))
        return

    # --- MODE 2: FAST LOCAL CROP EXPORT (with instant preview-cache hit & parallel folder batch) ---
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

    if input_path.is_file() and not has_manual_override:
        single_img = images[0]
        cached_hits = []
        for spec in size_specs:
            ckey = compute_crop_cache_key(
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
            results = []
            all_warnings: List[str] = []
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

    def process_one_image(img_path: Path) -> Tuple[List[dict], List[str]]:
        img_straight, lm, applied_rot, f_warns, vn_meta = prepare_image_and_landmarks(img_path)
        local_results: List[dict] = []
        local_warnings: List[str] = [f"{img_path.name}: {w}" for w in f_warns]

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
            max_cap_bytes = max_bytes_for_spec(spec)
            used_q, fsize_bytes, cap_applied, used_sub = save_jpeg_with_optional_us_cap(
                resized,
                out_path,
                dpi=(spec["dpi"], spec["dpi"]),
                explicit_quality=args.quality,
                max_bytes=max_cap_bytes,
            )
            fmt_label = "JPEG (Baseline, 4:4:4)" if used_sub == 0 else "JPEG (Baseline, 4:2:0)"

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
                "format": fmt_label,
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
                "quality_metrics": lm.quality_metrics,
                **metrics,
            }
            if spec["framing_mode"] in ("vn_passport_2d", "vn_passport_online"):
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
                local_warnings.append(f"{img_path.name}: {u_msg}")
                print(f"[CẢNH BÁO] {img_path.name}: {u_msg}", file=sys.stderr)
            if item_warnings:
                entry["warnings"] = item_warnings
            local_results.append(entry)

        return local_results, local_warnings

    results: List[dict] = []
    all_warnings: List[str] = []
    max_workers = min(4, max(1, os.cpu_count() or 2), len(images))
    if len(images) > 1 and max_workers > 1:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            batch_out = list(pool.map(process_one_image, images))
    else:
        batch_out = [process_one_image(p) for p in images]

    for local_res, local_warns in batch_out:
        results.extend(local_res)
        all_warnings.extend(local_warns)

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
