---
name: idphoto-retouch
description: >-
  Stage 1 of IDPhoto_Engine: fast smart sRGB staging (zero image read_file), 3 retouch presets or
  modular 4-group Customize + backdrop/outfit editing via image-generator preserving wide framing,
  and native-resolution export (tengoc_retouch[_N].jpg).
---

# Stage 1: ID Photo Retouch (`idphoto-retouch`)

Xử lý **GĐ1**: chuẩn bị `sRGB`, chọn cấu hình (3 preset nhanh hoặc `Customize` 4 nhóm mô-đun — **không** gọi `read_file` đọc ảnh), retouch + đổi phông/áo qua `image-generator`, và lưu độ phân giải nguyên bản từ Nano Banana (không phóng to ngược, không crop) thành `tengoc_retouch.jpg`.

> **Express One-Shot**: Nếu prompt đã đủ lựa chọn (mặc định retouch `Chuẩn Studio` nếu bỏ trống) **VÀ** có `"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"` → bỏ qua mọi `ask_question`, chạy thẳng GĐ1 → GĐ2 (`--mode crop --variant 1`) → GĐ3 (nếu yêu cầu).

## Step 1: Collect Stage 1 Configuration (Only Ask Unspecified Items)

Gọi **1 lần `ask_question`** cho các mục **chưa nêu hoặc chưa ngầm định** (VD `"visa Mỹ"` / `"hộ chiếu vn"` / `"visa Châu Âu"` đã ngầm định `Phông trắng (#ffffff)`):

1. **Màu phông nền**:
   - `Phông trắng (#ffffff)` *(Recommended — trắng tinh hoàn toàn 255, 255, 255 do Nano Banana xử lý)*
   - `Phông xanh (#04a5d3)`
   - `Giữ nguyên nền gốc (chỉ làm sạch/đều ánh sáng)`
   - *(Màu hex tuỳ chọn qua `Other`)*
2. **Trang phục** *(3 lựa chọn)*:
   - `Áo sơ mi trắng` *(Recommended nếu áo thường ngày)*
   - `Giữ nguyên áo gốc`
   - `Áo khác tuỳ chọn (nhập mô tả ở Other)`
3. **Mức độ Retouch** *(4 hướng độc lập ngang hàng)*:
   - `Chuẩn Studio (Mặc định)` *(Recommended)*
   - `Kỹ lưỡng (chỉn chu cho hồ sơ/CV)`
   - `Tự nhiên (nhẹ — hợp hộ chiếu/visa)`
   - `Customize (Tuỳ chỉnh chi tiết 4 nhóm ở bước tiếp theo)`
   - *(Ghi chú thêm qua `Other`: khử chói kính, trắng răng nhẹ, xoá mụn...)*

**Phân nhánh 4 hướng độc lập**:
- **Hướng 1 (`Chuẩn Studio`) · Hướng 2 (`Kỹ lưỡng`) · Hướng 3 (`Tự nhiên`)**: chạy thẳng sang Step 2 → Step 3 bằng prompt trọn gói tương ứng (không mở hộp phụ).
- **Hướng 4 (`Customize`)**: nhảy sang **Step 1b** (1 hộp duyệt phụ 4 nhóm độc lập) và lắp prompt riêng từ 4 nhóm đó (không trộn với prompt trọn gói của 3 hướng trên).
- **Chạy tắt**: Nếu prompt đầu đã nêu sẵn `"customize"` cùng phông & áo → nhảy thẳng vào hộp **Step 1b** luôn (không hỏi lại Step 1).

Nếu input là **folder**, áp dụng chung cho toàn bộ ảnh trừ khi người dùng chỉ định riêng.

### Step 1b: Hộp duyệt `Customize` (CHỈ gọi khi người dùng chọn `Customize`)

Gọi **1 hộp `ask_question` duy nhất** gồm 4 nhóm sau:

1. **Mức nền da** *(`is_multi_select: false`)*:
   - `Studio — da sáng mịn, trắng hồng nhẹ, còn vân da tự nhiên (Recommended)`
   - `Tự nhiên — cân sáng/màu nhẹ, giữ nguyên vân da`
   - `Kỹ lưỡng — da trắng hồng mịn rõ, làm đều sắc tố mạnh`
   - `Không chỉnh — giữ nguyên nền da gốc (chỉ cân sáng & cân bằng trắng)`
