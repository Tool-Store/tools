from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

import cutout
from constants import MASK_SNAP_FROM, MAX_BACKGROUND_IN_HAIR
from cutout import (
    background_in_hair,
    cross_check,
    fade_far_soft_edges,
    keep_face_region,
    person_mask,
    tidy_hair_edge,
    tidy_shoulders,
)
from face_detect import find_face
from face_frame import FaceGeometry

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


def test_wide_soft_haze_fades_out_but_hair_edges_and_person_stay() -> None:
    alpha = np.zeros((200, 200), dtype=np.uint8)
    alpha[60:200, 60:120] = 255  # the person
    alpha[60:200, 120:124] = 120  # hair strands right at the edge
    alpha[60:200, 124:180] = 80  # a wide ghost patch of wall joined to the hair

    faded = fade_far_soft_edges(alpha, face_width=50)

    assert (faded[60:200, 60:120] == 255).all()
    assert (faded[60:200, 120:122] == 120).all()
    assert (faded[60:200, 150:180] == 0).all()


def _head_on_leaves(patch: bool) -> tuple[Image.Image, np.ndarray, FaceGeometry]:
    """Dark hair over a skin-coloured face on green leaves; optionally a leafy patch the mask calls hair."""
    pixels = np.full((300, 300, 3), (60, 150, 60), dtype=np.uint8)
    alpha = np.zeros((300, 300), dtype=np.uint8)
    pixels[60:300, 90:210], alpha[60:300, 90:210] = (50, 35, 25), 255  # hair and head outline
    pixels[120:300, 110:190] = (200, 150, 120)  # face
    if patch:
        pixels[60:110, 90:150] = (60, 150, 60)  # leaves the mask wrongly kept as solid hair
    face = FaceGeometry(left_eye=(130, 160), right_eye=(170, 160), chin_y=250, left_x=110, right_x=190, nose_x=150)
    return Image.fromarray(pixels), alpha, face


def test_background_in_hair_is_high_only_when_leaves_are_kept_as_hair() -> None:
    clean = background_in_hair(*_head_on_leaves(patch=False))
    leafy = background_in_hair(*_head_on_leaves(patch=True))

    assert clean < 0.05
    assert leafy > MAX_BACKGROUND_IN_HAIR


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


def test_cutout_model_runs_lean_for_a_small_container() -> None:
    options = cutout._session().get_session_options()

    assert not options.enable_cpu_mem_arena and not options.enable_mem_pattern
    assert options.intra_op_num_threads == 1 and options.inter_op_num_threads == 1


def _head_on_pink_wall() -> tuple[Image.Image, np.ndarray, FaceGeometry, np.ndarray, np.ndarray]:
    """Dark hair around a face on a pink wall. Like the cutout on a real phone photo, the mask also marks a
    band of wall around the hair and a loose strand above the head as solid person."""
    rows, cols = np.mgrid[0:400, 0:400]
    hair = ((cols - 200) / 110) ** 2 + ((rows - 200) / 130) ** 2 < 1
    face_oval = ((cols - 200) / 70) ** 2 + ((rows - 215) / 95) ** 2 < 1
    pixels = np.full((400, 400, 3), (225, 190, 195), dtype=np.uint8)
    pixels[hair] = (30, 25, 25)
    pixels[face_oval] = (200, 150, 120)
    alpha = np.where(((cols - 200) / 118) ** 2 + ((rows - 200) / 138) ** 2 < 1, 255, 0).astype(np.uint8)
    pixels[30:70, 199:201], alpha[30:70, 199:201] = (30, 25, 25), 255  # a flyaway strand
    face = FaceGeometry(left_eye=(170, 190), right_eye=(230, 190), chin_y=300, left_x=130, right_x=270, nose_x=200)
    return Image.fromarray(pixels), alpha, face, hair, face_oval


def test_tidy_hair_edge_drops_the_wall_band_and_flyaways_above_the_ears() -> None:
    image, alpha, face, hair, _ = _head_on_pink_wall()

    tidied = tidy_hair_edge(image, alpha, face)

    wall_band = (alpha == 255) & ~hair
    upper = np.zeros_like(hair)
    upper[: int(face.eye_y)] = True
    assert tidied[wall_band & upper].mean() < 40
    assert tidied[30:60, 199:201].max() < 40


def test_tidy_hair_edge_keeps_the_hair_and_never_touches_the_face() -> None:
    image, alpha, face, hair, face_oval = _head_on_pink_wall()

    tidied = tidy_hair_edge(image, alpha, face)

    inner_hair = cv2.erode(hair.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    assert (tidied[inner_hair] == 255).all()
    assert (tidied[face_oval] == alpha[face_oval]).all()


def test_tidy_hair_edge_fades_see_through_fringe_beside_the_temples() -> None:
    # Loose hair over a grey bin beside the temple came out as a grey wedge: see-through mask inside the
    # face oval. Fading it never changes solid pixels, so the face stays as it is.
    rows, cols = np.mgrid[0:400, 0:400]
    distance = np.hypot(cols - 200, rows - 200)
    alpha = np.where(distance < 60, 255, np.where(distance < 75, 128, 0)).astype(np.uint8)
    image = Image.fromarray(np.full((400, 400, 3), (110, 110, 110), dtype=np.uint8))
    face = FaceGeometry(left_eye=(170, 190), right_eye=(230, 190), chin_y=300, left_x=130, right_x=270, nose_x=200)

    tidied = tidy_hair_edge(image, alpha, face)

    assert tidied[(distance > 68) & (distance < 75) & (rows < 300)].max() == 0
    assert (tidied[distance < 60] == 255).all()


def test_tidy_shoulders_drops_a_cable_and_see_through_clutter_but_keeps_the_shoulder() -> None:
    # Cables piled behind a shoulder came out as a thin solid strip and a grey see-through patch.
    alpha = np.zeros((400, 400), dtype=np.uint8)
    alpha[250:, 60:340] = 255  # shoulders
    alpha[200:250, 300:306] = 255  # a cable standing up from the shoulder
    alpha[200:250, 340:390] = 120  # see-through clutter beside it
    face = FaceGeometry(left_eye=(170, 110), right_eye=(230, 110), chin_y=190, left_x=130, right_x=270, nose_x=200)

    tidied = tidy_shoulders(alpha, face)

    assert tidied[215:245, 300:306].max() < 40
    assert tidied[215:250, 360:390].max() == 0
    assert (tidied[270:, 80:320] == 255).all()
    assert (tidied[:190] == alpha[:190]).all()


def test_tidy_shoulders_eases_in_below_the_chin_so_hair_falling_past_it_has_no_step() -> None:
    # Long hair falling past the chin is a thin strip too; cutting it right at the chin left a step.
    alpha = np.zeros((400, 400), dtype=np.uint8)
    alpha[250:, 60:340] = 255
    alpha[150:250, 330:336] = 255  # a lock of hair falling past the chin
    face = FaceGeometry(left_eye=(170, 110), right_eye=(230, 110), chin_y=190, left_x=130, right_x=270, nose_x=200)

    lock = tidy_shoulders(alpha, face)[150:250, 330:336].mean(axis=1)

    assert lock[:40].min() == 255
    assert np.all(np.diff(lock[40:60]) <= 0) and lock[40:60].max() > lock[40:60].min() > 0
    assert lock[80:95].max() < 40
