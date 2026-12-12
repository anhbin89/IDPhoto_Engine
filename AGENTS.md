---
description: Quy tắc bắt buộc cho dự án xử lý ảnh thẻ IDPhoto_Engine (sRGB thông minh, quality=100, quy trình 3 giai đoạn tốc độ cao & chế độ chạy một mạch cho khách làm gấp).
---

# IDPhoto_Engine — Quy tắc xử lý ảnh thẻ

Tất cả các tác vụ xử lý ảnh trong dự án này **bắt buộc** tuân thủ các quy tắc dưới đây.

## 1. Quy chuẩn màu sắc, độ phân giải tối ưu, chất lượng xuất & đa nền tảng
- **Chuẩn hóa không gian màu sang `sRGB` thông minh & tốc độ cao:**
  - **Chỉ chạy chuyển đổi màu / giải mã lại ở bước chuẩn bị GĐ1 (`prep_srgb.py`) khi thực sự cần**:
    - File `.jpg`/`.jpeg` có dung lượng **`≤ 2 MB`**, đúng chiều EXIF (`Orientation=1`), mode `RGB` và **đã gắn ICC `sRGB` (hoặc thiếu ICC profile nhưng `≤ 2 MB`)** → copy thẳng nguyên file sang staging (`~2 ms`, không giải mã hay nén lại thừa).
    - **Chỉ convert/xử lý lại** khi ảnh **không phải `sRGB`** (`Display P3`, `Adobe RGB`, `CMYK`, `LAB`, `Grayscale`, `16-bit`, có kênh alpha...), **hoặc thiếu ICC profile và file `> 2 MB`**, hoặc file **`> 2 MB`**, hoặc định dạng khác JPEG (`.heic`, `.psd`, `.png`, `.tif`, `.webp`...) / xoay EXIF.
    - **Khi file đầu vào `> 2 MB`**: tự động thu gọn về độ phân giải tối ưu của Nano Banana (**cạnh dài tối đa `2048 px`**) **trước** khi chuyển đổi ICC sang `sRGB` (giúp bước đổi màu và tải ảnh lên AI nhanh gấp ~8–10 lần, tránh xử lý dư thừa).
  - Khi cần chuyển đổi không gian màu: bắt buộc dùng ICC profile thực sự với chế độ **Relative Colorimetric + Black Point Compensation (BPC)** qua `.agents/lib/color_srgb.py` (tự động bỏ qua `profileToProfile` khi ảnh `RGB` đã mang bất kỳ ICC `sRGB` chuẩn nào).
  - Xử lý các trường hợp biên:
    - Ảnh RGB/Grayscale không gắn ICC (untagged): mặc định coi là `sRGB` (không biến đổi màu thừa) và nhúng ICC `sRGB` khi lưu file đầu ra.
    - Ảnh CMYK không gắn ICC: chuyển sang `sRGB` qua profile CMYK hệ thống (macOS ColorSync / Windows RSWOP), chỉ fallback `convert("RGB")` kèm cảnh báo nếu không có/lỗi.
    - Ảnh có kênh trong suốt (`RGBA`, `LA`, `P` có alpha): chuyển đổi màu sang `sRGB` trước rồi ghép lên nền trắng (`#FFFFFF`).
    - Nếu ICC profile gốc bị hỏng hoặc không tương thích: fallback sang chuyển đổi mặc định và in cảnh báo (không dừng cả lô).
  - Mọi ảnh hoặc sheet xuất ra ở tất cả các giai đoạn (GĐ1, GĐ2, GĐ3) đều bắt buộc **nhúng ICC profile `sRGB`** (`icc_profile`).
  - **Không chạy bước kiểm tra ICC thủ công rời rạc**: Tuyệt đối không tốn thêm lệnh `python3 -c`, `sips`, `exiftool`... trước hoặc sau script chỉ để soi ICC — chỉ đọc JSON/log trả về từ script.
