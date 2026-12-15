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
# Soft mask this far from the solid person (share of face width) starts fading, and is gone at twice it.
# Measured on busy-background photos: ghost patches vanished, hair edges and flyaways were kept.
_FADE_START_SHARE = 0.06
# Hair area checked for background colour, in face widths: around and above the eyes, minus the face oval.
_HAIR_AREA_HALF_WIDTH, _HAIR_AREA_HEIGHT = 1.5, 1.8
_FACE_OVAL_HALF_WIDTH, _FACE_OVAL_HALF_HEIGHT = 0.55, 0.75
_MIN_HAIR_PX = 50
_HAIR_CHECK_FACE_PX = 120
# "Nearby" background reaches this share of face width; a pixel counts as background when its colour
# distance to the background is under this share of its distance to the hair.
_NEARBY_SHARE, _CLEARLY_CLOSER = 0.3, 0.45
# Tidying a hair edge where wall shows through, in face widths (tuned on a phone photo against a pink wall
# and checked on the busy-background set). Edge pixels this deep are compared with the hair and wall colour
# around them; strands thinner than about twice the next value go; the solid edge moves in and is softened
# by the next two; see-through fringe fades from the last. Solid pixels are only trimmed above the ears.
_TIDY_BAND_SHARE = 0.08
_STRAND_SHARE, _EDGE_IN_SHARE, _EDGE_SOFT_SHARE = 0.03, 0.006, 0.004
_TIDY_FADE_START_SHARE = 0.008
_EARS_BELOW_EYES_SHARE = 0.05
_ZONE_SOFT_SHARE = 0.03
# Below the chin the solid outline is smoothed over this share of face width after thin strips are removed.
_OUTLINE_SMOOTH_SHARE = 0.004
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
    # Without the memory pool peak use drops from about 2.1 to 1.4 GB at the same speed.
    options = ort.SessionOptions()
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    # The container gets half a CPU: one thread did the work in 3 s of CPU, twelve spent 19 s waiting.
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(model_path(CUTOUT_MODEL_FILE)), options, providers=["CPUExecutionProvider"])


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
    return fade_far_soft_edges(keep_face_region(alpha, (int(face.center_x), int(face.eye_y))), face.width)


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


def fade_far_soft_edges(alpha: np.ndarray, face_width: float, start_share: float = _FADE_START_SHARE) -> np.ndarray:
    """Fade see-through mask that spreads far from the solid person; real hair edges are a narrow band.

    Wide soft patches are wall or leaves the cutout was unsure about and show as grey or green ghosts on white.
    Solid mask values are never changed.
    """
    start = max(_MIN_EDGE_REACH_PX, face_width * start_share)
    distance = cv2.distanceTransform((alpha < 255).astype(np.uint8), cv2.DIST_L2, 5)
    keep = np.clip(2 - distance / start, 0, 1)
    return np.where(alpha == 255, alpha, np.rint(alpha * keep)).astype(np.uint8)


def background_in_hair(image: Image.Image, alpha: np.ndarray, face: FaceGeometry) -> float:
    """Share of the solid hair area (above the eyes, outside the face) whose colour is clearly the nearby
    background's rather than the hair's: leaves or wall every model took for hair."""
    area = _hair_area(image, alpha, face)
    if area is None:
        return 0.0
    pixels, mask, hair, face_px = area
    # The median ignores a patch smaller than the real hair.
    to_hair = np.linalg.norm(pixels - np.median(pixels[hair], axis=0), axis=2)
    to_background = np.linalg.norm(pixels - _nearby_colour(pixels, mask == 0, face_px * _NEARBY_SHARE), axis=2)
    return float((hair & (to_background < _CLEARLY_CLOSER * to_hair)).sum() / hair.sum())


