# Quy chuẩn ảnh Hộ chiếu Việt Nam (`4 × 6 cm @ 600 DPI` — preset `4x6_hc`)

Tham chiếu quy chuẩn ảnh nộp hồ sơ cấp hộ chiếu Việt Nam (Cổng Dịch vụ công Bộ Công an / Cục Quản lý xuất nhập cảnh).

## 1. Thông số kỹ thuật & căn khung

| Thông số | Quy chuẩn Hộ chiếu Việt Nam (`4x6_hc`) | Ghi chú kỹ thuật |
| :--- | :--- | :--- |
| **Kích thước vật lý** | **`4.0 × 6.0 cm`** (`40 × 60 mm`) | Tỉ lệ rộng : dài = `2 : 3` |
| **Độ phân giải (DPI)** | **`600 DPI`** | Xuất chính xác **`945 × 1417 px`** |
| **Diện tích khuôn mặt (2D)** | **Mặc định `75%`** *(kèm 3 mức preview: **`75%` · `70%` · `65%`**)* | Tính theo diện tích 2D thực vùng đầu+mặt (`W_head × H_head`) trên diện tích khung `4×6`, có bảo vệ không cắt 2 vành tai & đỉnh tóc |
| **Vị trí đường mắt** | **Mắt → mép trên ≈ `2/3` mắt → mép dưới** | Mắt nằm ở **`40.0%`** từ mép trên xuống (**`24.0 mm`** trên / **`36.0 mm`** dưới) |
| **Trục giữa & độ nghiêng** | Chính giữa **`20.0 mm`** (`50%`), **eye roll `0.0°`** | Tự cân bằng ngang 2 mắt bằng OpenCV cục bộ |
| **Phông nền** | **Trắng chuẩn `#fafafa`** (`RGB 250, 250, 250`) | Script tự chuẩn hóa mượt nền trắng sáng về chính xác `#fafafa` (bảo vệ viền tóc & áo sơ mi trắng); nếu ảnh nền màu sẽ giữ nguyên & cảnh báo |
| **Chuẩn lưu file** | **Baseline JPEG (`progressive=False`), `quality=100`, `subsampling=0`, `sRGB ICC`** | Tên file xuất: `*_4x6_hc.jpg` |

## 2. Ý nghĩa 3 mức Preview (`75%` / `70%` / `65%`)

Script `crop_idphoto.py --mode preview --sizes 4x6_hc` tạo **1 ảnh preview ngang gồm 3 khung** ngay trên máy (`< 0.5 giây`):
1. **`1. 75% (Mặc định)`**: Đúng sát ngưỡng `75%` diện tích đầu+mặt theo quy định Hộ chiếu VN (khung chặt, mắt ở mức `2:3`).
2. **`2. 70%`**: Rộng hơn nhẹ so với `75%`, tạo thêm chút khoảng thoáng cho tóc cao/vành tai mà vẫn nằm sát chuẩn ~70–75%.
3. **`3. 65%`**: Thoáng hơn cho trường hợp tóc bồng/khuôn mặt rộng muốn giữ nhiều vai cổ hơn hoặc tránh chạm sát mép trên.

## 3. Checklist kiểm tra điều kiện Hộ chiếu Việt Nam (Compliance Check)

Khi xuất `4x6_hc`, luôn kiểm tra và nhắc rõ cho người dùng nếu ảnh gốc còn vi phạm bất kỳ điều kiện nào sau đây *(vẫn xuất file bình thường trừ khi người dùng yêu cầu dừng)*:
- **Phông nền trắng `#fafafa`**: Cảnh báo ngay nếu ảnh đầu vào là nền màu (VD phông xanh `#04a5d3`) — cần retouch lại GĐ1 với phông trắng `#fafafa`.
- **Mặt nhìn thẳng**: Không quay nghiêng, không cúi/ngẩng quá mức, biểu cảm nghiêm túc tự nhiên.
- **Lộ rõ 2 vành tai**: Tóc không che khuất 2 vành tai; khung crop tuyệt đối không cắt mép tai.
- **Đầu để trần**: Không đội mũ, khăn trùm đầu (trừ lý do tôn giáo theo quy định).
- **Không đeo kính**: Hộ chiếu Việt Nam yêu cầu **không đeo kính** (kể cả kính không màu).