- **Độ phân giải hợp lý cho file `*_retouch.jpg` (Giai đoạn 1):**
  - Lưu trực tiếp ở **độ phân giải nguyên bản do Nano Banana sinh ra** (giới hạn trần hợp lý tối đa `2400 px` cạnh dài nếu lớn hơn); **tuyệt đối KHÔNG phóng to ngược về kích thước ảnh máy cơ cũ (24–45 MP)** để tránh làm nặng file và làm chậm các bước sau, đồng thời **tuyệt đối KHÔNG crop**.
- **Chất lượng xuất JPEG mặc định là `quality=100`:**
  - Mọi ảnh hoặc sheet JPEG xuất ra ở cả 3 giai đoạn (GĐ1 Retouch, GĐ2 Crop, GĐ3 Print Sheet) bắt buộc dùng **`quality=100`** *(riêng `5x5` tự hạ nhẹ nếu vượt `240 KB` cho DS-160)*, chroma subsampling **`4:4:4` (`subsampling=0`)** và **Baseline JPEG (`progressive=False`)**, gắn đúng metadata **DPI** theo Mục 4 & Mục 5.
  - Chỉ dùng mức `quality` khác `100` khi người dùng yêu cầu rõ.
- **Tương thích đa nền tảng (`macOS` & `Windows`) & lọc file rác hệ thống:**
  - Bỏ qua mọi file/thư mục ẩn và file rác hệ thống (`.*`, `._*`, `.DS_Store`, `Thumbs.db`, `desktop.ini`).
  - Cấu hình UTF-8 cho `stdout`/`stderr`, dùng `pathlib.Path`, đặt `Image.MAX_IMAGE_PIXELS = None`, và **luôn gọi trực tiếp `.venv/bin/python`** (dùng chung `.agents/lib/image_io.py`).
- **Bảo toàn file gốc**: Tuyệt đối **không bao giờ** ghi đè, xoá hoặc chỉnh sửa trực tiếp lên file/folder đầu vào.

## 2. Cấu trúc Input / Output & Quy tắc đặt tên (3 Giai đoạn)
Output luôn được đặt **cùng cấp ngay bên cạnh** file hoặc folder đầu vào.

### Khi Input là 1 file đơn (`/duongdan/tengoc.ext`)
- **Giai đoạn 1 (Retouch — giữ nguyên khung rộng, độ phân giải nguyên bản từ Nano Banana)**:
  `/duongdan/tengoc_retouch.jpg` *(nếu tạo thêm bản chỉnh sửa thì tự tăng `_retouch_2.jpg`, `_retouch_3.jpg`... mà không ghi đè bản trước)*
- **Giai đoạn 2 (Crop theo kích thước ảnh thẻ)**:
  `/duongdan/tengoc_retouch_<kichthuoc>.jpg` *(giữ đúng tên bản Retouch được chọn, VD nếu chọn `_retouch_2.jpg` thì xuất `tengoc_retouch_2_5x5.jpg`)*
  *(Ví dụ: `tengoc_retouch_2x3.jpg`, `tengoc_retouch_3x4.jpg`, `tengoc_retouch_4x6_hc.jpg`, `tengoc_retouch_5x5.jpg`)*
- **Giai đoạn 3 (Xếp khổ giấy in — khi được yêu cầu)**:
  - File đơn 1 tờ: `/duongdan/<ten_da_crop>_sheet_<khogiay>.jpg` *(tự tăng `_2.jpg`, `_3.jpg` nếu đã tồn tại)*
  - Nhiều tờ hoặc phối nhiều khổ: `/duongdan/<ten_da_crop>_sheet_<khogiay>/` *(tự tăng `_2`, `_3` nếu đã tồn tại)*

### Khi Input là 1 folder (`/duongdan/TenFolder/`)
Bảo toàn cấu trúc thư mục con (nếu có):
- **Giai đoạn 1**: `/duongdan/TenFolder_retouch/` → chứa `anh1_retouch.jpg`, `anh2_retouch.jpg`...
- **Giai đoạn 2**: `/duongdan/TenFolder_retouch_<kichthuoc>/` → chứa `anh1_retouch_<kichthuoc>.jpg`...
- **Giai đoạn 3 (khi được yêu cầu)**: `/duongdan/<TenFolder_da_crop>_sheet_<khogiay>/` *(tự tăng `_2`, `_3` chống ghi đè)*