def hair_wall_contrast(image: Image.Image, alpha: np.ndarray, face: FaceGeometry) -> float:
    """Colour distance between the hair and the wall around it. When it is large (dark hair on a light wall)
    edge pixels can be told apart by colour alone; fair hair close to the wall's colour cannot."""
    area = _hair_area(image, alpha, face)
    if area is None:
        return 0.0
    pixels, mask, hair, _ = area
    return float(np.linalg.norm(np.median(pixels[hair], axis=0) - np.median(pixels[mask == 0], axis=0)))


def _hair_area(
    image: Image.Image, alpha: np.ndarray, face: FaceGeometry
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float] | None:
    """Pixels, mask and solid-hair pixels above the eyes and outside the face, at a small fixed face size;
    None when there is too little hair or no background to compare with."""
    left = int(max(0, face.center_x - face.width * _HAIR_AREA_HALF_WIDTH))
    right = int(min(image.width, face.center_x + face.width * _HAIR_AREA_HALF_WIDTH))
    top, bottom = int(max(0, face.eye_y - face.width * _HAIR_AREA_HEIGHT)), int(face.eye_y)
    # Shares and medians are all that is needed, so work small: full resolution took 35 s of CPU.
    scale = min(1.0, _HAIR_CHECK_FACE_PX / face.width)
    size = (max(1, round((right - left) * scale)), max(1, round((bottom - top) * scale)))
    pixels = np.asarray(image.crop((left, top, right, bottom)).resize(size, Image.Resampling.BOX), dtype=np.float32)
    mask = np.asarray(Image.fromarray(alpha[top:bottom, left:right]).resize(size, Image.Resampling.NEAREST))
    rows, cols = np.mgrid[0 : size[1], 0 : size[0]]
    face_px = face.width * scale
    hair = (mask == 255) & ~_face_oval(rows, cols, ((face.center_x - left) * scale, (face.eye_y - top) * scale), face_px)
    if hair.sum() < _MIN_HAIR_PX or not (mask == 0).any():
        return None
    return pixels, mask, hair, face_px


def tidy_hair_edge(image: Image.Image, alpha: np.ndarray, face: FaceGeometry) -> np.ndarray:
    """Clean a hair edge where the wall shows through; for photos `background_in_hair` flags, or where the hair
    stands out from the wall so the colour test is safe (`hair_wall_contrast`).

    Above the ears and outside the face oval: edge pixels coloured like the wall, flyaway strands and a thin
    solid band of wall are dropped and the new edge softened. Down to the chin: see-through fringe beyond a
    hair's width is faded; that never changes a solid pixel, so it also runs beside the temples.
    """
    width = face.width
    left = int(max(0, face.center_x - width * _HAIR_AREA_HALF_WIDTH))
    right = int(min(alpha.shape[1], face.center_x + width * _HAIR_AREA_HALF_WIDTH))
    bottom = int(min(alpha.shape[0], face.chin_y))
    crop = alpha[:bottom, left:right]
    if crop.size == 0 or not (crop == 0).any():
        return alpha
    rows, cols = np.mgrid[0:bottom, 0:right - left].astype(np.float32)
    oval = _face_oval(rows, cols, (face.center_x - left, face.eye_y), width)
    zone = cv2.GaussianBlur((~oval).astype(np.float32), (0, 0), width * _ZONE_SOFT_SHARE) * ~oval
    ear_line = face.eye_y + width * _EARS_BELOW_EYES_SHARE
    above_ears = zone * np.clip((ear_line - rows) / (width * _EARS_BELOW_EYES_SHARE) + 1, 0, 1)
    pixels = np.asarray(image.crop((left, 0, right, bottom)), dtype=np.float32)
    trimmed = np.minimum(crop, _trimmed_hair_edge(pixels, crop, width))
    tidied = np.rint(crop * (1 - above_ears) + trimmed * above_ears).astype(np.uint8)
    out = alpha.copy()
    out[:bottom, left:right] = fade_far_soft_edges(tidied, width, _TIDY_FADE_START_SHARE)
    return out


