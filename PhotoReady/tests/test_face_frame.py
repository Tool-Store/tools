import numpy as np
import pytest

from face_frame import (
    CropBox,
    FaceGeometry,
    crop_box,
    cut_sides,
    head_cut_off,
    head_top,
    tilt_degrees,
    turn_ratio,
)
from presets import photo_preset


def _face(left_eye=(450.0, 500.0), right_eye=(550.0, 500.0), chin_y=600.0, nose_x=500.0) -> FaceGeometry:
    return FaceGeometry(left_eye=left_eye, right_eye=right_eye, chin_y=chin_y, left_x=420.0, right_x=580.0,
                        nose_x=nose_x)


def test_level_eyes_have_no_tilt() -> None:
    assert tilt_degrees(_face()) == pytest.approx(0)


def test_tilt_follows_eye_line() -> None:
    assert tilt_degrees(_face(right_eye=(550.0, 510.0))) == pytest.approx(5.71, abs=0.01)


def test_turn_ratio_measures_nose_offset() -> None:
    assert turn_ratio(_face()) == pytest.approx(0)
    assert turn_ratio(_face(nose_x=532.0)) == pytest.approx(0.2)


def test_us_crop_meets_head_and_eye_rules() -> None:
    preset = photo_preset("us_visa")

    box = crop_box(_face(), head_top_y=400.0, preset=preset)

    assert box.width == pytest.approx(box.height)
    assert (600 - 400) / box.height == pytest.approx(preset.head_target)
    eye_from_bottom = (box.bottom - 500) / box.height
    assert preset.eye_from_bottom[0] <= eye_from_bottom <= preset.eye_from_bottom[1]
    assert (box.left + box.right) / 2 == pytest.approx(500)


def test_india_crop_keeps_whole_head_inside_tight_frame() -> None:
    preset = photo_preset("in_passport")

    box = crop_box(_face(), head_top_y=400.0, preset=preset)

    assert box.width / box.height == pytest.approx(630 / 810)
    assert (600 - 400) / box.height == pytest.approx(preset.head_target)
    assert box.top < 400 and box.bottom > 600


def test_head_top_is_first_person_row_above_face() -> None:
    alpha = np.zeros((1000, 1000), dtype=np.uint8)
    alpha[380:1000, 430:570] = 255
    alpha[100:120, 0:50] = 255  # unrelated blob outside the face columns

    assert head_top(alpha, _face()) == 380


def test_head_top_needs_a_person() -> None:
    with pytest.raises(ValueError, match="person"):
        head_top(np.zeros((100, 100), dtype=np.uint8), _face())


def test_head_cut_off_when_hair_reaches_the_top_or_the_straightening_fill() -> None:
    alpha = np.zeros((1000, 1000), dtype=np.uint8)
    alpha[380:1000, 430:570] = 255
    assert not head_cut_off(alpha, _face())

    alpha[0:380, 470:530] = 255
    assert head_cut_off(alpha, _face())

    tilted_top = np.ones((1000, 1000), dtype=bool)
    tilted_top[:400] = False  # rotation fill reaching down to the hair
    assert head_cut_off(np.where(np.arange(1000)[:, None] < 400, 0, alpha), _face(), tilted_top)


def test_cut_sides_flags_body_running_out_of_photo() -> None:
    alpha = np.zeros((1000, 1000), dtype=np.uint8)
    alpha[400:1000, 300:700] = 255  # shoulders reach the bottom edge

    assert cut_sides(alpha, CropBox(250, 300, 750, 1100)) == ["bottom"]
    assert cut_sides(alpha, CropBox(250, 300, 750, 900)) == []


def test_cut_sides_flags_person_reaching_fill_left_by_straightening() -> None:
    alpha = np.zeros((1000, 1000), dtype=np.uint8)
    alpha[400:1000, 300:700] = 255
    photo_area = np.ones((1000, 1000), dtype=bool)
    photo_area[:, 650:] = False  # fill added by rotating the photo; the shoulder runs into it

    assert cut_sides(alpha, CropBox(250, 300, 750, 900), photo_area) == ["photo edge"]
    assert cut_sides(alpha, CropBox(250, 300, 750, 900), np.ones((1000, 1000), dtype=bool)) == []


def test_cut_sides_ignores_tiny_corner_touching_fill() -> None:
    # Straightening a few degrees can leave a thin sliver of fill in a corner next to the shoulder.
    alpha = np.zeros((1000, 1000), dtype=np.uint8)
    alpha[400:1000, 300:700] = 255
    photo_area = np.ones((1000, 1000), dtype=bool)
    photo_area[880:, 698:] = False

    assert cut_sides(alpha, CropBox(250, 300, 750, 900), photo_area) == []


def test_cut_sides_flags_long_cut_beside_shoulder_in_a_big_crop() -> None:
    # A phone photo straightened a few degrees: the shoulder ends along a wedge of fill for a long stretch.
    # Little of the crop's area touches it, but the straight white cut is plain to see.
    alpha = np.zeros((2000, 2000), dtype=np.uint8)
    alpha[1000:2000, 300:1700] = 255
    photo_area = np.ones((2000, 2000), dtype=bool)
    photo_area[1500:, :300] = False

    assert cut_sides(alpha, CropBox(100, 100, 1900, 1900), photo_area) == ["photo edge"]


def test_cut_sides_allows_empty_background_outside_photo() -> None:
    alpha = np.zeros((1000, 1000), dtype=np.uint8)
    alpha[100:700, 400:600] = 255  # person fully inside, nothing at the edges

    assert cut_sides(alpha, CropBox(-100, -100, 1100, 1100)) == []