> **Lưu ý khi kéo ảnh trực tiếp vào khung chat (`.user_uploaded/`)**: Nhắc nhẹ người dùng nên copy đường dẫn Finder (`Option + Cmd + C`) dán vào chat để xuất ngang hàng đúng tên gốc trên máy; không âm thầm lưu vào `.user_uploaded/` mà không báo rõ.

## 3. Hai chế độ vận hành: Tương tác có điểm dừng (Mặc định) & Chạy một mạch (Làm gấp)

### A. Chế độ Chạy Một Mạch — Express One-Shot (Khi prompt từ đầu đã đủ lựa chọn + báo "không cần preview")
- Khi người dùng ngay từ đầu đã nêu đủ lựa chọn cần thiết (VD: *phông nền + trang phục + cỡ ảnh crop [+ số tấm/khổ in sheet]*; nếu không ghi mức retouch thì mặc định dùng `Chuẩn Studio`) **VÀ** có báo **`"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"`**:
  - **KHÔNG dừng hỏi ở giữa chừng** và **bỏ qua bước tạo ảnh preview** (`--mode preview`).
  - Chạy thẳng một mạch tới hết đúng phạm vi yêu cầu:
    - GĐ1 (`prep_srgb` → `image-generator` → `finalize_retouch`) → GĐ2 (`crop_idphoto.py --mode crop --variant 1`) → GĐ3 (nếu có yêu cầu xếp sheet: chạy thẳng `make_print_sheet.py --copies N --mode <khổ chỉ định, hoặc auto nếu yêu cầu khổ rẻ nhất>`).
  - Trả trọn bộ link kết quả (+ hình nhúng trực tiếp trong khung chat) ngay khi hoàn tất (mục tiêu tổng thời gian **~1–1.5 phút**).

### B. Chế độ Mặc định — Tương tác từng giai đoạn (Khi không báo "không cần preview" / "làm gấp")
- **Nguyên tắc chung**: **Cái gì đã đề cập xác định rõ trong prompt thì KHÔNG hỏi duyệt lại; cái gì chưa đề cập thì mở `ask_question` duyệt.** **Ngoại lệ bắt buộc**: Giai đoạn 1 (Retouch) **LUÔN chờ duyệt đồng ý** sau khi Nano Banana tạo ảnh trước khi sang GĐ2 *(chỉ bỏ qua khi user gõ rõ `"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"` ở Chế độ A)*.
- **Tự nhận diện cỡ ảnh & phông từ prompt** *(không hỏi lại cỡ ảnh nếu đã nêu)*:
  - `"visa Mỹ"` / `"5x5"` / `"2x2"` → cỡ **`5x5`** + phông trắng **`#ffffff`**.
  - `"hộ chiếu vn"` / `"hộ chiếu Việt Nam"` / `"4x6 hộ chiếu"` / `"4x6_hc"` → cỡ **`4x6_hc`** + phông trắng **`#ffffff`**.
  - `"visa Châu Âu"` / `"Schengen"` / `"3.5x4.5"` → cỡ **`3.5x4.5`** + phông trắng **`#ffffff`**.
  - `"2x3"`, `"3x4"`, `"4x6"` *(không kèm chữ hộ chiếu)* → đúng cỡ **`2x3`**, **`3x4`**, **`4x6`**.
