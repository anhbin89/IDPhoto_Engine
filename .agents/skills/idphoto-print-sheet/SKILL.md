---
name: idphoto-print-sheet
description: >-
  Stage 3 of IDPhoto_Engine: arrange cropped ID photos (single file or mixed folders) onto 5 lab
  paper sizes (9x12.7 to 15x21 cm) on #CCCCCC background at 300 DPI sRGB with cost optimization,
  <N>tam filename tags, and 6-option cost plan comparison.
---

# Stage 3: ID Photo Print Sheet (`idphoto-print-sheet`)

Xếp ảnh thẻ / ảnh đa kích thước (tối đa `15x21 cm`) lên **5 khổ giấy máy lab** trên nền xám **`#CCCCCC`** ở **`300 DPI`** qua [make_print_sheet.py](./scripts/make_print_sheet.py). Kích thước vật lý (`cm`) luôn tự quy đổi chính xác từ `pixel / DPI_file × 2.54` rồi resample về sheet `300 DPI` (không lấy pixel gốc đè lên sheet).

## 5 khổ giấy in chuẩn (`300 DPI`)

| Khổ giấy | Kích thước vật lý | Pixel (`300 DPI`) | Đơn giá | Output ngang hàng *(tự tăng `_2, _3` nếu trùng)* |
| :--- | :---: | :---: | :---: | :--- |
| `9x12.7` | `9.0 × 12.7 cm` | `1063 × 1500 px` | `2.700đ/tờ` | `<tengoc>_sheet_9x12.7[.jpg hoặc /]` |
| `10x15` | `10.0 × 15.0 cm` | `1181 × 1772 px` | `3.200đ/tờ` | `<tengoc>_sheet_10x15[.jpg hoặc /]` |
| `11x15` | `11.0 × 15.0 cm` | `1299 × 1772 px` | `3.200đ/tờ` | `<tengoc>_sheet_11x15[.jpg hoặc /]` |
| `12.7x18` | `12.7 × 18.0 cm` | `1500 × 2126 px` | `3.700đ/tờ` | `<tengoc>_sheet_12.7x18[.jpg hoặc /]` |
| `15x21` | `15.0 × 21.0 cm` | `1772 × 2480 px` | `4.800đ/tờ` | `<tengoc>_sheet_15x21[.jpg hoặc /]` |

## Đọc số lượng theo tên file (`<số>tam`)

- **Bật mặc định** (dùng `--ignore-qty` để tắt và tính mọi file là `1` tấm):
  - Khớp `<số>tam` **viết liền, không dấu**, không phân biệt hoa/thường trong tên file (không tính tên thư mục cha): VD `anh1_3x4_8tam.jpg`, `18tam 2x3.jpg`, `2x3_18TAM.png`.
  - Không khớp (tính `1` tấm): `18 tam.jpg`, `18tấm.jpg`, `18tamp.jpg`.
  - `0tam`: bỏ qua khỏi bản ráp (có liệt kê trong báo cáo); có `>= 2` cụm `<số>tam` trong 1 tên file → script báo lỗi dừng lại.
- `--mode plan` tự in rõ bảng quy đổi vật lý và cảnh báo nếu file thiếu metadata DPI.

## Quy trình vận hành

### A. Chạy thẳng (KHÔNG dừng hỏi)
Chỉ xuất thẳng trong 1 lệnh khi:
1. **Đã nêu cả số tấm + khổ giấy** *(hoặc `"khổ rẻ nhất"` / `"auto"`)* → `--copies N --mode all-<khổ>` (hoặc `--mode hybrid`, `--mode auto`).
2. **Chỉ nêu khổ giấy**:
   - **1 file đơn** chưa có `<số>tam` → tự hiểu **xếp ĐẦY tối đa 1 tờ khổ đó**: `--fill <khổ> --mode all-<khổ>`.
   - **Thư mục nhiều file** → `--mode all-<khổ>`.

### B. Hỏi 2 bước (`--mode plan` → `ask_question`)
1. **Chỉ nêu số tấm, CHƯA nêu khổ giấy** (VD `"8 tấm 5x5"` hoặc file có `<số>tam`):
   - **Không tự xuất ngầm**! Chạy `--mode plan` để in bảng 6 phương án (`all-9x12.7`..`all-15x21`, `hybrid`), tóm tắt trong tin nhắn + gọi `ask_question` chọn khổ (đặt phương án rẻ nhất kèm `(Recommended)`), rồi mới xuất.
2. **Không nêu cả số tấm lẫn khổ giấy**:
   - **1 File đơn** (chưa có `<số>tam`): gọi `ask_question` (`Xếp sheet — 4 tấm (so sánh khổ giấy) (Recommended)`, `Xếp sheet — 8 tấm (so sánh khổ giấy)`, `Xếp đầy 1 tờ khổ 9x12.7`, `Xếp đầy 1 tờ khổ 10x15`, `So sánh 6 phương án trước`, `Dừng tại đây`).
   - **Thư mục**: chạy `--mode plan` → gọi `ask_question` chọn phương án (đặt phương án rẻ nhất kèm `(Recommended)`) → xuất.

- **Đặt tên**: 1 tờ trên file đơn → `<tengoc>_sheet_<khogiay>[_2].jpg`; ≥ 2 tờ, `hybrid`, hoặc thư mục → `<tengoc>_sheet_<khogiay>[_2]/`.

## Tuỳ chọn kỹ thuật chính

- Mặc định: nền `#CCCCCC`, căn giữa từng tờ (`--top-left` để dồn góc trên-trái), lề/khe tự co giãn `0.20 → 0.05 cm` (`--margin`, `--gap`, `--min-margin` để chỉnh), `300 DPI` (`--dpi 600` nếu cần), `sRGB` Baseline JPEG `quality=100`, `subsampling=0`.

## Lệnh mẫu *(macOS/Linux dùng `.venv/bin/python`, Windows dùng `.venv\Scripts\python.exe`)*

```bash
# Chạy thẳng 1 — Số tấm + khổ rẻ nhất (auto):
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_3x4.jpg>" --copies 8 --mode auto

# Chạy thẳng 2 — Chỉ nêu khổ giấy (xếp ĐẦY tối đa 1 tờ khổ đó):
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_3x4.jpg>" --fill 10x15 --mode all-10x15

# Chạy thẳng 3 — Đủ số tấm + khổ giấy:
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_2x3.jpg>" --copies 36 --mode all-10x15

# Hỏi 2 bước A — Chỉ nêu số tấm -> so sánh 6 phương án -> ask_question -> xuất:
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_5x5.jpg>" --copies 8 --mode plan
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_5x5.jpg>" --copies 8 --mode all-15x21

# Hỏi 2 bước B — Thư mục chưa chọn khổ:
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan_thu_muc>"
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan_thu_muc>" --mode hybrid
```

## Xác minh sau khi xuất
1. Đọc trực tiếp thông số từ log/JSON của `make_print_sheet.py` (**không** gọi `read_file` mở lại tờ sheet trừ khi có cảnh báo hoặc người dùng yêu cầu xem trong chat — nếu yêu cầu xem thì copy sang `<artifact_dir>/sheet_preview.jpg` và nhúng `![Sheet in](<artifact_dir>/sheet_preview.jpg)`).
2. Báo cáo link file/thư mục ngang hàng, số tờ từng khổ, tổng số tấm, tổng chi phí (VND), `300 DPI` và `sRGB`.
