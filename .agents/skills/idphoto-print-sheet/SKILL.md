---
name: idphoto-print-sheet
description: >-
  Use this skill for Stage 3 of IDPhoto_Engine: arranging cropped ID photos (single file or
  mixed multi-size folders, recursively scanned) onto 5 standard lab print paper sizes with
  cost optimization — 9x12.7cm (2.700đ), 10x15cm (3.200đ), 11x15cm (3.200đ), 12.7x18cm (3.700đ),
  and 15x21cm (4.800đ) — on #CCCCCC gray background at 300 DPI sRGB (Baseline JPEG quality=100,
  subsampling=0), supporting <số>tam filename quantity tags, --copies/--fill for single files,
  2-step plan comparison (6 options including hybrid), dynamic margin/gap shrinking (0.20->0.05cm),
  and non-overwriting sibling outputs (<tengoc>_sheet_<khogiay>[_2, _3...]).
---

# Stage 3: ID Photo Print Sheet — Tối ưu chi phí 5 khổ giấy (`idphoto-print-sheet`)

Skill xếp ảnh thẻ / ảnh đa kích thước (từ ảnh thẻ `2x3` đến tối đa `15x21 cm`) lên **5 khổ giấy máy lab** trên nền xám nhạt **`#CCCCCC`** ở chuẩn **`300 DPI`** (tự tính **kích thước vật lý `cm` từ `pixel / DPI_file × 2.54`** rồi resample về đúng kích thước vật lý trên sheet `300 DPI` — tuyệt đối không lấy pixel gốc của file đè lên sheet: VD `2x3 @ 900 DPI [709×1063 px]` → `2.0×3.0 cm` → `236×354 px @ 300 DPI`; `3.5x4.5 @ 600 DPI [827×1063 px]` → `3.5×4.5 cm` → `414×532 px @ 300 DPI`; `5x5 @ 300 DPI [600×600 px]` → `5.08×5.08 cm` → `600×600 px @ 300 DPI`), tối ưu chi phí in và chống ghi đè bằng hậu tố `_2`, `_3`...

Script thực thi: [make_print_sheet.py](./scripts/make_print_sheet.py) (dùng chung module [color_srgb.py](../../lib/color_srgb.py) và [image_io.py](../../lib/image_io.py), tự ưu tiên `.venv`).

## Bảng 5 khổ giấy in chuẩn & đơn giá mặc định (`300 DPI`)

| Khổ giấy | Kích thước vật lý | Kích thước pixel (`300 DPI`) | Giá mặc định | Output ngang hàng *(tự tăng `_2, _3` nếu trùng)* |
| :--- | :---: | :---: | :---: | :--- |
| `9x12.7` | `9.0 × 12.7 cm` | `1063 × 1500 px` | `2.700đ/tờ` | `<tengoc>_sheet_9x12.7/` *(hoặc `.jpg` nếu 1 file 1 tờ)* |
| `10x15` | `10.0 × 15.0 cm` | `1181 × 1772 px` | `3.200đ/tờ` | `<tengoc>_sheet_10x15/` *(hoặc `.jpg` nếu 1 file 1 tờ)* |
| `11x15` | `11.0 × 15.0 cm` | `1299 × 1772 px` | `3.200đ/tờ` | `<tengoc>_sheet_11x15/` *(hoặc `.jpg` nếu 1 file 1 tờ)* |
| `12.7x18` | `12.7 × 18.0 cm` | `1500 × 2126 px` | `3.700đ/tờ` | `<tengoc>_sheet_12.7x18/` *(hoặc `.jpg` nếu 1 file 1 tờ)* |
| `15x21` | `15.0 × 21.0 cm` | `1772 × 2480 px` | `4.800đ/tờ` | `<tengoc>_sheet_15x21/` *(hoặc `.jpg` nếu 1 file 1 tờ)* |

## Quy tắc đọc số lượng theo tên file (`<số>tam`)

