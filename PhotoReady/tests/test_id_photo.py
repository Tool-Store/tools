import io
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from conftest import to_bytes
from PIL import Image, ImageDraw, ImageFilter

import id_photo
from constants import MAX_WORKING_SIDE
from cutout import person_mask
from face_detect import find_face
from face_frame import CropBox, FaceGeometry, tilt_degrees
from id_photo import (
    DARK_EYES_WARNING,
    check_eyes,
    frame_person,
    make_id_photo,
    make_print_sheet,
    print_px,
    rotated_point,
    sheet_positions,
)
from presets import photo_preset

FIXTURES = Path(__file__).parent / "fixtures"
# The fixture is 480 x 600, so pipeline tests use the US visa rules at a smaller size.
SMALL_VISA = replace(photo_preset("us_visa"), width_px=150, height_px=150, max_kb=60)
GREY_WALL = (238, 238, 238)


@pytest.fixture(scope="module")
def frontal() -> Image.Image:
    """One person facing the camera in front of a busy background (flag and shuttle model)."""
    return Image.open(FIXTURES / "one_person_frontal.jpg").convert("RGB")


@pytest.fixture(scope="module")
def frontal_bytes(frontal: Image.Image) -> bytes:
    return to_bytes(frontal, quality=95)


def _decode(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def test_id_photo_meets_preset_rules(frontal_bytes: bytes) -> None:
    result = make_id_photo(frontal_bytes, SMALL_VISA)

    assert _decode(result.data).size == (150, 150)
    assert len(result.data) <= SMALL_VISA.max_kb * 1024
    assert SMALL_VISA.head_ratio[0] <= result.head_ratio <= SMALL_VISA.head_ratio[1]
    assert SMALL_VISA.eye_from_bottom[0] <= result.eye_from_bottom <= SMALL_VISA.eye_from_bottom[1]


def test_busy_background_is_replaced_with_white(frontal_bytes: bytes) -> None:
    result = make_id_photo(frontal_bytes, SMALL_VISA)

    assert result.background_replaced
    top_corners = np.asarray(_decode(result.data))[2, [2, -3]]
    assert top_corners.min() > 235


def test_person_pixels_are_never_changed(frontal: Image.Image) -> None:
    face = find_face(frontal)
    alpha = person_mask(frontal, face)

    framed, replaced = frame_person(frontal, alpha, CropBox(0, 0, frontal.width, frontal.height), face.width)

    solid = alpha == 255
    assert replaced and solid.sum() > 10_000
    assert np.array_equal(np.asarray(framed)[solid], np.asarray(frontal)[solid])


def test_plain_light_background_is_kept(frontal: Image.Image) -> None:
    alpha = person_mask(frontal, find_face(frontal))[..., None] / 255
    on_wall = Image.fromarray((np.asarray(frontal) * alpha + np.array(GREY_WALL) * (1 - alpha)).astype(np.uint8))

    result = make_id_photo(to_bytes(on_wall, quality=95), SMALL_VISA)

    assert not result.background_replaced


def _mask_without_body(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the cutout lose everything below the chin, as happens with a white shirt on a light wall."""
    real_mask = id_photo.person_mask

    def headless(image: Image.Image, face) -> np.ndarray:
        alpha = real_mask(image, face).copy()
        alpha[int(face.chin_y + (face.chin_y - face.eye_y) * 0.2):] = 0
        return alpha

    monkeypatch.setattr(id_photo, "person_mask", headless)


def test_lost_clothes_on_light_wall_keeps_original_background(frontal: Image.Image, monkeypatch) -> None:
    alpha = person_mask(frontal, find_face(frontal))[..., None] / 255
    on_wall = Image.fromarray((np.asarray(frontal) * alpha + np.array(GREY_WALL) * (1 - alpha)).astype(np.uint8))
    _mask_without_body(monkeypatch)

    result = make_id_photo(to_bytes(on_wall, quality=95), SMALL_VISA)

    assert not result.background_replaced
    bottom_middle = np.asarray(_decode(result.data))[-10, 75]
    assert bottom_middle.min() < 200  # the orange suit is still there, not replaced by white


def test_lost_clothes_on_busy_background_is_refused(frontal_bytes: bytes, monkeypatch) -> None:
    _mask_without_body(monkeypatch)

    with pytest.raises(ValueError, match="clothes blend into the background"):
        make_id_photo(frontal_bytes, SMALL_VISA)


def test_background_left_in_hair_gives_a_retake_warning(frontal_bytes: bytes, monkeypatch) -> None:
    monkeypatch.setattr(id_photo, "background_in_hair", lambda image, alpha, face: 1.0)

    result = make_id_photo(frontal_bytes, SMALL_VISA)

    assert result.background_replaced
    assert any("plain" in warning for warning in result.warnings)


def test_clean_hair_edge_gives_no_warning(frontal_bytes: bytes) -> None:
    assert make_id_photo(frontal_bytes, SMALL_VISA).warnings == ()


def test_tilted_photo_is_straightened(frontal: Image.Image) -> None:
    tilted = frontal.rotate(-8, resample=Image.Resampling.BICUBIC, fillcolor=GREY_WALL)

    result = make_id_photo(to_bytes(tilted, quality=95), SMALL_VISA)

    assert result.straightened_degrees == pytest.approx(8 + tilt_degrees(find_face(frontal)), abs=1.5)


def _fill_cuts_shoulder(monkeypatch: pytest.MonkeyPatch) -> None:
    # Pretend straightening always leaves a white wedge against the shoulder, as on a tight phone selfie.
    real = id_photo.cut_sides
    monkeypatch.setattr(id_photo, "cut_sides", lambda alpha, box, area=None: ["photo edge"] if area is not None
                        else real(alpha, box))


def test_small_tilt_is_kept_when_straightening_would_cut_the_shoulder(
    frontal: Image.Image, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fill_cuts_shoulder(monkeypatch)
    tilted = frontal.rotate(-3, resample=Image.Resampling.BICUBIC, fillcolor=GREY_WALL)

    result = make_id_photo(to_bytes(tilted, quality=95), SMALL_VISA)

    assert result.straightened_degrees == 0


def test_larger_tilt_still_needs_straightening(frontal: Image.Image, monkeypatch: pytest.MonkeyPatch) -> None:
    _fill_cuts_shoulder(monkeypatch)
    tilted = frontal.rotate(-12, resample=Image.Resampling.BICUBIC, fillcolor=GREY_WALL)

    with pytest.raises(ValueError, match="shoulders run off the edge"):
        make_id_photo(to_bytes(tilted, quality=95), SMALL_VISA)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda im: im.rotate(-25, fillcolor=GREY_WALL), "tilted"),
        (lambda im: im.filter(ImageFilter.GaussianBlur(6)), "blurry"),
    ],
)
def test_refuses_bad_photos(frontal: Image.Image, change, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make_id_photo(to_bytes(change(frontal), quality=95), SMALL_VISA)


def test_refuses_dark_glasses(frontal: Image.Image) -> None:
    face = find_face(frontal)
    shaded = frontal.copy()
    draw = ImageDraw.Draw(shaded)
    radius = face.width * 0.13
    for x, y in (face.left_eye, face.right_eye):
        draw.ellipse((x - radius * 1.3, y - radius, x + radius * 1.3, y + radius), fill=(20, 20, 25))

    with pytest.raises(ValueError, match="eyes are hidden or covered"):
        make_id_photo(to_bytes(shaded, quality=95), SMALL_VISA)


def test_refuses_one_eye_covered(frontal: Image.Image) -> None:
    face = find_face(frontal)
    covered = frontal.copy()
    x, y = face.left_eye
    radius = face.width * 0.18
    ImageDraw.Draw(covered).rectangle((x - radius, y - radius, x + radius, y + radius), fill=(15, 15, 15))

    with pytest.raises(ValueError, match="eyes are hidden or covered"):
        make_id_photo(to_bytes(covered, quality=95), SMALL_VISA)


def test_refuses_closed_eyes(frontal: Image.Image, monkeypatch: pytest.MonkeyPatch) -> None:
    eyes_shut = replace(find_face(frontal), blink=0.9)
    monkeypatch.setattr(id_photo, "find_face", lambda image, near=None: eyes_shut)

    with pytest.raises(ValueError, match="eyes look closed"):
        make_id_photo(to_bytes(frontal, quality=95), SMALL_VISA)


@pytest.mark.parametrize("angle", [-8.0, 6.5])
def test_rotated_point_matches_pil_rotation(angle: float) -> None:
    canvas = Image.new("L", (400, 300), 0)
    canvas.putpixel((120, 90), 255)
    rotated = np.asarray(canvas.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True))
    y, x = np.unravel_index(int(rotated.argmax()), rotated.shape)

    assert rotated_point((120, 90), (400, 300), angle) == pytest.approx((x, y), abs=1.5)


def test_refuses_turned_head() -> None:
    angled_pose = (FIXTURES / "one_person_small_face.jpg").read_bytes()

    with pytest.raises(ValueError, match="not just your eyes"):
        make_id_photo(angled_pose, SMALL_VISA)


def test_refuses_photo_too_small_for_preset(frontal_bytes: bytes) -> None:
    with pytest.raises(ValueError, match="too small for US visa"):
        make_id_photo(frontal_bytes, photo_preset("us_visa"))


def test_tight_photo_is_framed_tighter_within_the_allowed_range(frontal: Image.Image) -> None:
    # Level first so no straightening happens, then crop so the target framing (head 60%) runs past the
    # shoulders while a head share of about 66% fits.
    level = frontal.rotate(tilt_degrees(find_face(frontal)), resample=Image.Resampling.BICUBIC, fillcolor=GREY_WALL)
    face = find_face(level)
    alpha = person_mask(level, face)
    head = face.chin_y - (alpha[:, int(face.left_x):int(face.right_x)] > 128).any(axis=1).argmax()
    half_width = head / 0.66 / 2
    tight = level.crop((int(face.center_x - half_width), 0, int(face.center_x + half_width), level.height))

    result = make_id_photo(to_bytes(tight, quality=95), SMALL_VISA)

    assert SMALL_VISA.head_target < result.head_ratio <= SMALL_VISA.head_ratio[1]


def test_refuses_when_shoulders_are_cut_off(frontal: Image.Image) -> None:
    face = find_face(frontal)
    tight = frontal.crop((int(face.left_x) - 15, 0, int(face.right_x) + 15, frontal.height))

    with pytest.raises(ValueError, match=f"shoulders.*{re.escape(SMALL_VISA.label)}.*further away"):
        make_id_photo(to_bytes(tight, quality=95), SMALL_VISA)


def test_refuses_when_top_of_head_is_cut_off(frontal: Image.Image) -> None:
    face = find_face(frontal)
    no_hair_top = frontal.crop((0, int(face.eye_y - face.width * 0.45), frontal.width, frontal.height))

    with pytest.raises(ValueError, match="top of your head"):
        make_id_photo(to_bytes(no_hair_top, quality=95), SMALL_VISA)


def test_refuses_group_photo() -> None:
    with pytest.raises(ValueError, match="Found 4 people"):
        make_id_photo((FIXTURES / "four_people.jpg").read_bytes(), SMALL_VISA)


@pytest.mark.parametrize(("photo_px", "copies"), [((600, 600), 6), ((413, 531), 8)])
def test_sheet_layout_fits_most_copies(photo_px: tuple[int, int], copies: int) -> None:
    positions = sheet_positions((1800, 1200), photo_px)

    assert len(positions) == copies
    assert all(0 <= x and x + photo_px[0] <= 1800 and 0 <= y and y + photo_px[1] <= 1200 for x, y in positions)


@pytest.mark.parametrize(("preset_id", "photo_px", "copies"), [("us_passport", (600, 600), 6), ("in_passport", (413, 531), 8)])
def test_real_print_presets_fill_the_sheet(preset_id: str, photo_px: tuple[int, int], copies: int) -> None:
    size = print_px(photo_preset(preset_id))

    assert size == photo_px
    assert len(sheet_positions((1800, 1200), size)) == copies


def test_print_sheet_is_4x6_at_300_dpi(frontal_bytes: bytes) -> None:
    small_print = replace(photo_preset("us_passport"), print_mm=(12.7, 12.7))

    sheet = make_print_sheet(frontal_bytes, small_print)

    image = Image.open(io.BytesIO(sheet.data))
    assert image.size == (1800, 1200)
    assert image.info.get("dpi") == pytest.approx((300, 300), abs=1)
    assert sheet.copies == 96


def test_print_sheet_needs_a_printable_preset(frontal_bytes: bytes) -> None:
    with pytest.raises(ValueError, match="upload only"):
        make_print_sheet(frontal_bytes, photo_preset("us_visa"))


def test_large_phone_photo_is_processed_at_a_capped_size(frontal: Image.Image, monkeypatch) -> None:
    # Full 12 MP phone photos needed ~2.5 GB and got the 2 GB container killed.
    scale = 4000 / max(frontal.size)
    big = frontal.resize((round(frontal.width * scale), round(frontal.height * scale)), Image.Resampling.LANCZOS)
    sizes = []
    real_find_face = id_photo.find_face
    monkeypatch.setattr(id_photo, "find_face", lambda image, **kw: sizes.append(image.size) or real_find_face(image, **kw))

    make_id_photo(to_bytes(big, quality=90), SMALL_VISA)

    assert max(sizes[0]) == MAX_WORKING_SIDE


def _face_with_eye_shade(eye_shade: float) -> FaceGeometry:
    return FaceGeometry(left_eye=(40.0, 50.0), right_eye=(60.0, 50.0), chin_y=90.0, left_x=30.0, right_x=70.0,
                        nose_x=50.0, eye_shade=eye_shade)


def test_dark_but_bare_eyes_get_a_warning_not_a_refusal() -> None:
    # Dark brown eyes narrowed by a smile scored 0.33; light tinted sunglasses 0.31.
    assert check_eyes(_face_with_eye_shade(0.31)) == (DARK_EYES_WARNING,)


def test_clearly_visible_eyes_get_no_warning() -> None:
    assert check_eyes(_face_with_eye_shade(0.5)) == ()


def test_covered_eyes_are_still_refused() -> None:
    with pytest.raises(ValueError, match="eyes are hidden or covered"):
        check_eyes(_face_with_eye_shade(0.2))


@pytest.mark.parametrize(
    ("score", "contrast", "tidied"),
    [(0.0, 50.0, False), (0.5, 50.0, True), (0.0, 260.0, True)],
)
def test_hair_edge_is_tidied_when_wall_shows_in_the_hair_or_hair_stands_out_from_it(
    frontal_bytes: bytes, monkeypatch, score: float, contrast: float, tidied: bool
) -> None:
    calls = []
    monkeypatch.setattr(id_photo, "background_in_hair", lambda image, alpha, face: score)
    monkeypatch.setattr(id_photo, "hair_wall_contrast", lambda image, alpha, face: contrast)
    monkeypatch.setattr(id_photo, "tidy_hair_edge", lambda image, alpha, face: calls.append(1) or alpha)
    monkeypatch.setattr(id_photo, "tidy_shoulders", lambda alpha, face: calls.append(2) or alpha)

    make_id_photo(frontal_bytes, SMALL_VISA)

    assert calls == ([1, 2] if tidied else [])
