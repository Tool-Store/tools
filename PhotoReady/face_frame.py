"""Face geometry: tilt, head turn, top of head, and the crop box that meets a preset's head and eye rules. Pure."""

import math
from dataclasses import dataclass

import cv2
import numpy as np

from presets import PhotoPreset

# Without an eye-height rule, this share of the spare height goes above the head; the rest shows the shoulders.
_SPARE_HEIGHT_ABOVE_HEAD = 0.35
# Mask values above this count as the person when measuring.
_PERSON_LEVEL = 128
_FILL_MARGIN_PX = 2
# A sliver of rotation fill in a corner (a straightened 4-degree portrait touched 0.05% of the crop) is not
# a cut-off shoulder; a real cut touches far more.
_FILL_TOUCH_TOLERANCE = 0.001


@dataclass(frozen=True)
class FaceGeometry:
    """Face points in image pixels, plus how closed and how shaded the eyes look."""

    left_eye: tuple[float, float]
    right_eye: tuple[float, float]
    chin_y: float
    left_x: float
    right_x: float
    nose_x: float
    blink: float = 0.0  # 0 = eyes open, 1 = closed (the higher of the two eyes)
    eye_shade: float = 1.0  # darker eye area over cheek brightness; sunglasses or a covered eye make it low

    @property
    def eye_y(self) -> float:
        return (self.left_eye[1] + self.right_eye[1]) / 2

    @property
    def center_x(self) -> float:
        return (self.left_x + self.right_x) / 2

    @property
    def width(self) -> float:
        return self.right_x - self.left_x


@dataclass(frozen=True)
class CropBox:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top

    def rounded(self) -> tuple[int, int, int, int]:
        return round(self.left), round(self.top), round(self.right), round(self.bottom)


def tilt_degrees(face: FaceGeometry) -> float:
    """Angle of the eye line; positive when the right-hand eye in the image sits lower."""
    dx = face.right_eye[0] - face.left_eye[0]
    dy = face.right_eye[1] - face.left_eye[1]
    return math.degrees(math.atan2(dy, dx))


def turn_ratio(face: FaceGeometry) -> float:
    """How far the nose sits from the face centre, as a share of face width (0 = looking straight on)."""
    return abs(face.nose_x - face.center_x) / face.width


def head_top(alpha: np.ndarray, face: FaceGeometry) -> int:
    """Top of the hair: the first person row above the face, looking only within the face's columns."""
    columns = alpha[:, max(0, int(face.left_x)):int(face.right_x) + 1] > _PERSON_LEVEL
    rows = np.flatnonzero(columns.any(axis=1))
    if rows.size == 0:
        raise ValueError("Could not find the person's outline. Use a photo with the head and shoulders clearly visible.")
    return int(rows[0])


def head_cut_off(alpha: np.ndarray, face: FaceGeometry, photo_area: np.ndarray | None = None) -> bool:
    """Whether the hair runs into the top of the photo, or into the fill left by straightening, above the eyes."""
    rows, cols = slice(0, int(face.eye_y)), slice(max(0, int(face.left_x)), int(face.right_x) + 1)
    if (alpha[0, cols] > _PERSON_LEVEL).any():
        return True
    return photo_area is not None and _touches_fill(alpha[rows, cols], photo_area[rows, cols])


def crop_box(face: FaceGeometry, head_top_y: float, preset: PhotoPreset) -> CropBox:
    """Box with the preset's aspect ratio where the head fills the target share and the eyes sit in range."""
    height = (face.chin_y - head_top_y) / preset.head_target
    width = height * preset.width_px / preset.height_px
    if preset.eye_from_bottom:
        eye_target = sum(preset.eye_from_bottom) / 2
        top = face.eye_y - (1 - eye_target) * height
    else:
        top = head_top_y - (1 - preset.head_target) * _SPARE_HEIGHT_ABOVE_HEAD * height
    left = face.center_x - width / 2
    return CropBox(left, top, left + width, top + height)


def cut_sides(alpha: np.ndarray, box: CropBox, photo_area: np.ndarray | None = None) -> list[str]:
    """Where the person is cut off inside the crop: at a canvas edge the crop runs past, or, after straightening,
    against the fill left by the rotation ("photo edge"). `photo_area` marks pixels that came from the photo."""
    height, width = alpha.shape
    left, top, right, bottom = box.rounded()
    rows = slice(max(0, top), min(height, bottom))
    cols = slice(max(0, left), min(width, right))
    edges = {
        "top": (top < 0, alpha[0, cols]),
        "bottom": (bottom > height, alpha[height - 1, cols]),
        "left": (left < 0, alpha[rows, 0]),
        "right": (right > width, alpha[rows, width - 1]),
    }
    cut = [side for side, (outside, edge) in edges.items() if outside and (edge > _PERSON_LEVEL).any()]
    if photo_area is not None and _touches_fill(alpha[rows, cols], photo_area[rows, cols]):
        cut.append("photo edge")
    return cut


def _touches_fill(alpha: np.ndarray, photo_area: np.ndarray) -> bool:
    # Grow the fill a little so a person ending right at its border still counts as touching it.
    near_fill = cv2.dilate((~photo_area).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=_FILL_MARGIN_PX) > 0
    touching = int((near_fill & (alpha > _PERSON_LEVEL)).sum())
    return touching > alpha.size * _FILL_TOUCH_TOLERANCE