- **Bắt buộc dùng `ask_question`** tại mọi điểm dừng duyệt/chuyển giai đoạn để người dùng chỉ cần bấm chọn (hoặc gõ vào `Other`) — **tuyệt đối không** hỏi chay bằng chữ.
- **Bắt buộc hiển thị trực tiếp hình ảnh ngay trong khung chat**:
  - Mọi ảnh preview GĐ1 và preview 1×3 GĐ2 phải được lưu/copy vào thư mục artifact của cuộc hội thoại (`/Users/anhbin/.gemini/antigravity/brain/<conversation-id>/...`).
  - **LUẬT BẮT BUỘC KHI GỌI `ask_question` DUYỆT ẢNH**: Trong **cùng lượt gọi `ask_question`**, agent **BẮT BUỘC phải xuất phần chữ Markdown hiển thị `![Mô tả](/duong/dan/tuyet/doi/trong/artifact_dir/anh.jpg)` ngay phía trên hộp `ask_question`** (kèm link `[Mở file gốc](file:///...)`). **Tuyệt đối không** gọi `ask_question` với nội dung tin nhắn trống khiến người dùng không thấy ảnh preview!
- **Kích hoạt tự động bằng đường dẫn (Auto-Trigger)**:
  - Đường dẫn file/folder gốc → kích hoạt **Giai đoạn 1 (`idphoto-retouch`)** và chỉ hỏi các mục GĐ1 chưa nêu trong prompt.
  - Đường dẫn đã có hậu tố `_retouch` (VD: `tengoc_retouch.jpg`, `tengoc_retouch_2.jpg` hoặc `TenFolder_retouch/`) → chuyển thẳng sang **Giai đoạn 2 (`idphoto-crop`)** (nếu prompt đã nêu cỡ ảnh thì chạy thẳng `--mode preview` ngay).
  - Đường dẫn đã có hậu tố `_retouch_<kichthuoc>` (VD: `tengoc_retouch_3x4.jpg`, `tengoc_retouch_4x6_hc.jpg`) → sang **Giai đoạn 3 (`idphoto-print-sheet`)**.

### Chi tiết các điểm dừng ở Chế độ Mặc định
1. **Trước Giai đoạn 1 (Retouch)** — hỏi gộp 1 lần bằng `ask_question` **(chỉ hỏi những mục chưa xác định trong prompt)**:
   - **Màu phông nền** *(bỏ qua nếu đã nêu phông hoặc nêu `"visa Mỹ"` / `"hộ chiếu vn"` / `"visa Châu Âu"` → mặc định `#ffffff`)*: Phông trắng `#ffffff` *(trắng tinh hoàn toàn `RGB 255, 255, 255` cho MỌI ảnh thẻ phông trắng, kể cả `4x6` thường & `4x6_hc` Hộ chiếu VN — xử lý trực tiếp bởi model Nano Banana ở GĐ1 kèm giữ khối bóng nhẹ tách viền khi mặc áo sơ mi trắng; **tuyệt đối KHÔNG dùng script Python chỉnh/ép màu nền ở GĐ2**)* · Phông xanh `#04a5d3` · Giữ nguyên nền gốc · Màu tuỳ chọn (`Other`).
   - **Trang phục** *(3 lựa chọn)*: Áo sơ mi trắng · Giữ nguyên áo gốc · Áo khác tuỳ chọn (`Other`).
   - **Mức độ Retouch** *(ánh sáng beauty studio mềm dịu, đồng đều da mặt & cổ, làm đều nhẹ chân tóc, tháo dây chuyền khi thay sơ mi trắng, giữ nốt ruồi nhận dạng; **tuyệt đối KHÔNG thêm mi giả/nối mi/trang điểm mắt nặng** trừ khi yêu cầu rõ)*:
     - **Chuẩn Studio** *(Mặc định)* · **Tự nhiên** *(hộ chiếu/visa)* · **Kỹ lưỡng** *(hồ sơ/CV)*.
