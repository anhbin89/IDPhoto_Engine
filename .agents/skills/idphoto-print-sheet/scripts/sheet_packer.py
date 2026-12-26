"""
2D bin packing (MaxRects + block-grid layout), studio flush-layout exceptions,
O(N) uniform DP fast-path, and multi-paper cost optimizer for Stage 3 (`idphoto-print-sheet`).
All functions accept an immutable `SheetConfig` — zero mutable global DPI/paper state.
"""

from __future__ import annotations

import itertools
import math

from sheet_config import DEFAULT_MARGIN_CM, SheetConfig, TOL_CM
from sheet_io import OptionSummary, PhotoItem, Placement, SheetPlan


class MaxRectsBin:
    """Một thùng chữ nhật dùng thuật toán MaxRects với khả năng xoay 90° tự do."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.free_rects: list[tuple[int, int, int, int]] = [(0, 0, width, height)]
        self.used_rects: list[tuple[int, int, int, int]] = []

    def find_position(
        self, w: int, h: int, heuristic: str = "bssf", allow_rotate: bool = True
    ) -> tuple[int, int, int, int, bool, tuple[int, int]] | None:
        best: tuple[int, int, int, int, bool, tuple[int, int]] | None = None
        orientations = [(w, h, False)]
        if allow_rotate and w != h:
            orientations.append((h, w, True))

        for fx, fy, fw, fh in self.free_rects:
            for pw, ph, rot in orientations:
                if pw <= fw and ph <= fh:
                    leftover_h = abs(fw - pw)
                    leftover_v = abs(fh - ph)
                    short_side = min(leftover_h, leftover_v)
                    long_side = max(leftover_h, leftover_v)
                    area_fit = fw * fh - pw * ph

                    if heuristic == "bssf":
                        score = (short_side, long_side)
                    elif heuristic == "blsf":
                        score = (long_side, short_side)
                    elif heuristic == "baf":
                        score = (area_fit, short_side)
                    elif heuristic == "bl":
                        score = (fy + ph, fx)
                    else:
                        score = (short_side, long_side)

                    if best is None or score < best[5]:
                        best = (fx, fy, pw, ph, rot, score)
        return best

    def place_rect(self, x: int, y: int, w: int, h: int) -> None:
        new_free: list[tuple[int, int, int, int]] = []
        for fx, fy, fw, fh in self.free_rects:
            if not self._split_free_node(fx, fy, fw, fh, x, y, w, h, new_free):
                new_free.append((fx, fy, fw, fh))
        self.free_rects = self._prune_free_list(new_free)
        self.used_rects.append((x, y, w, h))

    @staticmethod
    def _split_free_node(
        fx: int,
        fy: int,
        fw: int,
        fh: int,
        x: int,
        y: int,
        w: int,
        h: int,
        out: list[tuple[int, int, int, int]],
    ) -> bool:
        if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy:
            return False

        if x < fx + fw and x + w > fx:
            if y > fy and y < fy + fh:
                out.append((fx, fy, fw, y - fy))
            if y + h < fy + fh:
                out.append((fx, y + h, fw, (fy + fh) - (y + h)))

        if y < fy + fh and y + h > fy:
            if x > fx and x < fx + fw:
                out.append((fx, fy, x - fx, fh))
            if x + w < fx + fw:
                out.append((x + w, fy, (fx + fw) - (x + w), fh))

        return True

    @staticmethod
    def _prune_free_list(
        rects: list[tuple[int, int, int, int]]
    ) -> list[tuple[int, int, int, int]]:
        n = len(rects)
        keep = [True] * n
        for i in range(n):
            if not keep[i]:
                continue
            ax, ay, aw, ah = rects[i]
            for j in range(i + 1, n):
                if not keep[j]:
                    continue
                bx, by, bw, bh = rects[j]
                if ax >= bx and ay >= by and ax + aw <= bx + bw and ay + ah <= by + bh:
                    keep[i] = False
                    break
                if bx >= ax and by >= ay and bx + bw <= ax + aw and by + bh <= ay + ah:
                    keep[j] = False
        return [rects[i] for i in range(n) if keep[i]]


def _orient_for_box(item: PhotoItem, target_w: int, target_h: int) -> tuple[int, int, bool]:
    want_landscape = target_w >= target_h
    is_landscape = item.w_px >= item.h_px
    if want_landscape == is_landscape:
        return item.w_px, item.h_px, False
    return item.h_px, item.w_px, True


def _fit_proportional(w: int, h: int, max_w: int, max_h: int) -> tuple[int, int]:
    if w <= max_w and h <= max_h:
        return w, h
    scale = min(max_w / w, max_h / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def _make_full_sheet(item: PhotoItem, kind: str, cfg: SheetConfig) -> SheetPlan:
    spec = cfg.paper_by_key[kind]
    sheet_w, sheet_h = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    pw, ph, rot = _orient_for_box(item, sheet_w, sheet_h)
    pw, ph = _fit_proportional(pw, ph, sheet_w, sheet_h)
    x = (sheet_w - pw) // 2
    y = (sheet_h - ph) // 2
    return SheetPlan(
        kind=kind,
        width_px=sheet_w,
        height_px=sheet_h,
        placements=[Placement(item=item, x=x, y=y, w=pw, h=ph, rotated=rot)],
        note="full-sheet",
    )


def _make_pair_6x9_on_9x127(a: PhotoItem, b: PhotoItem, cfg: SheetConfig) -> SheetPlan:
    spec = cfg.paper_by_key["9x12.7"]
    sw, sh = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    w1, h1, r1 = _orient_for_box(a, sw, 1)
    w2, h2, r2 = _orient_for_box(b, sw, 1)
    w1, h1 = _fit_proportional(w1, h1, sw, sh // 2)
    w2, h2 = _fit_proportional(w2, h2, sw, sh // 2)

    rem_y = max(0, sh - h1 - h2)
    g1 = rem_y // 3
    g2 = (rem_y - g1) // 2

    x1 = (sw - w1) // 2
    x2 = (sw - w2) // 2
    return SheetPlan(
        kind="9x12.7",
        width_px=sw,
        height_px=sh,
        placements=[
            Placement(item=a, x=x1, y=g1, w=w1, h=h1, rotated=r1),
            Placement(item=b, x=x2, y=g1 + h1 + g2, w=w2, h=h2, rotated=r2),
        ],
        note="2x6x9-flush",
    )


def _make_quad_6x9_on_127x18(items: list[PhotoItem], cfg: SheetConfig) -> SheetPlan:
    assert len(items) == 4
    spec = cfg.paper_by_key["12.7x18"]
    sw, sh = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    oriented = [_orient_for_box(it, 1, sh) for it in items]
    fitted = [_fit_proportional(w, h, sw // 2, sh // 2) for w, h, _ in oriented]
    ws = [w for w, _ in fitted]

    col_w0 = max(ws[0], ws[2])
    col_w1 = max(ws[1], ws[3])
    rem_x = max(0, sw - col_w0 - col_w1)
    gx1 = rem_x // 3
    gx2 = (rem_x - gx1) // 2

    col_xs = [gx1, gx1 + col_w0 + gx2]
    row_ys = [0, sh // 2]

    placements: list[Placement] = []
    for idx, (it, (_, _, rot), (cw, ch)) in enumerate(zip(items, oriented, fitted)):
        r = idx // 2
        c = idx % 2
        cx = col_xs[c] + ((col_w0 if c == 0 else col_w1) - cw) // 2
        cy = row_ys[r] + (sh // 2 - ch) // 2
        placements.append(Placement(item=it, x=cx, y=cy, w=cw, h=ch, rotated=rot))

    return SheetPlan(
        kind="12.7x18",
        width_px=sw,
        height_px=sh,
        placements=placements,
        note="4x6x9-flush",
    )


def _make_pair_9x127_on_127x18(a: PhotoItem, b: PhotoItem, cfg: SheetConfig) -> SheetPlan:
    spec = cfg.paper_by_key["12.7x18"]
    sw, sh = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    w1, h1, r1 = _orient_for_box(a, sw, 1)
    w2, h2, r2 = _orient_for_box(b, sw, 1)
    w1, h1 = _fit_proportional(w1, h1, sw, sh // 2)
    w2, h2 = _fit_proportional(w2, h2, sw, sh - h1)

    return SheetPlan(
        kind="12.7x18",
        width_px=sw,
        height_px=sh,
        placements=[
            Placement(item=a, x=(sw - w1) // 2, y=0, w=w1, h=h1, rotated=r1),
            Placement(item=b, x=(sw - w2) // 2, y=h1, w=w2, h=h2, rotated=r2),
        ],
        note="2x9x12.7-flush",
    )


def _make_pair_10x15_on_15x21(a: PhotoItem, b: PhotoItem, cfg: SheetConfig) -> SheetPlan:
    spec = cfg.paper_by_key["15x21"]
    sw, sh = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    w1, h1, r1 = _orient_for_box(a, sw, 1)
    w2, h2, r2 = _orient_for_box(b, sw, 1)
    w1, h1 = _fit_proportional(w1, h1, sw, sh // 2)
    w2, h2 = _fit_proportional(w2, h2, sw, sh - h1)

    rem_y = max(0, sh - h1 - h2)
    g1 = rem_y // 3
    g2 = (rem_y - g1) // 2
    return SheetPlan(
        kind="15x21",
        width_px=sw,
        height_px=sh,
        placements=[
            Placement(item=a, x=(sw - w1) // 2, y=g1, w=w1, h=h1, rotated=r1),
            Placement(item=b, x=(sw - w2) // 2, y=g1 + h1 + g2, w=w2, h=h2, rotated=r2),
        ],
        note="2x10x15-flush",
    )


def _make_five_6x9_on_15x21(items: list[PhotoItem], cfg: SheetConfig) -> SheetPlan | None:
    assert len(items) == 5
    spec = cfg.paper_by_key["15x21"]
    sw, sh = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    left_items = items[:2]
    right_items = items[2:]

    left_oriented = [_orient_for_box(it, 1, sh) for it in left_items]
    right_oriented = [_orient_for_box(it, sw, 1) for it in right_items]

    left_col_w = max(w for w, _, _ in left_oriented)
    right_col_w = max(w for w, _, _ in right_oriented)
    left_total_h = sum(h for _, h, _ in left_oriented)
    right_total_h = sum(h for _, h, _ in right_oriented)

    if left_col_w + right_col_w > sw + 2:
        return None
    if left_total_h > sh or right_total_h > sh:
        return None

    rem_x = max(0, sw - left_col_w - right_col_w)
    gx1 = rem_x // 3
    gx2 = (rem_x - gx1) // 2
    left_x0 = gx1
    right_x0 = min(sw - right_col_w, gx1 + left_col_w + gx2)

    placements: list[Placement] = []

    rem_ly = max(0, sh - left_total_h)
    ly_gap1 = rem_ly // 3
    ly_gap2 = (rem_ly - ly_gap1) // 2
    cur_y = ly_gap1
    for idx, (it, (w, h, rot)) in enumerate(zip(left_items, left_oriented)):
        if left_x0 + w > right_x0:
            w, h = _fit_proportional(w, h, max(1, right_x0 - left_x0), h)
        cx = left_x0 + (left_col_w - w) // 2
        placements.append(Placement(item=it, x=cx, y=cur_y, w=w, h=h, rotated=rot))
        cur_y += h + (ly_gap2 if idx == 0 else 0)

    rem_ry = max(0, sh - right_total_h)
    ry_gaps = [rem_ry // 4] * 4
    for i in range(rem_ry % 4):
        ry_gaps[i] += 1
    cur_y = ry_gaps[0]
    for idx, (it, (w, h, rot)) in enumerate(zip(right_items, right_oriented)):
        max_rw = sw - right_x0
        if w > max_rw:
            w, h = _fit_proportional(w, h, max_rw, h)
        cx = right_x0 + max(0, (right_col_w - w) // 2)
        placements.append(Placement(item=it, x=cx, y=cur_y, w=w, h=h, rotated=rot))
        cur_y += h + ry_gaps[idx + 1]

    return SheetPlan(
        kind="15x21",
        width_px=sw,
        height_px=sh,
        placements=placements,
        note="5x6x9-flush",
    )


def _pack_with_maxrects(
    items: list[PhotoItem],
    kind: str,
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
    heuristic: str,
    sort_key: str,
    initial_sheets: list[tuple[SheetPlan, MaxRectsBin, int, int]] | None = None,
) -> list[SheetPlan]:
    spec = cfg.paper_by_key[kind]
    sheet_w, sheet_h = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    usable_w = max(1, sheet_w - 2 * margin_px)
    usable_h = max(1, sheet_h - 2 * margin_px)
    bin_w = usable_w + gap_px
    bin_h = usable_h + gap_px

    if sort_key == "area":
        ordered = sorted(items, key=lambda it: (it.area_px, max(it.w_px, it.h_px)), reverse=True)
    elif sort_key == "max_side":
        ordered = sorted(items, key=lambda it: (max(it.w_px, it.h_px), it.area_px), reverse=True)
    elif sort_key == "perimeter":
        ordered = sorted(items, key=lambda it: (it.w_px + it.h_px, it.area_px), reverse=True)
    elif sort_key == "min_side":
        ordered = sorted(items, key=lambda it: (min(it.w_px, it.h_px), it.area_px), reverse=True)
    elif sort_key == "group_size":
        ordered = sorted(
            items,
            key=lambda it: (
                -it.area_px,
                -max(it.w_px, it.h_px),
                -min(it.w_px, it.h_px),
                it.rel_path,
                it.index,
            ),
        )
    else:
        ordered = list(items)

    open_bins: list[tuple[SheetPlan, MaxRectsBin, int, int]] = []
    if initial_sheets:
        open_bins.extend(initial_sheets)
    full_sheets: list[SheetPlan] = []

    for it in ordered:
        short_px = min(it.w_px, it.h_px)
        long_px = max(it.w_px, it.h_px)

        fits_with_margin = short_px <= min(usable_w, usable_h) and long_px <= max(usable_w, usable_h)
        if not fits_with_margin:
            full_sheets.append(_make_full_sheet(it, kind, cfg))
            continue

        req_w = it.w_px + gap_px
        req_h = it.h_px + gap_px

        best_bin_idx = -1
        best_pos: tuple[int, int, int, int, bool, tuple[int, int]] | None = None

        for b_idx, (_, mr_bin, _, _) in enumerate(open_bins):
            pos = mr_bin.find_position(req_w, req_h, heuristic=heuristic)
            if pos is not None:
                if best_pos is None or pos[5] < best_pos[5]:
                    best_pos = pos
                    best_bin_idx = b_idx

        if best_pos is None:
            new_sheet = SheetPlan(kind=kind, width_px=sheet_w, height_px=sheet_h)
            new_bin = MaxRectsBin(bin_w, bin_h)
            pos = new_bin.find_position(req_w, req_h, heuristic=heuristic)
            if pos is None:
                full_sheets.append(_make_full_sheet(it, kind, cfg))
                continue
            open_bins.append((new_sheet, new_bin, margin_px, margin_px))
            best_bin_idx = len(open_bins) - 1
            best_pos = pos

        sheet, mr_bin, off_x, off_y = open_bins[best_bin_idx]
        fx, fy, pw_gap, ph_gap, rot, _ = best_pos
        mr_bin.place_rect(fx, fy, pw_gap, ph_gap)
        actual_w = pw_gap - gap_px
        actual_h = ph_gap - gap_px
        sheet.placements.append(
            Placement(
                item=it,
                x=off_x + fx,
                y=off_y + fy,
                w=actual_w,
                h=actual_h,
                rotated=rot,
            )
        )

    return full_sheets + [s for s, _, _, _ in open_bins if s.placements]


def pack_single_size(
    items: list[PhotoItem],
    kind: str,
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan]:
    """Pack `items` onto a single paper size `kind` (supports built-in flush exceptions + custom papers)."""
    if not items:
        return []
    if kind not in cfg.paper_by_key:
        raise ValueError(f"Khổ giấy không hỗ trợ: {kind}")

    spec = cfg.paper_by_key[kind]
    sw, sh = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)

    fixed_sheets: list[SheetPlan] = []
    remaining: list[PhotoItem] = []
    initial_open: list[tuple[SheetPlan, MaxRectsBin, int, int]] = []

    if kind == "9x12.7":
        six_nine = [it for it in items if it.is_6x9]
        others = [it for it in items if not it.is_6x9]
        pair_count = len(six_nine) // 2
        for i in range(pair_count):
            fixed_sheets.append(_make_pair_6x9_on_9x127(six_nine[2 * i], six_nine[2 * i + 1], cfg))
        if len(six_nine) % 2 == 1:
            odd_6x9 = six_nine[-1]
            w1, h1, r1 = _orient_for_box(odd_6x9, sw, 1)
            w1, h1 = _fit_proportional(w1, h1, sw, sh)
            x1 = (sw - w1) // 2
            y1 = margin_px if (h1 + 2 * margin_px <= sh) else 0
            s = SheetPlan(
                kind="9x12.7",
                width_px=sw,
                height_px=sh,
                placements=[Placement(item=odd_6x9, x=x1, y=y1, w=w1, h=h1, rotated=r1)],
                note="1x6x9+mix",
            )
            rem_y_start = y1 + h1 + gap_px
            rem_h = sh - rem_y_start - margin_px
            rem_w = sw - 2 * margin_px
            if rem_h > 20 and rem_w > 20 and others:
                initial_open.append(
                    (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                )
            else:
                fixed_sheets.append(s)
        remaining = others

    elif kind == "12.7x18":
        nines = [it for it in items if it.is_9x127]
        six_nine = [it for it in items if it.is_6x9]
        others = [it for it in items if not it.is_9x127 and not it.is_6x9]

        pair_9 = len(nines) // 2
        for i in range(pair_9):
            fixed_sheets.append(_make_pair_9x127_on_127x18(nines[2 * i], nines[2 * i + 1], cfg))

        if len(nines) % 2 == 1:
            odd_9 = nines[-1]
            w1, h1, r1 = _orient_for_box(odd_9, sw, 1)
            w1, h1 = _fit_proportional(w1, h1, sw, sh // 2)
            x1 = (sw - w1) // 2
            s = SheetPlan(
                kind="12.7x18",
                width_px=sw,
                height_px=sh,
                placements=[Placement(item=odd_9, x=x1, y=0, w=w1, h=h1, rotated=r1)],
                note="1x9x12.7+mix",
            )
            if len(six_nine) >= 2:
                a6, b6 = six_nine[0], six_nine[1]
                six_nine = six_nine[2:]
                wa, ha, ra = _orient_for_box(a6, 1, sh // 2)
                wb, hb, rb = _orient_for_box(b6, 1, sh // 2)
                wa, ha = _fit_proportional(wa, ha, sw // 2, sh - h1)
                wb, hb = _fit_proportional(wb, hb, sw // 2, sh - h1)
                rem_x = max(0, sw - wa - wb)
                gx1 = rem_x // 3
                gx2 = (rem_x - gx1) // 2
                s.placements.append(Placement(item=a6, x=gx1, y=h1, w=wa, h=ha, rotated=ra))
                s.placements.append(Placement(item=b6, x=gx1 + wa + gx2, y=h1, w=wb, h=hb, rotated=rb))
                s.note = "1x9x12.7+2x6x9-flush"
                fixed_sheets.append(s)
            else:
                rem_y_start = h1 + gap_px
                rem_h = sh - rem_y_start - margin_px
                rem_w = sw - 2 * margin_px
                if rem_h > 20 and rem_w > 20 and (six_nine or others):
                    initial_open.append(
                        (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                    )
                else:
                    fixed_sheets.append(s)

        quad_count = len(six_nine) // 4
        for i in range(quad_count):
            fixed_sheets.append(_make_quad_6x9_on_127x18(six_nine[4 * i : 4 * i + 4], cfg))
        leftover_6x9 = six_nine[4 * quad_count :]

        if len(leftover_6x9) >= 2:
            a6, b6 = leftover_6x9[0], leftover_6x9[1]
            leftover_6x9 = leftover_6x9[2:]
            wa, ha, ra = _orient_for_box(a6, 1, sh // 2)
            wb, hb, rb = _orient_for_box(b6, 1, sh // 2)
            wa, ha = _fit_proportional(wa, ha, sw // 2, sh // 2)
            wb, hb = _fit_proportional(wb, hb, sw // 2, sh // 2)
            rem_x = max(0, sw - wa - wb)
            gx1 = rem_x // 3
            gx2 = (rem_x - gx1) // 2
            top_h = max(ha, hb)
            s = SheetPlan(
                kind="12.7x18",
                width_px=sw,
                height_px=sh,
                placements=[
                    Placement(item=a6, x=gx1, y=0, w=wa, h=ha, rotated=ra),
                    Placement(item=b6, x=gx1 + wa + gx2, y=0, w=wb, h=hb, rotated=rb),
                ],
                note="2x6x9+mix",
            )
            rem_y_start = top_h + gap_px
            rem_h = sh - rem_y_start - margin_px
            rem_w = sw - 2 * margin_px
            if rem_h > 20 and rem_w > 20 and (leftover_6x9 or others):
                initial_open.append(
                    (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                )
            else:
                fixed_sheets.append(s)

        remaining = leftover_6x9 + others

    elif kind == "15x21":
        tens = [it for it in items if it.is_10x15]
        six_nine = [it for it in items if it.is_6x9]
        others = [it for it in items if not it.is_10x15 and not it.is_6x9]

        pair_10 = len(tens) // 2
        for i in range(pair_10):
            fixed_sheets.append(_make_pair_10x15_on_15x21(tens[2 * i], tens[2 * i + 1], cfg))

        if len(tens) % 2 == 1:
            odd_10 = tens[-1]
            w1, h1, r1 = _orient_for_box(odd_10, sw, 1)
            w1, h1 = _fit_proportional(w1, h1, sw, sh // 2)
            x1 = (sw - w1) // 2
            s = SheetPlan(
                kind="15x21",
                width_px=sw,
                height_px=sh,
                placements=[Placement(item=odd_10, x=x1, y=0, w=w1, h=h1, rotated=r1)],
                note="1x10x15+mix",
            )
            rem_y_start = h1 + gap_px
            rem_h = sh - rem_y_start - margin_px
            rem_w = sw - 2 * margin_px
            if rem_h > 20 and rem_w > 20 and (six_nine or others):
                initial_open.append(
                    (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                )
            else:
                fixed_sheets.append(s)

        leftover_6x9: list[PhotoItem] = []
        idx = 0
        while idx + 5 <= len(six_nine):
            sheet_5 = _make_five_6x9_on_15x21(six_nine[idx : idx + 5], cfg)
            if sheet_5 is not None:
                fixed_sheets.append(sheet_5)
                idx += 5
            else:
                leftover_6x9.append(six_nine[idx])
                idx += 1
        leftover_6x9.extend(six_nine[idx:])

        remaining = leftover_6x9 + others

    else:
        # 10x15, 11x15, and any custom paper size from lab_config.json
        remaining = list(items)

    if not remaining:
        return fixed_sheets + [s for s, _, _, _ in initial_open]

    best_packed: list[SheetPlan] | None = None
    best_score: tuple[int, float] | None = None

    heuristics = ("bssf", "baf", "blsf", "bl")
    sort_keys = ("area", "max_side", "perimeter", "min_side")

    for h_name in heuristics:
        for s_key in sort_keys:
            cloned_open: list[tuple[SheetPlan, MaxRectsBin, int, int]] = []
            for s0, b0, ox, oy in initial_open:
                s_copy = SheetPlan(
                    kind=s0.kind,
                    width_px=s0.width_px,
                    height_px=s0.height_px,
                    placements=list(s0.placements),
                    note=s0.note,
                )
                b_copy = MaxRectsBin(b0.width, b0.height)
                b_copy.free_rects = list(b0.free_rects)
                b_copy.used_rects = list(b0.used_rects)
                cloned_open.append((s_copy, b_copy, ox, oy))

            packed = _pack_with_maxrects(
                remaining,
                kind=kind,
                cfg=cfg,
                margin_px=margin_px,
                gap_px=gap_px,
                heuristic=h_name,
                sort_key=s_key,
                initial_sheets=cloned_open,
            )
            min_fill = min((s.fill_ratio for s in packed), default=0.0)
            score = (len(packed), min_fill)
            if best_score is None or score < best_score:
                best_score = score
                best_packed = packed

    if not initial_open and best_packed and len(best_packed) > 1:
        usable_area = max(0, sw - 2 * margin_px) * max(0, sh - 2 * margin_px)
        if sum(it.area_px for it in remaining) <= usable_area:
            block_one = _layout_single_sheet_block_grid(
                remaining, kind, cfg, cfg.px_to_cm(margin_px), cfg.px_to_cm(gap_px)
            )
            if block_one is not None:
                best_packed = [block_one[0]]

    return fixed_sheets + (best_packed or [])


def _sheets_cost(sheets: list[SheetPlan], cfg: SheetConfig) -> int:
    return sum(cfg.prices[s.kind] for s in sheets)


def _sheets_fill(sheets: list[SheetPlan]) -> float:
    if not sheets:
        return 0.0
    used = sum(s.used_area_px for s in sheets)
    total = sum(s.width_px * s.height_px for s in sheets)
    return (used / total) if total > 0 else 0.0


def _group_sheets_by_size(sheets: list[SheetPlan], cfg: SheetConfig) -> dict[str, list[SheetPlan]]:
    grouped: dict[str, list[SheetPlan]] = {k: [] for k in cfg.paper_keys}
    for s in sheets:
        grouped[s.kind].append(s)
    return grouped


def _cheapest_single_sheet_for(
    items: list[PhotoItem],
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
    max_cost: int | None = None,
) -> SheetPlan | None:
    ordered_keys = sorted(cfg.paper_keys, key=lambda k: (cfg.prices[k], cfg.paper_by_key[k].area_px(cfg.dpi)))
    for k in ordered_keys:
        if max_cost is not None and cfg.prices[k] >= max_cost:
            continue
        spec = cfg.paper_by_key[k]
        if not all(it.fits_paper(spec) for it in items):
            continue
        packed = pack_single_size(items, k, cfg, margin_px, gap_px)
        if len(packed) == 1:
            return packed[0]
    return None


def _downgrade_each_sheet(
    sheets: list[SheetPlan],
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan]:
    result: list[SheetPlan] = []
    for s in sheets:
        s_items = [p.item for p in s.placements]
        cheaper = _cheapest_single_sheet_for(s_items, cfg, margin_px, gap_px, max_cost=cfg.prices[s.kind])
        result.append(cheaper if cheaper is not None else s)
    return result


def _improve_plan(
    sheets: list[SheetPlan],
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan]:
    current = _downgrade_each_sheet(sheets, cfg, margin_px, gap_px)
    if len(current) <= 1:
        return current

    for _ in range(12):
        improved = False
        indices = sorted(range(len(current)), key=lambda i: current[i].fill_ratio)
        check_indices = indices[: min(8, len(indices))]

        best_pair_move: tuple[int, int, list[SheetPlan], int] | None = None
        for a_pos in range(len(check_indices)):
            i = check_indices[a_pos]
            for b_pos in range(a_pos + 1, len(check_indices)):
                j = check_indices[b_pos]
                old_cost = cfg.prices[current[i].kind] + cfg.prices[current[j].kind]
                pair_items = [p.item for p in current[i].placements] + [
                    p.item for p in current[j].placements
                ]

                merged_one = _cheapest_single_sheet_for(
                    pair_items, cfg, margin_px, gap_px, max_cost=old_cost
                )
                if merged_one is not None:
                    new_cost = cfg.prices[merged_one.kind]
                    if best_pair_move is None or (new_cost - old_cost) < best_pair_move[3]:
                        best_pair_move = (i, j, [merged_one], new_cost - old_cost)
                    continue

                for k in cfg.paper_keys:
                    spec = cfg.paper_by_key[k]
                    if not all(it.fits_paper(spec) for it in pair_items):
                        continue
                    repacked = pack_single_size(pair_items, k, cfg, margin_px, gap_px)
                    repacked = _downgrade_each_sheet(repacked, cfg, margin_px, gap_px)
                    new_cost = _sheets_cost(repacked, cfg)
                    if new_cost < old_cost:
                        if best_pair_move is None or (new_cost - old_cost) < best_pair_move[3]:
                            best_pair_move = (i, j, repacked, new_cost - old_cost)

        if best_pair_move is not None:
            i, j, replacement, _ = best_pair_move
            hi, lo = max(i, j), min(i, j)
            current = [s for idx, s in enumerate(current) if idx not in (lo, hi)] + replacement
            current = _downgrade_each_sheet(current, cfg, margin_px, gap_px)
            improved = True
            continue

        if len(current) >= 3:
            tail_idxs = indices[:3]
            tail_set = set(tail_idxs)
            old_tail_cost = sum(cfg.prices[current[idx].kind] for idx in tail_idxs)
            tail_items = [p.item for idx in tail_idxs for p in current[idx].placements]
            best_tail: list[SheetPlan] | None = None
            best_tail_cost = old_tail_cost
            for k in cfg.paper_keys:
                spec = cfg.paper_by_key[k]
                if not all(it.fits_paper(spec) for it in tail_items):
                    continue
                repacked = pack_single_size(tail_items, k, cfg, margin_px, gap_px)
                repacked = _downgrade_each_sheet(repacked, cfg, margin_px, gap_px)
                c = _sheets_cost(repacked, cfg)
                if c < best_tail_cost:
                    best_tail_cost = c
                    best_tail = repacked
            if best_tail is not None:
                current = [s for idx, s in enumerate(current) if idx not in tail_set] + best_tail
                current = _downgrade_each_sheet(current, cfg, margin_px, gap_px)
                improved = True

        if not improved:
            break

    return current


def _pack_n_primary_then_rest(
    items: list[PhotoItem],
    primary_key: str,
    n_primary: int,
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan] | None:
    primary_spec = cfg.paper_by_key[primary_key]
    if not all(it.fits_paper(primary_spec) for it in items):
        return None

    primary_area = primary_spec.area_px(cfg.dpi)
    smaller_keys = [k for k in cfg.paper_keys if cfg.paper_by_key[k].area_px(cfg.dpi) < primary_area]
    if not smaller_keys:
        return None
    largest_smaller_spec = cfg.paper_by_key[smaller_keys[-1]]

    must_primary = [it for it in items if not it.fits_paper(largest_smaller_spec)]
    flexible = [it for it in items if it.fits_paper(largest_smaller_spec)]

    ordered_flex = sorted(
        flexible, key=lambda it: (it.area_px, max(it.w_px, it.h_px)), reverse=True
    )

    primary_only = pack_single_size(must_primary, primary_key, cfg, margin_px, gap_px)
    if len(primary_only) > n_primary:
        return None

    if n_primary == 0:
        if must_primary:
            return None
        return _downgrade_each_sheet(
            pack_single_size(items, largest_smaller_spec.key, cfg, margin_px, gap_px),
            cfg,
            margin_px,
            gap_px,
        )

    if not ordered_flex:
        return primary_only

    all_test = pack_single_size(must_primary + ordered_flex, primary_key, cfg, margin_px, gap_px)
    if len(all_test) <= n_primary:
        return all_test

    lo, hi = 0, len(ordered_flex)
    best_prefix = 0
    best_sheets = primary_only
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = pack_single_size(must_primary + ordered_flex[:mid], primary_key, cfg, margin_px, gap_px)
        if len(cand) <= n_primary:
            best_prefix = mid
            best_sheets = cand
            lo = mid + 1
        else:
            hi = mid - 1

    chosen_flex = ordered_flex[:best_prefix]
    leftover_flex = ordered_flex[best_prefix:]

    still_left: list[PhotoItem] = []
    if leftover_flex:
        failed_dims: set[tuple[int, int]] = set()
        for it in leftover_flex:
            dim_key = _dim_key_px(it)
            is_special = it.is_6x9 or it.is_9x127 or it.is_10x15
            can_skip = (not is_special) and (dim_key in failed_dims)
            if (not can_skip) and it.area_px < primary_area * 0.25:
                cand = pack_single_size(
                    must_primary + chosen_flex + [it], primary_key, cfg, margin_px, gap_px
                )
                if len(cand) <= n_primary:
                    chosen_flex.append(it)
                    best_sheets = cand
                    continue
                if not is_special:
                    failed_dims.add(dim_key)
            still_left.append(it)

    best_rem: list[SheetPlan] | None = None
    best_rem_cost: int | None = None
    for k in smaller_keys:
        spec = cfg.paper_by_key[k]
        if all(it.fits_paper(spec) for it in still_left):
            rem_sheets = _downgrade_each_sheet(
                pack_single_size(still_left, k, cfg, margin_px, gap_px),
                cfg,
                margin_px,
                gap_px,
            )
            c = _sheets_cost(rem_sheets, cfg)
            if best_rem_cost is None or c < best_rem_cost:
                best_rem_cost = c
                best_rem = rem_sheets

    if best_rem is None:
        return None
    return best_sheets + best_rem


def _dim_key_px(item: PhotoItem) -> tuple[int, int]:
    return (min(item.w_px, item.h_px), max(item.w_px, item.h_px))


def _validate_sheet_placements(
    sheet: SheetPlan,
    expected_count: int,
    margin_px: int,
    gap_px: int,
) -> bool:
    if len(sheet.placements) != expected_count:
        return False
    min_x = margin_px
    min_y = margin_px
    max_x = sheet.width_px - margin_px
    max_y = sheet.height_px - margin_px
    for p in sheet.placements:
        if p.w <= 0 or p.h <= 0:
            return False
        if p.x < min_x or p.y < min_y or p.x + p.w > max_x or p.y + p.h > max_y:
            return False
    n = len(sheet.placements)
    for i in range(n):
        a = sheet.placements[i]
        ax2, ay2 = a.x + a.w, a.y + a.h
        for j in range(i + 1, n):
            b = sheet.placements[j]
            bx2, by2 = b.x + b.w, b.y + b.h
            sep_x = (b.x - ax2) if b.x >= ax2 else ((a.x - bx2) if a.x >= bx2 else -1)
            sep_y = (b.y - ay2) if b.y >= ay2 else ((a.y - by2) if a.y >= by2 else -1)
            if sep_x < gap_px and sep_y < gap_px:
                return False
    return True


def _count_unique_coords(coords: list[int], tol: int = 2) -> int:
    if not coords:
        return 0
    s = sorted(coords)
    count = 1
    last = s[0]
    for v in s[1:]:
        if v - last > tol:
            count += 1
            last = v
    return count


def _layout_quality_score(
    sheet: SheetPlan,
    gap_px: int,
    *,
    block_tier: int = 2,
) -> tuple[int, int, int, int, int, int]:
    pls = sheet.placements
    if not pls:
        return (block_tier, 0, 0, 0, 0, 0)

    by_dim: dict[tuple[int, int], list[Placement]] = {}
    for p in pls:
        by_dim.setdefault(_dim_key_px(p.item), []).append(p)

    extra_components = 0
    orientation_splits = 0
    tol_align = 3
    tol_gap = 3

    for group in by_dim.values():
        orientations = {(p.w, p.h) for p in group}
        orientation_splits += max(0, len(orientations) - 1)

        m = len(group)
        if m <= 1:
            continue
        parent = list(range(m))

        def find(u: int) -> int:
            while parent[u] != u:
                parent[u] = parent[parent[u]]
                u = parent[u]
            return u

        def union(u: int, v: int) -> None:
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv

        for i in range(m):
            a = group[i]
            for j in range(i + 1, m):
                b = group[j]
                same_row = abs(a.y - b.y) <= tol_align and (
                    abs((a.x + a.w + gap_px) - b.x) <= tol_gap
                    or abs((b.x + b.w + gap_px) - a.x) <= tol_gap
                )
                same_col = abs(a.x - b.x) <= tol_align and (
                    abs((a.y + a.h + gap_px) - b.y) <= tol_gap
                    or abs((b.y + b.h + gap_px) - a.y) <= tol_gap
                )
                if same_row or same_col:
                    union(i, j)

        comps = len({find(i) for i in range(m)})
        extra_components += max(0, comps - 1)

    xs = [p.x for p in pls] + [p.x + p.w for p in pls]
    ys = [p.y for p in pls] + [p.y + p.h for p in pls]
    alignment_lines = _count_unique_coords(xs) + _count_unique_coords(ys)

    min_x = min(p.x for p in pls)
    min_y = min(p.y for p in pls)
    max_x = max(p.x + p.w for p in pls)
    max_y = max(p.y + p.h for p in pls)
    bbox_area = (max_x - min_x) * (max_y - min_y)
    bbox_waste = max(0, bbox_area - sheet.used_area_px)
    bbox_height = max_y - min_y

    return (
        block_tier,
        extra_components,
        orientation_splits,
        alignment_lines,
        bbox_waste,
        bbox_height,
    )


def _generate_group_block_candidates(
    count: int,
    short_px: int,
    long_px: int,
    usable_w: int,
    usable_h: int,
    gap_px: int,
    *,
    allow_split: bool = True,
) -> list[tuple[int, list[tuple[int, int, int, int, int]]]]:
    orientations = [(short_px, long_px)]
    if short_px != long_px:
        orientations.append((long_px, short_px))

    single_cands: list[tuple[int, int, int, int, int, int, int, int]] = []
    seen_single: set[tuple[int, int, int, int]] = set()

    for cw, ch in orientations:
        if cw > usable_w or ch > usable_h:
            continue
        max_cols = min(count, (usable_w + gap_px) // (cw + gap_px))
        if max_cols <= 0:
            continue
        for cols in range(1, max_cols + 1):
            rows = math.ceil(count / cols)
            bw = cols * cw + (cols - 1) * gap_px
            bh = rows * ch + (rows - 1) * gap_px
            if bw <= usable_w and bh <= usable_h:
                key = (cols, rows, cw, ch)
                if key in seen_single:
                    continue
                seen_single.add(key)
                waste = rows * cols - count
                single_cands.append((waste, bw * bh, bh, -bw, cols, rows, cw, ch))

    chosen_single: list[tuple[int, int, int, int, int, int, int, int]] = []
    seen_chosen: set[tuple[int, int, int, int]] = set()

    def add_single(cand: tuple[int, int, int, int, int, int, int, int]) -> None:
        key = (cand[4], cand[5], cand[6], cand[7])
        if key not in seen_chosen:
            seen_chosen.add(key)
            chosen_single.append(cand)

    full_rects = [c for c in single_cands if c[0] == 0]
    full_rects.sort(key=lambda c: (c[2], c[3], c[1]))
    for c in full_rects[:6]:
        add_single(c)

    for cw, ch in orientations:
        orient_cands = [c for c in single_cands if c[6] == cw and c[7] == ch]
        if orient_cands:
            add_single(min(orient_cands, key=lambda c: (c[0], c[2], c[3])))
            add_single(min(orient_cands, key=lambda c: (c[3], c[2])))
            add_single(min(orient_cands, key=lambda c: (c[1], c[0], c[2])))

    chosen_single.sort(key=lambda c: (c[0], c[1], c[2], c[3]))
    result: list[tuple[int, list[tuple[int, int, int, int, int]]]] = [
        (0, [(count, c[4], c[5], c[6], c[7])]) for c in chosen_single[:7]
    ]

    if allow_split and count >= 3:
        seen_split: set[tuple[int, int, int, int, int]] = set()
        for cw, ch in orientations:
            if cw > usable_w or ch > usable_h:
                continue
            max_cols = min(count - 1, (usable_w + gap_px) // (cw + gap_px))
            if max_cols < 2:
                continue
            full_rows = count // max_cols
            rem = count % max_cols
            if full_rows >= 1 and rem > 0:
                bh_main = full_rows * ch + (full_rows - 1) * gap_px
                if bh_main <= usable_h:
                    skey = (max_cols, full_rows, rem, cw, ch)
                    if skey not in seen_split:
                        seen_split.add(skey)
                        result.append(
                            (
                                1,
                                [
                                    (full_rows * max_cols, max_cols, full_rows, cw, ch),
                                    (rem, rem, 1, cw, ch),
                                ],
                            )
                        )

    return result


def _place_subblocks_on_sheet(
    kind: str,
    sheet_w: int,
    sheet_h: int,
    margin_px: int,
    gap_px: int,
    margin_cm: float,
    gap_cm: float,
    block_entries: list[tuple[list[PhotoItem], int, int, int, int]],
    order_mode: str,
) -> SheetPlan | None:
    usable_w = sheet_w - 2 * margin_px
    usable_h = sheet_h - 2 * margin_px
    if usable_w <= 0 or usable_h <= 0:
        return None

    indexed_blocks: list[tuple[int, int, int, list[PhotoItem], int, int, int, int]] = []
    total_block_area = 0
    for idx, (its, cols, rows, cw, ch) in enumerate(block_entries):
        bw = cols * cw + (cols - 1) * gap_px
        bh = rows * ch + (rows - 1) * gap_px
        if bw > usable_w or bh > usable_h:
            return None
        total_block_area += bw * bh
        indexed_blocks.append((idx, bw, bh, its, cols, rows, cw, ch))

    if total_block_area > usable_w * usable_h:
        return None

    if order_mode == "wide":
        ordered = sorted(indexed_blocks, key=lambda x: (-x[1], -x[2], x[0]))
    else:
        ordered = sorted(indexed_blocks, key=lambda x: (-(x[1] * x[2]), -x[1], x[0]))

    mr_bin = MaxRectsBin(usable_w + gap_px, usable_h + gap_px)
    placements: list[Placement] = []

    for _, bw, bh, its, cols, rows, cw, ch in ordered:
        pos = mr_bin.find_position(bw + gap_px, bh + gap_px, heuristic="bl", allow_rotate=False)
        if pos is None:
            return None
        bx, by, pw_gap, ph_gap, _, _ = pos
        mr_bin.place_rect(bx, by, pw_gap, ph_gap)

        for item_i, it in enumerate(its):
            r = item_i // cols
            c = item_i % cols
            px = margin_px + bx + c * (cw + gap_px)
            py = margin_px + by + r * (ch + gap_px)
            rot = not (it.w_px == cw and it.h_px == ch)
            placements.append(Placement(item=it, x=px, y=py, w=cw, h=ch, rotated=rot))

    return SheetPlan(
        kind=kind,
        width_px=sheet_w,
        height_px=sheet_h,
        placements=placements,
        note="block-grid",
        margin_cm=margin_cm,
        gap_cm=gap_cm,
    )


def _layout_single_sheet_block_grid(
    items: list[PhotoItem],
    kind: str,
    cfg: SheetConfig,
    margin_cm: float,
    gap_cm: float,
) -> tuple[SheetPlan, tuple[int, int, int, int, int, int]] | None:
    if not items:
        return None
    spec = cfg.paper_by_key[kind]
    sheet_w, sheet_h = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
    margin_px = max(0, cfg.cm_to_px(margin_cm))
    gap_px = max(0, cfg.cm_to_px(gap_cm))
    usable_w = sheet_w - 2 * margin_px
    usable_h = sheet_h - 2 * margin_px
    if usable_w <= 0 or usable_h <= 0:
        return None

    grouped: dict[tuple[int, int], list[PhotoItem]] = {}
    for it in items:
        grouped.setdefault(_dim_key_px(it), []).append(it)

    groups_sorted: list[tuple[tuple[int, int], list[PhotoItem]]] = []
    for dk, grp in grouped.items():
        grp_ordered = sorted(grp, key=lambda it: (it.rel_path, it.index))
        groups_sorted.append((dk, grp_ordered))
    groups_sorted.sort(key=lambda pair: (-(pair[0][0] * pair[0][1]), -pair[0][1], -pair[0][0]))

    allow_split = len(groups_sorted) <= 4
    cand_lists: list[list[tuple[int, list[tuple[int, int, int, int, int]]]]] = []
    for (s_px, l_px), grp in groups_sorted:
        cands = _generate_group_block_candidates(
            len(grp), s_px, l_px, usable_w, usable_h, gap_px, allow_split=allow_split
        )
        if not cands:
            return None
        cand_lists.append(cands)

    best_sheet: SheetPlan | None = None
    best_score: tuple[int, int, int, int, int, int] | None = None

    if len(groups_sorted) <= 5:
        cap = 7 if len(groups_sorted) <= 3 else (4 if len(groups_sorted) == 4 else 3)
        trimmed = [cl[:cap] for cl in cand_lists]
        checked = 0
        for combo in itertools.product(*trimmed):
            checked += 1
            if checked > 650:
                break
            tier = max(t for t, _ in combo)
            if best_score is not None and tier > best_score[0]:
                continue
            block_entries: list[tuple[list[PhotoItem], int, int, int, int]] = []
            for (_, grp), (_, subblocks) in zip(groups_sorted, combo):
                offset = 0
                for n_sub, cols, rows, cw, ch in subblocks:
                    block_entries.append((grp[offset : offset + n_sub], cols, rows, cw, ch))
                    offset += n_sub

            for order_mode in ("wide", "area"):
                sheet = _place_subblocks_on_sheet(
                    kind, sheet_w, sheet_h, margin_px, gap_px, margin_cm, gap_cm, block_entries, order_mode
                )
                if sheet is None or not _validate_sheet_placements(sheet, len(items), margin_px, gap_px):
                    continue
                sc = _layout_quality_score(sheet, gap_px, block_tier=tier)
                if best_score is None or sc < best_score:
                    best_score = sc
                    best_sheet = sheet
    else:
        for pick_idx in range(min(3, min(len(cl) for cl in cand_lists))):
            combo = [cl[min(pick_idx, len(cl) - 1)] for cl in cand_lists]
            tier = max(t for t, _ in combo)
            block_entries = []
            for (_, grp), (_, subblocks) in zip(groups_sorted, combo):
                offset = 0
                for n_sub, cols, rows, cw, ch in subblocks:
                    block_entries.append((grp[offset : offset + n_sub], cols, rows, cw, ch))
                    offset += n_sub
            for order_mode in ("wide", "area"):
                sheet = _place_subblocks_on_sheet(
                    kind, sheet_w, sheet_h, margin_px, gap_px, margin_cm, gap_cm, block_entries, order_mode
                )
                if sheet is None or not _validate_sheet_placements(sheet, len(items), margin_px, gap_px):
                    continue
                sc = _layout_quality_score(sheet, gap_px, block_tier=tier)
                if best_score is None or sc < best_score:
                    best_score = sc
                    best_sheet = sheet

    if best_sheet is None or best_score is None:
        return None
    return best_sheet, best_score


def _optimize_single_sheet_layout(
    items: list[PhotoItem],
    kind: str,
    cfg: SheetConfig,
    margin_cm: float,
    gap_cm: float,
) -> SheetPlan | None:
    if not items:
        return None

    margin_px = max(0, cfg.cm_to_px(margin_cm))
    gap_px = max(0, cfg.cm_to_px(gap_cm))

    best_sheet: SheetPlan | None = None
    best_score: tuple[int, int, int, int, int, int] | None = None

    block_res = _layout_single_sheet_block_grid(items, kind, cfg, margin_cm, gap_cm)
    if block_res is not None:
        best_sheet, best_score = block_res
        if best_score[0] == 0 and best_score[1] == 0 and best_score[2] == 0:
            return best_sheet

    for h_name in ("bl", "bssf", "baf", "blsf"):
        for s_key in ("group_size", "area", "max_side"):
            packed = _pack_with_maxrects(
                items, kind=kind, cfg=cfg, margin_px=margin_px, gap_px=gap_px, heuristic=h_name, sort_key=s_key
            )
            if len(packed) != 1 or packed[0].is_flush_layout:
                continue
            cand = packed[0]
            cand.margin_cm = margin_cm
            cand.gap_cm = gap_cm
            if not _validate_sheet_placements(cand, len(items), margin_px, gap_px):
                continue
            sc = _layout_quality_score(cand, gap_px, block_tier=2)
            if best_score is None or sc < best_score:
                best_score = sc
                best_sheet = cand

    return best_sheet


def _stamp_sheets_spacing(sheets: list[SheetPlan], margin_cm: float, gap_cm: float) -> list[SheetPlan]:
    for s in sheets:
        if not s.is_flush_layout:
            s.margin_cm = margin_cm
            s.gap_cm = gap_cm
    return sheets


def _refine_sheets_spacing_and_layout(
    sheets: list[SheetPlan],
    cfg: SheetConfig,
    spacing_pairs_desc: list[tuple[float, float]],
) -> list[SheetPlan]:
    refined: list[SheetPlan] = []
    for s in sheets:
        if s.note not in ("", "block-grid"):
            refined.append(s)
            continue
        s_items = [p.item for p in s.placements]
        if not s_items:
            refined.append(s)
            continue

        chosen_sheet: SheetPlan | None = None
        for m_cm, g_cm in spacing_pairs_desc:
            cand = _optimize_single_sheet_layout(s_items, s.kind, cfg, m_cm, g_cm)
            if cand is not None:
                chosen_sheet = cand
                break

        refined.append(chosen_sheet if chosen_sheet is not None else s)
    return refined


def _plan_rank_key(
    sheets: list[SheetPlan],
    cfg: SheetConfig,
) -> tuple[int, int, float, float, tuple[int, int, int, int, int, int], float]:
    cost = _sheets_cost(sheets, cfg)
    n_sheets = len(sheets)
    spaced = [s for s in sheets if not s.is_flush_layout]
    min_sp = min((min(s.margin_cm, s.gap_cm) for s in spaced), default=DEFAULT_MARGIN_CM)
    avg_sp = (
        sum(min(s.margin_cm, s.gap_cm) for s in spaced) / len(spaced)
        if spaced
        else DEFAULT_MARGIN_CM
    )
    sum_tier = sum_comp = sum_ori = sum_lines = sum_waste = sum_h = 0
    for s in sheets:
        if s.note in ("", "block-grid"):
            tier = 0 if s.note == "block-grid" else 2
            sc = _layout_quality_score(s, max(0, cfg.cm_to_px(s.gap_cm)), block_tier=tier)
            sum_tier += sc[0]
            sum_comp += sc[1]
            sum_ori += sc[2]
            sum_lines += sc[3]
            sum_waste += sc[4]
            sum_h += sc[5]
    layout_agg = (sum_tier, sum_comp, sum_ori, sum_lines, sum_waste, sum_h)
    return (
        cost,
        n_sheets,
        -round(min_sp, 4),
        -round(avg_sp, 4),
        layout_agg,
        -round(_sheets_fill(sheets), 6),
    )


def _compute_plans_fixed_spacing(
    items: list[PhotoItem],
    cfg: SheetConfig,
    margin_cm: float,
    gap_cm: float,
    only_paper_key: str | None = None,
) -> dict[str, OptionSummary]:
    margin_px = max(0, cfg.cm_to_px(margin_cm))
    gap_px = max(0, cfg.cm_to_px(gap_cm))

    plans: dict[str, OptionSummary] = {}
    pure_sheets: dict[str, list[SheetPlan]] = {}

    target_specs = (cfg.paper_by_key[only_paper_key],) if only_paper_key else cfg.paper_specs

    for spec in target_specs:
        mode_key = f"all-{spec.key}"
        oversized = [it for it in items if not it.fits_paper(spec)]
        if oversized:
            plans[mode_key] = OptionSummary(
                mode=mode_key,
                label=f"Toàn {spec.label}",
                feasible=False,
                reason=f"Có {len(oversized)} ảnh vượt khổ {spec.label}",
                sheets_by_size={k: [] for k in cfg.paper_keys},
                prices=cfg.prices,
                paper_order=cfg.paper_keys,
            )
        else:
            packed = _stamp_sheets_spacing(
                pack_single_size(items, spec.key, cfg, margin_px, gap_px), margin_cm, gap_cm
            )
            pure_sheets[spec.key] = packed
            plans[mode_key] = OptionSummary(
                mode=mode_key,
                label=f"Toàn {spec.label}",
                feasible=True,
                sheets_by_size=_group_sheets_by_size(packed, cfg),
                prices=cfg.prices,
                paper_order=cfg.paper_keys,
            )

    if only_paper_key:
        return plans

    candidates: list[list[SheetPlan]] = []

    for sheets in pure_sheets.values():
        candidates.append(sheets)
        candidates.append(_improve_plan(sheets, cfg, margin_px, gap_px))

    for spec in reversed(cfg.paper_specs[:-1]):
        over = [it for it in items if not it.fits_paper(spec)]
        fit = [it for it in items if it.fits_paper(spec)]
        if not over or not fit:
            continue
        over_packed: list[SheetPlan] | None = None
        for bigger in cfg.paper_specs:
            if all(it.fits_paper(bigger) for it in over):
                over_packed = pack_single_size(over, bigger.key, cfg, margin_px, gap_px)
                break
        if over_packed is not None:
            fit_packed = pack_single_size(fit, spec.key, cfg, margin_px, gap_px)
            candidates.append(_improve_plan(over_packed + fit_packed, cfg, margin_px, gap_px))

    for spec in reversed(cfg.paper_specs[1:]):
        if spec.key not in pure_sheets:
            continue
        total_p = len(pure_sheets[spec.key])
        for n_try in range(max(0, total_p - 2), total_p):
            res = _pack_n_primary_then_rest(items, spec.key, n_try, cfg, margin_px, gap_px)
            if res is not None:
                candidates.append(_improve_plan(res, cfg, margin_px, gap_px))

    if "15x21" in cfg.paper_by_key:
        tens = [it for it in items if it.is_10x15]
        non_tens = [it for it in items if not it.is_10x15]
        if len(tens) >= 2 and non_tens:
            pair_count = len(tens) // 2
            ten_pairs = tens[: 2 * pair_count]
            ten_rem = tens[2 * pair_count :]
            s_tens = pack_single_size(ten_pairs, "15x21", cfg, margin_px, gap_px)
            rest = ten_rem + non_tens
            for rest_spec in cfg.paper_specs:
                if all(it.fits_paper(rest_spec) for it in rest):
                    s_rest = pack_single_size(rest, rest_spec.key, cfg, margin_px, gap_px)
                    candidates.append(_improve_plan(s_tens + s_rest, cfg, margin_px, gap_px))

    best_sheets = min(
        candidates,
        key=lambda sh: (
            _sheets_cost(sh, cfg),
            len(sh),
            -_sheets_fill(sh),
        ),
    )
    _stamp_sheets_spacing(best_sheets, margin_cm, gap_cm)

    plans["hybrid"] = OptionSummary(
        mode="hybrid",
        label=f"Kết hợp tối ưu ({len(cfg.paper_specs)} khổ)",
        feasible=True,
        sheets_by_size=_group_sheets_by_size(best_sheets, cfg),
        prices=cfg.prices,
        paper_order=cfg.paper_keys,
    )
    return plans


def _uniform_sheet_slots(
    iw: int,
    ih: int,
    paper_key: str,
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
    target_count: int | None = None,
) -> list[tuple[int, int, int, int, bool]]:
    spec = cfg.paper_by_key[paper_key]
    usable_w = max(0, spec.w_px(cfg.dpi) - 2 * margin_px)
    usable_h = max(0, spec.h_px(cfg.dpi) - 2 * margin_px)
    if usable_w <= 0 or usable_h <= 0:
        return []

    def grid_count(w: int, h: int, rw: int, rh: int) -> tuple[int, int]:
        if w <= 0 or h <= 0 or rw < w or rh < h:
            return 0, 0
        return max(0, (rw + gap_px) // (w + gap_px)), max(0, (rh + gap_px) // (h + gap_px))

    def make_grid(
        ox: int, oy: int, cols: int, rows: int, w: int, h: int, rot: bool
    ) -> list[tuple[int, int, int, int, bool]]:
        return [
            (ox + c * (w + gap_px), oy + r * (h + gap_px), w, h, rot)
            for r in range(rows)
            for c in range(cols)
        ]

    best_key = (-1, -1, 0)
    best_slots: list[tuple[int, int, int, int, bool]] = []

    def consider(slots: list[tuple[int, int, int, int, bool]], is_pure: int) -> None:
        nonlocal best_key, best_slots
        cnt = len(slots)
        if cnt <= 0:
            return
        eff_slots = slots[:target_count] if (target_count is not None and cnt >= target_count) else slots
        eff_cnt = min(cnt, target_count) if target_count is not None else cnt
        max_x = max(x + w for x, y, w, h, _ in eff_slots) - margin_px
        max_y = max(y + h for x, y, w, h, _ in eff_slots) - margin_px
        key = (eff_cnt, is_pure, -(max_x * max_y))
        if key > best_key:
            best_key = key
            best_slots = eff_slots if target_count is not None else slots

    cu, ru = grid_count(iw, ih, usable_w, usable_h)
    if cu * ru > 0:
        consider(make_grid(margin_px, margin_px, cu, ru, iw, ih, False), 1)
    cr, rr = grid_count(ih, iw, usable_w, usable_h)
    if cr * rr > 0:
        consider(make_grid(margin_px, margin_px, cr, rr, ih, iw, True), 1)

    if iw != ih:
        for (w1, h1, rot1, w2, h2, rot2, max_r1) in (
            (iw, ih, False, ih, iw, True, ru),
            (ih, iw, True, iw, ih, False, rr),
        ):
            c1, _ = grid_count(w1, h1, usable_w, usable_h)
            if c1 <= 0:
                continue
            for r1 in range(1, max_r1 + 1):
                used_h1 = r1 * h1 + (r1 - 1) * gap_px
                rem_h = usable_h - used_h1 - gap_px
                c2, r2 = grid_count(w2, h2, usable_w, rem_h)
                if c2 * r2 > 0:
                    s1 = make_grid(margin_px, margin_px, c1, r1, w1, h1, rot1)
                    s2 = make_grid(margin_px, margin_px + used_h1 + gap_px, c2, r2, w2, h2, rot2)
                    consider(s1 + s2, 0)

        for (w1, h1, rot1, w2, h2, rot2, max_c1) in (
            (iw, ih, False, ih, iw, True, cu),
            (ih, iw, True, iw, ih, False, cr),
        ):
            _, r1 = grid_count(w1, h1, usable_w, usable_h)
            if r1 <= 0:
                continue
            for c1 in range(1, max_c1 + 1):
                used_w1 = c1 * w1 + (c1 - 1) * gap_px
                rem_w = usable_w - used_w1 - gap_px
                c2, r2 = grid_count(w2, h2, rem_w, usable_h)
                if c2 * r2 > 0:
                    s1 = make_grid(margin_px, margin_px, c1, r1, w1, h1, rot1)
                    s2 = make_grid(margin_px + used_w1 + gap_px, margin_px, c2, r2, w2, h2, rot2)
                    consider(s1 + s2, 0)

    return best_slots


def _make_uniform_sheet(
    batch: list[PhotoItem],
    paper_key: str,
    cfg: SheetConfig,
    spacing_pairs: list[tuple[float, float]],
    fallback_margin_cm: float,
    fallback_gap_cm: float,
) -> SheetPlan:
    spec = cfg.paper_by_key[paper_key]
    n = len(batch)
    base = batch[0]

    if n == 1 and abs(base.short_cm - spec.w_cm) <= TOL_CM and abs(base.long_cm - spec.h_cm) <= TOL_CM:
        sh = _make_full_sheet(base, paper_key, cfg)
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "9x12.7" and n == 2 and base.is_6x9:
        sh = _make_pair_6x9_on_9x127(batch[0], batch[1], cfg)
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "12.7x18" and n == 2 and base.is_9x127:
        sh = _make_pair_9x127_on_127x18(batch[0], batch[1], cfg)
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "12.7x18" and n == 4 and base.is_6x9:
        sh = _make_quad_6x9_on_127x18(batch, cfg)
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "15x21" and n == 2 and base.is_10x15:
        sh = _make_pair_10x15_on_15x21(batch[0], batch[1], cfg)
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "15x21" and n == 5 and base.is_6x9:
        sh5 = _make_five_6x9_on_15x21(batch, cfg)
        if sh5 is not None:
            sh5.margin_cm, sh5.gap_cm = 0.0, 0.0
            return sh5

    ordered_pairs = sorted(spacing_pairs, key=lambda pair: (min(pair), sum(pair)), reverse=True)
    chosen_slots: list[tuple[int, int, int, int, bool]] | None = None
    chosen_m, chosen_g = fallback_margin_cm, fallback_gap_cm
    for m_cm, g_cm in ordered_pairs:
        m_px = max(0, cfg.cm_to_px(m_cm))
        g_px = max(0, cfg.cm_to_px(g_cm))
        slots = _uniform_sheet_slots(base.w_px, base.h_px, paper_key, cfg, m_px, g_px, target_count=n)
        if len(slots) >= n:
            chosen_slots = slots[:n]
            chosen_m, chosen_g = m_cm, g_cm
            break

    if chosen_slots is None:
        m_px = max(0, cfg.cm_to_px(fallback_margin_cm))
        g_px = max(0, cfg.cm_to_px(fallback_gap_cm))
        slots = _uniform_sheet_slots(base.w_px, base.h_px, paper_key, cfg, m_px, g_px, target_count=n)
        if len(slots) >= n:
            chosen_slots = slots[:n]
        else:
            sh = _make_full_sheet(base, paper_key, cfg)
            sh.margin_cm, sh.gap_cm = 0.0, 0.0
            return sh

    # Fix P0: compute rotation PER ITEM so mixed portrait + landscape images of the
    # same physical size are rotated correctly instead of distorted!
    placements: list[Placement] = []
    for it, (x, y, w, h, _slot_rot) in zip(batch, chosen_slots):
        if it.w_px == w and it.h_px == h:
            item_rot = False
        elif it.h_px == w and it.w_px == h:
            item_rot = True
        else:
            item_rot = (it.w_px >= it.h_px) != (w >= h)
        placements.append(Placement(item=it, x=x, y=y, w=w, h=h, rotated=item_rot))

    return SheetPlan(
        kind=paper_key,
        width_px=spec.w_px(cfg.dpi),
        height_px=spec.h_px(cfg.dpi),
        placements=placements,
        note="uniform-grid",
        margin_cm=chosen_m,
        gap_cm=chosen_g,
    )


def _uniform_sheet_capacity(
    base: PhotoItem,
    paper_key: str,
    cfg: SheetConfig,
    margin_px: int,
    gap_px: int,
) -> int:
    spec = cfg.paper_by_key[paper_key]
    if not base.fits_paper(spec):
        return 0
    cap = len(_uniform_sheet_slots(base.w_px, base.h_px, paper_key, cfg, margin_px, gap_px))
    if abs(base.short_cm - spec.w_cm) <= TOL_CM and abs(base.long_cm - spec.h_cm) <= TOL_CM:
        cap = max(cap, 1)
    if paper_key == "9x12.7" and base.is_6x9:
        cap = max(cap, 2)
    elif paper_key == "12.7x18" and base.is_9x127:
        cap = max(cap, 2)
    elif paper_key == "12.7x18" and base.is_6x9:
        cap = max(cap, 4)
    elif paper_key == "15x21" and base.is_10x15:
        cap = max(cap, 2)
    elif paper_key == "15x21" and base.is_6x9:
        cap = max(cap, 5)
    return max(cap, 1)


def _compute_uniform_all_plans(
    items: list[PhotoItem],
    cfg: SheetConfig,
    spacing_pairs: list[tuple[float, float]],
    only_paper_key: str | None = None,
) -> dict[str, OptionSummary]:
    n_total = len(items)
    base = items[0]
    ordered_pairs = sorted(spacing_pairs, key=lambda pair: (min(pair), sum(pair)), reverse=True)
    target_specs = (cfg.paper_by_key[only_paper_key],) if only_paper_key else cfg.paper_specs

    caps_by_level: list[tuple[float, float, dict[str, int]]] = []
    for m_cm, g_cm in ordered_pairs:
        m_px, g_px = max(0, cfg.cm_to_px(m_cm)), max(0, cfg.cm_to_px(g_cm))
        caps = {spec.key: _uniform_sheet_capacity(base, spec.key, cfg, m_px, g_px) for spec in target_specs}
        caps_by_level.append((m_cm, g_cm, caps))

    final_plans: dict[str, OptionSummary] = {}

    for spec in target_specs:
        mode_key = f"all-{spec.key}"
        if not base.fits_paper(spec):
            final_plans[mode_key] = OptionSummary(
                mode=mode_key,
                label=f"Toàn {spec.label}",
                feasible=False,
                reason=f"Có {n_total} ảnh vượt khổ {spec.label}",
                sheets_by_size={k: [] for k in cfg.paper_keys},
                prices=cfg.prices,
                paper_order=cfg.paper_keys,
            )
            continue

        best_choice: tuple[int, int, float, float, int] | None = None
        best_cap = 1
        best_m, best_g = ordered_pairs[0]
        for m_cm, g_cm, caps in caps_by_level:
            cap = caps[spec.key]
            n_sheets = math.ceil(n_total / cap)
            cost = n_sheets * cfg.prices[spec.key]
            cand = (cost, n_sheets, -min(m_cm, g_cm), -(m_cm + g_cm), cap)
            if best_choice is None or cand < best_choice:
                best_choice = cand
                best_cap = cap
                best_m, best_g = m_cm, g_cm

        sheets: list[SheetPlan] = []
        idx = 0
        while idx < n_total:
            batch = items[idx : idx + best_cap]
            sheets.append(_make_uniform_sheet(batch, spec.key, cfg, ordered_pairs, best_m, best_g))
            idx += best_cap

        final_plans[mode_key] = OptionSummary(
            mode=mode_key,
            label=f"Toàn {spec.label}",
            feasible=True,
            sheets_by_size=_group_sheets_by_size(sheets, cfg),
            prices=cfg.prices,
            paper_order=cfg.paper_keys,
        )

    if only_paper_key:
        return final_plans

    sheet_actions: list[tuple[str, int, int, float, float]] = []
    seen_action: set[tuple[str, int]] = set()
    for m_cm, g_cm, caps in caps_by_level:
        for spec in cfg.paper_specs:
            cap = caps[spec.key]
            if cap <= 0:
                continue
            key_act = (spec.key, cap)
            if key_act in seen_action:
                continue
            seen_action.add(key_act)
            sheet_actions.append((spec.key, cap, cfg.prices[spec.key], m_cm, g_cm))

    INF = 10**18
    dp: list[tuple[int, int, float, float]] = [(INF, INF, 0.0, 0.0)] * (n_total + 1)
    parent: list[tuple[int, tuple[str, int, int, float, float]] | None] = [None] * (n_total + 1)
    dp[0] = (0, 0, -999.0, 0.0)

    for i in range(1, n_total + 1):
        best_val = (INF, INF, 0.0, 0.0)
        best_par = None
        for act in sheet_actions:
            p_key, cap, price, m_cm, g_cm = act
            prev = max(0, i - cap)
            p_cost, p_sh, p_neg_min, p_neg_sum = dp[prev]
            if p_cost >= INF:
                continue
            sp = min(m_cm, g_cm)
            new_min = sp if prev == 0 else min(-p_neg_min, sp)
            cand = (p_cost + price, p_sh + 1, -round(new_min, 4), round(p_neg_sum - sp, 4))
            if cand < best_val:
                best_val = cand
                best_par = (prev, act)
        dp[i] = best_val
        parent[i] = best_par

    chosen_acts: list[tuple[str, int, int, float, float]] = []
    cur = n_total
    while cur > 0 and parent[cur] is not None:
        prev, act = parent[cur]  # type: ignore[misc]
        chosen_acts.append(act)
        cur = prev

    chosen_acts.sort(key=lambda a: (-a[1], -a[2]))
    hybrid_sheets: list[SheetPlan] = []
    idx = 0
    for p_key, cap, _, m_cm, g_cm in chosen_acts:
        if idx >= n_total:
            break
        batch = items[idx : idx + cap]
        hybrid_sheets.append(_make_uniform_sheet(batch, p_key, cfg, ordered_pairs, m_cm, g_cm))
        idx += len(batch)

    hybrid_candidates = [hybrid_sheets] + [
        final_plans[f"all-{s.key}"].all_sheets for s in cfg.paper_specs if final_plans[f"all-{s.key}"].feasible
    ]
    best_hybrid_sheets = min(hybrid_candidates, key=lambda sh: _plan_rank_key(sh, cfg))
    final_plans["hybrid"] = OptionSummary(
        mode="hybrid",
        label=f"Kết hợp tối ưu ({len(cfg.paper_specs)} khổ)",
        feasible=True,
        sheets_by_size=_group_sheets_by_size(best_hybrid_sheets, cfg),
        prices=cfg.prices,
        paper_order=cfg.paper_keys,
    )
    return final_plans


def compute_all_plans(
    items: list[PhotoItem],
    cfg: SheetConfig,
    *,
    margin_cm: float | None = None,
    gap_cm: float | None = None,
    spacing_levels_cm: list[float] | None = None,
    target_mode: str | None = None,
) -> dict[str, OptionSummary]:
    from sheet_config import MODE_ALIASES

    only_paper_key: str | None = None
    if target_mode:
        canonical = MODE_ALIASES.get(target_mode, target_mode)
        if canonical.startswith("all-") and canonical[4:] in cfg.paper_by_key:
            only_paper_key = canonical[4:]

    if spacing_levels_cm:
        ordered_levels = sorted({round(max(0.0, v), 2) for v in spacing_levels_cm}, reverse=True)
        spacing_pairs = [(v, v) for v in ordered_levels]
    else:
        m_cm = round(margin_cm, 4) if margin_cm is not None else cfg.default_margin_cm
        g_cm = round(gap_cm, 4) if gap_cm is not None else cfg.default_gap_cm
        spacing_pairs = [(m_cm, g_cm)]

    # Fast-path O(N) khi toàn bộ ảnh cùng kích thước vật lý (rotate per-item bên trong _make_uniform_sheet)
    if items and len({_dim_key_px(it) for it in items}) == 1:
        return _compute_uniform_all_plans(items, cfg, spacing_pairs, only_paper_key=only_paper_key)

    plans_by_level = [
        _compute_plans_fixed_spacing(items, cfg, m_cm, g_cm, only_paper_key=only_paper_key)
        for m_cm, g_cm in spacing_pairs
    ]

    all_mode_keys = (
        (f"all-{only_paper_key}",)
        if only_paper_key
        else tuple(f"all-{s.key}" for s in cfg.paper_specs) + ("hybrid",)
    )
    final_plans: dict[str, OptionSummary] = {}

    for mode_key in all_mode_keys:
        feasible_opts = [pl[mode_key] for pl in plans_by_level if pl[mode_key].feasible]
        if not feasible_opts:
            final_plans[mode_key] = plans_by_level[0][mode_key]
            continue

        best_cost_sheets = min((opt.total_cost, opt.total_sheets) for opt in feasible_opts)
        top_opts = [
            opt for opt in feasible_opts if (opt.total_cost, opt.total_sheets) == best_cost_sheets
        ]

        refined_candidates: list[list[SheetPlan]] = []
        seen_sig: set[tuple[tuple[str, tuple[int, ...]], ...]] = set()
        for opt in top_opts:
            raw_sheets = opt.all_sheets
            sig = tuple(
                sorted(
                    (s.kind, tuple(sorted(p.item.index for p in s.placements)))
                    for s in raw_sheets
                )
            )
            if sig in seen_sig:
                continue
            seen_sig.add(sig)
            refined_candidates.append(_refine_sheets_spacing_and_layout(raw_sheets, cfg, spacing_pairs))

        best_sheets = min(refined_candidates, key=lambda sh: _plan_rank_key(sh, cfg))
        template = top_opts[0]
        final_plans[mode_key] = OptionSummary(
            mode=template.mode,
            label=template.label,
            feasible=True,
            sheets_by_size=_group_sheets_by_size(best_sheets, cfg),
            prices=cfg.prices,
            paper_order=cfg.paper_keys,
        )

    if only_paper_key:
        return final_plans

    hybrid_candidates = [final_plans["hybrid"].all_sheets]
    for spec in cfg.paper_specs:
        mk = f"all-{spec.key}"
        if final_plans[mk].feasible:
            hybrid_candidates.append(final_plans[mk].all_sheets)
    best_hybrid_sheets = min(hybrid_candidates, key=lambda sh: _plan_rank_key(sh, cfg))
    final_plans["hybrid"] = OptionSummary(
        mode="hybrid",
        label=f"Kết hợp tối ưu ({len(cfg.paper_specs)} khổ)",
        feasible=True,
        sheets_by_size=_group_sheets_by_size(best_hybrid_sheets, cfg),
        prices=cfg.prices,
        paper_order=cfg.paper_keys,
    )
    return final_plans


def pick_cheapest_mode(plans: dict[str, OptionSummary], cfg: SheetConfig) -> str:
    feasible = [p for p in plans.values() if p.feasible]
    # Prefer hybrid, then larger paper sizes on exact ties
    priority: dict[str, int] = {"hybrid": 0}
    for idx, spec in enumerate(reversed(cfg.paper_specs), start=1):
        priority[f"all-{spec.key}"] = idx
    best = min(
        feasible,
        key=lambda p: (
            p.total_cost,
            p.total_sheets,
            -round(p.min_spacing_cm, 4),
            -round(p.avg_spacing_cm, 4),
            priority.get(p.mode, 99),
        ),
    )
    return best.mode


def compute_max_fill_copies(
    base_item: PhotoItem,
    paper_key: str,
    cfg: SheetConfig,
    spacing_levels_cm: list[float] | None,
    margin_cm: float,
    gap_cm: float,
) -> int:
    spec = cfg.paper_by_key[paper_key]
    if not base_item.fits_paper(spec):
        return 1
    if spacing_levels_cm:
        min_sp = min(spacing_levels_cm)
        m_px = max(0, cfg.cm_to_px(min_sp))
        g_px = max(0, cfg.cm_to_px(min_sp))
    else:
        m_px = max(0, cfg.cm_to_px(margin_cm))
        g_px = max(0, cfg.cm_to_px(gap_cm))
    return max(1, _uniform_sheet_capacity(base_item, paper_key, cfg, m_px, g_px))
