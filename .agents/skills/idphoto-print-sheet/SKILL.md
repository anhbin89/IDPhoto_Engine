---
name: idphoto-print-sheet
description: >-
  Stage 3 of IDPhoto_Engine: arrange cropped ID photos (single file or mixed folders) onto 5 lab
  paper sizes (9x12.7 to 15x21 cm) on #CCCCCC background at 300 DPI sRGB with cost optimization,
  <N>tam filename tags, and 6-option cost plan comparison.
---

# Stage 3: ID Photo Print Sheet (`idphoto-print-sheet`)

Xếp ảnh thẻ / đa kích thước (tối đa `15x21 cm`) lên **5 khổ giấy máy lab** trên nền xám **`#CCCCCC`** ở **`300 DPI`** qua [make_print_sheet.py](./scripts/make_print_sheet.py). Kích thước vật lý (`cm`) tự quy đổi từ `pixel / DPI_file × 2.54` (hỗ trợ đúng PSD fixed-point DPI qua `image_io.inspect_image_header`).

> Mọi lệnh dùng `.venv/bin/python` (macOS/Linux) hoặc `.venv\Scripts\python.exe` (Windows) trên **1 dòng**.

## 5 khổ giấy in chuẩn (`300 DPI`)

| Khổ giấy | Kích thước vật lý | Pixel (`300 DPI`) | Đơn giá | Output ngang hàng *(tự tăng `_2, _3` nếu trùng)* |
| :--- | :---: | :---: | :---: | :--- |
| `9x12.7` | `9.0 × 12.7 cm` | `1063 × 1500 px` | `2.700đ/tờ` | `<stem>_sheet_9x12.7[.jpg hoặc /]` |
| `10x15` | `10.0 × 15.0 cm` | `1181 × 1772 px` | `3.200đ/tờ` | `<stem>_sheet_10x15[.jpg hoặc /]` |
| `11x15` | `11.0 × 15.0 cm` | `1299 × 1772 px` | `3.200đ/tờ` | `<stem>_sheet_11x15[.jpg hoặc /]` |
| `12.7x18` | `12.7 × 18.0 cm` | `1500 × 2126 px` | `3.700đ/tờ` | `<stem>_sheet_12.7x18[.jpg hoặc /]` |
| `15x21` | `15.0 × 21.0 cm` | `1772 × 2480 px` | `4.800đ/tờ` | `<stem>_sheet_15x21[.jpg hoặc /]` |

Mode `hybrid` tách riêng **từng thư mục khổ giấy** (`<stem>_sheet_10x15/`, `<stem>_sheet_9x12.7/`...) để dễ đẩy vào hàng đợi máy lab.

## Đọc số lượng theo tên file (`<số>tam`)

- **Bật mặc định** (`--ignore-qty` để tắt): khớp `<số>tam` viết liền không dấu, không phân biệt hoa/thường trong tên file (không tính thư mục cha). VD: `anh1_3x4_8tam.jpg`, `18tam 2x3.jpg`.
- Không khớp (tính `1` tấm): `18 tam.jpg`, `18tấm.jpg`, `18tamp.jpg`. `0tam`: bỏ qua; `>= 2` cụm trong 1 tên file → script báo lỗi dừng lại.

## Quy trình vận hành

- **Chạy thẳng** khi: (1) đủ số tấm + khổ giấy (hoặc `auto` / `"khổ rẻ nhất"`), hoặc (2) chỉ nêu khổ giấy (`--fill <khổ>` cho 1 file đơn chưa có `<số>tam`; `--mode all-<khổ>` cho folder).
- **Hỏi 2 bước (`--mode plan` → `ask_question`)** khi: (1) chỉ nêu số tấm chưa nêu khổ (hoặc có `<số>tam`), hoặc (2) folder chưa chọn khổ. Đặt phương án rẻ nhất kèm `(Recommended)`.
- **1 file đơn chưa nêu cả số tấm lẫn khổ**: hỏi `ask_question` (`4 tấm`, `8 tấm`, `Xếp đầy 1 tờ 9x12.7`, `Xếp đầy 1 tờ 10x15`, `So sánh 6 phương án trước`, `Dừng tại đây`).

## Lệnh mẫu

```bash
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_3x4.jpg>" --copies 8 --mode auto
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_3x4.jpg>" --fill 10x15 --mode all-10x15
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_5x5.jpg>" --copies 8 --mode plan
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_5x5.jpg>" --copies 8 --mode all-15x21
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan_thu_muc>" --mode hybrid
```

- Khi xuất 1 khổ cụ thể (`all-<khổ>`), script chỉ tính đúng khổ đó và in log ngắn gọn (thêm `--verbose` nếu muốn in lại bảng so sánh phương án).
- **Cấu hình bảng giá & khổ giấy (`lab_config.json`)**: đọc tự động `lab_config.json` ở thư mục gốc (hoặc `lab_config.local.json` nếu có, không bị git đè). Dùng `--config <path>` để chỉ định file cấu hình riêng, hoặc `--price KEY=AMOUNT` (lặp lại được) để ghi đè đơn giá từng khổ kể cả khổ tuỳ chỉnh.
- **Vạch cắt & nhãn mép tờ (mặc định TẮT)**: `--cut-marks` vẽ vạch cắt mảnh ngoài góc từng ảnh trên nền `#CCCCCC` (tự bỏ qua tờ sát mép flush); `--sheet-label` in nhãn nhỏ khổ giấy / số tờ / số tấm / DPI ở lề dưới nếu đủ khoảng trống.
- Tuỳ chọn khác: `--top-left`, `--margin`, `--gap`, `--min-margin` (mặc định tự co giãn `0.20 → 0.05 cm`), `--dpi 600`, `--json` (với `--mode plan`).

## Xác minh sau khi xuất
Đọc thông số từ log của script (**không** gọi `read_file` mở lại sheet trừ khi có cảnh báo hoặc người dùng yêu cầu xem — khi đó copy sang `<artifact_dir>/sheet_preview.jpg` và nhúng Markdown). Báo cáo link file/thư mục ngang hàng, số tờ từng khổ, tổng số tấm, tổng chi phí (VND), `300 DPI` và `sRGB`.
