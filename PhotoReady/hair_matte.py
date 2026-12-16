"""Soft hair edge: the band around the hair is worked out by alpha matting from the photo's own colours.

Strands stay soft and the wall showing between them goes, where a keep-or-drop cut looked chopped.
Only the mask changes; no pixel of the photo is touched, and the face stays solid.
"""

import cv2
import numpy as np
from PIL import Image
from pymatting import estimate_alpha_cf

from cutout import face_oval, tidy_hair_edge
from face_frame import FaceGeometry

# Matting covers the head, in face widths: this far above the eyes and to each side of the face centre.
_ABOVE_EYES, _HALF_WIDTH = 2.2, 2.5
# The solve also sees this far below the chin, so the hair beside the jaw is judged with the shoulders in view.
_BELOW_CHIN = 0.4
# It runs on a copy no longer than this, about half a second on one CPU for a 12 MP photo.
_WORK_SIDE = 900
# Band left to matting on each side of the outline, share of face width. Tuned on long, tied-up and short hair
# against pink, grey and patterned walls: wider bands blurred clothes into the wall.
_BAND_SHARE = 0.03
# Mask values above this count as maybe the person, at least this as surely the person.
_MAYBE_LEVEL, _SURE_LEVEL = 20, 250
# Matting hands over to the cutout's own outline over this share of face width, centred on the chin.
_CHIN_BLEND_SHARE = 0.15
_UNKNOWN, _SURE = 0.5, 1.0


def matte_hair(image: Image.Image, alpha: np.ndarray, face: FaceGeometry) -> np.ndarray:
    """0-255 mask whose head outline is matted: soft where hair and wall mix, solid on the hair, clear on the
    wall. Below the chin the clothes keep the cutout's outline."""
    width = face.width
    left = int(max(0, face.center_x - width * _HALF_WIDTH))
    right = int(min(alpha.shape[1], face.center_x + width * _HALF_WIDTH))
    top = int(max(0, face.eye_y - width * _ABOVE_EYES))
    bottom = int(min(alpha.shape[0], face.chin_y + width * _BELOW_CHIN))
    if right <= left or bottom <= top:
        return alpha
    cutout = alpha[top:bottom, left:right]
    # Wall the cutout took for hair is not sure hair, so the tidied outline picks the core and matting the rest.
    core = tidy_hair_edge(image, alpha, face)[top:bottom, left:right]
    scale = min(1.0, _WORK_SIDE / max(cutout.shape))
    small = (max(1, round(cutout.shape[1] * scale)), max(1, round(cutout.shape[0] * scale)))
    trimap = _trimap(cv2.resize(cutout, small, interpolation=cv2.INTER_AREA),
                     cv2.resize(core, small, interpolation=cv2.INTER_AREA), max(1, round(width * scale * _BAND_SHARE)))
    pixels = image.crop((left, top, right, bottom)).resize(small, Image.Resampling.LANCZOS)
    matte = estimate_alpha_cf(np.asarray(pixels, dtype=np.float64) / 255, trimap)

    full = (cutout.shape[1], cutout.shape[0])
    matted = cv2.resize(matte.astype(np.float32), full, interpolation=cv2.INTER_LINEAR) * 255
    unknown = cv2.resize((trimap == _UNKNOWN).astype(np.uint8), full, interpolation=cv2.INTER_NEAREST) > 0
    sure = cv2.resize((trimap == _SURE).astype(np.uint8), full, interpolation=cv2.INTER_NEAREST) > 0
    rows, cols = np.mgrid[top:bottom, 0:right - left].astype(np.float32)
    head = np.clip((face.chin_y - rows) / (width * _CHIN_BLEND_SHARE) + 0.5, 0, 1)
    region = np.where(unknown, head * matted + (1 - head) * cutout, np.where(sure, 255, core))
    # The face is never matted away: what the cutout marked solid inside the face oval stays solid.
    face_kept = face_oval(rows, cols, (face.center_x - left, face.eye_y), width) & (cutout == 255)
    out = alpha.copy()
    out[top:bottom, left:right] = np.where(face_kept, 255, np.clip(np.rint(region), 0, 255)).astype(np.uint8)
    return out


def _trimap(cutout: np.ndarray, core: np.ndarray, band: int) -> np.ndarray:
    """Sure person (1), sure background (0) and the band between them that matting decides (0.5)."""
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * band + 1, 2 * band + 1))
    sure = cv2.erode((core >= _SURE_LEVEL).astype(np.uint8), kernel) > 0
    maybe = cv2.dilate((cutout > _MAYBE_LEVEL).astype(np.uint8), kernel) > 0
    return np.where(sure, _SURE, np.where(maybe, _UNKNOWN, 0.0))