- **Tự động bật mặc định** (thêm `--ignore-qty` để tắt và coi mọi file là `1` tấm):
  - Nhận diện cụm `<số>tam` **viết liền, không dấu**, không phân biệt hoa/thường trong phần tên file (không tính phần mở rộng, không kế thừa tên thư mục cha).
  - Khớp: `anh1_retouch_3x4_8tam.jpg`, `18tam 2x3.jpg`, `2x3_18TAM.png` → nhân bản đủ số tấm trong bộ nhớ (không tạo file rác).
  - Không khớp (tính `1` tấm): `18 tam.jpg` (có dấu cách), `18tấm.jpg` (có dấu), `18tamp.jpg`.
  - `0tam`: bỏ qua không đưa vào bản ráp (có liệt kê rõ trong báo cáo).
  - Có từ **2 cụm `<số>tam`** trở lên trong cùng 1 tên file: báo lỗi và dừng để người dùng sửa tên (hoặc chạy kèm `--ignore-qty`).
- Kích thước vật lý (`cm`) luôn đọc chính xác từ `pixel / DPI_file × 2.54` rồi resample về sheet **`300 DPI`** (`709×1063 @ 900 DPI` → `2.0×3.0 cm` = `236×354 px @ 300 DPI`; `709×945 @ 600 DPI` → `3.0×4.0 cm` = `354×472 px @ 300 DPI`; `827×1063 @ 600 DPI` → `3.5×4.5 cm` = `414×532 px @ 300 DPI`; `600×600 @ 300 DPI` → `5.08×5.08 cm` = `600×600 px @ 300 DPI`). Báo cáo `--mode plan` luôn in rõ bảng quy đổi này và cảnh báo nếu file đầu vào bị thiếu metadata DPI.

## Quy trình vận hành (Chạy thẳng 1 lệnh khi đã nêu số tấm hoặc khổ giấy — Chỉ dừng hỏi khi thiếu cả hai)

### A. Chế độ Chạy Thẳng (KHÔNG dừng hỏi — ưu tiên tốc độ tối đa)
Ngay khi người dùng đã prompt **số tấm** HOẶC **khổ giấy in** (hoặc file đã có sẵn thẻ `<số>tam`), gọi thẳng **1 lệnh `.venv/bin/python` xuất file sheet luôn** mà không dừng ở `--mode plan`:
1. **Đã nêu cả số tấm + khổ giấy** (VD *"xếp 8 tấm khổ 10x15"*) → chạy thẳng `--copies 8 --mode all-10x15` (hoặc `--mode hybrid`).
2. **Chỉ nêu số tấm** (VD *"xếp 8 tấm"*, *"clone 18 tấm"*, hoặc file có thẻ `<số>tam` mà không ghi khổ giấy) → **tự chọn khổ RẺ NHẤT (`--mode auto`) và xuất thẳng ngay**!
3. **Chỉ nêu khổ giấy** (VD *"ráp khổ 10x15"*, *"in tờ 9x12.7"*):
   - Với **1 file đơn** chưa có `<số>tam` → **tự xếp ĐẦY tối đa 1 tờ khổ đó (`--fill <khổ> --mode all-<khổ>`) và xuất thẳng ngay**!
   - Với **thư mục nhiều file** → chạy thẳng `--mode all-<khổ>` xuất ngay!

### B. Chế độ Hỏi 2 bước (CHỈ áp dụng khi người dùng KHÔNG nêu cả số tấm lẫn khổ giấy)
- **Đầu vào là 1 File đơn** (không có `<số>tam`, chưa nêu số tấm & khổ giấy): gọi `ask_question` chọn nhanh (`Xếp sheet — 4 tấm (khổ rẻ nhất) (Recommended)`, `Xếp sheet — 8 tấm (khổ rẻ nhất)`, `Xếp đầy 1 tờ khổ 9x12.7`, `Xếp đầy 1 tờ khổ 10x15`, `So sánh 6 phương án trước`, `Dừng tại đây`) → nếu người dùng chọn 1 trong 4 nút đầu thì xuất thẳng ngay 1 lệnh; chỉ chạy `--mode plan` rồi hỏi tiếp nếu người dùng chọn `So sánh 6 phương án trước`.
- **Đầu vào là Thư mục** (chưa nêu khổ giấy): chạy `--mode plan` so sánh 6 phương án (`all-9x12.7`, `all-10x15`, `all-11x15`, `all-12.7x18`, `all-15x21`, `hybrid`) → gọi `ask_question` chọn phương án (đặt phương án rẻ nhất kèm `(Recommended)`) → xuất file.
- **Quy tắc đặt tên ngang hàng (chống ghi đè `_2`, `_3`...)**:
  - Đúng **1 tờ duy nhất** trên file đơn → xuất 1 file `<tengoc>_sheet_<khogiay>.jpg`.
  - Từ **2 tờ trở lên** hoặc `hybrid` nhiều khổ / thư mục → xuất thư mục `<tengoc>_sheet_<khogiay>/`.

