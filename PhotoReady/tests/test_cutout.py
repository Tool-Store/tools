from pathlib import Path

import numpy as np
import pytest
from PIL import Image

import cutout
from constants import MASK_SNAP_FROM
from cutout import cross_check, keep_face_region, person_mask
from face_detect import find_face

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def photo_and_mask() -> tuple[Image.Image, np.ndarray, object]:
    image = Image.open(FIXTURES / "one_person_small_face.jpg").convert("RGB")
    face = find_face(image)
    return image, person_mask(image, face), face


def test_mask_matches_photo_and_marks_the_face(photo_and_mask) -> None:
    image, alpha, face = photo_and_mask

    assert alpha.shape == (image.height, image.width) and alpha.dtype == np.uint8
    assert alpha[int(face.eye_y), int(face.center_x)] == 255
    assert alpha[5, 5] == 0


def test_near_solid_values_are_snapped_to_solid(photo_and_mask) -> None:
    _, alpha, _ = photo_and_mask

    assert not ((alpha >= MASK_SNAP_FROM) & (alpha < 255)).any()


def test_keep_face_region_drops_separate_blobs() -> None:
    alpha = np.zeros((100, 100), dtype=np.uint8)
    alpha[40:100, 30:60] = 255  # the person
    alpha[5:15, 80:95] = 255  # a plant leaf elsewhere

    kept = keep_face_region(alpha, (45, 50))

    assert kept[50, 45] == 255 and kept[10, 85] == 0


def test_faint_mask_far_from_person_is_dropped_but_soft_edges_stay() -> None:
    alpha = np.zeros((200, 200), dtype=np.uint8)
    alpha[80:200, 60:120] = 255  # the person
    alpha[80:200, 120:123] = 90  # soft edge right next to them (hair, shoulder)
    alpha[0:200, 180:185] = 60  # faint streak far away, e.g. the edge left by straightening

    kept = keep_face_region(alpha, (90, 100))

    assert (kept[80:200, 120:123] == 90).all()
    assert (kept[:, 180:185] == 0).all()


def _person_confidence() -> np.ndarray:
    """Segmenter view: a person block in the middle, background elsewhere."""
    confidence = np.zeros((200, 200), dtype=np.float32)
    confidence[40:200, 60:140] = 1.0
    return confidence


def test_cross_check_fills_clothes_the_cutout_was_unsure_about() -> None:
    alpha = np.zeros((200, 200), dtype=np.uint8)
    alpha[40:200, 60:140] = 110  # light shirt on a light wall: cutout only half sure

    combined = cross_check(alpha, _person_confidence())

    assert (combined[100:180, 80:120] == 255).all()


def test_cross_check_removes_things_far_from_the_person() -> None:
    alpha = np.zeros((200, 200), dtype=np.uint8)
    alpha[40:200, 60:140] = 255
    alpha[0:30, 0:40] = 255  # someone behind, or leaves, joined to nothing the segmenter calls a person

    combined = cross_check(alpha, _person_confidence())

    assert (combined[0:30, 0:40] == 0).all()


def test_cross_check_keeps_soft_edges_next_to_the_person() -> None:
    alpha = np.zeros((200, 200), dtype=np.uint8)
    alpha[40:200, 60:140] = 255
    alpha[40:200, 140:142] = 90  # hair strands just outside the segmenter's coarse outline (edge zone: 1%)

    combined = cross_check(alpha, _person_confidence())

    assert (combined[40:200, 140:142] == 90).all()


def test_cross_check_is_skipped_when_segmenter_sees_no_person() -> None:
    alpha = np.zeros((200, 200), dtype=np.uint8)
    alpha[40:200, 60:140] = 200

    combined = cross_check(alpha, np.zeros((200, 200), dtype=np.float32))

    assert np.array_equal(combined, alpha)


def test_keep_face_region_needs_person_at_face() -> None:
    with pytest.raises(ValueError, match="separate you from the background"):
        keep_face_region(np.zeros((50, 50), dtype=np.uint8), (25, 25))


def test_missing_model_fails_fast(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, photo_and_mask) -> None:
    image, _, face = photo_and_mask
    monkeypatch.setenv("PHOTOREADY_MODELS_DIR", str(tmp_path))
    cutout._session.cache_clear()

    with pytest.raises(RuntimeError, match="isnet-general-use.onnx is missing"):
        person_mask(image, face)
    cutout._session.cache_clear()
