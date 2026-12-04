from pathlib import Path

import pytest
from PIL import Image, ImageFilter

import face_detect
from constants import MAX_BLUR_SCORE
from face_detect import blur_score, find_face

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def one_person() -> Image.Image:
    return Image.open(FIXTURES / "one_person_small_face.jpg").convert("RGB")


def test_finds_small_face_in_tall_photo(one_person: Image.Image) -> None:
    face = find_face(one_person)

    assert 50 < face.width < 100
    assert face.left_eye[0] < face.right_eye[0]
    assert face.eye_y < face.chin_y
    assert 150 < face.center_x < 300


def test_open_eyes_without_dark_glasses() -> None:
    face = find_face(Image.open(FIXTURES / "one_person_frontal.jpg").convert("RGB"))

    assert face.blink < 0.5
    assert face.eye_shade > 0.45


def test_large_photo_gives_same_face_in_its_own_pixels(one_person: Image.Image) -> None:
    big = one_person.resize((one_person.width * 4, one_person.height * 4))

    small_face, big_face = find_face(one_person), find_face(big)

    assert big_face.center_x == pytest.approx(small_face.center_x * 4, rel=0.05)
    assert big_face.chin_y == pytest.approx(small_face.chin_y * 4, rel=0.05)


def test_refuses_group_photo() -> None:
    with pytest.raises(ValueError, match="Found 4 people"):
        find_face(Image.open(FIXTURES / "four_people.jpg").convert("RGB"))


def test_refuses_two_people_side_by_side(one_person: Image.Image) -> None:
    pair = Image.new("RGB", (one_person.width * 2, one_person.height), "white")
    pair.paste(one_person, (0, 0))
    pair.paste(one_person, (one_person.width, 0))

    with pytest.raises(ValueError, match="Found 2 people"):
        find_face(pair)


def test_face_near_a_point_is_picked_without_the_one_person_rule(one_person: Image.Image) -> None:
    pair = Image.new("RGB", (one_person.width * 2, one_person.height), "white")
    pair.paste(one_person, (0, 0))
    pair.paste(one_person, (one_person.width, 0))
    left_face = find_face(one_person)

    face = find_face(pair, near=(left_face.center_x, left_face.eye_y))

    assert face.center_x == pytest.approx(left_face.center_x, abs=5)


def test_ignores_small_face_far_behind() -> None:
    frontal = Image.open(FIXTURES / "one_person_frontal.jpg").convert("RGB")
    with_stranger = frontal.copy()
    with_stranger.paste(frontal.resize((frontal.width // 4, frontal.height // 4)), (0, 0))

    face = find_face(with_stranger)

    assert face.center_x == pytest.approx(find_face(frontal).center_x, abs=5)


def test_refuses_photo_without_face() -> None:
    with pytest.raises(ValueError, match="No face found"):
        find_face(Image.new("RGB", (600, 800), (180, 200, 220)))


def test_blur_score_drops_for_blurred_photo(one_person: Image.Image) -> None:
    face = find_face(one_person)
    blurred = one_person.filter(ImageFilter.GaussianBlur(4))

    assert blur_score(one_person, face) < MAX_BLUR_SCORE
    assert blur_score(blurred, face) > MAX_BLUR_SCORE


def test_missing_model_fails_fast(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, one_person: Image.Image) -> None:
    monkeypatch.setenv("PHOTOREADY_MODELS_DIR", str(tmp_path))
    face_detect._landmarker.cache_clear()

    with pytest.raises(RuntimeError, match="face_landmarker.task is missing"):
        find_face(one_person)
    face_detect._landmarker.cache_clear()