2. **Nguyên tắc bảo toàn khung rộng ở GĐ1 (Anti-Crop Lock), Giữ đa phiên bản & Điểm dừng sau GĐ1**:
   - Tuyệt đối KHÔNG crop hay zoom cận khung mặt ở GĐ1; `finalize_retouch.py` giữ độ phân giải nguyên bản từ Nano Banana (không phóng to về ảnh cũ, không cắt xén) và **tự động chống ghi đè** (`*_retouch.jpg`, rồi `*_retouch_2.jpg`, `*_retouch_3.jpg`... khi chỉnh sửa thêm).
   - Sau GĐ1: copy bản xem nhanh vào `<artifact_dir>/retouch_preview_v<N>.jpg`, **viết tin nhắn kèm `![Kết quả Retouch](<artifact_dir>/retouch_preview_v<N>.jpg)` + link file ngay phía trên** và gọi ngay `ask_question`:
     - **Nếu prompt ĐÃ nêu sẵn cỡ ảnh Crop** (VD `"visa Mỹ"` → `5x5`, `"hộ chiếu vn"` → `4x6_hc`, `"3x4"`...): **KHÔNG hỏi chọn cỡ ảnh lại** — chỉ hỏi duyệt bản Retouch (`Duyệt bản hiện tại (*_retouch[_N].jpg) → sang Crop <size> (Recommended)`, thêm lựa chọn bản đầu tiên `*_retouch.jpg` / các bản trước nếu `N ≥ 2`, `Dừng tại đây — chỉ giữ ảnh Retouch`, hoặc nhập yêu cầu chỉnh lại Retouch vào `Other`).
     - **Nếu prompt CHƯA nêu cỡ ảnh Crop**: gọi `ask_question` (`is_multi_select: true`) gộp duyệt GĐ1 *(kèm lựa chọn phiên bản nếu `N ≥ 2`)* & chọn **1 hoặc nhiều kích thước Crop GĐ2** (`3x4`, `4x6`, `4x6_hc`, `2x3`, `3.5x4.5`, `5x5`, hoặc `Dừng tại đây — chỉ giữ ảnh Retouch`, hoặc nhập yêu cầu chỉnh lại Retouch vào `Other`).
3. **Ở Giai đoạn 2 (Crop — OpenCV local `< 0.3s` + Cache xuất tức thì `~20 ms`)**:
   - **Nếu prompt ĐÃ nêu luôn mức crop cụ thể** (VD `"hộ chiếu vn 70%"`, `"5x5 mặc định"`) → bỏ qua `--mode preview`, xuất thẳng `--mode crop --variant <tương ứng>`.
   - **Mặc định (kể cả khi đã biết cỡ ảnh từ prompt)**: chạy `.venv/bin/python .agents/skills/idphoto-crop/scripts/crop_idphoto.py --mode preview` lưu ảnh preview ngang **3 khung** (`75% / 70% / 65%` với `4x6_hc`; `Mặc định / -10% / +10%` với các cỡ khác) vào `<artifact_dir>/crop_preview_<size>.jpg` *(script tự tiền lưu sẵn 3 bản crop chuẩn in vào cache)*.
   - **Viết tin nhắn kèm `![Preview 3 khung crop](<artifact_dir>/crop_preview_<size>.jpg)` hiện trực tiếp trong chat ngay phía trên** + gọi `ask_question` chọn `1 / 2 / 3` → chạy `--mode crop --variant <1|2|3>` (lấy thẳng từ cache trong `~20 ms`, **không** gọi `read_file` mở lại ảnh sau khi xuất).
   - Sau khi xuất: nếu prompt ban đầu **CHƯA** nêu số tấm hoặc khổ giấy in → gọi `ask_question` chuyển sang GĐ3 (`Xếp sheet — 4 tấm (Recommended)` / `8 tấm` / `Xếp đầy 1 tờ` / `Crop thêm cỡ khác` / `Dừng tại đây`); nếu prompt đã nêu sẵn yêu cầu GĐ3 (VD `"8 tấm"`) thì đi thẳng sang GĐ3 theo đúng quy tắc Mục 4 bên dưới.
