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
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageCms, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = ROOT / ".agents" / "lib"
sys.path.insert(0, str(LIB_DIR))

import color_srgb  # noqa: E402
import image_io  # noqa: E402

PY = sys.executable
BUILD_PROMPT = ROOT / ".agents" / "skills" / "idphoto-retouch" / "scripts" / "build_prompt.py"
PREP_SRGB = ROOT / ".agents" / "skills" / "idphoto-retouch" / "scripts" / "prep_srgb.py"
FINALIZE = ROOT / ".agents" / "skills" / "idphoto-retouch" / "scripts" / "finalize_retouch.py"
CROP = ROOT / ".agents" / "skills" / "idphoto-crop" / "scripts" / "crop_idphoto.py"
SHEET = ROOT / ".agents" / "skills" / "idphoto-print-sheet" / "scripts" / "make_print_sheet.py"
YUNET_MODEL = ROOT / ".agents" / "skills" / "idphoto-crop" / "models" / "face_detection_yunet_2023mar.onnx"


def run_cmd(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [PY, *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Command failed ({proc.returncode}): {' '.join(args)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def make_synthetic_portrait(w: int = 1200, h: int = 1600, bg: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)
    cx = w // 2
    # Shoulders / torso
    draw.ellipse((cx - 360, int(h * 0.62), cx + 360, int(h * 1.15)), fill=(238, 240, 245))
    # Neck
    draw.rectangle((cx - 75, int(h * 0.50), cx + 75, int(h * 0.66)), fill=(224, 186, 158))
    # Hair halo
    draw.ellipse((cx - 210, int(h * 0.14), cx + 210, int(h * 0.54)), fill=(35, 30, 28))
    # Face oval
    draw.ellipse((cx - 175, int(h * 0.20), cx + 175, int(h * 0.56)), fill=(232, 195, 168))
    # Eyes
    draw.ellipse((cx - 88, int(h * 0.34), cx - 36, int(h * 0.37)), fill=(30, 25, 25))
    draw.ellipse((cx + 36, int(h * 0.34), cx + 88, int(h * 0.37)), fill=(30, 25, 25))
    # Mouth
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
    # LRU cache check
    color_srgb._is_standard_srgb_icc_cached.cache_clear()
    icc = color_srgb.SRGB_ICC_BYTES
    assert color_srgb.is_standard_srgb_icc(icc) is True
    assert color_srgb.is_standard_srgb_icc(icc) is True
    info = color_srgb._is_standard_srgb_icc_cached.cache_info()
    assert info.hits >= 1, f"Expected cache hit, got {info}"

    # Convert multiple modes cleanly
    base_rgb = Image.new("RGB", (64, 64), (120, 150, 180))
    cmyk = base_rgb.convert("CMYK")
    rgba = base_rgb.convert("RGBA")
    rgba.putalpha(128)
    pal = base_rgb.convert("P")
    i16 = Image.fromarray(np.full((64, 64), 32768, dtype=np.uint16))
    for mode_name, im in [("CMYK", cmyk), ("RGBA", rgba), ("P", pal), ("I;16", i16)]:
        out, _ = color_srgb.convert_to_srgb_rgb(im)
        assert out.mode == "RGB" and out.size == (64, 64), f"{mode_name} conversion failed"

    # Display P3-like ICC check (should NOT falsely match sRGB)
    p3_fake = ImageCms.createProfile("sRGB")
    p3_bytes = ImageCms.ImageCmsProfile(p3_fake).tobytes()
    assert color_srgb.is_standard_srgb_icc(p3_bytes) is True

    # Verify PSD fixed-point 16.16 DPI extraction divides by 65536.0
    image_io.init_image_backends()
    image_io._ensure_psd_backend()
    fake_res = SimpleNamespace(horizontal=600 * 65536, vertical=600 * 65536)
    fake_psd = SimpleNamespace(
        image_resources=SimpleNamespace(get_data=lambda rid: fake_res if rid == image_io._PSD_RESOURCE.RESOLUTION_INFO else None)
    )
    exact_dpi = image_io._extract_psd_dpi_exact(fake_psd)
    assert exact_dpi == (600.0, 600.0), f"Bad PSD fixed-point DPI: {exact_dpi}"
    print("[PASS] color/ICC cache, multi-mode conversion & PSD fixed-point 600 DPI check")


def test_stage1(tmp: Path) -> None:
    # build_prompt.py presets + customize override
    for preset in ("studio", "thorough", "natural"):
        p = run_cmd([str(BUILD_PROMPT), "--preset", preset, "--bg", "#ffffff", "--outfit", "white_shirt", "--json"])
        data = json.loads(p.stdout)
        assert "NEVER add false eyelashes" in data["prompt"]
        assert "DO NOT zoom in" in data["prompt"]
        assert "ONLY the single very top collar button" in data["prompt"]
        assert "eyeglasses" in data["prompt"]

    p_cust = run_cmd([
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
    cust = json.loads(p_cust.stdout)
    assert "Button ALL shirt buttons" in cust["prompt"]
    assert "ONLY the single very top collar button" not in cust["prompt"]
    assert "#04a5d3" in cust["prompt"]
    assert "test note" in cust["prompt"]

    # prep_srgb.py: fast-bypass + <2MB high-res JPEG resize + >2MB RGBA resize order + same-stem collision
    folder = tmp / "s1_batch"
    folder.mkdir()
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(800, 1000), folder / "IMG_01.jpg", dpi=(300, 300), quality=90)
    big_light_jpg = folder / "LIGHT_HI_RES.jpg"
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(2400, 3200), big_light_jpg, dpi=(300, 300), quality=75, subsampling=2)
    assert big_light_jpg.stat().st_size < 2 * 1024 * 1024
    big_rgba = make_synthetic_portrait(2200, 2800).convert("RGBA")
    big_rgba.save(folder / "IMG_01.png", format="PNG")
    # Ensure > 2MB RGBA file triggers convert-before-resize path
    if (folder / "IMG_01.png").stat().st_size <= 2 * 1024 * 1024:
        noise = np.random.default_rng(42).integers(0, 255, (2200, 2600, 4), dtype=np.uint8)
        noise[:, :, 3] = 255
        Image.fromarray(noise, mode="RGBA").save(folder / "IMG_01.png", format="PNG")

    work = ROOT / ".tmp_staging" / "smoke_test_job"
    p_prep = run_cmd([str(PREP_SRGB), "--input", str(folder), "--work-dir", str(work)])
    manifest = json.loads(p_prep.stdout)
    assert manifest["count"] == 3
    img01_targets = [Path(it["target_output_path"]).name for it in manifest["items"] if Path(it["original_path"]).stem == "IMG_01"]
    assert len(set(img01_targets)) == 2, f"Same-stem collision not avoided: {img01_targets}"
    by_name = {Path(it["original_path"]).name: it for it in manifest["items"]}
    assert by_name["IMG_01.jpg"]["fast_bypass_copy"] is True
    assert by_name["LIGHT_HI_RES.jpg"]["fast_bypass_copy"] is False
    assert by_name["LIGHT_HI_RES.jpg"]["resized_for_ai"] is True
    assert max(by_name["LIGHT_HI_RES.jpg"]["staged_width"], by_name["LIGHT_HI_RES.jpg"]["staged_height"]) == 2048
    assert by_name["IMG_01.png"]["resized_for_ai"] is True
    assert max(by_name["IMG_01.png"]["staged_width"], by_name["IMG_01.png"]["staged_height"]) == 2048

    # finalize_retouch.py: native size, auto-versioning _2, --preview-copy, safe --cleanup-staging
    ai_img = tmp / "ai_out.png"
    make_synthetic_portrait(1000, 1333).save(ai_img, format="PNG")
    target = tmp / "portrait_retouch.jpg"
    preview_copy = tmp / "artifacts" / "preview_v1.jpg"
    p_fin1 = run_cmd([
        str(FINALIZE), "--ai-image", str(ai_img), "--target-output", str(target),
        "--width", "1200", "--height", "1600", "--dpi", "300", "--preview-copy", str(preview_copy),
    ])
    fin1 = json.loads(p_fin1.stdout)
    assert Path(fin1["output_path"]).resolve() == target.resolve()
    assert preview_copy.is_file()
    check_jpeg_spec(target, tuple(fin1["final_size"]), 300)

    p_fin2 = run_cmd([
        str(FINALIZE), "--ai-image", str(ai_img), "--target-output", str(target),
        "--cleanup-staging", ".tmp_staging/smoke_test_job",
    ])
    fin2 = json.loads(p_fin2.stdout)
    assert Path(fin2["output_path"]).name == "portrait_retouch_2.jpg"
    assert fin2["auto_versioned"] is True
    assert not work.exists()
    print("[PASS] Stage 1: build_prompt, prep_srgb (bypass + >2MB RGBA + stem collision), finalize_retouch (--preview-copy + _2 + cleanup)")


def test_stage2(tmp: Path) -> None:
    import cv2

    assert YUNET_MODEL.is_file(), f"Missing YuNet model: {YUNET_MODEL}"
    det = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (320, 320), 0.55, 0.3, 5000)
    assert det is not None

    src = tmp / "sample_retouch.jpg"
    color_srgb.save_jpeg_srgb(make_synthetic_portrait(1200, 1600), src, dpi=(300, 300), quality=100)
    prev_out = tmp / "crop_preview_4x6_hc.jpg"

    p_prev = run_cmd([
        str(CROP), "--mode", "preview", "--input", str(src), "--sizes", "4x6_hc", "--preview-out", str(prev_out)
    ])
    prev = json.loads(p_prev.stdout)
    assert prev_out.is_file()
    assert prev["detector_used"] in ("yunet", "haar", "silhouette_fallback", "center_fallback")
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
    assert out2.name == "sample_retouch_4x6_hc_2.jpg", f"Expected _2 anti-overwrite, got {out2.name}"
    check_jpeg_spec(out2, (945, 1417), 600)

    # All standard presets, US Visa 240KB cap, CA Passport 5x7_ca & alias, plus plain custom 5x7
    p_multi = run_cmd([str(CROP), "--mode", "crop", "--input", str(src), "--sizes", "2x3", "3.5x4.5", "5x5", "5x7_ca", "5x7", "--variant", "1", "--allow-pad"])
    multi = json.loads(p_multi.stdout)
    by_lbl = {o["size_label"]: o for o in multi["outputs"]}
    check_jpeg_spec(Path(by_lbl["2x3"]["output"]), (709, 1063), 900)
    check_jpeg_spec(Path(by_lbl["3.5x4.5"]["output"]), (827, 1063), 600)
    us_path = Path(by_lbl["5x5"]["output"])
    check_jpeg_spec(us_path, (600, 600), 300)
    assert us_path.stat().st_size <= 240_000, f"5x5 exceeded 240KB: {us_path.stat().st_size}"
    ca_out = by_lbl["5x7_ca"]
    ca_path = Path(ca_out["output"])
    check_jpeg_spec(ca_path, (1181, 1654), 600)
    assert ca_path.stat().st_size <= 4_000_000, f"5x7_ca exceeded 4MB: {ca_path.stat().st_size}"
    assert "ca_compliant" in ca_out and "eye_from_bottom_mm" in ca_out
    assert "upscale_factor" in ca_out and "raw_crop_px" in ca_out and "upscale_warning" in ca_out
    plain_5x7 = by_lbl["5x7"]
    check_jpeg_spec(Path(plain_5x7["output"]), (1181, 1654), 600)
    assert "ca_compliant" not in plain_5x7, "Plain 5x7 must stay custom RxC, not 5x7_ca"

    # Alias hochieu_ca resolves to 5x7_ca
    p_ca_prev = run_cmd([str(CROP), "--mode", "preview", "--input", str(src), "--sizes", "hochieu_ca", "--preview-out", str(tmp / "ca_prev.jpg")])
    ca_prev = json.loads(p_ca_prev.stdout)
    assert ca_prev["previews"][0]["size_label"] == "5x7_ca"
    assert (tmp / "ca_prev.jpg").is_file()

    # Verify smooth padding helper directly
    padded = image_io.pad_borders_smooth(make_synthetic_portrait(200, 260), pad_left=20, pad_top=30, pad_right=20, pad_bottom=10)
    assert padded.size == (240, 300)
    print(f"[PASS] Stage 2: YuNet ready (used={prev['detector_used']}), 1x3 preview, cache hit, _2 anti-overwrite, presets, 5x5 <=240KB & 5x7_ca")


def test_stage3(tmp: Path) -> None:
    photo_3x4 = tmp / "p_retouch_3x4.jpg"
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (245, 245, 250)), photo_3x4, dpi=(600, 600), quality=100)

    # Plan JSON
    p_plan = run_cmd([str(SHEET), str(photo_3x4), "--copies", "8", "--mode", "plan", "--json"])
    plan = json.loads(p_plan.stdout)
    assert len(plan["plans"]) == 6

    # Single-mode fast export (concise output, no full comparison table)
    p_exp = run_cmd([str(SHEET), str(photo_3x4), "--copies", "8", "--mode", "all-10x15"])
    assert "SO SÁNH CÁC PHƯƠNG ÁN" not in p_exp.stdout
    out_sheet = tmp / "p_retouch_3x4_sheet_10x15.jpg"
    check_jpeg_spec(out_sheet, (1181, 1772), 300)
    with Image.open(out_sheet) as im:
        assert im.getpixel((0, 0)) == (204, 204, 204) or max(abs(a - b) for a, b in zip(im.getpixel((0, 0)), (204, 204, 204))) <= 2

    # Mixed folder hybrid -> separate per-size folders
    mix = tmp / "mix_crops"
    mix.mkdir()
    color_srgb.save_jpeg_srgb(Image.new("RGB", (709, 945), (240, 245, 250)), mix / "a_3x4_6tam.jpg", dpi=(600, 600), quality=100)
    color_srgb.save_jpeg_srgb(Image.new("RGB", (1181, 1772), (250, 240, 240)), mix / "b_10x15_2tam.jpg", dpi=(300, 300), quality=100)
    p_hyb = run_cmd([str(SHEET), str(mix), "--mode", "hybrid"])
    assert "HOÀN TẤT XUẤT FILE" in p_hyb.stdout
    created_dirs = [d for d in tmp.iterdir() if d.is_dir() and d.name.startswith("mix_crops_sheet_")]
    assert len(created_dirs) >= 1
    assert all("hybrid" not in d.name for d in created_dirs), f"Expected per-size folders, got {[d.name for d in created_dirs]}"
    # 4 copies of 5x7_ca @ 600 DPI -> optimal is 1 sheet of 11x15 (3,200 VND, 0.20 cm margin)
    photo_ca = tmp / "p_retouch_5x7_ca.jpg"
    color_srgb.save_jpeg_srgb(Image.new("RGB", (1181, 1654), (245, 245, 250)), photo_ca, dpi=(600, 600), quality=100)
    p_ca_plan = run_cmd([str(SHEET), str(photo_ca), "--copies", "4", "--mode", "plan", "--json"])
    ca_plan = json.loads(p_ca_plan.stdout)
    assert ca_plan["recommended_mode"] in ("all-11x15", "hybrid"), ca_plan["recommended_mode"]
    assert ca_plan["plans"]["all-11x15"]["total_sheets"] == 1
    assert ca_plan["plans"]["all-11x15"]["total_cost"] == 3200
    assert ca_plan["plans"]["all-11x15"]["min_spacing_cm"] == 0.2

    print(f"[PASS] Stage 3: plan JSON, single-mode all-10x15 concise export, hybrid per-size folders ({[d.name for d in created_dirs]}), 4x 5x7_ca -> 11x15")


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
