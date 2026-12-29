---
name: idphoto-retouch
description: >-
  Stage 1 of IDPhoto_Engine: fast smart sRGB staging (zero image read_file), 3 retouch presets or
  modular 4-group Customize assembled via build_prompt.py CLI, backdrop/outfit editing via
  image-generator preserving wide framing, and native-resolution export (tengoc_retouch[_N].jpg).
---

# Stage 1: ID Photo Retouch (`idphoto-retouch`)

Xử lý **GĐ1**: chuẩn bị `sRGB`, lắp prompt chuẩn bằng CLI `build_prompt.py` (**không** tự viết lại prompt dài, **không** gọi `read_file` đọc ảnh), retouch + đổi phông/áo qua `image-generator`, và lưu độ phân giải nguyên bản từ Nano Banana thành `tengoc_retouch[_N].jpg`.

> Mọi lệnh dưới đây dùng `.venv/bin/python` (macOS/Linux) hoặc `.venv\Scripts\python.exe` (Windows) trên **1 dòng** (không dùng dấu `\` nối dòng).

## Step 1: Collect Stage 1 Configuration (Only Ask Unspecified Items)

Gọi **1 lần `ask_question`** cho các mục **chưa nêu hoặc chưa ngầm định**:

1. **Màu phông nền**:
   - `Phông trắng (#ffffff)` *(Recommended — trắng tinh 255,255,255)*
   - `Phông xanh (#04a5d3)`
   - `Giữ nguyên nền gốc (chỉ làm sạch/đều ánh sáng)`
   - *(Mã hex `#RRGGBB` tuỳ chọn qua `Other`)*
2. **Trang phục** *(riêng `5x7_ca` Hộ chiếu Canada: nhắc ưu tiên áo tối màu/trung tính, tránh áo trắng tệp nền `#ffffff` theo IRCC)*:
   - `Áo sơ mi trắng` *(Recommended nếu áo thường ngày)*
   - `Giữ nguyên áo gốc`
   - `Áo khác tuỳ chọn (nhập mô tả ở Other)`
3. **Mức độ Retouch** *(4 hướng độc lập)*:
   - `Chuẩn Studio (Mặc định)` *(Recommended)* → `--preset studio`
   - `Kỹ lưỡng (chỉn chu cho hồ sơ/CV)` → `--preset thorough`
   - `Tự nhiên (nhẹ — hợp hộ chiếu/visa)` → `--preset natural`
   - `Customize (Tuỳ chỉnh chi tiết 4 nhóm ở bước tiếp theo)` → `--preset customize`

Nếu prompt đầu đã nêu sẵn `"customize"` cùng phông & áo → nhảy thẳng vào **Step 1b**. Folder áp dụng chung cho toàn bộ ảnh trừ khi người dùng chỉ định riêng.

### Step 1b: Hộp duyệt `Customize` (CHỈ gọi khi chọn `Customize`)

Gọi **1 hộp `ask_question` duy nhất** gồm 4 nhóm sau:

1. **Mức nền da** *(`is_multi_select: false`)*: `Studio (Recommended)` (`studio`) · `Tự nhiên` (`natural`) · `Kỹ lưỡng` (`thorough`) · `Không chỉnh` (`none`)
2. **Chi tiết khuôn mặt** *(`is_multi_select: true`)*: `Xoá mụn, thâm & tàn nhang` (`blemish`) · `Giảm bọng mắt & quầng thâm` (`eyebags`) · `Làm mềm nếp nhăn` (`wrinkles`) · `Làm sáng mắt & hồng môi` (`eyes_lips`) · `Làm trắng răng nhẹ` (`teeth`) · `Không chỉnh thêm`
3. **Tóc & Tư thế** *(`is_multi_select: true`)*: `Dọn gọn tóc con bay` (`flyaways`) · `Phủ chân tóc bạc / nhạt màu` (`roots`) · `Nắn thẳng nhẹ đầu & vai` (`posture`) · `Gọn tóc mái lộ rõ trán & lông mày` (`bangs`) · `Không chỉnh nhóm này`
4. **Kính mắt, Phụ kiện & Cổ áo** *(`is_multi_select: true`)*: `Khử chói tròng kính` (`deglare`) · `Gỡ kính mắt hoàn toàn` (`remove_glasses`) · `Xoá dây chuyền / khuyên tai` (`remove_jewelry`) · `Cài kín toàn bộ nút áo` (`button_all`) · `Giữ nguyên mặc định`

## Step 2: Prepare sRGB Inputs & Assemble Prompt (Zero `read_file`)

Chạy song song 2 lệnh nhẹ sau:

```bash
.venv/bin/python .agents/skills/idphoto-retouch/scripts/prep_srgb.py --input "/path/to/input" --work-dir ".tmp_staging/<job_name>"
.venv/bin/python .agents/skills/idphoto-retouch/scripts/build_prompt.py --preset studio --bg "#ffffff" --outfit white_shirt
```

Ví dụ nhánh `Customize`:
```bash
.venv/bin/python .agents/skills/idphoto-retouch/scripts/build_prompt.py --preset customize --bg "#ffffff" --outfit white_shirt --skin studio --face blemish,eyebags --hair flyaways --acc remove_glasses,button_all --notes "<ghi_chu_khach>"
```

- `prep_srgb.py` tự bypass giải mã/nén lại với mọi JPEG `sRGB` đúng chiều EXIF có cạnh dài `<= 2752 px` (bất kể dung lượng MB); chỉ hạ về `max_edge <= 2752 px` khi ảnh đầu vào vượt `2752 px` (lưu tạm `q=92, 4:2:0` khi bắt buộc convert/resize), tự convert trước khi resize với `CMYK/LAB/RGBA/LA`, tự tránh đụng tên khi trùng stem khác đuôi, tự tăng thư mục `TenFolder_retouch_2/` khi chạy lại cả folder *(dùng `--resume` để chạy tiếp vào `TenFolder_retouch/` và bỏ qua các ảnh đã có file output)*, tự dọn staging cũ `> 24h` và xuất `<work-dir>/manifest.json`.
- `build_prompt.py` (stdlib thuần, tức thì) xuất sẵn đủ **5 khối prompt chuẩn** (khóa nhận diện & khung rộng, ánh sáng studio/mi mắt tự nhiên, retouch, phông, áo/cổ áo).
- **Zero `read_file`**: KHÔNG gọi `read_file` mở ảnh đầu vào hay kết quả; chỉ dùng khi người dùng chủ động yêu cầu soi lỗi một ảnh cụ thể.

## Step 3: Retouch with `image-generator` Subagent

Với mỗi ảnh trong `manifest.json` (folder nhiều ảnh: chạy lô 2–3 subagent song song), truyền đúng chuỗi prompt từ `build_prompt.py` + `staged_srgb_path` cho `image-generator`.

**Tinh chỉnh (`_retouch_2`, `_retouch_3`...)**:
- Phông/áo/tóc/nhận diện đã đạt, chỉ muốn chỉnh độ sáng/mịn da → stage bản `v1` vào `.tmp_staging/` và tinh chỉnh tiếp từ `v1`.
- Lệch nhận dạng, dáng áo hoặc lỗi tóc/ánh sáng lớn → tạo lại từ `staged_srgb_path` gốc.

## Step 4: Finalize Output (+ Preview Copy in 1 Command)

```bash
.venv/bin/python .agents/skills/idphoto-retouch/scripts/finalize_retouch.py --ai-image "<ai_path>" --target-output "/path/to/tengoc_retouch.jpg" --width <orig_w> --height <orig_h> --dpi <orig_dpi_or_300> --preview-copy "<artifact_dir>/retouch_preview_v1.jpg"
```

- Tự giữ nguyên 100% độ phân giải native của Nano Banana (không ép trần `2400 px`, không phóng to ngược, không crop), tự tăng `_2, _3...` chống ghi đè, và copy sẵn preview qua `--preview-copy` (không cần lệnh `cp` rời).
- **Dọn `.tmp_staging`**: ở Express One-Shot (hoặc ảnh cuối của folder), gắn thêm `--cleanup-staging ".tmp_staging/<job_name>"` ngay trong lệnh trên; ở chế độ Mặc định có thể gọi độc lập `finalize_retouch.py --cleanup-staging` sau khi duyệt (hoặc để `prep_srgb.py` tự dọn sau 24h).

## Step 5: Approval Checkpoint (Zero `read_file`)

Đọc thông số từ JSON của `finalize_retouch.py`.
- **Express One-Shot** → sang thẳng **GĐ2 (`idphoto-crop --mode crop --variant 1`)** (và GĐ3 nếu có yêu cầu).
- **Chế độ Mặc định** → xuất Markdown `![Kết quả Retouch](<artifact_dir>/retouch_preview_v<N>.jpg)` + link `[<ten_file>](file:///...)` + kích thước từ JSON **ngay phía trên** `ask_question` trong cùng lượt:
  - **Đã nêu sẵn cỡ crop**: `Duyệt bản hiện tại (*_retouch[_N].jpg) → sang Crop <size> (Recommended)` · *(nếu `N >= 2`, liệt kê bản trước)* · `Dừng tại đây (chỉ giữ ảnh Retouch)` · *(gõ ghi chú vào `Other` để tạo bản `_<N+1>.jpg`)*.
  - **Chưa nêu cỡ crop** (`is_multi_select: true`): `Duyệt → Crop 3x4 (Recommended)` · `4x6` · `4x6_hc (Hộ chiếu VN)` · `4x6_online (DVC ≤500KB)` · `2x3` · `3.5x4.5 (EU/KR/AU/HC Nhật)` · `3.3x4.8 (Visa TQ)` · `4.5x4.5 (Visa Nhật)` · `5x5 (Visa Mỹ)` · `5x7_ca (Hộ chiếu Canada)` · `Dừng tại đây`.
  - Truyền đúng bản retouch được duyệt sang GĐ2.
