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

## Quy trình chuẩn (2 bước ở chế độ Mặc định — hoặc 1 bước chạy thẳng khi Làm gấp)

- **Chế độ Chạy Một Mạch / Làm Gấp**: Khi người dùng đã chỉ định rõ số lượng tấm (`--copies N`, `--fill <khogiay>`, hoặc thẻ `<số>tam`) **VÀ** chỉ định rõ khổ giấy (VD `all-10x15`, `hybrid`) hoặc yêu cầu `"khổ rẻ nhất"` / `"không cần preview"` (`--mode auto`), **chạy thẳng 1 lệnh xuất sheet luôn** bằng `.venv/bin/python` mà không dừng ở `--mode plan`!
- **Chế độ Mặc định**: Không tự ý xuất file ngay ở lần chạy đầu tiên — chạy `--mode plan` để so sánh 6 phương án trước rồi cho người dùng bấm chọn qua `ask_question`.

### Trường hợp A — Đầu vào là 1 File ảnh đơn (`anh1_retouch_3x4.jpg`)
1. Nếu tên file chưa có `<số>tam` và người dùng chưa nêu số tấm: **bắt buộc hỏi bằng `ask_question`** (không hỏi chay bằng chữ) với các nút gọn: `Xếp sheet — 4 tấm (Recommended)`, `Xếp sheet — 8 tấm`, `Xếp đầy 1 tờ (tự chọn khổ in)`, `Dừng tại đây` *(có sẵn ô `Other` để nhập số tấm khác như `6 tấm`, `12 tấm`)*. Nếu người dùng chọn `Xếp đầy 1 tờ`, gọi tiếp `ask_question` chọn khổ (`9x12.7`, `10x15`, `11x15`, `12.7x18`, `15x21`).
2. Chạy **Bước 1 (`--mode plan`)** kèm `--copies N` (hoặc `--fill <khogiay>`) để hiển thị bảng so sánh **6 phương án** → **bắt buộc gọi `ask_question`** (đặt phương án rẻ nhất/tối ưu lên đầu kèm `(Recommended)`, kèm nút `Huỷ / Dừng tại đây` và ô `Other`) → chạy **Bước 2** xuất file.
   - Nếu phương án chọn chỉ có **đúng 1 tờ duy nhất**: xuất thành **1 file ngang hàng** `<tengoc>_sheet_<khogiay>.jpg` (tự tăng `_2.jpg`, `_3.jpg` nếu đã tồn tại).
   - Nếu từ **2 tờ trở lên** hoặc dùng nhiều khổ (`hybrid`): xuất thành thư mục ngang hàng `<tengoc>_sheet_<khogiay>/` (tự tăng `_2`, `_3` nếu đã tồn tại).

### Trường hợp B — Đầu vào là Thư mục (1 cỡ hoặc nhiều cỡ hỗn hợp)
1. **Bước 1 — Phân tích & so sánh 6 phương án (`--mode plan`, mặc định):**
   - Chạy script ở chế độ `plan` để quét đệ quy, đọc thẻ `<số>tam` / `0tam` và so sánh 6 phương án:
     1. **Toàn `9x12.7cm` (`all-9x12.7`)**: `2.700đ/tờ`
     2. **Toàn `10x15cm` (`all-10x15`)**: `3.200đ/tờ`
     3. **Toàn `11x15cm` (`all-11x15`)**: `3.200đ/tờ`
     4. **Toàn `12.7x18cm` (`all-12.7x18`)**: `3.700đ/tờ`
     5. **Toàn `15x21cm` (`all-15x21`)**: `4.800đ/tờ`
     6. **Kết hợp tối ưu (`hybrid`)**: phối tự do cả 5 khổ giấy để đạt tổng chi phí in thấp nhất tuyệt đối.
   - Hiển thị bảng so sánh (số tờ từng khổ, lề/khe cắt, tổng tiền, % lấp đầy, đánh dấu `★ RẺ NHẤT`) và **bắt buộc gọi `ask_question`** liệt kê các phương án (đặt phương án rẻ nhất lên đầu kèm `(Recommended)`, kèm nút `Huỷ / Dừng tại đây` và ô `Other`) để người dùng bấm chọn trước khi xuất — không hỏi chay bắt người dùng gõ chữ.