2. **Chi tiết khuôn mặt** *(`is_multi_select: true`)*:
   - `Xoá mụn, thâm & tàn nhang (giữ nốt ruồi nhận diện)`
   - `Giảm bọng mắt & quầng thâm`
   - `Làm mềm nếp nhăn (trán, đuôi mắt, rãnh cười, cổ)`
   - `Làm sáng mắt & hồng môi nhẹ tự nhiên`
   - `Làm trắng răng nhẹ tự nhiên`
   - `Không chỉnh thêm (giữ nguyên)`
3. **Tóc & Tư thế** *(`is_multi_select: true`)*:
   - `Dọn gọn tóc con bay`
   - `Phủ chân tóc bạc / nhạt màu ở đỉnh & mái`
   - `Nắn thẳng nhẹ đầu & vai bị nghiêng`
   - `Gọn tóc mái lộ rõ trán & lông mày`
   - `Không chỉnh nhóm này`
4. **Kính mắt, Phụ kiện & Cổ áo** *(`is_multi_select: true`)*:
   - `Khử chói / phản chiếu trên tròng kính`
   - `Gỡ kính mắt hoàn toàn (hợp Hộ chiếu VN / Visa Mỹ)`
   - `Xoá dây chuyền / khuyên tai / phụ kiện cổ`
   - `Cài kín toàn bộ nút áo (kể cả nút cổ trên cùng)`
   - `Giữ nguyên mặc định`

## Step 2: Prepare sRGB Inputs (Zero `read_file`)

Chạy [prep_srgb.py](./scripts/prep_srgb.py) (tạo staging tương đối trong workspace `.tmp_staging/<job_name>` để `image-generator` đọc được ngay; script cũng tự dọn các job cũ hơn `24h`; trên Windows thay `.venv/bin/python` bằng `.venv\Scripts\python.exe`):

```bash
.venv/bin/python .agents/skills/idphoto-retouch/scripts/prep_srgb.py \
  --input "/path/to/input_file_or_folder" \
  --work-dir ".tmp_staging/<job_name>"
```

Script tự bỏ qua giải mã với JPEG `sRGB <= 2 MB` đúng chiều EXIF, tự thu gọn ảnh `> 2 MB` về cạnh dài tối đa `2048 px` trước khi chuyển ICC `sRGB`, và xuất `<work-dir>/manifest.json`.

> **Quy tắc Zero `read_file`**: **KHÔNG** gọi `read_file` mở ảnh đầu vào ở Step 2 hay ảnh kết quả ở Step 5 (kể cả Express One-Shot). Nano Banana tự quan sát trực tiếp ảnh gốc qua đường dẫn `staged_srgb_path`; chỉ dùng `read_file` khi người dùng chủ động yêu cầu soi lỗi một ảnh cụ thể.

## Step 3: Retouch with `image-generator` Subagent

Với mỗi ảnh trong `manifest.json`, gọi `image-generator` (folder nhiều ảnh: chạy theo lô 2–3 subagent song song) và **luôn ghép đủ 5 khối prompt dưới đây**:

1. **Identity & STRICT Full-Frame Anti-Crop Lock (Non-Negotiable)**:
   - *"Edit the provided reference portrait photo directly. Preserve 100% of the subject's exact facial identity, bone structure, exact eye/eyebrow/nose/mouth/ear shapes, facial proportions, distinctive permanent identity moles/birthmarks, hairstyle shape, and authentic likeness. CRITICAL FRAMING RULE: Preserve 100% of the exact original wide camera framing, camera distance, zoom level, head-to-frame proportion, full empty headroom above the hair, and full shoulders/arms/chest/torso visible in the input photo. DO NOT zoom in, DO NOT crop tighter, and DO NOT reframe into a close-up passport/ID headshot — keep all original margins wide and uncropped so the photo can later be cropped into multiple aspect ratios."*
2. **Global Vietnamese Studio Lighting, Anti-Harsh-Contrast & Natural-Lashes Rule (Always Include in ALL Presets)**:
   - *"Use soft, diffused frontal studio beauty lighting with LOW harsh micro-contrast on skin folds and wrinkles (NEVER apply gritty clarity/high-contrast sharpening that accentuates creases or pores). Match brightness and skin tone seamlessly across both the face and neck. CRITICAL EYE/LASH RULE: Keep the subject's exact natural eyelashes and eye makeup from the original photo — NEVER add false eyelashes, lash extensions, thick/long mascara, or heavy eyeliner in any preset unless explicitly requested."*