4. **Ở Giai đoạn 3 (Print Sheet — Chỉ chạy thẳng khi đủ thông tin; thiếu khổ giấy thì mở bảng so sánh hỏi duyệt)**:
   - **Đã nêu cả số tấm + khổ giấy** (hoặc ghi rõ `"khổ rẻ nhất"` / `"auto"`) → xuất thẳng trong 1 lệnh (`--copies N --mode all-<khổ>`, `hybrid` hoặc `auto`).
   - **Chỉ nêu khổ giấy trên 1 file đơn** chưa có `<số>tam` (VD `"ráp khổ 10x15"`) → tự hiểu **xếp ĐẦY tối đa 1 tờ khổ đó** (`--fill <khổ> --mode all-<khổ>`) và xuất thẳng ngay *(thư mục nhiều file đã nêu khổ giấy → `--mode all-<khổ>`)*.
   - **Chỉ nêu số tấm** (VD `"8 tấm 5x5"`, hoặc file có `<số>tam` mà **CHƯA** nêu khổ giấy) → **KHÔNG tự xuất ngầm**! Chạy `--mode plan --copies N` in bảng so sánh 6 phương án (số tờ, lề/khe, giá VND) rồi **gọi `ask_question`** để người dùng chọn khổ giấy in (đánh dấu `(Recommended)` ở phương án rẻ nhất).
   - **Không nêu cả số tấm lẫn khổ giấy** (hoặc thư mục chưa nêu khổ giấy) → dừng 2 bước (`--mode plan` → `ask_question`; sau khi xuất không gọi `read_file` mở lại tờ sheet nếu script báo thành công).

## 4. Bảng quy chuẩn kích thước & DPI (Giai đoạn 2)
- **`2x3`**: **`2.0 × 3.0 cm @ 900 DPI`** → **`709 × 1063 px`** *(khi ráp sheet GĐ3 tự quy đổi đúng `2.0×3.0 cm` @ `300 DPI`)*
- **`5x5`** (Visa Mỹ — 2×2 inch): **`5.08 × 5.08 cm @ 300 DPI`** → **`600 × 600 px`**
- **Tất cả các kích thước khác**: **`600 DPI`** (`px = round(cm / 2.54 × 600)`):

| Tên kích thước | Kích thước vật lý (cm) | DPI | Kích thước pixel (W × H) | Ghi chú chuẩn |
| :--- | :--- | :---: | :---: | :--- |
| **`2x3`** | **`2.0 × 3.0 cm`** | **900** | **`709 × 1063 px`** | **Ảnh thẻ 2×3 VN (`900 DPI`)** |
| `3x4` | `3.0 × 4.0 cm` | 600 | `709 × 945 px` | Ảnh thẻ 3×4 VN |
| `4x6` | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | **Ảnh thẻ 4×6 thường** *(mặc định khi user chỉ nói `"4x6"` mà không nhắc hộ chiếu)*: đầu `54%`, preview `Mặc định / -10% / +10%`, phông trắng tinh `#ffffff` (xử lý ở GĐ1) |
| **`4x6_hc`** | **`4.0 × 6.0 cm`** | **600** | **`945 × 1417 px`** | **Hộ chiếu Việt Nam** *(CHỈ dùng khi user nhắc rõ `"4x6 hộ chiếu"` / `"hộ chiếu VN"` / `"4x6_hc"`)*: diện tích 2D đầu+mặt `75%` (preview `75% / 70% / 65%`), mắt tỉ lệ `2:3` (`40%` từ mép trên), phông trắng tinh **`#ffffff`**, nhìn thẳng, lộ 2 vành tai, đầu trần, không kính |
| `3.5x4.5` | `3.5 × 4.5 cm` | 600 | `827 × 1063 px` | Visa Châu Âu / Schengen (`34.5 mm` đầu / `3.0 mm` lề trên), phông trắng tinh `#ffffff` |
| `5x5` | `5.08 × 5.08 cm` | **300** | **`600 × 600 px`** | **Visa Mỹ (`2×2 in @ 300 DPI`)**: đầu `1.29 in` (`64.5%`, dải `50–69%`), mắt từ đáy `1.18 in` (`59%`, dải `56–69%`), phông trắng tinh **`#ffffff`**, không kính; giữ `quality=100` nếu `≤ 240 KB` (tự hạ nhẹ chỉ khi vượt `240 KB` để nộp DS-160) |
| Tuỳ chọn `RxC` | `R × C cm` | 600 | `round(R/2.54*600) × round(C/2.54*600)` | Tỉ lệ tuỳ chọn theo cm |

