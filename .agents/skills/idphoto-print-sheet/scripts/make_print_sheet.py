#!/usr/bin/env python3
"""
Stage 3 Print Sheet CLI for IDPhoto_Engine (`idphoto-print-sheet`).
- Modular internal layout inside `.agents/skills/idphoto-print-sheet/scripts/`:
    * `sheet_config.py` : Immutable SheetConfig/PaperSpec & `lab_config.json` loader.
    * `sheet_io.py`     : Models, header inspection & `<N>tam` quantity parsing.
    * `sheet_packer.py` : MaxRects + block-grid packer, flush exceptions & DP optimizer.
    * `sheet_render.py` : Bounded-LRU renderer (+ optional `--cut-marks` & `--sheet-label`) & reports.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
for _p in (str(_LIB_DIR), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from image_io import SUPPORTED_EXTS, ensure_venv, init_image_backends  # noqa: E402

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
init_image_backends()

from sheet_config import (  # noqa: E402
    MODE_ALIASES,
    SheetConfig,
    build_spacing_levels,
    load_sheet_config,
)
from sheet_io import (  # noqa: E402
    expand_photos_by_filename,
    inspect_photo,
    scan_images_recursive,
)
from sheet_packer import (  # noqa: E402
    compute_all_plans,
    compute_max_fill_copies,
    pick_cheapest_mode,
)
from sheet_render import (  # noqa: E402
    build_json_payload,
    fmt_vnd,
    format_sheet_breakdown,
    print_plan_report,
    render_and_save_plan,
)


def _parse_kv_prices(raw_prices: list[str] | None, cfg: SheetConfig) -> dict[str, int]:
    overrides: dict[str, int] = {}
    if not raw_prices:
        return overrides
    for entry in raw_prices:
        if "=" not in entry:
            raise ValueError(f"Cờ --price phải có dạng KEY=AMOUNT (vd --price 10x15=3500), nhận được: '{entry}'")
        k, v = entry.split("=", 1)
        k = k.strip()
        if k not in cfg.paper_by_key:
            valid = ", ".join(cfg.paper_keys)
            raise ValueError(f"Mã khổ giấy không tồn tại trong cấu hình: '{k}'. Chọn trong: {valid}")
        overrides[k] = int(v.strip())
    return overrides


def _legacy_price_overrides(args: argparse.Namespace, cfg: SheetConfig) -> dict[str, int]:
    overrides: dict[str, int] = {}
    mapping = {
        "9x12.7": args.price_9x127,
        "10x15": args.price_10x15,
        "11x15": args.price_11x15,
        "12.7x18": args.price_127x18,
        "15x21": args.price_15x21,
    }
    for key, val in mapping.items():
        if val is not None and key in cfg.paper_by_key:
            overrides[key] = int(val)
    return overrides


def resolve_target_mode(mode: str, plans: dict, cfg: SheetConfig) -> str:
    canonical = MODE_ALIASES.get(mode, mode)
    return pick_cheapest_mode(plans, cfg) if canonical == "auto" else canonical


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ráp ảnh thẻ / đa kích thước tối ưu chi phí in trên các khổ giấy trong lab_config.json "
            "nền #CCCCCC, 300 DPI sRGB, quality=100."
        )
    )
    parser.add_argument(
        "input_path",
        type=str,
        help="Đường dẫn 1 file ảnh đơn HOẶC 1 thư mục chứa ảnh đầu vào",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Đường dẫn file cấu hình lab_config.json tuỳ chỉnh (mặc định đọc lab_config.json ở thư mục gốc)",
    )
    parser.add_argument(
        "--mode",
        type=str,
        default="plan",
        help="Chế độ chạy: plan, auto, hybrid, all-<khổ> (vd all-9x12.7, all-10x15, all-11x15, all-12.7x18, all-15x21)",
    )
    parser.add_argument(
        "--price",
        action="append",
        default=None,
        metavar="KEY=AMOUNT",
        help="Ghi đè đơn giá theo mã khổ giấy (có thể lặp lại, vd --price 13x18=4000)",
    )
    parser.add_argument("--price-9x12.7", "--price-small", dest="price_9x127", type=int, default=None, help="Ghi đè giá 9x12.7cm")
    parser.add_argument("--price-10x15", dest="price_10x15", type=int, default=None, help="Ghi đè giá 10x15cm")
    parser.add_argument("--price-11x15", dest="price_11x15", type=int, default=None, help="Ghi đè giá 11x15cm")
    parser.add_argument("--price-12.7x18", "--price-large", dest="price_127x18", type=int, default=None, help="Ghi đè giá 12.7x18cm")
    parser.add_argument("--price-15x21", dest="price_15x21", type=int, default=None, help="Ghi đè giá 15x21cm")
    parser.add_argument("--copies", type=int, default=None, help="Số tấm cần nhân bản cho mỗi ảnh")
    parser.add_argument("--fill", type=str, default=None, help="Chỉ dùng cho 1 file đơn: tự tính số tấm tối đa xếp đầy 1 tờ khổ chỉ định")
    parser.add_argument("--dpi", type=int, default=None, help="Ghi đè DPI của tờ Print Sheet xuất ra (mặc định theo lab_config.json = 300)")
    parser.add_argument("--margin", type=float, default=None, help="Khóa cố định lề mép giấy theo cm")
    parser.add_argument("--gap", type=float, default=None, help="Khóa cố định khe cắt giữa các ảnh theo cm")
    parser.add_argument("--min-margin", type=float, default=None, help="Ngưỡng lề/khe cắt tối thiểu theo cm khi tự co giãn")
    parser.add_argument("--center", dest="center", action="store_true", default=True, help="Căn giữa khối ảnh trên từng tờ giấy (bật mặc định)")
    parser.add_argument("--top-left", "--no-center", dest="center", action="store_false", help="Dồn khối ảnh về góc trên-trái")
    parser.add_argument("--cut-marks", action="store_true", default=False, help="Vẽ vạch cắt mảnh ngoài góc từng ảnh trên nền #CCCCCC (mặc định tắt)")
    parser.add_argument("--sheet-label", action="store_true", default=False, help="In nhãn nhỏ thông tin khổ/số tờ ở mép dưới nền #CCCCCC (mặc định tắt)")
    parser.add_argument("--quality", type=int, default=100, help="Chất lượng JPEG xuất ra (mặc định 100)")
    parser.add_argument("--ignore-qty", action="store_true", help="Bỏ qua thẻ `<số>tam` trong tên file và coi mỗi file là đúng 1 tấm")
    parser.add_argument("--json", action="store_true", help="In kết quả phân tích dạng JSON (dùng với --mode plan)")
    parser.add_argument("--verbose", action="store_true", help="In thêm bảng so sánh phương án khi chạy chế độ xuất file")
    args = parser.parse_args()

    cfg = load_sheet_config(config_path=args.config, project_root=_SCRIPT_DIR.parents[3])
    if args.dpi is not None:
        cfg = cfg.with_dpi(args.dpi)

    overrides = _legacy_price_overrides(args, cfg)
    overrides.update(_parse_kv_prices(args.price, cfg))
    if overrides:
        cfg = cfg.with_price_overrides(overrides)

    valid_modes = {"plan", "auto", "hybrid"} | {f"all-{k}" for k in cfg.paper_keys} | set(MODE_ALIASES.keys())
    if args.mode not in valid_modes:
        valid_str = ", ".join(sorted(valid_modes))
        print(f"[LỖI] --mode không hợp lệ: '{args.mode}'. Chọn trong: {valid_str}", file=sys.stderr)
        sys.exit(1)

    if args.fill is not None and args.fill not in cfg.paper_by_key:
        valid_fill = ", ".join(cfg.paper_keys)
        print(f"[LỖI] --fill không hợp lệ: '{args.fill}'. Chọn trong: {valid_fill}", file=sys.stderr)
        sys.exit(1)

    min_margin_cm = cfg.default_min_margin_cm if args.min_margin is None else args.min_margin
    if min_margin_cm < 0:
        print("[LỖI] --min-margin không được âm.", file=sys.stderr)
        sys.exit(1)
    if args.margin is not None and args.margin < 0:
        print("[LỖI] --margin không được âm.", file=sys.stderr)
        sys.exit(1)
    if args.gap is not None and args.gap < 0:
        print("[LỖI] --gap không được âm.", file=sys.stderr)
        sys.exit(1)
    if args.copies is not None and args.copies <= 0:
        print("[LỖI] --copies phải lớn hơn 0.", file=sys.stderr)
        sys.exit(1)

    input_path = Path(args.input_path).expanduser().resolve()
    if not input_path.exists():
        print(f"[LỖI] Không tìm thấy đường dẫn: {input_path}", file=sys.stderr)
        sys.exit(1)

    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_EXTS:
            print(f"[LỖI] Định dạng file không được hỗ trợ: {input_path.suffix}", file=sys.stderr)
            sys.exit(1)
        image_paths = [input_path]
        base_root = input_path.parent
    else:
        if args.fill is not None:
            print("[LỖI] Cờ --fill chỉ áp dụng khi đầu vào là 1 file ảnh đơn.", file=sys.stderr)
            sys.exit(1)
        image_paths = scan_images_recursive(input_path)
        base_root = input_path

    if not image_paths:
        print(f"[CẢNH BÁO] Không tìm thấy file ảnh hỗ trợ nào trong: {input_path}")
        sys.exit(0)

    if args.margin is None and args.gap is None:
        spacing_levels: list[float] | None = build_spacing_levels(
            cfg.default_margin_cm, min_margin_cm, cfg.spacing_step_cm
        )
        report_margin_cm = cfg.default_margin_cm
        report_gap_cm = cfg.default_gap_cm
    else:
        spacing_levels = None
        report_margin_cm = args.margin if args.margin is not None else cfg.default_margin_cm
        report_gap_cm = args.gap if args.gap is not None else cfg.default_gap_cm

    copies_override = args.copies
    if args.fill is not None and input_path.is_file():
        probe_item = inspect_photo(0, input_path, base_root, cfg)
        copies_override = compute_max_fill_copies(
            probe_item, args.fill, cfg, spacing_levels, report_margin_cm, report_gap_cm
        )

    entries, items, tag_errors = expand_photos_by_filename(
        image_paths,
        base_root,
        cfg,
        ignore_qty=args.ignore_qty,
        copies_override=copies_override,
    )
    if tag_errors:
        print(
            "[LỖI] Phát hiện tên file chứa nhiều hơn 1 cụm `<số>tam`. "
            "Vui lòng sửa lại tên file trước khi chạy (hoặc thêm --ignore-qty):",
            file=sys.stderr,
        )
        for err in tag_errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)

    if not items:
        print(
            f"[CẢNH BÁO] Toàn bộ {len(entries)} file trong {input_path} đều được đánh dấu 0tam (bỏ qua). "
            "Không có ảnh nào để ráp."
        )
        sys.exit(0)

    plan_target = None if args.mode in ("plan", "auto", "hybrid") else args.mode
    if spacing_levels is not None:
        plans = compute_all_plans(
            items,
            cfg,
            spacing_levels_cm=spacing_levels,
            target_mode=plan_target,
        )
    else:
        plans = compute_all_plans(
            items,
            cfg,
            margin_cm=report_margin_cm,
            gap_cm=report_gap_cm,
            target_mode=plan_target,
        )

    if args.mode == "plan":
        if args.json:
            print(
                json.dumps(
                    build_json_payload(input_path, items, plans, cfg, entries=entries),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print_plan_report(
                input_path,
                items,
                plans,
                cfg,
                report_margin_cm,
                report_gap_cm,
                entries=entries,
                spacing_levels_cm=spacing_levels,
            )
        return

    target_mode = resolve_target_mode(args.mode, plans, cfg)
    chosen = plans[target_mode]
    if not chosen.feasible:
        print(
            f"[LỖI] Phương án '{chosen.label}' không khả dụng: {chosen.reason}",
            file=sys.stderr,
        )
        sys.exit(1)

    if args.verbose and plan_target is None:
        print_plan_report(
            input_path,
            items,
            plans,
            cfg,
            report_margin_cm,
            report_gap_cm,
            entries=entries,
            spacing_levels_cm=spacing_levels,
        )
    else:
        seen_warns = [it for it in items if it.warning]
        if seen_warns:
            print("[CẢNH BÁO KÍCH THƯỚC / DPI]:")
            for it in seen_warns:
                print(f"  - {it.rel_path}: {it.warning}")

    print(
        f"Xuất phương án: {chosen.label} ({format_sheet_breakdown(chosen, cfg)}) | "
        f"{len(items)} tấm | lề/khe: {chosen.spacing_label} | "
        f"{cfg.dpi} DPI sRGB | Baseline JPEG quality={args.quality} 4:4:4"
    )

    saved_by_size, color_warns = render_and_save_plan(
        input_path,
        chosen,
        cfg,
        quality=args.quality,
        center=args.center,
        cut_marks=args.cut_marks,
        sheet_label=args.sheet_label,
    )

    if color_warns:
        print("\n[CẢNH BÁO MÀU SẮC]:")
        for w in color_warns:
            print(f"  - {w}")

    print("\nHOÀN TẤT XUẤT FILE (ngang hàng với nguồn):")
    for spec in reversed(cfg.paper_specs):
        saved = saved_by_size.get(spec.key, [])
        if saved:
            if input_path.is_file() and chosen.total_sheets == 1:
                out_file = saved[0]
                print(
                    f"  - {out_file.name:<34} 1 tờ "
                    f"({fmt_vnd(cfg.prices[spec.key])})  -> {out_file}"
                )
            else:
                out_dir = saved[0].parent
                print(
                    f"  - {out_dir.name + '/':<34} {len(saved)} tờ "
                    f"({fmt_vnd(len(saved) * cfg.prices[spec.key])})  -> {out_dir}"
                )
    if any(e.quantity != 1 for e in entries):
        print(f"  - Tổng số tấm đã ghép: {len(items)} tấm (từ {len(entries)} file nguồn)")
    print(f"  - Tổng chi phí in: {fmt_vnd(chosen.total_cost)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