def tidy_shoulders(alpha: np.ndarray, face: FaceGeometry) -> np.ndarray:
    """Below the chin: drop thin solid strips (a cable or strap behind the shoulder), see-through clutter
    beyond a hair's width, and small bumps on the outline. Clothes are wide and solid, so they stay; mask is
    only ever removed, never added."""
    top = int(max(0, face.chin_y))
    below = alpha[top:]
    if below.size == 0:
        return alpha
    solid = below == 255
    kept = cv2.morphologyEx(solid.astype(np.uint8), cv2.MORPH_OPEN, _disc(face.width * _STRAND_SHARE))
    smooth = cv2.GaussianBlur(kept.astype(np.float32), (0, 0), max(0.8, face.width * _OUTLINE_SMOOTH_SHARE)) > 0.5
    cleaned = np.where(solid & ~(smooth & (kept > 0)), 0, below).astype(np.uint8)
    out = alpha.copy()
    out[top:] = fade_far_soft_edges(cleaned, face.width, _TIDY_FADE_START_SHARE)
    return out


def _trimmed_hair_edge(pixels: np.ndarray, alpha: np.ndarray, face_width: float) -> np.ndarray:
    """The solid mask without wall-coloured edge pixels and thin strands, pulled in a little and softened."""
    outside = alpha == 0
    depth = cv2.distanceTransform((~outside).astype(np.uint8), cv2.DIST_L2, 5)
    band = (alpha > 0) & (depth < face_width * _TIDY_BAND_SHARE)
    reach = face_width * _TIDY_BAND_SHARE
    hair = _nearby_colour_coarse(pixels, (alpha == 255) & ~band, reach, face_width)
    wall = _nearby_colour_coarse(pixels, outside, reach, face_width)
    wall_like = band & (np.linalg.norm(pixels - wall, axis=2) < np.linalg.norm(pixels - hair, axis=2))
    solid = ((alpha == 255) & ~wall_like).astype(np.uint8)
    solid = cv2.morphologyEx(solid, cv2.MORPH_OPEN, _disc(face_width * _STRAND_SHARE))
    solid = cv2.erode(solid, _disc(face_width * _EDGE_IN_SHARE))
    return cv2.GaussianBlur(solid.astype(np.float32) * 255, (0, 0), max(0.8, face_width * _EDGE_SOFT_SHARE))


def _nearby_colour_coarse(pixels: np.ndarray, where: np.ndarray, reach: float, face_width: float) -> np.ndarray:
    """`_nearby_colour` worked out on a small copy (it is a wide blur anyway) and scaled back up."""
    scale = min(1.0, _HAIR_CHECK_FACE_PX / face_width)
    size = (max(1, round(pixels.shape[1] * scale)), max(1, round(pixels.shape[0] * scale)))
    small = _nearby_colour(cv2.resize(pixels, size, interpolation=cv2.INTER_AREA),
                           cv2.resize(where.astype(np.float32), size, interpolation=cv2.INTER_AREA), reach * scale)
    return cv2.resize(small, (pixels.shape[1], pixels.shape[0]), interpolation=cv2.INTER_LINEAR)


def _face_oval(rows: np.ndarray, cols: np.ndarray, eyes: tuple[float, float], face_width: float) -> np.ndarray:
    """Pixels inside the oval around the face skin, centred between the eyes."""
    return (((cols - eyes[0]) / (face_width * _FACE_OVAL_HALF_WIDTH)) ** 2
            + ((rows - eyes[1]) / (face_width * _FACE_OVAL_HALF_HEIGHT)) ** 2) < 1


def _disc(radius: float) -> np.ndarray:
    size = 2 * max(1, round(radius)) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def _nearby_colour(pixels: np.ndarray, where: np.ndarray, reach: float) -> np.ndarray:
    """Average colour of the `where` pixels around each point."""
    weight = where.astype(np.float32)
    total = cv2.GaussianBlur(pixels * weight[..., None], (0, 0), max(1.0, reach))
    return total / np.maximum(cv2.GaussianBlur(weight, (0, 0), max(1.0, reach))[..., None], 1e-6)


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
