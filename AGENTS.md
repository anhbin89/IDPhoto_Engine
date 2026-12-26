---
description: Quy tắc bất biến toàn cục & định tuyến 3 giai đoạn cho dự án xử lý ảnh thẻ IDPhoto_Engine.
---

# IDPhoto_Engine — Quy tắc chung & Định tuyến

## 1. Luật bất biến toàn cục
- **Bảo toàn file gốc**: Không bao giờ ghi đè, xoá hoặc chỉnh sửa trực tiếp file/folder đầu vào. Mọi output đặt **ngang hàng** ngay bên cạnh input.
- **Thực thi script**: Luôn gọi trực tiếp `.venv/bin/python` *(macOS/Linux)* hoặc `.venv\Scripts\python.exe` *(Windows)*. **Không** chạy thêm lệnh kiểm tra ICC rời rạc (`python3 -c`, `sips`, `exiftool`...) trước/sau script — đọc kết quả trực tiếp từ JSON/log trả về của script.
- **Chuẩn xuất file (cả 3 giai đoạn)**: Mọi JPEG xuất ra đều nhúng **ICC `sRGB`**, **Baseline JPEG (`progressive=False`)**, **`quality=100`**, **`subsampling=0`** *(riêng `5x5` tự hạ nhẹ nếu vượt `240 KB` cho DS-160)*. Chuyển màu (`sRGB`/CMYK/RGBA/untagged) và lọc file rác hệ thống (`.DS_Store`, `._*`, `Thumbs.db`) đã được xử lý tự động qua `.agents/lib/`.
- **Bảo toàn nhận diện**: Giữ nguyên **100%** cấu trúc xương mặt, tỷ lệ ngũ quan, nốt ruồi/đặc điểm cố định và độ chân thực da; tuyệt đối không tự thêm mi giả/nối mi hay trang điểm mắt nặng.
- **Ảnh kéo thả (`.user_uploaded/`)**: Nhắc nhẹ người dùng copy đường dẫn dán vào chat (*macOS*: `Option + Cmd + C` · *Windows*: `Ctrl + Shift + C` hoặc `Shift + Chuột phải → Copy as path`) để output nằm ngang hàng đúng tên gốc trên máy.

## 2. Quy tắc đặt tên Output (Chống ghi đè)
- **Input là file `/dir/tengoc.ext`**:
  - GĐ1 (Retouch — giữ nguyên khung rộng & độ phân giải gốc Nano Banana, không crop): `/dir/tengoc_retouch.jpg` *(tự tăng `_retouch_2.jpg`, `_retouch_3.jpg`... nếu đã tồn tại)*.
  - GĐ2 (Crop): `/dir/tengoc_retouch[_N]_<kichthuoc>[_2].jpg` *(tự tăng `_2`, `_3`... chống ghi đè khi crop lại)*.
  - GĐ3 (Print Sheet): `/dir/<stem>_sheet_<khogiay>[_2].jpg` *(nếu 1 tờ trên file đơn)* hoặc tách riêng thư mục ngang hàng theo từng khổ `/dir/<stem>_sheet_<khogiay>[_2]/` *(nếu ≥ 2 tờ hoặc `hybrid` — dễ đẩy hàng đợi máy lab theo khổ giấy)*.
- **Input là folder `/dir/TenFolder/`** *(bảo toàn thư mục con, tự phân biệt file trùng stem khác đuôi)*:
  - GĐ1: `/dir/TenFolder_retouch/` · GĐ2: `/dir/TenFolder_retouch_<kichthuoc>[_2]/` · GĐ3: `/dir/<TenFolder_da_crop>_sheet_<khogiay>[_2]/`.

## 3. Định tuyến & Chế độ tương tác

### Auto-Trigger theo đường dẫn đầu vào
- File/folder gốc → **GĐ1 (`idphoto-retouch`)**
- Hậu tố `*_retouch*` → **GĐ2 (`idphoto-crop`)**
- Hậu tố `*_retouch_<kichthuoc>*` → **GĐ3 (`idphoto-print-sheet`)**

