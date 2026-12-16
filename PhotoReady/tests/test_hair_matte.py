import cv2
import numpy as np
from PIL import Image

from face_frame import FaceGeometry
from hair_matte import matte_hair

HAIR, WALL, SKIN = (30, 25, 25), (225, 190, 195), (200, 150, 120)


def _head(loose_strands: bool = False) -> tuple[Image.Image, np.ndarray, FaceGeometry, dict[str, np.ndarray]]:
    """Dark hair around a face on a pink wall, with shoulders below the chin. Like the cutout on a real
    phone photo, the mask also marks a band of wall around the hair as solid person."""
    rows, cols = np.mgrid[0:400, 0:400]
    distance = np.hypot((cols - 200) / 110, (rows - 200) / 130)
    hair = distance < 1
    face_oval = ((cols - 200) / 70) ** 2 + ((rows - 215) / 95) ** 2 < 1
    shoulders = rows >= 330
    pixels = np.full((400, 400, 3), WALL, dtype=np.float64)
    pixels[hair | shoulders] = HAIR
    fringe = (distance >= 1) & (distance < 1.06) & (rows < 300)
    strands = fringe & ((cols + rows) % 4 == 0)
    if loose_strands:
        # Thin strands with wall showing between them, all of which the cutout marked as solid.
        pixels[strands] = HAIR
    pixels[face_oval] = SKIN
    alpha = np.where((distance < 1.07) | shoulders, 255, 0).astype(np.uint8)
    face = FaceGeometry(left_eye=(170, 190), right_eye=(230, 190), chin_y=300, left_x=130, right_x=270, nose_x=200)
    areas = {"hair": hair, "face": face_oval, "fringe": fringe, "strands": strands,
             "wall_band": (alpha == 255) & ~hair & ~shoulders}
    return Image.fromarray(pixels.astype(np.uint8)), alpha, face, areas


def test_wall_the_cutout_took_for_hair_is_removed() -> None:
    image, alpha, face, areas = _head()

    matted = matte_hair(image, alpha, face)

    upper = np.zeros_like(alpha, dtype=bool)
    upper[: int(face.eye_y)] = True
    assert matted[areas["wall_band"] & upper].mean() < 40


def test_loose_strands_stay_and_the_wall_between_them_goes() -> None:
    image, alpha, face, areas = _head(loose_strands=True)

    matted = matte_hair(image, alpha, face)

    above_eyes = np.zeros_like(alpha, dtype=bool)
    above_eyes[: int(face.eye_y)] = True
    strands = areas["strands"] & above_eyes
    gaps = areas["fringe"] & ~areas["strands"] & above_eyes
    assert matted[strands].mean() > 200
    assert matted[gaps].mean() < 40


def test_hair_stays_solid_and_the_face_is_never_touched() -> None:
    image, alpha, face, areas = _head()

    matted = matte_hair(image, alpha, face)

    inner_hair = cv2.erode(areas["hair"].astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
    assert (matted[inner_hair] == 255).all()
    assert (matted[areas["face"]] == alpha[areas["face"]]).all()


def test_clothes_below_the_chin_keep_the_cutout_outline() -> None:
    image, alpha, face, _ = _head()

    matted = matte_hair(image, alpha, face)

    below = int(face.chin_y + face.width * 0.2)
    assert (matted[below:] == alpha[below:]).all()
