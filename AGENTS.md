---
description: Quy tắc bắt buộc cho dự án xử lý ảnh thẻ IDPhoto_Engine (sRGB, quality=100, quy trình 2 giai đoạn retouch/crop và xếp khổ in).
---

# IDPhoto_Engine — Quy tắc xử lý ảnh thẻ

Tất cả các tác vụ xử lý ảnh trong dự án này **bắt buộc** tuân thủ các quy tắc dưới đây.

## 1. Quy chuẩn màu sắc, chất lượng xuất & tương thích đa nền tảng
- **Chuẩn hóa không gian màu sang `sRGB`:**
  - Mọi ảnh đầu vào ở bất kỳ không gian màu nào (`Display P3`, `Adobe RGB`, `CMYK`, `LAB`, `Grayscale`, `16-bit`...) đều phải được chuyển đổi sang **`sRGB` (RGB 8-bit)** bằng ICC profile thực sự với chế độ **Relative Colorimetric + Black Point Compensation (BPC)** (kèm áp dụng đúng hướng xoay EXIF) trước khi xử lý hoặc xuất file; **không** chỉ gọi `.convert("RGB")` bỏ qua ICC gốc.
  - Mọi ảnh hoặc sheet xuất ra ở tất cả các giai đoạn đều bắt buộc **nhúng ICC profile `sRGB`** (`icc_profile`) để đảm bảo hiển thị và in đúng màu.
  - Xử lý các trường hợp biên:
    - Ảnh RGB/Grayscale không gắn ICC (untagged): mặc định coi là `sRGB` (không biến đổi màu thừa) và nhúng ICC `sRGB` khi lưu.
    - Ảnh CMYK không gắn ICC: chuyển sang `sRGB` qua profile CMYK hệ thống (macOS ColorSync / Windows RSWOP), chỉ fallback `convert("RGB")` kèm cảnh báo nếu không có/lỗi.
    - Ảnh có kênh trong suốt (`RGBA`, `LA`, `P` có alpha): chuyển đổi màu sang `sRGB` trước rồi ghép lên nền trắng (`#FFFFFF`).
    - Nếu ICC profile gốc bị hỏng hoặc không tương thích: fallback sang chuyển đổi mặc định và in cảnh báo (không dừng cả lô).
  - Các script Python trong dự án ưu tiên dùng chung module `.agents/lib/color_srgb.py` (tích hợp fast-path bỏ qua chuyển đổi thừa khi ảnh RGB đã mang đúng ICC `sRGB` của pipeline).
  - **Không chạy bước kiểm tra ICC thủ công rời rạc**: Việc chuẩn hóa ICC → `sRGB` và nhúng `sRGB ICC` đầu ra đã được các script xử lý tự động 1 lần qua `.agents/lib/color_srgb.py`. **Tuyệt đối không** tốn thêm lệnh/lượt chạy `python3 -c`, `sips`, `exiftool`... trước hoặc sau script chỉ để soi ICC — chỉ đọc log/JSON của script.
- **Chất lượng xuất JPEG mặc định là `quality=100`:**
  - Mọi ảnh hoặc sheet JPEG xuất ra ở tất cả các giai đoạn (GĐ1 Retouch, GĐ2 Crop, GĐ3 Print Sheet) bắt buộc sử dụng **`quality=100`**, chroma subsampling **`4:4:4` (`subsampling=0`)** và định dạng **Baseline JPEG (`progressive=False`)** để đảm bảo chất lượng in cao nhất và tương thích tối đa với mọi máy rọi/máy in lab.
  - Chỉ được dùng mức `quality` khác `100` khi người dùng yêu cầu rõ.
  - Gắn đúng metadata **DPI** theo bảng kích thước ở Mục 4 (GĐ2) và Mục 5 (GĐ3).