3. **Retouch Block (4 hướng độc lập — chọn đúng 1 hướng, KHÔNG trộn lẫn)**:
   - **Hướng 1 — `Chuẩn Studio` *(trọn gói mặc định)***:
     - *"Apply clean, flattering Vietnamese photo-studio retouching: soft diffused beauty lighting, smooth and brighten the complexion cleanly to a luminous, natural light rosy-ivory tone ('sáng mịn trắng hồng nhẹ') matched evenly across face and neck while preserving fine realistic skin texture (never plastic or waxy); fade temporary blemishes, oil shine, freckles, and uneven pigmentation by ~65–75% (while keeping distinctive identity moles intact); soften under-eye bags and dark circles by ~65–70%; softly lift dark contrast in forehead, eye-corner, nasolabial, and neck lines by ~45–50%; brighten eyes subtly; add a gentle natural healthy rosy lip tint; neatly tidy stray flyaway hairs; subtly blend exposed pale/gray roots at the crown/front hairline into the main hair color (unless the subject has naturally uniform gray/white hair); and straighten minor head/shoulder tilt if needed."*
   - **Hướng 2 — `Kỹ lưỡng` *(trọn gói hồ sơ / CV)***:
     - *"Apply polished high-end Vietnamese beauty-studio retouching (soft frequency-separation look) while keeping 100% authentic likeness and subtle natural skin realism (never cartoonish): brighten and shift the complexion noticeably fairer, fresher, and more luminous with a healthy rosy-ivory/rosy-pink studio tone ('da sáng mịn, trắng hồng') seamlessly matched across both face and neck (removing dull yellowish/tan cast); cleanly remove 85–95% of freckles, melasma patches, dark spots, and blemishes on cheeks/forehead/temples (still preserving clear distinctive identity moles); reduce under-eye bags, puffiness, and dark circles by ~75–85%; smoothly soften harsh forehead, nasolabial, and neck wrinkles by ~60–70% for a genuinely rested, radiant, flattering look; keep eyes crisp and bright; add a fresh flattering rosy-pink lip tint; neatly tidy stray hairs and blend exposed pale/gray hairline roots cleanly into the main hair tone."*
   - **Hướng 3 — `Tự nhiên` *(trọn gói hộ chiếu / visa khắt khe)***:
     - *"Apply subtle, realistic ID-photo retouching suitable for strict passport/visa standards: gentle balanced studio exposure and neutral white-balance correction, clean even natural skin tone across face and neck, light temporary blemish and oil-shine reduction while fully preserving real skin texture and pores, soft lifting of harsh shadows inside under-eye areas (~35–40%), and clean tidy stray flyaway hairs."*
   - Với cả 3 hướng trọn gói (Hướng 1–3), luôn nối thêm: *"If the subject wears eyeglasses, cleanly reduce harsh lens glare while keeping the glasses and natural eyes intact."*
   - **Hướng 4 — `Customize` *(Mô-đun độc lập — KHÔNG dùng prompt trọn gói của Hướng 1–3; tích mục nào mới ghép câu lệnh tương ứng, không tích giữ tự nhiên như ảnh gốc)***:
     - *Nhóm 1 — Mức nền da (chỉ xử lý nền da & ánh sáng mặt-cổ, không tự ý thêm hiệu ứng của nhóm 2–4)*:
       - `Studio`: *"Smooth and brighten the complexion cleanly to a luminous, natural light rosy-ivory tone ('sáng mịn trắng hồng nhẹ') matched evenly across face and neck while preserving fine realistic skin texture (never plastic or waxy)."*
       - `Tự nhiên`: *"Apply gentle balanced studio exposure, neutral white-balance, and clean even natural skin tone across face and neck while fully preserving real skin texture and pores."*
       - `Kỹ lưỡng`: *"Brighten and shift the complexion noticeably fairer, fresher, and more luminous with a healthy rosy-ivory/rosy-pink studio tone ('da sáng mịn, trắng hồng') seamlessly matched across face and neck, removing dull yellowish/tan cast while keeping subtle realistic skin texture."*
       - `Không chỉnh`: *"Keep the subject's original skin texture and tone completely intact, only correcting overall exposure and neutral white balance."*
     - *Nhóm 2 — Chi tiết khuôn mặt (chỉ ghép mục được tích)*:
       - `Xoá mụn, thâm & tàn nhang`: *"Cleanly remove temporary blemishes, oil shine, freckles, and dark spots while strictly preserving distinctive permanent identity moles."*
       - `Giảm bọng mắt & quầng thâm`: *"Soften under-eye bags, puffiness, and dark circles naturally (~65–75%)."*
       - `Làm mềm nếp nhăn`: *"Softly lift harsh contrast in forehead, eye-corner, nasolabial, and neck lines (~50–60%) for a naturally rested look."*
       - `Làm sáng mắt & hồng môi`: *"Brighten eyes subtly and add a gentle natural healthy rosy lip tint."*
       - `Làm trắng răng nhẹ`: *"Apply very subtle natural teeth brightening."*
     - *Nhóm 3 — Tóc & Tư thế (chỉ ghép mục được tích)*:
       - `Dọn gọn tóc con bay`: *"Neatly tidy stray flyaway hairs."*
       - `Phủ chân tóc bạc / nhạt màu`: *"Subtly blend exposed pale/gray roots at the crown and front hairline into the main hair color."*
       - `Nắn thẳng nhẹ đầu & vai`: *"Subtly straighten minor head and shoulder tilt to level posture."*
       - `Gọn tóc mái lộ rõ trán & lông mày`: *"Neatly tidy forehead bangs so the eyes and eyebrows are clearly visible."*
     - *Nhóm 4 — Kính mắt, Phụ kiện & Cổ áo (chỉ ghép mục được tích)*:
       - `Khử chói tròng kính`: *"Cleanly remove harsh eyeglass lens glare/reflections while keeping the frames and natural eyes clearly visible behind the lenses."*
       - `Gỡ kính mắt hoàn toàn`: *"Cleanly remove the eyeglasses completely and reconstruct natural, authentic eyes, eyebrows, nose bridge, and skin underneath matching the subject's exact likeness."*
       - `Xoá dây chuyền / khuyên tai`: *"Cleanly remove necklaces, pendants, and earrings for a neat studio portrait look."*
       - `Cài kín toàn bộ nút áo`: Ghi đè quy tắc cổ áo ở Block 5 thành *"Button ALL shirt buttons neatly and firmly all the way up including the very top collar button."*
   - Kèm thêm ghi chú riêng của khách ở `Other` (nếu có).