## Quy chuẩn kỹ thuật (`300 DPI`, `sRGB`, `Baseline JPEG Quality 100`)

- **Nền sheet**: xám nhạt **`#CCCCCC`** (`RGB 204, 204, 204`) giúp tách rõ mép ảnh thẻ phông trắng `#ffffff`.
- **Lề mép & khe cắt tự động co giãn (`0.20 → 0.05 cm`, bước `0.05 cm`)**: mặc định ưu tiên rộng nhất `0.20 cm`, chỉ hạ xuống `0.15 / 0.10 / 0.05 cm` (`--min-margin`) khi thực sự giảm chi phí/số tờ; tờ còn dư chỗ tự nới rộng lề tối đa. Có thể khóa cứng bằng `--margin` / `--gap`.
- **Thứ tự ưu tiên bố cục**: Rẻ nhất → Ít tờ nhất → Lề/khe rộng nhất → Gom block lưới thẳng cùng kích thước/cùng file gốc, **căn giữa mặc định trên từng tờ giấy** để phần viền xám `#CCCCCC` cân đối đều các bên (thêm `--top-left` nếu muốn dồn góc trên-trái) → fallback 2D Bin Packing (**MaxRects**). Giữ nguyên các ngoại lệ sát mép chuẩn (`2×6x9` trên `9x12.7`, `2×9x12.7` trên `12.7x18`, `4×6x9` trên `12.7x18`, `2×10x15` trên `15x21`, `5×6x9` trên `15x21`).
- **Chuẩn màu & xuất file**: chuyển đổi ICC sang **sRGB (RGB 8-bit)** bằng **Relative Colorimetric + Black Point Compensation (BPC)** qua `.agents/lib/color_srgb.py` (fast-path bỏ qua chuyển đổi thừa khi ảnh đã mang đúng sRGB ICC); xuất **Baseline JPEG (`progressive=False`)**, `quality=100`, `subsampling=0`, `dpi=(300, 300)` (hoặc `--dpi 600`), nhúng `sRGB ICC`. Tuyệt đối không sửa/ghi đè ảnh gốc và **không chạy thêm lệnh kiểm tra ICC thủ công rời rạc** trước hoặc sau khi chạy script.

## Cách chạy (luôn gọi trực tiếp `.venv/bin/python` để đạt tốc độ cao nhất)

```bash
# Chạy thẳng 1 — Chỉ nêu số tấm (tự chọn khổ RẺ NHẤT và xuất luôn):
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_3x4.jpg>" --copies 8 --mode auto

# Chạy thẳng 2 — Chỉ nêu khổ giấy (tự xếp ĐẦY tối đa 1 tờ khổ đó và xuất luôn):
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_3x4.jpg>" --fill 10x15 --mode all-10x15

# Chạy thẳng 3 — Nêu cả số tấm + khổ giấy:
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_2x3.jpg>" --copies 36 --mode all-10x15

# Chế độ 2 bước (Thư mục chưa chọn khổ): Bước 1 so sánh 6 phương án -> Bước 2 xuất
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan_thu_muc>"
.venv/bin/python .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan_thu_muc>" --mode hybrid
```

## Xác minh sau khi xuất (Tốc độ cao)
1. Đọc trực tiếp thông số kết quả từ log/JSON của `make_print_sheet.py` (**không** cần tốn thêm lượt gọi `read_file` mở lại tờ sheet nặng trừ khi có cảnh báo bất thường hoặc người dùng yêu cầu xem trực tiếp tờ sheet trong chat — nếu người dùng muốn xem trong chat thì copy sang `<artifact_dir>/sheet_preview.jpg` và nhúng `![Sheet in](<artifact_dir>/sheet_preview.jpg)`).
2. Báo cáo kèm link file/thư mục ngang hàng, tổng số tờ từng khổ, tổng số tấm đã ghép, tổng chi phí in (VND), `300 DPI` và `sRGB`.
