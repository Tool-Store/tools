"""Find exactly one face with MediaPipe, including small faces in tall photos, and score how sharp it is."""

import math
import threading
from dataclasses import replace
from functools import cache

import cv2
import mediapipe as mp
import numpy as np
from PIL import Image

from constants import (
    DETECTION_MAX_SIDE_PX,
    FACE_MODEL_FILE,
    SIMILAR_FACE_SHARE,
    model_path,
)
from face_frame import FaceGeometry

# Landmark indexes in MediaPipe's face mesh (image-left eye, image-right eye, chin, nose tip).
_LEFT_EYE, _RIGHT_EYE, _CHIN, _NOSE = 33, 263, 152, 1
# Small faces are missed on the whole photo, so square windows of these sizes (share of the short side) are searched.
_WINDOW_SHARES = (1.0, 0.5)
_MAX_FACES_PER_WINDOW = 5
_BLUR_FACE_WIDTH_PX = 256
_REBLUR_KERNEL = 9
# Face mesh points outlining each eye, and cheek points used as the skin brightness reference.
_EYE_POINTS_LEFT = (33, 133, 159, 145, 160, 144, 158, 153)
_EYE_POINTS_RIGHT = (263, 362, 386, 374, 387, 373, 385, 380)
_CHEEK_POINTS = (50, 280, 205, 425)
_EYE_PAD_SHARE = 0.03
_CHEEK_PATCH_SHARE = 0.04
# The landmarker is not safe to call from several threads at once.
_DETECT_LOCK = threading.Lock()


@cache
def _landmarker() -> mp.tasks.vision.FaceLandmarker:
    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path(FACE_MODEL_FILE))),
        num_faces=_MAX_FACES_PER_WINDOW,
        output_face_blendshapes=True,
    )
    return mp.tasks.vision.FaceLandmarker.create_from_options(options)


def find_face(image: Image.Image, near: tuple[float, float] | None = None) -> FaceGeometry:
    """The one face in the photo, in the photo's own pixels; refuses no face or more than one person.

    With `near` (a point already known to be the person's face, e.g. after straightening) the face closest
    to it is returned and the one-person rule, already applied to the original photo, is not repeated.
    """
    scale = min(1.0, DETECTION_MAX_SIDE_PX / max(image.size))
    work = image if scale == 1.0 else image.resize((round(image.width * scale), round(image.height * scale)))
    faces = _distinct_faces(work)
    if not faces:
        raise ValueError("No face found. Use a photo where your whole face is clearly visible and you look at the camera.")
    if near is not None:
        target = (near[0] * scale, near[1] * scale)
        return _scaled(min(faces, key=lambda face: math.dist((face.center_x, face.eye_y), target)), 1 / scale)
    main = max(faces, key=lambda face: face.width)
    similar = [face for face in faces if face.width >= main.width * SIMILAR_FACE_SHARE]
    if len(similar) > 1:
        raise ValueError(f"Found {len(similar)} people. An ID photo must show only you; retake it alone.")
    return _scaled(main, 1 / scale)


def blur_score(image: Image.Image, face: FaceGeometry) -> float:
    """Face blur from 0 (sharp) to 1 (blurred): how little detail is lost when the face is blurred a bit more.

    Re-blur method (Crete et al. 2007); unlike edge strength it does not depend on how much contrast the photo has.
    """
    gray = _face_gray(image, face)
    losses = []
    for axis, kernel in ((0, (1, _REBLUR_KERNEL)), (1, (_REBLUR_KERNEL, 1))):
        sharp_steps = np.abs(np.diff(gray, axis=axis))
        blurred_steps = np.abs(np.diff(cv2.blur(gray, kernel), axis=axis))
        lost = np.maximum(0.0, sharp_steps - blurred_steps).sum()
        losses.append(1 - lost / max(float(sharp_steps.sum()), 1e-6))
    return float(max(losses))


def _face_gray(image: Image.Image, face: FaceGeometry) -> np.ndarray:
    """Face from forehead to chin in grey, shrunk to a fixed width but never enlarged (enlarging adds blur)."""
    top = max(0, int(face.eye_y - face.width * 0.5))
    gray = np.asarray(image.crop((max(0, int(face.left_x)), top, int(face.right_x), int(face.chin_y))).convert("L"),
                      dtype=np.float64)
    width = min(_BLUR_FACE_WIDTH_PX, gray.shape[1])
    height = max(1, round(gray.shape[0] * width / gray.shape[1]))
    return cv2.resize(gray, (width, height), interpolation=cv2.INTER_AREA)