### Tự nhận diện cỡ ảnh & phông (không hỏi lại khi đã nêu)
- `"visa Mỹ"` / `"5x5"` / `"2x2in"` → `5x5` + phông trắng `#ffffff`
- `"hộ chiếu vn"` / `"hộ chiếu Việt Nam"` / `"4x6 hộ chiếu"` / `"4x6_hc"` → `4x6_hc` + phông trắng `#ffffff`
- `"dvc"` / `"dịch vụ công"` / `"hộ chiếu online"` / `"4x6_online"` → `4x6_online` + phông trắng `#ffffff` *(tự giới hạn `≤ 500 KB`)*
- `"hộ chiếu Canada"` / `"5x7 Canada"` / `"5x7_ca"` / `"50x70"` → `5x7_ca` + phông trắng `#ffffff` *(**KHÔNG** tự chuyển `"5x7"` thuần sang `5x7_ca`)*
- `"visa Châu Âu"` / `"Schengen"` / `"visa Hàn"` / `"visa Úc"` / `"hộ chiếu Nhật"` / `"3.5x4.5"` → `3.5x4.5` + phông trắng `#ffffff`
- `"visa Trung Quốc"` / `"visa TQ"` / `"3.3x4.8"` / `"33x48"` → `3.3x4.8` + phông trắng `#ffffff`
- `"visa Nhật"` / `"4.5x4.5"` / `"45x45"` → `4.5x4.5` + phông trắng `#ffffff`
- `"2x3"`, `"3x4"`, `"4x6"` *(không kèm chữ hộ chiếu)* → đúng cỡ `2x3`, `3x4`, `4x6` (**KHÔNG** tự chuyển `"4x6"` sang `4x6_hc`).
- Mọi ảnh thẻ phông trắng (kể cả `4x6` thường & `4x6_hc`) đều dùng nền trắng tinh **`#ffffff`** do **Nano Banana xử lý trực tiếp ở GĐ1**.

### Chế độ Chạy Một Mạch (Express One-Shot) vs Mặc định
- **Express One-Shot**: Khi prompt đầu đã nêu đủ lựa chọn cần thiết *(phông + trang phục + cỡ crop [+ số tấm/khổ sheet]; retouch mặc định `Chuẩn Studio`)* **VÀ** ghi rõ **`"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"`** → bỏ qua mọi `ask_question` & `--mode preview`, chạy thẳng GĐ1 → GĐ2 (`--mode crop --variant 1`) → GĐ3 (nếu yêu cầu).
- **Chế độ Mặc định**:
  - **Không hỏi lại** những mục đã nêu/ngầm định trong prompt. **Ngoại lệ**: GĐ1 (Retouch) **luôn dừng duyệt** sau khi Nano Banana tạo ảnh trước khi sang GĐ2 (trừ Express One-Shot).
  - Mọi điểm dừng duyệt/chuyển giai đoạn **bắt buộc gọi `ask_question`** (không hỏi chay bằng chữ).
  - **Luật hiển thị ảnh preview bắt buộc**: Lưu/copy preview GĐ1 và 1×3 GĐ2 vào `<artifact_dir>/...` và **trong cùng lượt gọi `ask_question`**, bắt buộc xuất chữ Markdown chứa `![Mô tả](<artifact_dir>/anh.jpg)` + link `[Mở file](file:///...)` ngay phía trên hộp `ask_question` (tuyệt đối không để tin nhắn trống).

## 4. Skills chuyên biệt (Đọc đúng skill trước khi chạy từng giai đoạn)
- **GĐ1 (Retouch + Phông + Áo)**: `idphoto-retouch`
- **GĐ2 (Crop chuẩn cm + DPI)**: `idphoto-crop`
- **GĐ3 (Xếp khổ giấy in `#CCCCCC` @ `300 DPI`)**: `idphoto-print-sheet`