> **Quy tắc phân biệt bắt buộc `4x6` thường vs `4x6_hc` Hộ chiếu VN**:
> - Khi người dùng nói **`"4x6"` / `"ảnh 4x6"` / `"crop 4x6"`** mà **không** đề cập `"4x6 hộ chiếu"` / `"hộ chiếu VN"` / `"4x6_hc"` → **LUÔN dùng `4x6` thường** (`*_4x6.jpg`), tuyệt đối không tự chuyển sang `4x6_hc`.
> - **CHỈ** khi người dùng đề cập rõ **`"4x6 hộ chiếu"` / `"hộ chiếu VN"` / `"hộ chiếu Việt Nam"` / `"4x6_hc"`** → mới dùng **`4x6_hc`** (`*_4x6_hc.jpg`).
> - **Phông trắng tinh đồng nhất `#ffffff` (`RGB 255, 255, 255`)**: Mọi ảnh thẻ phông trắng (cả `4x6` thường, `4x6_hc` Hộ chiếu VN, `2x3`, `3x4`, `3.5x4.5`, `5x5`) đều dùng nền trắng hoàn toàn **`#ffffff`** do **model Nano Banana xử lý trực tiếp ở GĐ1** — **không dùng script Python chỉnh/ép màu nền ở GĐ2**.

## 5. Bảng khổ giấy in chuẩn & tối ưu chi phí (Giai đoạn 3 — Print Sheet)
- **Màu nền & căn lề Print Sheet bắt buộc**: Nền **`#CCCCCC`**, **căn giữa mặc định (`center=True`)** khối ảnh trên từng tờ in.
- **Chuẩn xuất Print Sheet**: luôn xuất ở **`300 DPI`** (tự tính **kích thước vật lý `cm` từ `pixel / DPI_file × 2.54`** rồi resample về đúng kích thước vật lý trên sheet `300 DPI`, **không** dùng pixel gốc của file), **Baseline JPEG (`progressive=False`)**, `quality=100`, `subsampling=0`, `sRGB ICC`.
- **5 khổ giấy in chuẩn (cm) & giá mặc định**:
  - `9x12.7` (`2.700đ/tờ`) · `10x15` (`3.200đ/tờ`) · `11x15` (`3.200đ/tờ`) · `12.7x18` (`3.700đ/tờ`) · `15x21` (`4.800đ/tờ`)
- **Tối ưu tốc độ nhân bản clone**: `make_print_sheet.py` dùng bộ giải O(1) lưới + quy hoạch động 1 chiều cho ảnh đồng kích thước & cache tile đã resize/xoay (`tile_cache`) giúp ráp 8–500 tấm chỉ mất vài chục mili-giây.

## 6. Nguyên tắc bảo toàn nhận diện (Identity Preservation)
- Tuyệt đối giữ nguyên **100% đặc điểm nhận dạng khuôn mặt** của chủ thể: cấu trúc xương mặt, dáng mắt/mũi/miệng/tai, khoảng cách ngũ quan, nốt ruồi/đặc điểm cố định và độ tuổi tự nhiên; không làm da bệt nhựa/giả AI.

## 7. Skills chuyên biệt của dự án (3 Giai đoạn)
Luôn đọc và áp dụng đúng skill tương ứng trong `.agents/skills/`:
- **Giai đoạn 1 (Retouch + Phông + Áo — không crop, lưu nguyên bản Nano Banana)**: `idphoto-retouch`
- **Giai đoạn 2 (Crop ảnh thẻ local tốc độ cao + cache preview)**: `idphoto-crop`
- **Giai đoạn 3 (Xếp khổ giấy in nền `#CCCCCC` @ `300 DPI`)**: `idphoto-print-sheet`
