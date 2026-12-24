import io
from pathlib import Path

import pytest
from conftest import noise_image, to_bytes
from PIL import Image, ImageCms, ImageStat

import image_fit
from image_fit import (
    FitMode,
    SizeSpec,
    encode_jpeg,
    fit_image,
    open_image,
    resize_exact,
)

FIXTURES = Path(__file__).parent / "fixtures"
ORIENTATION_TAG = 0x0112
GPS_TAG = 0x8825


def test_crop_gives_exact_pixels() -> None:
    result = fit_image(to_bytes(noise_image(1200, 900)), SizeSpec(600, 600, max_kb=500), FitMode.CROP)

    assert (result.width_px, result.height_px) == (600, 600)
    assert Image.open(io.BytesIO(result.data)).size == (600, 600)


def test_pad_keeps_whole_photo_on_white() -> None:
    wide = Image.new("RGB", (1200, 600), (200, 0, 0))

    result = fit_image(to_bytes(wide), SizeSpec(600, 600, max_kb=500), FitMode.PAD)

    out = Image.open(io.BytesIO(result.data))
    assert out.size == (600, 600)
    assert min(out.getpixel((300, 5))) > 240
    assert out.getpixel((300, 300))[0] > 150


def test_refuses_to_upscale_small_photo() -> None:
    with pytest.raises(ValueError, match="smaller than"):
        fit_image(to_bytes(noise_image(300, 300)), SizeSpec(600, 600, max_kb=500), FitMode.CROP)


def test_uses_highest_quality_under_max_kb() -> None:
    result = fit_image(to_bytes(noise_image(1000, 1000)), SizeSpec(600, 600, max_kb=120), FitMode.CROP)

    assert len(result.data) <= 120 * 1024
    one_step_better = encode_jpeg(Image.open(io.BytesIO(result.data)).convert("RGB"), result.quality + 1)
    assert result.quality == 100 or len(one_step_better) > 120 * 1024 * 0.9


def test_refuses_when_max_kb_cannot_be_reached() -> None:
    with pytest.raises(ValueError, match="over 5 KB"):
        fit_image(to_bytes(noise_image(2000, 2000)), SizeSpec(2000, 2000, max_kb=5), FitMode.CROP)


def test_refuses_when_min_kb_cannot_be_reached() -> None:
    flat = Image.new("RGB", (800, 800), (120, 120, 120))

    with pytest.raises(ValueError, match="below the minimum of 30 KB"):
        fit_image(to_bytes(flat), SizeSpec(600, 600, max_kb=50, min_kb=30), FitMode.CROP)


def test_spec_rejects_min_above_max() -> None:
    with pytest.raises(ValueError, match="min_kb"):
        SizeSpec(600, 600, max_kb=20, min_kb=50)


def test_applies_phone_rotation() -> None:
    sideways = Image.new("RGB", (400, 200), "white")
    exif = sideways.getexif()
    exif[ORIENTATION_TAG] = 6

    upright = open_image(to_bytes(sideways, exif=exif.tobytes()))

    assert upright.size == (200, 400)


def test_output_has_no_metadata() -> None:
    photo = noise_image(800, 800)
    exif = photo.getexif()
    exif[GPS_TAG] = {1: "N", 2: (12.0, 58.0, 0.0)}
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()

    result = fit_image(to_bytes(photo, exif=exif.tobytes(), icc_profile=srgb), SizeSpec(600, 600, 500), FitMode.CROP)

    out = Image.open(io.BytesIO(result.data))
    assert not out.getexif()
    assert "icc_profile" not in out.info


def test_reads_heic() -> None:
    heic = to_bytes(noise_image(700, 700), "HEIF")

    assert open_image(heic).size == (700, 700)


def test_flattens_transparency_onto_white() -> None:
    clear = Image.new("RGBA", (100, 100), (0, 0, 0, 0))

    assert open_image(to_bytes(clear, "PNG")).getpixel((50, 50)) == (255, 255, 255)


def test_rejects_non_image() -> None:
    with pytest.raises(ValueError, match="not a photo"):
        open_image(b"%PDF-1.7 not an image")


def test_rejects_too_many_pixels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_fit, "MAX_IMAGE_PIXELS", 10_000)

    with pytest.raises(ValueError, match="too large"):
        open_image(to_bytes(noise_image(200, 200)))


def test_size_spec_keeps_the_photo_shape_for_missing_sides() -> None:
    assert SizeSpec(None, None, max_kb=100).pixels_for(4000, 3000) == (4000, 3000)
    assert SizeSpec(800, None, max_kb=100).pixels_for(4000, 3000) == (800, 600)
    assert SizeSpec(None, 300, max_kb=100).pixels_for(4000, 3000) == (400, 300)


def test_crop_keeps_the_focus_point_in_frame() -> None:
    # Red band at the top of a tall photo: a middle crop loses it, a crop around a point in it keeps it.
    tall = Image.new("RGB", (400, 1200), "blue")
    tall.paste((255, 0, 0), (0, 0, 400, 200))

    middle = resize_exact(tall, 300, 300, FitMode.CROP)
    around_top = resize_exact(tall, 300, 300, FitMode.CROP, focus=(200, 100))

    assert middle.getpixel((150, 5)) == (0, 0, 255)
    assert around_top.getpixel((150, 5)) == (255, 0, 0)


def test_crop_keeps_a_face_near_the_top_of_a_tall_photo() -> None:
    portrait = Image.open(FIXTURES / "one_person_frontal.jpg").convert("RGB")
    tall = Image.new("RGB", (portrait.width, portrait.height * 3), "white")
    tall.paste(portrait, (0, 0))
    side = portrait.width // 2

    result = fit_image(to_bytes(tall), SizeSpec(side, side, max_kb=500), FitMode.CROP)

    # A middle crop would be blank wall; around the face it shows the person.
    assert ImageStat.Stat(Image.open(io.BytesIO(result.data)).convert("L")).stddev[0] > 20