- **Tương thích đa nền tảng (`macOS` & `Windows`) & lọc file rác hệ thống:**
  - Mọi script quét thư mục bắt buộc **bỏ qua file/thư mục ẩn và file rác hệ thống** (tên bắt đầu bằng `.` kể cả AppleDouble `._*` trên macOS/USB exFAT, cùng `Thumbs.db`, `desktop.ini`, `.DS_Store`).
  - Mọi script Python trong dự án bắt buộc cấu hình UTF-8 cho `stdout`/`stderr`, dùng `pathlib.Path` (không hardcode dấu `/` hoặc `\`), đặt `Image.MAX_IMAGE_PIXELS = None` cho ảnh độ phân giải lớn, và luôn ưu tiên chạy bằng `.venv` của dự án (dùng chung module `.agents/lib/image_io.py`).
- **Bảo toàn file gốc**: Tuyệt đối **không bao giờ** ghi đè, xoá hoặc chỉnh sửa trực tiếp lên file/folder đầu vào.

## 2. Cấu trúc Input / Output & Quy tắc đặt tên
Output luôn được đặt **cùng cấp ngay bên cạnh** file hoặc folder đầu vào.

### Khi Input là 1 file đơn (`/duongdan/tengoc.ext`)
- **Giai đoạn 1 (Retouch — tuyệt đối KHÔNG crop, giữ nguyên khung rộng gốc)**:
  `/duongdan/tengoc_retouch.jpg`
- **Giai đoạn 1.5 (Smoothskin — tuỳ chọn làm mịn da kèm preview 4 mức `Không / Nhẹ / Vừa / Mạnh`)**:
  - Nếu chọn `Nhẹ / Vừa / Mạnh`: `/duongdan/tengoc_retouch_smoothskin.jpg` *(dùng chính file này cho GĐ2 & GĐ3)*
  - Nếu chọn `Không`: không tạo thêm file, dùng nguyên `tengoc_retouch.jpg` cho GĐ2 & GĐ3
- **Giai đoạn 2 (Crop theo kích thước ảnh thẻ)**:
  `/duongdan/tengoc_retouch_<kichthuoc>.jpg` *(hoặc `/duongdan/tengoc_retouch_smoothskin_<kichthuoc>.jpg` nếu đã áp dụng GĐ1.5)*
  *(Ví dụ: `tengoc_retouch_3x4.jpg`, `tengoc_retouch_smoothskin_3.5x4.5.jpg`)*
- **Giai đoạn 3 (Xếp khổ giấy in — khi được yêu cầu)**:
  - File đơn 1 tờ: `/duongdan/<ten_da_crop>_sheet_<khogiay>.jpg` *(tự tăng `_2.jpg`, `_3.jpg` nếu đã tồn tại)*
  - Nhiều tờ hoặc phối nhiều khổ: `/duongdan/<ten_da_crop>_sheet_<khogiay>/` *(tự tăng `_2`, `_3` nếu đã tồn tại)*

### Khi Input là 1 folder (`/duongdan/TenFolder/`)
Bảo toàn cấu trúc thư mục con (nếu có):
- **Giai đoạn 1**: `/duongdan/TenFolder_retouch/` → chứa `anh1_retouch.jpg`, `anh2_retouch.jpg`...
- **Giai đoạn 1.5 (nếu chọn làm mịn da)**: `/duongdan/TenFolder_retouch_smoothskin/` → chứa `anh1_retouch_smoothskin.jpg`, `anh2_retouch_smoothskin.jpg`...
- **Giai đoạn 2**: `/duongdan/TenFolder_retouch_<kichthuoc>/` *(hoặc `TenFolder_retouch_smoothskin_<kichthuoc>/` nếu đã chạy GĐ1.5)*
- **Giai đoạn 3 (khi được yêu cầu)**: `/duongdan/<TenFolder_da_crop>_sheet_<khogiay>/` *(tự tăng `_2`, `_3` nếu đã tồn tại để tuyệt đối không ghi đè lần chạy trước)*

> **Lưu ý khi người dùng kéo ảnh trực tiếp vào khung chat (`.user_uploaded/`)**: Antigravity không truyền đường dẫn thư mục thật và tên file gốc của ảnh đính kèm. Hãy nhắc nhẹ người dùng nên copy đường dẫn Finder (`Option + Cmd + C`) dán vào chat để xuất ngang hàng đúng tên gốc trên máy; không âm thầm lưu kết quả vào `.user_uploaded/` mà không báo rõ.

## 3. Quy trình tương tác bắt buộc (GĐ1 → Duyệt → GĐ1.5 Smoothskin → GĐ2 Crop → Tuỳ chọn GĐ3)

### Nguyên tắc giao diện lựa chọn (`ask_question`) ở MỌI điểm dừng
- **Bắt buộc dùng `ask_question`** tại mọi điểm dừng duyệt hoặc chuyển giai đoạn (trước GĐ1, sau GĐ1 duyệt sang GĐ1.5/GĐ2, chọn mức làm mịn GĐ1.5, chọn kích thước crop GĐ2, sau GĐ2 hỏi sang GĐ3 Print Sheet, và sau bảng so sánh 6 phương án GĐ3) để người dùng chỉ cần **bấm chọn nút hoặc nhập nhanh vào ô `Other`** — **tuyệt đối không** hỏi chay bằng chữ rồi chờ người dùng tự gõ `"tiếp"`, `"dừng"`, `"8 tấm"`, `"hybrid"` vào khung chat.

### Kích hoạt tự động bằng đường dẫn (Auto-Trigger)
Khi người dùng **chỉ gửi/dán đường dẫn tới 1 file ảnh hoặc 1 folder ảnh** (hoặc đính kèm ảnh mà không kèm yêu cầu khác), **tự động hiểu ngay là yêu cầu xử lý ảnh thẻ** mà không cần người dùng phải gõ lệnh mở đầu:
- Đường dẫn file/folder gốc thông thường → **tự động kích hoạt Giai đoạn 1 (`idphoto-retouch`)** và hỏi ngay cấu hình GĐ1.
- Đường dẫn đã có hậu tố `_retouch` (VD: `tengoc_retouch.jpg` hoặc `TenFolder_retouch/`, chưa có `_smoothskin`) → **tự động chạy preview GĐ1.5 (`idphoto_smoothskin`)** để chọn làm mịn da (hoặc chọn `Không` để chuyển thẳng GĐ2 `idphoto-crop`).
- Đường dẫn đã có hậu tố `_retouch_smoothskin` (VD: `tengoc_retouch_smoothskin.jpg` hoặc `TenFolder_retouch_smoothskin/`) → **tự động hiểu là chuyển sang Giai đoạn 2 (`idphoto-crop`)** và hỏi ngay kích thước cần crop.
- Đường dẫn đã có hậu tố `_retouch_<kichthuoc>` hoặc `_retouch_smoothskin_<kichthuoc>` (VD: `tengoc_retouch_3x4.jpg`, `tengoc_retouch_smoothskin_3x4.jpg`) → **tự động hỏi xếp khổ giấy in Giai đoạn 3 (`idphoto-print-sheet`)**.

### Nguyên tắc bảo toàn khung rộng ở Giai đoạn 1 (Anti-Crop Lock)
- **Tuyệt đối KHÔNG crop hay zoom cận khung mặt ở Giai đoạn 1 (`idphoto-retouch`)**: Giữ nguyên 100% khoảng trống đỉnh đầu, toàn bộ vai/thân trên và độ rộng khung hình gốc để người dùng linh hoạt chuyển đổi sang mọi kích thước ảnh thẻ ở GĐ2 (`2x3`, `3x4`, `4x6`, `3.5x4.5`, `5x5`...).
- Trong `finalize_retouch.py`, tuyệt đối không dùng `center-crop` khi ảnh AI hơi lệch tỉ lệ: tự mở rộng nền mượt (trên/trái/phải nếu mép là nền trơn), hoặc giữ nguyên toàn bộ khung hình AI kèm cảnh báo.

### Trước khi chạy Giai đoạn 1 (Retouch)
**LUÔN hỏi gộp 1 lần** (dùng `ask_question` hoặc tóm tắt rõ ràng nếu user chưa cung cấp đủ) các thông số sau trước khi chỉnh sửa bất kỳ ảnh nào:
1. **Màu phông nền**:
   - **Phông trắng**: `#fafafa`
   - **Phông xanh**: `#04a5d3`
   - **Màu tuỳ chọn**: người dùng nhập mã hex
   - **Giữ nguyên nền gốc**: chỉ làm sạch/đều ánh sáng phông
   - *Nguyên tắc render nền*: Để AI (`image-generator`) render ánh sáng studio tự nhiên bám sát mã hex mục tiêu để viền tóc mềm thật; **không** dùng Python ép phẳng pixel nền cứng.
2. **Trang phục** *(giữ gọn đúng 3 lựa chọn)*:
   - **Giữ nguyên áo gốc**
   - **Áo sơ mi trắng** (lịch sự, vừa vặn theo giới tính và dáng vai chủ thể)
   - **Áo khác tuỳ chọn** (người dùng tự mô tả)
3. **Mức độ Retouch** *(luôn dùng ánh sáng beauty studio mềm dịu, giảm contrast gắt ở nếp nhăn, đồng đều sắc da mặt & cổ; mặc định làm đều nhẹ chân tóc bạc/nhuộm hở, tháo dây chuyền khi thay sơ mi trắng, làm sạch nám/tàn nhang nhưng giữ nốt ruồi nhận dạng; **tuyệt đối KHÔNG thêm mi giả / nối mi / chuốt mi dày dài hoặc trang điểm mắt nặng ở mọi preset trừ khi người dùng yêu cầu rõ**; kèm ghi chú thêm nếu có như khử chói kính, trắng răng nhẹ...)*:
   - **Tự nhiên** (nhẹ — ưu tiên hồ sơ/hộ chiếu khắt khe: sáng đều, giảm ~35–40% thâm mắt, giữ tối đa nét gốc)
   - **Chuẩn Studio** *(Mặc định)* (da sáng mịn trắng hồng nhẹ, mờ ~65–75% khuyết điểm & bọng mắt, làm mềm ~45–50% nếp nhăn gắt, tươi môi nhẹ, dọn tóc con & đều nhẹ chân tóc)
   - **Kỹ lưỡng** (chuẩn làm đẹp tiệm ảnh VN cho hồ sơ/CV: da sáng mịn trắng hồng rõ rệt mặt & cổ, làm sạch 85–95% nám/tàn nhang/đốm nâu, giảm ~75–85% bọng mắt & mềm ~60–70% nếp nhăn nhưng vẫn giữ 100% nhận diện và kết cấu da thật)

### Sau khi hoàn tất Giai đoạn 1 — Điểm dừng duyệt & Giai đoạn 1.5 (`idphoto_smoothskin`)
- **DỪNG LẠI** sau khi xuất xong file/folder `*_retouch` (đã đối chiếu đảm bảo **không bị crop/zoom** so với ảnh gốc).
- Hiển thị link các file `*_retouch.jpg` + thông số kỹ thuật, đồng thời **gọi ngay `ask_question`** với 3 nút bấm *(có sẵn `Other` nếu muốn ghi chú chỉnh lại Retouch)*:
  - `Duyệt → Xem preview Làm mịn da (GĐ1.5) (Recommended)`
  - `Duyệt → Bỏ qua làm mịn da, Crop ngay (GĐ2)`
  - `Dừng tại đây (chỉ giữ ảnh Retouch)`
- Khi chọn GĐ1.5 (`idphoto_smoothskin`), chạy `smooth_skin.py --mode preview` tạo ảnh preview 2×2 zoom cận mặt 4 mức (**Không / Nhẹ / Vừa *(Recommended — ~60% vân da)* / Mạnh *(~48% vân da)***) rồi gọi `ask_question` để người dùng chọn:
  - Nếu chọn `Nhẹ` / `Vừa` / `Mạnh` → xuất `tengoc_retouch_smoothskin.jpg` (hoặc `TenFolder_retouch_smoothskin/`) và **dùng chính file/folder này** sang GĐ2 (`idphoto-crop`) & GĐ3 (`idphoto-print-sheet`).
  - Nếu chọn `Không` → không tạo thêm file, dùng nguyên `*_retouch` sang GĐ2 (`idphoto-crop`).
- Sau đó gọi `ask_question` (`is_multi_select: true`) để chọn **1 hoặc nhiều kích thước crop** (kèm lựa chọn `Dừng tại đây`) cho Giai đoạn 2.

### Sau khi hoàn tất Giai đoạn 2 (Crop — Tự động định vị local siêu nhanh + Preview 3 khung)
- Chạy trực tiếp `crop_idphoto.py --mode preview` (OpenCV cục bộ `< 0.5s`, **không** tự đoán tọa độ bằng nhiều vòng lặp chậm) để hiển thị ảnh preview ngang **3 khung** (`75% / 70% / 65%` với `4x6_hc`; **`Mặc định / -10% / +10%`** — có kẹp an toàn trong dải hợp lệ Visa Mỹ/EU — với tất cả các cỡ còn lại) + gọi `ask_question` cho người dùng chọn → chạy `crop_idphoto.py --mode crop --variant <1|2|3>` xuất file sạch trong 1 lệnh.
- Báo cáo thông số từ JSON của script (`px`, `cm`, `DPI`, `sRGB`, cảnh báo điều kiện Hộ chiếu VN / Schengen nếu có) và **gọi ngay `ask_question`** để chuyển sang GĐ3 (`idphoto-print-sheet`) mà không bắt gõ chat:
  - Với **file đơn** (chưa có `<số>tam`): gộp 1 bước gồm `Xếp sheet — 4 tấm (Recommended)`, `Xếp sheet — 8 tấm`, `Xếp đầy 1 tờ (tự chọn khổ in)`, `Crop thêm kích thước khác`, `Dừng tại đây (hoàn tất)` *(+ `Other` để nhập số tấm khác)*.
  - Với **thư mục** (hoặc file đã có `<số>tam`): `So sánh 6 phương án xếp khổ in (GĐ3) (Recommended)`, `Crop thêm kích thước khác`, `Dừng tại đây (hoàn tất)`.

## 4. Bảng quy chuẩn kích thước & DPI (Giai đoạn 2)
- **`2x3`**: **`2.0 × 3.0 cm @ 900 DPI`** → **`709 × 1063 px`** *(siêu nét cho khổ nhỏ; khi ráp sheet GĐ3 tự quy đổi đúng `2.0×3.0 cm` trên khổ `300 DPI`)*
- **`5x5`** (Visa Mỹ — 2×2 inch): **`5.08 × 5.08 cm @ 300 DPI`** → **`600 × 600 px`**
- **Tất cả các kích thước khác**: **`600 DPI`** (`px = round(cm / 2.54 × 600)`):

| Tên kích thước | Kích thước vật lý (cm) | DPI | Kích thước pixel (W × H) | Ghi chú chuẩn |
| :--- | :--- | :---: | :---: | :--- |
| **`2x3`** | **`2.0 × 3.0 cm`** | **900** | **`709 × 1063 px`** | **Ảnh thẻ 2×3 VN (`900 DPI`)** |
| `3x4` | `3.0 × 4.0 cm` | 600 | `709 × 945 px` | Ảnh thẻ 3×4 VN |
| `4x6` | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | Ảnh thẻ 4×6 hồ sơ VN |
| **`4x6_hc`** | **`4.0 × 6.0 cm`** | **600** | **`945 × 1417 px`** | **Hộ chiếu Việt Nam**: diện tích 2D đầu+mặt `75%` (preview `75% / 70% / 65%`), mắt tỉ lệ `2:3` (`40%` từ mép trên), nền trắng `#ffffff`, nhìn thẳng, lộ 2 vành tai, đầu trần, không kính |
| `3.5x4.5` | `3.5 × 4.5 cm` | 600 | `827 × 1063 px` | Visa Châu Âu / Schengen (`34.5 mm` đầu / `3.0 mm` lề trên) |
| `5x5` | `5.08 × 5.08 cm` | **300** | **`600 × 600 px`** | **Visa Mỹ (`2×2 in @ 300 DPI`)**: đầu `1.29 in` (`64.5%`, dải `50–69%`), mắt từ đáy `1.18 in` (`59%`, dải `56–69%`), nền trắng/trắng ngà, không kính; giữ `quality=100` nếu `≤ 240 KB` (tự hạ nhẹ chỉ khi vượt `240 KB` để nộp DS-160) |
| Tuỳ chọn `RxC` | `R × C cm` | 600 | `round(R/2.54*600) × round(C/2.54*600)` | Tỉ lệ tuỳ chọn theo cm |

## 5. Bảng khổ giấy in chuẩn & tối ưu chi phí (Giai đoạn 3 — Print Sheet)
- **Màu nền & căn lề Print Sheet bắt buộc**: Nền **`#CCCCCC`** (xám trung tính giúp dễ thấy mép cắt khi ảnh thẻ dùng phông trắng), **căn giữa mặc định (`center=True`)** khối ảnh trên từng tờ in để viền cân đối đều các bên.
- **Chuẩn xuất Print Sheet**: luôn xuất sheet ở **`300 DPI`** (tự tính **kích thước vật lý `cm` từ `pixel / DPI_file × 2.54`** rồi resample về đúng kích thước vật lý trên sheet `300 DPI`, **không** dùng kích thước pixel gốc của file — VD `2x3 @ 900 DPI` → `2.0×3.0 cm` @ 300 DPI, `3.5x4.5 @ 600 DPI` → `3.5×4.5 cm` @ 300 DPI), **Baseline JPEG (`progressive=False`)**, `quality=100`, `subsampling=0`, `sRGB ICC` (Relative Colorimetric + BPC).
- **5 khổ giấy in chuẩn (cm) & giá mặc định**:
  - `9x12.7` (`2.700đ/tờ`) · `10x15` (`3.200đ/tờ`) · `11x15` (`3.200đ/tờ`) · `12.7x18` (`3.700đ/tờ`) · `15x21` (`4.800đ/tờ`)
- **Quy trình 2 bước bắt buộc**: Luôn chạy `--mode plan` so sánh **6 phương án** (5 khổ đơn + `hybrid` phối tối ưu) và hỗ trợ thẻ `<số>tam` / `0tam` trong tên file → **gọi `ask_question`** liệt kê các phương án (phương án rẻ nhất đặt `(Recommended)`, kèm `Huỷ / Dừng tại đây` + `Other`) → mới xuất file ngang hàng `_sheet_<khogiay>` (tự tăng `_2`, `_3`... chống ghi đè). Với 1 file đơn chưa có `<số>tam`, hỏi số tấm bằng `ask_question` (4 tấm / 8 tấm / xếp đầy 1 tờ / Other).

## 6. Nguyên tắc bảo toàn nhận diện (Identity Preservation)
- Tuyệt đối giữ nguyên **100% đặc điểm nhận dạng khuôn mặt** của chủ thể: cấu trúc xương mặt, dáng mắt/mũi/miệng/tai, khoảng cách ngũ quan, nốt ruồi/đặc điểm cố định và độ tuổi tự nhiên.
- Không làm da bệt nhựa/giả AI; luôn giữ vân da tự nhiên.

## 7. Skills chuyên biệt của dự án
Luôn đọc và áp dụng đúng skill tương ứng trong `.agents/skills/`:
- **Giai đoạn 1 (Retouch + Phông + Áo — tuyệt đối không crop)**: `idphoto-retouch`
- **Giai đoạn 1.5 (Làm mịn da chuẩn studio kèm preview 2×2 4 mức)**: `idphoto_smoothskin`
- **Giai đoạn 2 (Crop ảnh thẻ theo cm & DPI)**: `idphoto-crop`
- **Giai đoạn 3 (Xếp khổ giấy in nền `#CCCCCC`)**: `idphoto-print-sheet`