4. **Backdrop Block**:
   - `#ffffff`: *"Replace the background with a completely pure, evenly lit solid white studio portrait backdrop matching exact hex #ffffff (RGB 255, 255, 255) with zero gray cast, no wall shadows, and soft natural fine hair-edge blending (no harsh cutout edges). If the subject wears a white shirt, preserve gentle natural fabric shading and subtle shoulder/collar edge definition so the white shirt remains cleanly distinguishable against the pure #ffffff white background."*
   - `#04a5d3`: *"Replace the background with a clean, evenly lit studio blue portrait backdrop closely matching hex #04a5d3, with soft natural studio lighting and realistic fine hair-edge blending (no harsh cutout edges)."*
   - Custom `#RRGGBB`: *"Replace the background with a clean, evenly lit studio portrait backdrop closely matching hex #RRGGBB, with soft natural studio lighting and realistic fine hair-edge blending."*
   - Giữ nguyên nền: *"Keep the original background intact, only cleaning up distracting marks/seams and evening out harsh shadows naturally."*
5. **Outfit & Accessory Block** *(tôn trọng tuỳ chọn ghi đè từ Nhóm 4 của `Customize` nếu có)*:
   - Giữ nguyên áo: *"Keep the subject's original clothing (and accessories/necklaces if any, unless removed by Customize Group 4) completely intact, only neatening harsh fabric wrinkles and aligning the collar cleanly under soft studio lighting."*
   - `Áo sơ mi trắng`: *"Completely replace the subject's top with a crisp, neat, well-fitting classic white collared button-up dress shirt tailored to the subject's gender (classic structured men's dress shirt vs elegant feminine collared white shirt with neat sleeves covering upper arms). STRICT COLLAR & BUTTON RULE: Button the shirt neatly and firmly all the way up through the second button right at the base of the throat/collarbone, leaving ONLY the single very top collar button very slightly unbuttoned to form a tiny, tidy, formal, modest opening at the base of the neck — NEVER unbutton the second button, NEVER create a wide/deep V-neck, and NEVER expose the upper chest (unless 'Cài kín toàn bộ nút áo' was selected or the user explicitly requests all buttons closed including the top collar button). Cleanly remove distracting necklaces/pendants for a neat studio portrait look. Match the subject's exact shoulder frame, neck proportions, torso framing, and soft studio lighting naturally with realistic fabric texture and shading."*
   - Áo tuỳ chọn: mô tả đúng yêu cầu với ánh sáng studio tự nhiên và cổ/vai vừa vặn.

