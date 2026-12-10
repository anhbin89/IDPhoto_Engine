# Quy chuẩn ảnh Visa Châu Âu / Schengen (`35 × 45 mm` — theo Visafoto / ICAO)

Nguồn tham chiếu: `https://vi.visafoto.com/eu-visa-photo` (chuẩn sinh trắc học ICAO 9303 / Visa Schengen).

## 1. Thông số kích thước & căn khung chính xác (mm)

| Thông số | Giá trị mục tiêu (Visafoto) | Dải hợp lệ (Schengen / ICAO) | Tỉ lệ theo chiều cao `45 mm` | Pixel @ `600 DPI` (`827 × 1063 px`) |
| :--- | :---: | :---: | :---: | :---: |
| **Chiều rộng ảnh** | **`35.0 mm`** | `35.0 mm` | — | `827 px` |
| **Chiều cao ảnh** | **`45.0 mm`** | `45.0 mm` | `100%` | `1063 px` |
| **Chiều cao đầu (cằm → đỉnh tóc)** | **`34.5 mm`** | **`32.0 – 36.0 mm`** (`70% – 80%`) | **`76.67%`** | **`815 px`** (`756 – 850 px`) |
| **Lề trên (mép trên → đỉnh tóc)** | **`3.0 mm`** | `2.0 – 4.5 mm` | **`6.67%`** | **`71 px`** |
| **Vị trí đáy cằm (từ mép trên)** | **`37.5 mm`** | `35.0 – 39.0 mm` | **`83.33%`** | **`886 px`** |
| **Khoảng dưới cằm (cổ & vai trên)** | **`7.5 mm`** | `6.0 – 10.0 mm` | **`16.67%`** | **`177 px`** |
| **Trục giữa khuôn mặt (từ mép trái)** | **`17.5 mm`** | Chính giữa `50%` | — | **`413.5 px`** |
| **Độ nghiêng đầu (Eye Roll)** | **`0.0°`** | `< ±2°` | — | Hai mắt nằm ngang tuyệt đối |

## 2. Quy tắc đo cho trường hợp tóc dày / tóc dựng cao
- **Mặc định**: đo từ **đáy cằm** đến **đỉnh tóc** = **`34.5 mm`**, lề trên = **`3.0 mm`**.
- **Khi chủ thể có tóc bồng / tóc dựng quá cao** khiến chiều cao khuôn mặt (từ cằm đến đỉnh hộp sọ) có nguy cơ bị thu nhỏ dưới `32 mm`:
  - Ưu tiên giữ chiều cao phần đầu/hộp sọ nằm chắc chắn trong dải **`32–36 mm`**.
  - Cho phép đỉnh tóc dựng sát hơn một chút ở mức **`2.0–3.0 mm`** thay vì ép thu nhỏ khuôn mặt.

## 3. Quy trình kiểm chuẩn vòng lặp bằng `--verify-grid`
Khi crop cỡ `3.5x4.5`, luôn chạy kèm `--verify-grid <scratch_dir>` để xuất ảnh lưới kiểm chứng tạm thời (không ghi vào thư mục kết quả của người dùng):
1. Mở ảnh lưới tạm bằng `read_file`.
2. Đối chiếu trực quan 4 điểm:
   - **Đỉnh tóc** chạm đúng vạch xanh lá **`3.0 mm`** (`TOP 3.0mm`).
   - **Đáy cằm** chạm đúng vạch xanh lá **`37.5 mm`** (`CHIN 37.5mm / 34.5mm head`), nằm gọn giữa 2 vạch nét đứt vùng an toàn **`32–36 mm`**.
   - **Sống mũi & điểm giữa 2 mắt** trùng trục dọc **`17.5 mm`**.
   - **Hai đồng tử mắt** thẳng ngang (nếu hơi nghiêng thì truyền `--left-eye x,y --right-eye x,y` để xoay cân bằng tự động).
3. Nếu lệch quá `~1 mm`, hiệu chỉnh lại `--head-top`, `--chin-y`, `--center-x` và chạy lại cho đến khi khớp chính xác từng milimet.

## 4. Checklist cảnh báo rủi ro hồ sơ Schengen (Compliance Pre-Check)
Trong quá trình kiểm tra ảnh, **vẫn xuất ảnh bình thường** nhưng **cảnh báo rõ cho người dùng** nếu phát hiện bất kỳ rủi ro nào sau đây:
- **Phông nền**: không phải màu sáng đồng đều (trắng ngà `#fafafa` hoặc xám rất nhạt), ví dụ khách chọn phông xanh `#04a5d3` hoặc nền còn bóng đổ.
- **Kính mắt**: có phản chiếu/lóa ánh sáng trên tròng kính, tròng kính có màu, hoặc gọng kính che một phần mắt/lông mày *(khuyên chụp không đeo kính cho Visa Châu Âu)*.
- **Biểu cảm & tư thế**: cười hở răng, miệng không khép kín, nheo mắt, mặt xoay nghiêng không chính diện.
- **Tóc & phụ kiện**: tóc mái che mắt/lông mày, tai nghe, mũ (trừ lý do tôn giáo vẫn phải lộ rõ khuôn mặt từ cằm đến trán).
- **Chất lượng ảnh gốc**: độ phân giải ảnh gốc quá thấp hoặc mờ/nhòe rõ rệt.
