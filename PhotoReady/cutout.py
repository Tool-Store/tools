"""Person mask: ISNet draws the fine outline, a selfie segmenter checks what is really the person.

Both models only label pixels; no pixel of the photo is ever changed here.
"""

import threading
from functools import cache

import cv2
import mediapipe as mp
import numpy as np
import onnxruntime as ort
from PIL import Image

from constants import (
    CUTOUT_MODEL_FILE,
    MASK_SNAP_FROM,
    SEGMENTER_MODEL_FILE,
    model_path,
)
from face_frame import FaceGeometry

# ISNet expects a 1024 x 1024 input, scaled to 0-1 by its brightest value, minus 0.5.
_MODEL_SIDE = 1024
_INPUT_MEAN = 0.5
_PERSON_LEVEL = 128
# Soft mask values count as the person's edge only this close to them (share of the photo's long side).
_EDGE_REACH_SHARE = 0.01
_MIN_EDGE_REACH_PX = 3
# The segmenter works at 256 x 256, so it runs on a square around the face, this many face widths wide.
_SEGMENT_WINDOW_FACES = 6
# Segmenter confidence that a pixel is the person: above "sure" the mask is filled in (light clothes the
# cutout doubted); with no "maybe" nearby the mask is cleared (people behind, leaves above the hair).
_SURE_PERSON, _MAYBE_PERSON = 0.9, 0.5
# Its outline is coarse, so the filled area is shrunk and the kept area grown by these shares of the window.
_SURE_SHRINK_SHARE, _NEAR_GROW_SHARE = 0.01, 0.01
# Below this share of the window being the person, the segmenter is assumed to have missed and is ignored.
_MIN_SEGMENTED_SHARE = 0.02
_PAD_GREY = 128
# The segmenter is not safe to call from several threads at once.
_SEGMENT_LOCK = threading.Lock()


@cache
def _session() -> ort.InferenceSession:
    return ort.InferenceSession(str(model_path(CUTOUT_MODEL_FILE)), providers=["CPUExecutionProvider"])


@cache
def _segmenter() -> mp.tasks.vision.ImageSegmenter:
    options = mp.tasks.vision.ImageSegmenterOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path(SEGMENTER_MODEL_FILE))),
        output_confidence_masks=True, output_category_mask=False,
    )
    return mp.tasks.vision.ImageSegmenter.create_from_options(options)


def person_mask(image: Image.Image, face: FaceGeometry) -> np.ndarray:
    """0-255 mask of the person whose face was found; near-solid values count as solid."""
    raw = _predict(image)
    alpha = np.where(raw >= MASK_SNAP_FROM, 255, raw).astype(np.uint8)
    window = _segment_window(image.size, face)
    left, top, right, bottom = window
    alpha[top:bottom, left:right] = cross_check(alpha[top:bottom, left:right], _person_confidence(image, window))
    return keep_face_region(alpha, (int(face.center_x), int(face.eye_y)))


def cross_check(alpha: np.ndarray, confidence: np.ndarray) -> np.ndarray:
    """Fill in where the segmenter is sure it sees the person; clear what is far from anything it calls the person.

    Near the segmenter's coarse outline the cutout's fine edge (hair strands) is kept as it is.
    """
    if (confidence > _SURE_PERSON).mean() < _MIN_SEGMENTED_SHARE:
        return alpha
    side, kernel = max(alpha.shape), np.ones((3, 3), np.uint8)
    sure = cv2.erode((confidence > _SURE_PERSON).astype(np.uint8), kernel,
                     iterations=max(1, int(side * _SURE_SHRINK_SHARE))) > 0
    near = cv2.dilate((confidence > _MAYBE_PERSON).astype(np.uint8), kernel,
                      iterations=max(1, int(side * _NEAR_GROW_SHARE))) > 0
    return np.where(near, np.where(sure, 255, alpha), 0).astype(np.uint8)


def keep_face_region(alpha: np.ndarray, face_point: tuple[int, int]) -> np.ndarray:
    """Keep only the person whose face this is, plus their soft edges (hair, shoulders).

    Separate objects (plants, other things) and faint mask haze away from the person are dropped; haze would
    otherwise show as grey streaks on the white background.
    """
    _, labels = cv2.connectedComponents((alpha > _PERSON_LEVEL).astype(np.uint8))
    face_label = labels[face_point[1], face_point[0]]
    if face_label == 0:
        raise ValueError("Could not separate you from the background. Stand in front of a plain, light wall and retake.")
    reach = max(_MIN_EDGE_REACH_PX, int(max(alpha.shape) * _EDGE_REACH_SHARE))
    person = (labels == face_label).astype(np.uint8)
    near_person = cv2.dilate(person, np.ones((3, 3), np.uint8), iterations=reach) > 0
    return np.where(near_person, alpha, 0).astype(np.uint8)


def _segment_window(size: tuple[int, int], face: FaceGeometry) -> tuple[int, int, int, int]:
    """Square around the face (above it for hair, below for shoulders), kept inside the photo."""
    width, height = size
    side = min(max(size), int(face.width * _SEGMENT_WINDOW_FACES))
    left = int(min(max(0, face.center_x - side / 2), max(0, width - side)))
    top = int(min(max(0, face.eye_y - side * 0.35), max(0, height - side)))
    return left, top, min(width, left + side), min(height, top + side)


def _person_confidence(image: Image.Image, window: tuple[int, int, int, int]) -> np.ndarray:
    """Per-pixel confidence (0-1) that the segmenter sees a person (hair, skin, clothes or accessories).

    The window is padded to a square with neutral grey first: the model squeezes its input to 256 x 256, and a
    narrow window would otherwise distort the person enough to lose parts of them.
    """
    crop = np.asarray(image.crop(window))
    height, width = crop.shape[:2]
    side = max(height, width)
    square = np.full((side, side, 3), _PAD_GREY, dtype=np.uint8)
    square[:height, :width] = crop
    with _SEGMENT_LOCK:
        masks = _segmenter().segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=square)).confidence_masks
    background = masks[0].numpy_view().squeeze()
    if background.shape != (side, side):
        background = cv2.resize(background, (side, side), interpolation=cv2.INTER_LINEAR)
    return 1.0 - background[:height, :width]


def _predict(image: Image.Image) -> np.ndarray:
    session = _session()
    pixels = np.asarray(image.resize((_MODEL_SIDE, _MODEL_SIDE), Image.Resampling.LANCZOS), dtype=np.float32)
    pixels = pixels / max(float(pixels.max()), 1e-6) - _INPUT_MEAN
    batch = np.expand_dims(pixels.transpose(2, 0, 1), 0)
    prediction = session.run(None, {session.get_inputs()[0].name: batch})[0][0, 0]
    low, high = float(prediction.min()), float(prediction.max())
    scaled = ((prediction - low) / max(high - low, 1e-6) * 255).astype(np.uint8)
    return np.asarray(Image.fromarray(scaled, mode="L").resize(image.size, Image.Resampling.LANCZOS))