### Refining Stage 1 (`_retouch_2`, `_retouch_3`...)
- Khi sửa thêm sau khi xem `v1`, `finalize_retouch.py` tự lưu thành `tengoc_retouch_2.jpg`, `tengoc_retouch_3.jpg`... không ghi đè bản trước.
- Nếu phông, áo, tóc và nhận dạng của `v1` đã đạt, chỉ cần tăng/giảm độ mịn sáng da → stage `v1` vào `.tmp_staging/` và tinh chỉnh trực tiếp từ `v1`.
- Nếu bị lệch nhận dạng, dáng áo hoặc lỗi tóc/ánh sáng lớn → tạo lại từ `staged_srgb_path` gốc.

## Step 4: Finalize Output (`finalize_retouch.py`)

Chạy [finalize_retouch.py](./scripts/finalize_retouch.py) để lưu đúng độ phân giải gốc của Nano Banana (giới hạn trần `2400 px`, tự tăng `_2`, `_3` nếu file đích đã tồn tại, chuẩn `sRGB` Baseline JPEG `quality=100`, `subsampling=0`):

```bash
# macOS/Linux (Windows dùng .venv\Scripts\python.exe):
.venv/bin/python .agents/skills/idphoto-retouch/scripts/finalize_retouch.py \
  --ai-image "<ai_generated_image_path>" \
  --target-output "/path/to/tengoc_retouch.jpg" \
  --width <original_width> \
  --height <original_height> \
  --dpi <original_dpi_or_300>
```

**Dọn `.tmp_staging` an toàn (KHÔNG chạy `rm -rf` thủ công)**:
- Ở **Express One-Shot** (hoặc ảnh cuối của folder): truyền kèm `--cleanup-staging ".tmp_staging/<job_name>"` ngay trong lệnh `finalize_retouch.py` trên.
- Ở **Chế độ Mặc định**: sau khi người dùng duyệt GĐ1 ở Step 5, chạy độc lập:
```bash
.venv/bin/python .agents/skills/idphoto-retouch/scripts/finalize_retouch.py --cleanup-staging
```

## Step 5: Approval Checkpoint (Zero `read_file`)

1. Xác nhận thông số đầu ra (`width × height`, `DPI`, `sRGB`) trực tiếp từ JSON/log của `finalize_retouch.py` (**KHÔNG** gọi `read_file` mở ảnh — kể cả ở Express One-Shot).
2. **Express One-Shot** → chuyển thẳng sang **GĐ2 (`idphoto-crop --mode crop --variant 1`)** (và GĐ3 nếu có yêu cầu).
3. **Chế độ Mặc định** → copy file sang `<artifact_dir>/retouch_preview_v<N>.jpg`, **xuất chữ Markdown hiển thị `![Kết quả Retouch](<artifact_dir>/retouch_preview_v<N>.jpg)` + link `[<ten_file>](file:///...)` + kích thước xác nhận từ JSON ngay phía trên** và gọi `ask_question` trong cùng lượt để người dùng tự duyệt trực quan:
   - **Case A — Prompt ĐÃ nêu sẵn cỡ ảnh Crop** *(không hỏi lại cỡ ảnh)*:
     - `Duyệt bản hiện tại (*_retouch[_N].jpg) → sang Crop <size> (Recommended)`
     - *(Nếu `N >= 2`, liệt kê thêm các bản trước để chọn lại nếu muốn)*
     - `Dừng tại đây (chỉ giữ ảnh Retouch)`
     - *(Gõ ghi chú chỉnh sửa vào `Other` để tạo bản `_retouch_<N+1>.jpg`)*
   - **Case B — Prompt CHƯA nêu cỡ ảnh Crop** (`is_multi_select: true`):
     - `Duyệt → Crop 3x4 (3×4 cm @ 600 DPI) (Recommended)`
     - `Duyệt → Crop 4x6 (Ảnh thẻ 4×6 cm thường @ 600 DPI)`
     - `Duyệt → Crop 4x6_hc (Hộ chiếu VN 4×6 @ 600 DPI — mặt 75%, nền #ffffff)`
     - `Duyệt → Crop 2x3 (2×3 cm @ 900 DPI)`
     - `Duyệt → Crop 3.5x4.5 (Visa Châu Âu @ 600 DPI)`
     - `Duyệt → Crop 5x5 (Visa Mỹ 2×2 in @ 300 DPI, ≤ 240 KB)`
     - `Dừng tại đây (chỉ giữ ảnh Retouch)`
   - Truyền đúng đường dẫn bản retouch được duyệt (VD `tengoc_retouch_2.jpg`) sang GĐ2 để giữ nguyên hậu tố phiên bản.