2. **Bước 2 — Xuất file theo phương án đã chọn:**
   - Chạy lại với `--mode all-9x12.7 | all-10x15 | all-11x15 | all-12.7x18 | all-15x21 | hybrid | auto`.
   - Chỉ tạo thư mục ngang hàng `<tengoc>_sheet_<khogiay>/` cho những khổ thực sự có tờ xuất (tự tăng `_2`, `_3`... chống ghi đè).

## Quy chuẩn kỹ thuật (`300 DPI`, `sRGB`, `Baseline JPEG Quality 100`)

- **Nền sheet**: xám nhạt **`#CCCCCC`** (`RGB 204, 204, 204`) giúp tách rõ mép ảnh thẻ phông trắng `#ffffff`.
- **Lề mép & khe cắt tự động co giãn (`0.20 → 0.05 cm`, bước `0.05 cm`)**: mặc định ưu tiên rộng nhất `0.20 cm`, chỉ hạ xuống `0.15 / 0.10 / 0.05 cm` (`--min-margin`) khi thực sự giảm chi phí/số tờ; tờ còn dư chỗ tự nới rộng lề tối đa. Có thể khóa cứng bằng `--margin` / `--gap`.
- **Thứ tự ưu tiên bố cục**: Rẻ nhất → Ít tờ nhất → Lề/khe rộng nhất → Gom block lưới thẳng cùng kích thước/cùng file gốc, **căn giữa mặc định trên từng tờ giấy** để phần viền xám `#CCCCCC` cân đối đều các bên (thêm `--top-left` nếu muốn dồn góc trên-trái) → fallback 2D Bin Packing (**MaxRects**). Giữ nguyên các ngoại lệ sát mép chuẩn (`2×6x9` trên `9x12.7`, `2×9x12.7` trên `12.7x18`, `4×6x9` trên `12.7x18`, `2×10x15` trên `15x21`, `5×6x9` trên `15x21`).
- **Chuẩn màu & xuất file**: chuyển đổi ICC sang **sRGB (RGB 8-bit)** bằng **Relative Colorimetric + Black Point Compensation (BPC)** qua `.agents/lib/color_srgb.py` (fast-path bỏ qua chuyển đổi thừa khi ảnh đã mang đúng sRGB ICC); xuất **Baseline JPEG (`progressive=False`)**, `quality=100`, `subsampling=0`, `dpi=(300, 300)` (hoặc `--dpi 600`), nhúng `sRGB ICC`. Tuyệt đối không sửa/ghi đè ảnh gốc và **không chạy thêm lệnh kiểm tra ICC thủ công rời rạc** trước hoặc sau khi chạy script.

## Cách chạy

```bash
# Bước 1 (Thư mục): Phân tích & so sánh 6 phương án (chưa xuất file)
python3 .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan_thu_muc>"

# Bước 2 (Thư mục): Xuất theo phương án đã chọn
python3 .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan_thu_muc>" --mode hybrid

# File đơn — Bước 1: Thử xếp 8 tấm và so sánh 6 phương án
python3 .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_3x4.jpg>" --copies 8

# File đơn — Xếp đầy tối đa 1 tờ 11x15cm và xuất ngay
python3 .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<anh_retouch_5x5.jpg>" --fill 11x15 --mode all-11x15

# Tuỳ chọn nâng cao (đổi giá, đổi DPI 600, khóa lề/khe, dồn góc trên-trái, bỏ qua <số>tam):
python3 .agents/skills/idphoto-print-sheet/scripts/make_print_sheet.py "<duong_dan>" \
  --price-9x12.7 2700 --price-10x15 3200 --price-11x15 3200 --price-12.7x18 3700 --price-15x21 4800 \
  --min-margin 0.05 --dpi 300 --quality 100 --top-left --ignore-qty
```

## Xác minh sau khi xuất (Tốc độ cao)
1. Đọc trực tiếp thông số kết quả từ log/JSON của `make_print_sheet.py` (**không** cần tốn thêm lượt gọi `read_file` mở lại tờ sheet nặng trừ khi có cảnh báo bất thường hoặc người dùng yêu cầu xem trực tiếp tờ sheet trong chat — nếu người dùng muốn xem trong chat thì copy sang `<artifact_dir>/sheet_preview.jpg` và nhúng `![Sheet in](<artifact_dir>/sheet_preview.jpg)`).
2. Báo cáo kèm link file/thư mục ngang hàng, tổng số tờ từng khổ, tổng số tấm đã ghép, tổng chi phí in (VND), `300 DPI` và `sRGB`.