def _distinct_faces(image: Image.Image) -> list[FaceGeometry]:
    found: list[FaceGeometry] = []
    for window in _windows(image.size):
        for face in _detect(image, window):
            if not any(_same_face(face, known) for known in found):
                found.append(face)
    return found


def _windows(size: tuple[int, int]) -> list[tuple[int, int, int, int]]:
    """Overlapping square windows covering the photo, the last one in each row flush with the edge."""
    width, height = size
    windows = []
    for share in _WINDOW_SHARES:
        side = max(1, int(min(size) * share))
        step = max(1, side // 2)
        for top in _positions(height, side, step):
            windows.extend((left, top, left + side, top + side) for left in _positions(width, side, step))
    return windows


def _positions(length: int, side: int, step: int) -> list[int]:
    return sorted({*range(0, length - side, step), length - side})


def _detect(image: Image.Image, window: tuple[int, int, int, int]) -> list[FaceGeometry]:
    crop = np.ascontiguousarray(np.asarray(image.crop(window)))
    with _DETECT_LOCK:
        result = _landmarker().detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop))
    side = window[2] - window[0]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    return [
        _geometry(points, shapes, gray, window[0], window[1], side)
        for points, shapes in zip(result.face_landmarks, result.face_blendshapes, strict=True)
    ]


def _geometry(points: list, shapes: list, gray: np.ndarray, left: int, top: int, side: int) -> FaceGeometry:
    def at(index: int) -> tuple[float, float]:
        return left + points[index].x * side, top + points[index].y * side

    xs = [left + p.x * side for p in points]
    scores = {shape.category_name: shape.score for shape in shapes}
    return FaceGeometry(
        left_eye=at(_LEFT_EYE), right_eye=at(_RIGHT_EYE), chin_y=at(_CHIN)[1],
        left_x=min(xs), right_x=max(xs), nose_x=at(_NOSE)[0],
        blink=max(scores.get("eyeBlinkLeft", 0.0), scores.get("eyeBlinkRight", 0.0)),
        eye_shade=_eye_shade(gray, [(p.x * side, p.y * side) for p in points], (max(xs) - min(xs))),
    )


def _eye_shade(gray: np.ndarray, points: list[tuple[float, float]], face_width: float) -> float:
    """Brightness of the darker eye area over the cheeks: low when sunglasses, a hand or an object covers an eye."""
    eyes = [_patch(gray, points, _EYE_POINTS_LEFT, face_width * _EYE_PAD_SHARE),
            _patch(gray, points, _EYE_POINTS_RIGHT, face_width * _EYE_PAD_SHARE)]
    cheeks = [_patch(gray, points, (index,), face_width * _CHEEK_PATCH_SHARE) for index in _CHEEK_POINTS]
    cheek_level = float(np.mean([patch.mean() for patch in cheeks]))
    return min(float(patch.mean()) for patch in eyes) / max(cheek_level, 1.0)


def _patch(gray: np.ndarray, points: list[tuple[float, float]], indexes: tuple[int, ...], pad: float) -> np.ndarray:
    xs, ys = [points[i][0] for i in indexes], [points[i][1] for i in indexes]
    top, bottom = max(0, int(min(ys) - pad)), max(1, int(max(ys) + pad))
    left, right = max(0, int(min(xs) - pad)), max(1, int(max(xs) + pad))
    patch = gray[top:bottom, left:right]
    return patch if patch.size else np.zeros(1, dtype=np.float32)


def _same_face(a: FaceGeometry, b: FaceGeometry) -> bool:
    reach = max(a.width, b.width) / 2
    return abs(a.center_x - b.center_x) < reach and abs(a.eye_y - b.eye_y) < reach


def _scaled(face: FaceGeometry, factor: float) -> FaceGeometry:
    if factor == 1.0:
        return face
    return replace(
        face,
        left_eye=(face.left_eye[0] * factor, face.left_eye[1] * factor),
        right_eye=(face.right_eye[0] * factor, face.right_eye[1] * factor),
        chin_y=face.chin_y * factor, left_x=face.left_x * factor, right_x=face.right_x * factor,
        nose_x=face.nose_x * factor,
    )
