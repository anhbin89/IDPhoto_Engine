"""
Configuration loader for Stage 3 (`idphoto-print-sheet`):
- Immutable `PaperSpec` & `SheetConfig` (zero mutable global DPI/paper state).
- Loads project-root `lab_config.json` (and optional `lab_config.local.json` override)
  or explicit `--config <path>`, supporting custom paper sizes and prices.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

CM_PER_INCH = 2.54
TOL_CM = 0.06  # Dung sai 0.6mm cho sai số làm tròn pixel/DPI

DEFAULT_DPI = 300
DEFAULT_MARGIN_CM = 0.20
DEFAULT_GAP_CM = 0.20
DEFAULT_MIN_MARGIN_CM = 0.05
DEFAULT_SPACING_STEP_CM = 0.05

MODE_ALIASES: dict[str, str] = {
    "all-small": "all-9x12.7",
    "all-large": "all-12.7x18",
}


def cm_to_px(cm: float, dpi: int) -> int:
    return round((cm / CM_PER_INCH) * dpi)


def px_to_cm(px: int, dpi: float) -> float:
    return (px / dpi) * CM_PER_INCH


def build_spacing_levels(
    max_cm: float = DEFAULT_MARGIN_CM,
    min_cm: float = DEFAULT_MIN_MARGIN_CM,
    step_cm: float = DEFAULT_SPACING_STEP_CM,
) -> list[float]:
    """Tạo danh sách các nấc lề/khe cắt giảm dần từ max_cm xuống min_cm theo bước step_cm."""
    max_v = round(max(0.0, max_cm), 4)
    min_v = round(max(0.0, min_cm), 4)
    if min_v >= max_v or step_cm <= 0:
        return [round(max_v, 2)]
    levels: list[float] = []
    cur = max_v
    while cur > min_v + 1e-6:
        val = round(cur, 2)
        if not levels or abs(levels[-1] - val) > 1e-6:
            levels.append(val)
        cur -= step_cm
    min_r = round(min_v, 2)
    if not levels or abs(levels[-1] - min_r) > 1e-6:
        levels.append(min_r)
    return levels


@dataclass(frozen=True)
class PaperSpec:
    key: str
    label: str
    w_cm: float
    h_cm: float
    default_price: int
    file_prefix: str

    def w_px(self, dpi: int = DEFAULT_DPI) -> int:
        return cm_to_px(self.w_cm, dpi)

    def h_px(self, dpi: int = DEFAULT_DPI) -> int:
        return cm_to_px(self.h_cm, dpi)

    def area_px(self, dpi: int = DEFAULT_DPI) -> int:
        return self.w_px(dpi) * self.h_px(dpi)


DEFAULT_PAPER_SPECS: tuple[PaperSpec, ...] = (
    PaperSpec(key="9x12.7", label="9x12.7cm", w_cm=9.0, h_cm=12.7, default_price=2700, file_prefix="sheet_9x12.7"),
    PaperSpec(key="10x15", label="10x15cm", w_cm=10.0, h_cm=15.0, default_price=3200, file_prefix="sheet_10x15"),
    PaperSpec(key="11x15", label="11x15cm", w_cm=11.0, h_cm=15.0, default_price=3200, file_prefix="sheet_11x15"),
    PaperSpec(key="12.7x18", label="12.7x18cm", w_cm=12.7, h_cm=18.0, default_price=3700, file_prefix="sheet_12.7x18"),
    PaperSpec(key="15x21", label="15x21cm", w_cm=15.0, h_cm=21.0, default_price=4800, file_prefix="sheet_15x21"),
)


@dataclass(frozen=True)
class SheetConfig:
    dpi: int = DEFAULT_DPI
    default_margin_cm: float = DEFAULT_MARGIN_CM
    default_gap_cm: float = DEFAULT_GAP_CM
    default_min_margin_cm: float = DEFAULT_MIN_MARGIN_CM
    spacing_step_cm: float = DEFAULT_SPACING_STEP_CM
    paper_specs: tuple[PaperSpec, ...] = DEFAULT_PAPER_SPECS
    config_source: str = "builtin"
    paper_by_key: dict[str, PaperSpec] = field(init=False)
    paper_keys: tuple[str, ...] = field(init=False)
    prices: dict[str, int] = field(init=False)
    max_paper: PaperSpec = field(init=False)

    def __post_init__(self) -> None:
        if not self.paper_specs:
            raise ValueError("Cấu hình giấy in phải có ít nhất 1 khổ giấy.")
        ordered = tuple(sorted(self.paper_specs, key=lambda p: (p.w_cm * p.h_cm, max(p.w_cm, p.h_cm))))
        object.__setattr__(self, "paper_specs", ordered)
        by_key: dict[str, PaperSpec] = {}
        for spec in ordered:
            if spec.key in by_key:
                raise ValueError(f"Trùng mã khổ giấy '{spec.key}' trong cấu hình.")
            by_key[spec.key] = spec
        object.__setattr__(self, "paper_by_key", by_key)
        object.__setattr__(self, "paper_keys", tuple(p.key for p in ordered))
        object.__setattr__(self, "prices", {p.key: p.default_price for p in ordered})
        object.__setattr__(self, "max_paper", ordered[-1])

    def cm_to_px(self, cm: float) -> int:
        return cm_to_px(cm, self.dpi)

    def px_to_cm(self, px: int) -> float:
        return px_to_cm(px, self.dpi)

    def with_dpi(self, new_dpi: int) -> "SheetConfig":
        if int(new_dpi) <= 0:
            raise ValueError("--dpi phải lớn hơn 0.")
        return SheetConfig(
            dpi=int(new_dpi),
            default_margin_cm=self.default_margin_cm,
            default_gap_cm=self.default_gap_cm,
            default_min_margin_cm=self.default_min_margin_cm,
            spacing_step_cm=self.spacing_step_cm,
            paper_specs=self.paper_specs,
            config_source=self.config_source,
        )

    def with_price_overrides(self, overrides: dict[str, int]) -> "SheetConfig":
        if not overrides:
            return self
        new_specs = []
        for spec in self.paper_specs:
            if spec.key in overrides:
                price_val = int(overrides[spec.key])
                if price_val < 0:
                    raise ValueError(f"Giá khổ giấy '{spec.key}' không được âm: {price_val}")
                new_specs.append(
                    PaperSpec(
                        key=spec.key,
                        label=spec.label,
                        w_cm=spec.w_cm,
                        h_cm=spec.h_cm,
                        default_price=price_val,
                        file_prefix=spec.file_prefix,
                    )
                )
            else:
                new_specs.append(spec)
        return SheetConfig(
            dpi=self.dpi,
            default_margin_cm=self.default_margin_cm,
            default_gap_cm=self.default_gap_cm,
            default_min_margin_cm=self.default_min_margin_cm,
            spacing_step_cm=self.spacing_step_cm,
            paper_specs=tuple(new_specs),
            config_source=self.config_source,
        )


def _parse_paper_specs(raw_papers: object) -> tuple[PaperSpec, ...]:
    if not isinstance(raw_papers, list) or not raw_papers:
        raise ValueError("Trường 'papers' trong lab_config phải là danh sách khác rỗng.")
    parsed: list[PaperSpec] = []
    for idx, item in enumerate(raw_papers):
        if not isinstance(item, dict):
            raise ValueError(f"Mục papers[{idx}] phải là object JSON.")
        key = str(item.get("key", "")).strip()
        if not key:
            raise ValueError(f"Thiếu 'key' ở papers[{idx}].")
        w_cm = float(item["w_cm"])
        h_cm = float(item["h_cm"])
        if w_cm <= 0 or h_cm <= 0:
            raise ValueError(f"Kích thước khổ giấy '{key}' phải lớn hơn 0.")
        # Giữ khổ giấy hướng dọc chuẩn (w_cm <= h_cm)
        if w_cm > h_cm:
            w_cm, h_cm = h_cm, w_cm
        price = int(item["price"])
        if price < 0:
            raise ValueError(f"Giá khổ giấy '{key}' không được âm.")
        label = str(item.get("label") or f"{key}cm").strip()
        file_prefix = str(item.get("file_prefix") or f"sheet_{key}").strip()
        parsed.append(
            PaperSpec(
                key=key,
                label=label,
                w_cm=w_cm,
                h_cm=h_cm,
                default_price=price,
                file_prefix=file_prefix,
            )
        )
    return tuple(parsed)


def load_sheet_config(
    config_path: Path | str | None = None,
    project_root: Path | None = None,
) -> SheetConfig:
    """
    Load `SheetConfig` from explicit `--config`, or `<project_root>/lab_config.json`
    (optionally overlaid by `<project_root>/lab_config.local.json`), falling back to built-in defaults.
    """
    root = Path(__file__).resolve().parents[4] if project_root is None else Path(project_root).resolve()

    data: dict = {}
    sources: list[str] = []

    if config_path is not None:
        cfg_file = Path(config_path).expanduser().resolve()
        if not cfg_file.is_file():
            raise FileNotFoundError(f"Không tìm thấy file cấu hình lab_config: {cfg_file}")
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
        sources.append(str(cfg_file))
    else:
        default_file = root / "lab_config.json"
        if default_file.is_file():
            data = json.loads(default_file.read_text(encoding="utf-8"))
            sources.append(str(default_file))
        local_file = root / "lab_config.local.json"
        if local_file.is_file():
            local_data = json.loads(local_file.read_text(encoding="utf-8"))
            data = {**data, **local_data}
            sources.append(str(local_file))

    if not data:
        return SheetConfig()

    dpi = int(data.get("default_dpi", DEFAULT_DPI))
    if dpi <= 0:
        raise ValueError("default_dpi phải lớn hơn 0.")
    default_margin_cm = float(data.get("default_margin_cm", DEFAULT_MARGIN_CM))
    default_gap_cm = float(data.get("default_gap_cm", DEFAULT_GAP_CM))
    default_min_margin_cm = float(data.get("default_min_margin_cm", DEFAULT_MIN_MARGIN_CM))
    spacing_step_cm = float(data.get("spacing_step_cm", DEFAULT_SPACING_STEP_CM))
    paper_specs = _parse_paper_specs(data["papers"]) if "papers" in data else DEFAULT_PAPER_SPECS

    return SheetConfig(
        dpi=dpi,
        default_margin_cm=default_margin_cm,
        default_gap_cm=default_gap_cm,
        default_min_margin_cm=default_min_margin_cm,
        spacing_step_cm=spacing_step_cm,
        paper_specs=paper_specs,
        config_source=" + ".join(sources),
    )
