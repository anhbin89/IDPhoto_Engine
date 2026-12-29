#!/usr/bin/env python3
"""
Cross-platform automated smoke test for IDPhoto_Engine (P0 + P1 + P2).
Runs entirely inside tempfile.TemporaryDirectory() and leaves zero files in the workspace.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = ROOT / ".agents" / "lib"
SHEET_DIR = ROOT / ".agents" / "skills" / "idphoto-print-sheet" / "scripts"
for _p in (str(LIB_DIR), str(SHEET_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import color_srgb  # noqa: E402
import image_io  # noqa: E402

PY = sys.executable
BUILD_PROMPT = ROOT / ".agents" / "skills" / "idphoto-retouch" / "scripts" / "build_prompt.py"
PREP_SRGB = ROOT / ".agents" / "skills" / "idphoto-retouch" / "scripts" / "prep_srgb.py"
FINALIZE = ROOT / ".agents" / "skills" / "idphoto-retouch" / "scripts" / "finalize_retouch.py"
CROP = ROOT / ".agents" / "skills" / "idphoto-crop" / "scripts" / "crop_idphoto.py"
SHEET = ROOT / ".agents" / "skills" / "idphoto-print-sheet" / "scripts" / "make_print_sheet.py"
YUNET_MODEL = ROOT / ".agents" / "skills" / "idphoto-crop" / "models" / "face_detection_yunet_2023mar.onnx"
FIXTURE_PORTRAIT = ROOT / "tests" / "fixtures" / "synthetic_portrait.jpg"


def run_cmd(args: list[str], cwd: Path = ROOT, expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [PY, *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if expect_ok and proc.returncode != 0:
        raise AssertionError(
            f"Command failed ({proc.returncode}): {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    if not expect_ok and proc.returncode == 0:
        raise AssertionError(
            f"Command unexpectedly succeeded: {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def make_synthetic_portrait(w: int = 1200, h: int = 1600, bg: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)
    cx = w // 2
    draw.ellipse((cx - 360, int(h * 0.62), cx + 360, int(h * 1.15)), fill=(238, 240, 245))
    draw.rectangle((cx - 75, int(h * 0.50), cx + 75, int(h * 0.66)), fill=(224, 186, 158))
    draw.ellipse((cx - 210, int(h * 0.14), cx + 210, int(h * 0.54)), fill=(35, 30, 28))
    draw.ellipse((cx - 175, int(h * 0.20), cx + 175, int(h * 0.56)), fill=(232, 195, 168))
    draw.ellipse((cx - 88, int(h * 0.34), cx - 36, int(h * 0.37)), fill=(30, 25, 25))
    draw.ellipse((cx + 36, int(h * 0.34), cx + 88, int(h * 0.37)), fill=(30, 25, 25))
    draw.arc((cx - 55, int(h * 0.44), cx + 55, int(h * 0.49)), start=10, end=170, fill=(165, 85, 80), width=5)
    return img


def check_jpeg_spec(path: Path, expected_size: tuple[int, int], expected_dpi: int) -> None:
    with Image.open(path) as im:
        assert im.format == "JPEG", f"{path}: expected JPEG, got {im.format}"
        assert im.size == expected_size, f"{path}: expected {expected_size}, got {im.size}"
        assert not im.info.get("progressive", False), f"{path}: must be Baseline JPEG"
        dpi = im.info.get("dpi")
        assert dpi and round(dpi[0]) == expected_dpi and round(dpi[1]) == expected_dpi, f"{path}: bad DPI {dpi}"
        icc = im.info.get("icc_profile")
        assert icc and color_srgb.is_standard_srgb_icc(icc), f"{path}: missing/non-sRGB ICC profile"


def test_lazy_import(tmp: Path) -> None:
    jpg = tmp / "lazy_test.jpg"
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(600, 800), jpg, dpi=(300, 300), quality=95)
    work = tmp / "staging_lazy"
    code = (
        "import sys, runpy; "
        f"sys.argv = [{str(PREP_SRGB)!r}, '--input', {str(jpg)!r}, '--work-dir', {str(work)!r}, '--stale-hours', '0']; "
        f"runpy.run_path({str(PREP_SRGB)!r}, run_name='__main__'); "
        "assert 'psd_tools' not in sys.modules, 'psd_tools eagerly imported!'; "
        "assert 'pillow_heif' not in sys.modules, 'pillow_heif eagerly imported!'; "
        "print('LAZY_OK')"
    )
    proc = run_cmd(["-c", code])
    assert "LAZY_OK" in proc.stdout, proc.stdout
    print("[PASS] lazy-import check (no psd_tools / pillow_heif on JPEG)")


def test_color_and_psd_dpi(tmp: Path) -> None:
    color_srgb._is_standard_srgb_icc_cached.cache_clear()
    icc = color_srgb.SRGB_ICC_BYTES
    assert color_srgb.is_standard_srgb_icc(icc) is True
    assert color_srgb.is_standard_srgb_icc(icc) is True
    info = color_srgb._is_standard_srgb_icc_cached.cache_info()
    assert info.hits >= 1, f"Expected cache hit, got {info}"

    # Multi-mode conversions
    base_rgb = Image.new("RGB", (64, 64), (120, 150, 180))
    cmyk = base_rgb.convert("CMYK")
    rgba = base_rgb.convert("RGBA")
    rgba.putalpha(128)
    pal = base_rgb.convert("P")
    i16 = Image.fromarray(np.full((64, 64), 32768, dtype=np.uint16))
    for mode_name, im in [("CMYK", cmyk), ("RGBA", rgba), ("P", pal), ("I;16", i16)]:
        out, _ = color_srgb.convert_to_srgb_rgb(im)
        assert out.mode == "RGB" and out.size == (64, 64), f"{mode_name} conversion failed"

    # Real non-sRGB ICC checks: LAB profile & synthetic RGB Display-P3 description profile
    lab_bytes = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()
    assert color_srgb.is_standard_srgb_icc(lab_bytes) is False, "LAB ICC must NOT match sRGB"
    lab_img = Image.new("LAB", (32, 32), (160, 130, 130))
    lab_out, _ = color_srgb.convert_to_srgb_rgb(lab_img, icc_bytes=lab_bytes)
    assert lab_out.mode == "RGB" and lab_out.size == (32, 32)

    srgb_bytes = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    p3_bytes = srgb_bytes.replace("sRGB".encode("utf-16-be"), "D-P3".encode("utf-16-be"))
    assert p3_bytes != srgb_bytes
    assert color_srgb.is_standard_srgb_icc(p3_bytes) is False, "Non-sRGB RGB ICC must NOT match sRGB"
    p3_out, p3_warn = color_srgb.convert_to_srgb_rgb(base_rgb, icc_bytes=p3_bytes)
    assert p3_out.mode == "RGB" and p3_warn is None

    # PSD fixed-point 16.16 DPI extraction
    image_io.init_image_backends()
    image_io._ensure_psd_backend()
    fake_res = SimpleNamespace(horizontal=600 * 65536, vertical=600 * 65536)
    fake_psd = SimpleNamespace(
        image_resources=SimpleNamespace(get_data=lambda rid: fake_res if rid == image_io._PSD_RESOURCE.RESOLUTION_INFO else None)
    )
    exact_dpi = image_io._extract_psd_dpi_exact(fake_psd)
    assert exact_dpi == (600.0, 600.0), f"Bad PSD fixed-point DPI: {exact_dpi}"
    print("[PASS] color/ICC cache, non-sRGB ICC (LAB + D-P3), multi-mode & PSD 600 DPI check")


def test_stage1(tmp: Path) -> None:
    # build_prompt.py presets
    for preset in ("studio", "thorough", "natural"):
        p = run_cmd([str(BUILD_PROMPT), "--preset", preset, "--bg", "#ffffff", "--outfit", "white_shirt", "--json"])
        data = json.loads(p.stdout)
        assert "NEVER add false eyelashes" in data["prompt"]
        assert "DO NOT zoom in" in data["prompt"]
        assert "ONLY the single very top collar button" in data["prompt"]
        assert "eyeglasses" in data["prompt"]
        assert "remove distracting necklaces/pendants" in data["prompt"].lower()

    # Customize WITHOUT remove_jewelry must NOT remove necklaces/jewelry on white_shirt
    p_cust_keep_j = run_cmd([
        str(BUILD_PROMPT),
        "--preset", "customize",
        "--bg", "#04a5d3",
        "--outfit", "white_shirt",
        "--skin", "natural",
        "--face", "blemish,eyebags",
        "--hair", "flyaways",
        "--acc", "remove_glasses,button_all",
        "--notes", "test note",
        "--json",
    ])
    cust_keep = json.loads(p_cust_keep_j.stdout)
    assert "Button ALL shirt buttons" in cust_keep["prompt"]
    assert "ONLY the single very top collar button" not in cust_keep["prompt"]
    assert "necklace" not in cust_keep["prompt"].lower(), "Customize without remove_jewelry must not strip jewelry"
    assert "#04a5d3" in cust_keep["prompt"]
    assert "test note" in cust_keep["prompt"]

    # Customize WITH remove_jewelry must mention jewelry removal exactly ONCE (no duplication)
    p_cust_rm_j = run_cmd([
        str(BUILD_PROMPT),
        "--preset", "customize",
        "--bg", "#ffffff",
        "--outfit", "white_shirt",
        "--skin", "studio",
        "--acc", "remove_jewelry",
        "--json",
    ])
    cust_rm = json.loads(p_cust_rm_j.stdout)
    assert cust_rm["prompt"].lower().count("necklace") == 1, f"Expected jewelry clause once, got: {cust_rm['prompt']}"

    # prep_srgb.py: bypass <=2752px (even >2MB), >2752px resize, RGBA <=2752px convert-only, same-stem collision
    folder = tmp / "s1_batch"
    folder.mkdir()
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(800, 1000), folder / "IMG_01.jpg", dpi=(300, 300), quality=90)
    heavy_noise = np.random.default_rng(7).integers(0, 255, (2600, 2000, 3), dtype=np.uint8)
    heavy_bypass_jpg = folder / "HEAVY_BYPASS.jpg"
    color_srgb.save_jpeg_srgb(Image.fromarray(heavy_noise, mode="RGB"), heavy_bypass_jpg, dpi=(300, 300), quality=100, subsampling=0)
    assert heavy_bypass_jpg.stat().st_size > 2 * 1024 * 1024
    big_light_jpg = folder / "LIGHT_HI_RES.jpg"
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(2400, 3200), big_light_jpg, dpi=(300, 300), quality=75, subsampling=2)
    assert big_light_jpg.stat().st_size < 2 * 1024 * 1024
    noise = np.random.default_rng(42).integers(0, 255, (2200, 2600, 4), dtype=np.uint8)
    noise[:, :, 3] = 255
    Image.fromarray(noise, mode="RGBA").save(folder / "IMG_01.png", format="PNG")

    work = ROOT / ".tmp_staging" / "smoke_test_job"
    p_prep = run_cmd([str(PREP_SRGB), "--input", str(folder), "--work-dir", str(work)])
    manifest = json.loads(p_prep.stdout)
    assert manifest["count"] == 4
    assert Path(manifest["output_root"]).name == "s1_batch_retouch"
    img01_targets = [Path(it["target_output_path"]).name for it in manifest["items"] if Path(it["original_path"]).stem == "IMG_01"]
    assert len(set(img01_targets)) == 2, f"Same-stem collision not avoided: {img01_targets}"
    by_name = {Path(it["original_path"]).name: it for it in manifest["items"]}
    assert by_name["IMG_01.jpg"]["fast_bypass_copy"] is True
    assert by_name["HEAVY_BYPASS.jpg"]["fast_bypass_copy"] is True
    assert by_name["HEAVY_BYPASS.jpg"]["resized_for_ai"] is False
    assert (by_name["HEAVY_BYPASS.jpg"]["staged_width"], by_name["HEAVY_BYPASS.jpg"]["staged_height"]) == (2000, 2600)
    assert by_name["LIGHT_HI_RES.jpg"]["fast_bypass_copy"] is False
    assert by_name["LIGHT_HI_RES.jpg"]["resized_for_ai"] is True
    assert max(by_name["LIGHT_HI_RES.jpg"]["staged_width"], by_name["LIGHT_HI_RES.jpg"]["staged_height"]) == 2752
    assert by_name["IMG_01.png"]["fast_bypass_copy"] is False
    assert by_name["IMG_01.png"]["resized_for_ai"] is False

    # Folder re-run versioning (_retouch_2) vs --resume skipping existing
    out_v1_dir = tmp / "s1_batch_retouch"
    out_v1_dir.mkdir()
    existing_target = Path(by_name["IMG_01.jpg"]["target_output_path"])
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(400, 500), existing_target, dpi=(300, 300), quality=90)

    p_rerun = run_cmd([str(PREP_SRGB), "--input", str(folder), "--work-dir", str(work)])
    man_rerun = json.loads(p_rerun.stdout)
    assert Path(man_rerun["output_root"]).name == "s1_batch_retouch_2", man_rerun["output_root"]
    assert man_rerun["count"] == 4

    p_resume = run_cmd([str(PREP_SRGB), "--input", str(folder), "--work-dir", str(work), "--resume"])
    man_resume = json.loads(p_resume.stdout)
    assert Path(man_resume["output_root"]).name == "s1_batch_retouch", man_resume["output_root"]
    assert man_resume["skipped_count"] == 1 and man_resume["count"] == 3

    # finalize_retouch.py: preserves 2K native AI resolution > 2400px with no default cap
    ai_img = tmp / "ai_out.png"
    make_synthetic_portrait(1792, 2688).save(ai_img, format="PNG")
    target = tmp / "portrait_retouch.jpg"
    preview_copy = tmp / "artifacts" / "preview_v1.jpg"
    p_fin1 = run_cmd([
        str(FINALIZE), "--ai-image", str(ai_img), "--target-output", str(target),
        "--width", "1792", "--height", "2688", "--dpi", "300", "--preview-copy", str(preview_copy),
    ])
    fin1 = json.loads(p_fin1.stdout)
    assert Path(fin1["output_path"]).resolve() == target.resolve()
    assert fin1["final_size"] == [1792, 2688]
    assert fin1["framing_action"] == "native_ai_resolution"
    assert preview_copy.is_file()
    check_jpeg_spec(target, (1792, 2688), 300)

    p_fin2 = run_cmd([
        str(FINALIZE), "--ai-image", str(ai_img), "--target-output", str(target),
        "--cleanup-staging", ".tmp_staging/smoke_test_job",
    ])
    fin2 = json.loads(p_fin2.stdout)
    assert Path(fin2["output_path"]).name == "portrait_retouch_2.jpg"
    assert fin2["auto_versioned"] is True
    assert not work.exists()
    print("[PASS] Stage 1: build_prompt (jewelry fix), prep_srgb (_retouch_2 + --resume), finalize_retouch")


def test_stage2(tmp: Path) -> None:
    import cv2

    assert YUNET_MODEL.is_file(), f"Missing YuNet model: {YUNET_MODEL}"
    assert FIXTURE_PORTRAIT.is_file(), f"Missing AI test fixture: {FIXTURE_PORTRAIT}"
    det = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (320, 320), 0.55, 0.3, 5000)
    assert det is not None

    # Copy synthetic AI portrait into temp dir
    src = tmp / "real_retouch.jpg"
    src.write_bytes(FIXTURE_PORTRAIT.read_bytes())
    prev_out = tmp / "crop_preview_4x6_hc.jpg"

    p_prev = run_cmd([
        str(CROP), "--mode", "preview", "--input", str(src), "--sizes", "4x6_hc", "--preview-out", str(prev_out)
    ])
    prev = json.loads(p_prev.stdout)
    assert prev_out.is_file()
    assert prev["detector_used"] == "yunet", f"Expected yunet on fixture, got {prev['detector_used']}"
    assert prev["face_detected"] is True and prev["eyes_detected"] == 2
    qm = prev["quality_metrics"]
    assert "blur_score" in qm and "yaw_asymmetry" in qm and "overexposed_pct" in qm
    v0 = prev["previews"][0]["variants"][0]
    assert "actual_eye_top_ratio" in v0 and "actual_top_hair_ratio" in v0

    # Cache hit + anti-overwrite _2
    p_c1 = run_cmd([str(CROP), "--mode", "crop", "--input", str(src), "--sizes", "4x6_hc", "--variant", "1"])
    c1 = json.loads(p_c1.stdout)
    assert c1.get("cache_hit") is True
    out1 = Path(c1["outputs"][0]["output"])
    check_jpeg_spec(out1, (945, 1417), 600)

    p_c2 = run_cmd([str(CROP), "--mode", "crop", "--input", str(src), "--sizes", "4x6_hc", "--variant", "1"])
    c2 = json.loads(p_c2.stdout)
    out2 = Path(c2["outputs"][0]["output"])
    assert out2.name == "real_retouch_4x6_hc_2.jpg", f"Expected _2 anti-overwrite, got {out2.name}"
    check_jpeg_spec(out2, (945, 1417), 600)

    # Preview cache MUST NOT be poisoned by manual override
    poison_src = tmp / "poison_retouch.jpg"
    poison_src.write_bytes(FIXTURE_PORTRAIT.read_bytes())
    run_cmd([
        str(CROP), "--mode", "preview", "--input", str(poison_src), "--sizes", "3x4",
        "--rotate-deg", "5.0", "--preview-out", str(tmp / "poison_prev.jpg"),
    ])
    p_after_poison = run_cmd([str(CROP), "--mode", "crop", "--input", str(poison_src), "--sizes", "3x4", "--variant", "1"])
    after_poison = json.loads(p_after_poison.stdout)
    assert not after_poison.get("cache_hit", False), "Overridden preview poisoned default export cache!"
    assert abs(after_poison["outputs"][0]["rotation_deg"]) < 3.0

    # Auto roll-straightening on tilted portrait (4.5 deg)
    with Image.open(src) as im:
        tilted = im.rotate(-4.5, resample=Image.Resampling.BICUBIC, fillcolor=(255, 255, 255))
        tilted_path = tmp / "tilted_retouch.jpg"
        color_srgb.save_jpeg_srgb(tilted, tilted_path, dpi=(300, 300), quality=95)
    p_tilt = run_cmd([str(CROP), "--mode", "crop", "--input", str(tilted_path), "--sizes", "3x4", "--variant", "1"])
    tilt_res = json.loads(p_tilt.stdout)["outputs"][0]
    assert abs(tilt_res["rotation_deg"]) >= 3.0, f"Expected auto-straighten >=3 deg, got {tilt_res['rotation_deg']}"

    # Manual --left-eye / --right-eye WITHOUT --rotate-deg MUST rotate image (P0 fix)
    p_eye = run_cmd([
        str(CROP), "--mode", "crop", "--input", str(src), "--sizes", "3x4",
        "--left-eye", "0.40,0.40", "--right-eye", "0.60,0.44",
    ])
    eye_res = json.loads(p_eye.stdout)["outputs"][0]
    assert eye_res["rotation_deg"] > 5.0, f"Manual eye rotation was ignored: {eye_res['rotation_deg']}"

    # Quality warnings: blur & overexposure
    with Image.open(src) as im:
        blurry = im.filter(ImageFilter.GaussianBlur(radius=6.0))
        blur_path = tmp / "blurry_retouch.jpg"
        color_srgb.save_jpeg_srgb(blurry, blur_path, dpi=(300, 300), quality=90)
    p_blur = run_cmd([str(CROP), "--mode", "crop", "--input", str(blur_path), "--sizes", "3x4"])
    blur_warns = " ".join(json.loads(p_blur.stdout).get("warnings", []))
    assert "mờ" in blur_warns or "sharpness" in blur_warns, f"Expected blur warning, got: {blur_warns}"

    with Image.open(src) as im:
        arr_b = np.asarray(im, dtype=np.int16)
        bw, bh = im.size
        # Blow out highlights across cheeks/forehead/nose while keeping facial structure for YuNet
        face_slice = arr_b[int(bh * 0.25) : int(bh * 0.56), int(bw * 0.30) : int(bw * 0.70)]
        arr_b[int(bh * 0.25) : int(bh * 0.56), int(bw * 0.30) : int(bw * 0.70)] = np.clip(face_slice + 95, 0, 255)
        blown = Image.fromarray(arr_b.astype(np.uint8), mode="RGB")
        blown_path = tmp / "blown_retouch.jpg"
        color_srgb.save_jpeg_srgb(blown, blown_path, dpi=(300, 300), quality=95)
    p_blown = run_cmd([str(CROP), "--mode", "crop", "--input", str(blown_path), "--sizes", "3x4"])
    blown_warns = " ".join(json.loads(p_blown.stdout).get("warnings", []))
    assert "cháy sáng" in blown_warns, f"Expected overexposure warning, got: {blown_warns}"

    # All presets including new ones: 3.3x4.8 (CN), 4.5x4.5 (JP), 4x6_online (VN DVC), 5x5, 5x7_ca, 5x7
    p_multi = run_cmd([
        str(CROP), "--mode", "crop", "--input", str(src),
        "--sizes", "2x3", "3.5x4.5", "3.3x4.8", "4.5x4.5", "4x6_online", "5x5", "5x7_ca", "5x7",
        "--variant", "1", "--allow-pad",
    ])
    by_lbl = {o["size_label"]: o for o in json.loads(p_multi.stdout)["outputs"]}
    check_jpeg_spec(Path(by_lbl["2x3"]["output"]), (709, 1063), 900)
    check_jpeg_spec(Path(by_lbl["3.5x4.5"]["output"]), (827, 1063), 600)
    assert "eu_compliant" in by_lbl["3.5x4.5"]
    check_jpeg_spec(Path(by_lbl["3.3x4.8"]["output"]), (780, 1134), 600)
    assert "cn_compliant" in by_lbl["3.3x4.8"]
    check_jpeg_spec(Path(by_lbl["4.5x4.5"]["output"]), (1063, 1063), 600)
    assert "jp_compliant" in by_lbl["4.5x4.5"]
    online_path = Path(by_lbl["4x6_online"]["output"])
    check_jpeg_spec(online_path, (945, 1417), 600)
    assert online_path.stat().st_size <= 500_000, f"4x6_online exceeded 500KB: {online_path.stat().st_size}"
    us_path = Path(by_lbl["5x5"]["output"])
    check_jpeg_spec(us_path, (600, 600), 300)
    assert us_path.stat().st_size <= 240_000, f"5x5 exceeded 240KB: {us_path.stat().st_size}"
    ca_path = Path(by_lbl["5x7_ca"]["output"])
    check_jpeg_spec(ca_path, (1181, 1654), 600)
    assert ca_path.stat().st_size <= 4_000_000, f"5x7_ca exceeded 4MB: {ca_path.stat().st_size}"
    assert "ca_compliant" not in by_lbl["5x7"]

    # Post-clamp metric consistency check for 5x5 on tight-cropped portrait
    with Image.open(src) as im:
        tw, th = im.size
        tight = im.crop((int(tw * 0.16), int(th * 0.08), int(tw * 0.84), int(th * 0.68)))
        tight_path = tmp / "tight_retouch.jpg"
        color_srgb.save_jpeg_srgb(tight, tight_path, dpi=(300, 300), quality=95)
    p_tight = run_cmd([str(CROP), "--mode", "crop", "--input", str(tight_path), "--sizes", "5x5"])
    t_us = json.loads(p_tight.stdout)["outputs"][0]
    expected_eye_in = round((1.0 - t_us["actual_eye_top_ratio"]) * 2.0, 2)
    assert abs(t_us["eye_from_bottom_in"] - expected_eye_in) <= 0.02, f"Post-clamp mismatch: {t_us}"

    # Aliases + white backdrop warnings on blue backdrop (incl. 3.5x4.5, 3.3x4.8, 4.5x4.5, 4x6_online)
    blue_src = tmp / "blue_retouch.jpg"
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(800, 1000, bg=(4, 165, 211)), blue_src, dpi=(300, 300), quality=95)
    p_aliases = run_cmd([
        str(CROP), "--mode", "crop", "--input", str(blue_src),
        "--sizes", "visa_tq", "visa_nhat", "dvc", "visa_han", "visa_uc", "hochieu_nhat", "hochieu_ca",
    ])
    alias_data = json.loads(p_aliases.stdout)
    alias_labels = {o["size_label"] for o in alias_data["outputs"]}
    assert {"3.3x4.8", "4.5x4.5", "4x6_online", "3.5x4.5", "5x7_ca"}.issubset(alias_labels), alias_labels
    warns_joined = " ".join(alias_data["warnings"])
    for token in ("3.5x4.5", "3.3x4.8", "4.5x4.5", "4x6_online", "5x7"):
        assert token in warns_joined, f"Missing white-backdrop warning for {token}: {warns_joined}"

    # Verify grid + folder parallel batch crop + folder contact sheet preview
    batch_dir = tmp / "s2_batch_retouch"
    (batch_dir / "sub").mkdir(parents=True)
    (batch_dir / "a.jpg").write_bytes(FIXTURE_PORTRAIT.read_bytes())
    (batch_dir / "sub" / "b.jpg").write_bytes(FIXTURE_PORTRAIT.read_bytes())
    p_bprev = run_cmd([
        str(CROP), "--mode", "preview", "--input", str(batch_dir), "--sizes", "3x4",
        "--preview-out", str(tmp / "batch_prev.jpg"),
    ])
    bprev = json.loads(p_bprev.stdout)
    cs_path = Path(bprev["previews"][0]["contact_sheet"]["contact_sheet_path"])
    assert cs_path.is_file() and bprev["previews"][0]["contact_sheet"]["shown_count"] == 2

    grid_out = tmp / "verify_grid.jpg"
    p_bcrop = run_cmd([
        str(CROP), "--mode", "crop", "--input", str(batch_dir), "--sizes", "3x4",
    ])
    bcrop = json.loads(p_bcrop.stdout)
    assert bcrop["count"] == 2
    assert all(o["detector_used"] == "yunet" for o in bcrop["outputs"])
    run_cmd([str(CROP), "--mode", "crop", "--input", str(src), "--sizes", "4x6_hc", "--verify-grid", str(grid_out)])
    assert grid_out.is_file()

    print("[PASS] Stage 2: real YuNet, auto-tilt, manual eye rotate, cache isolation, quality warnings, new presets/aliases, folder contact sheet & parallel crop")


def test_stage3(tmp: Path) -> None:
    photo_3x4 = tmp / "p_retouch_3x4.jpg"
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (245, 245, 250)), photo_3x4, dpi=(600, 600), quality=100)

    # Plan JSON
    p_plan = run_cmd([str(SHEET), str(photo_3x4), "--copies", "8", "--mode", "plan", "--json"])
    plan = json.loads(p_plan.stdout)
    assert len(plan["plans"]) == 6

    # Single-mode concise export
    p_exp = run_cmd([str(SHEET), str(photo_3x4), "--copies", "8", "--mode", "all-10x15"])
    assert "SO SÁNH CÁC PHƯƠNG ÁN" not in p_exp.stdout
    out_sheet = tmp / "p_retouch_3x4_sheet_10x15.jpg"
    check_jpeg_spec(out_sheet, (1181, 1772), 300)

    # --cut-marks & --sheet-label
    p_marked = run_cmd([str(SHEET), str(photo_3x4), "--copies", "4", "--mode", "all-10x15", "--cut-marks", "--sheet-label"])
    assert "HOÀN TẤT XUẤT FILE" in p_marked.stdout
    marked_path = tmp / "p_retouch_3x4_sheet_10x15_2.jpg"
    check_jpeg_spec(marked_path, (1181, 1772), 300)
    with Image.open(marked_path) as im:
        arr = np.asarray(im)
        # Expect dark gray pixels present in bottom margin (label) or gaps (cut marks)
        assert np.any(np.mean(arr, axis=2) < 130), "Expected visible cut-marks/sheet-label dark gray pixels"

    # Mixed portrait + landscape same-size folder (P0 fix: per-item rotation, zero distortion)
    import sheet_config as sc
    import sheet_io as sio
    import sheet_packer as sp

    orient_dir = tmp / "orient_mix"
    orient_dir.mkdir()
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (255, 0, 0)), orient_dir / "port_3x4.jpg", dpi=(600, 600), quality=100)
    color_srgb.save_jpeg_srgb(Image.new("RGB", (945, 709), (0, 0, 255)), orient_dir / "land_4x3.jpg", dpi=(600, 600), quality=100)
    cfg = sc.load_sheet_config(project_root=ROOT)
    _, items, errs = sio.expand_photos_by_filename(
        [orient_dir / "port_3x4.jpg", orient_dir / "land_4x3.jpg"], orient_dir, cfg
    )
    assert not errs and len(items) == 2
    u_plans = sp.compute_all_plans(items, cfg, spacing_levels_cm=[0.2, 0.15, 0.1, 0.05], target_mode="all-9x12.7")
    pls = u_plans["all-9x12.7"].all_sheets[0].placements
    assert len(pls) == 2
    for pl in pls:
        src_is_land = pl.item.w_px > pl.item.h_px
        dst_is_land = pl.w > pl.h
        assert pl.rotated == (src_is_land != dst_is_land), f"Wrong rotation flag on {pl.item.rel_path}: {pl}"

    # Custom lab_config.json with a 6th paper size (13x18) + --price override
    custom_cfg_path = tmp / "custom_lab.json"
    custom_cfg_path.write_text(
        json.dumps({
            "default_dpi": 300,
            "papers": [
                {"key": "9x12.7", "label": "9x12.7cm", "w_cm": 9.0, "h_cm": 12.7, "price": 2700},
                {"key": "10x15", "label": "10x15cm", "w_cm": 10.0, "h_cm": 15.0, "price": 3200},
                {"key": "13x18", "label": "13x18cm", "w_cm": 13.0, "h_cm": 18.0, "price": 4500},
            ],
        }),
        encoding="utf-8",
    )
    p_custom = run_cmd([
        str(SHEET), str(photo_3x4), "--config", str(custom_cfg_path),
        "--price", "13x18=4000", "--copies", "4", "--mode", "all-13x18",
    ])
    assert "4.000đ" in p_custom.stdout, p_custom.stdout
    custom_out = tmp / "p_retouch_3x4_sheet_13x18.jpg"
    check_jpeg_spec(custom_out, (1535, 2126), 300)

    # Unicode NFC/NFD Vietnamese <N>tam tags, 0tam skip, duplicate tag failure
    vn_dir = tmp / "vn_qty"
    vn_dir.mkdir()
    nfc_name = unicodedata.normalize("NFC", "ảnh_2tam.jpg")
    nfd_name = unicodedata.normalize("NFD", "bé_3tam.jpg")
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (240, 240, 240)), vn_dir / nfc_name, dpi=(600, 600), quality=100)
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (240, 240, 240)), vn_dir / nfd_name, dpi=(600, 600), quality=100)
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (240, 240, 240)), vn_dir / "skip_0tam.jpg", dpi=(600, 600), quality=100)
    p_vn = run_cmd([str(SHEET), str(vn_dir), "--mode", "plan", "--json"])
    vn_plan = json.loads(p_vn.stdout)
    assert vn_plan["total_copies"] == 5, vn_plan
    assert len(vn_plan["skipped_files"]) == 1

    dup_dir = tmp / "dup_qty"
    dup_dir.mkdir()
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (240, 240, 240)), dup_dir / "bad_2tam_4tam.jpg", dpi=(600, 600), quality=100)
    run_cmd([str(SHEET), str(dup_dir), "--mode", "plan"], expect_ok=False)

    # Mixed folder hybrid -> separate per-size folders + 4x 5x7_ca -> 11x15
    mix = tmp / "mix_crops"
    mix.mkdir()
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (240, 245, 250)), mix / "a_3x4_6tam.jpg", dpi=(600, 600), quality=100)
    color_srgb.save_jpeg_srgb(Image.new("RGB", (1181, 1772), (250, 240, 240)), mix / "b_10x15_2tam.jpg", dpi=(300, 300), quality=100)
    p_hyb = run_cmd([str(SHEET), str(mix), "--mode", "hybrid"])
    assert "HOÀN TẤT XUẤT FILE" in p_hyb.stdout
    created_dirs = [d for d in tmp.iterdir() if d.is_dir() and d.name.startswith("mix_crops_sheet_")]
    assert len(created_dirs) >= 1 and all("hybrid" not in d.name for d in created_dirs)

    photo_ca = tmp / "p_retouch_5x7_ca.jpg"
    color_srgb.save_jpeg_srgb(Image.new("RGB", (1181, 1654), (245, 245, 250)), photo_ca, dpi=(600, 600), quality=100)
    ca_plan = json.loads(run_cmd([str(SHEET), str(photo_ca), "--copies", "4", "--mode", "plan", "--json"]).stdout)
    assert ca_plan["plans"]["all-11x15"]["total_sheets"] == 1
    assert ca_plan["plans"]["all-11x15"]["total_cost"] == 3200
    assert ca_plan["plans"]["all-11x15"]["min_spacing_cm"] == 0.2

    print(f"[PASS] Stage 3: plan JSON, --cut-marks/--sheet-label, mixed orient fix, custom lab_config.json, NFC/NFD <N>tam, hybrid ({[d.name for d in created_dirs]}), 4x 5x7_ca -> 11x15")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="idphoto_smoke_") as td:
        tmp = Path(td)
        test_lazy_import(tmp)
        test_color_and_psd_dpi(tmp)
        test_stage1(tmp)
        test_stage2(tmp)
        test_stage3(tmp)
    print("\nALL SMOKE TESTS PASSED.")


if __name__ == "__main__":
    main()
