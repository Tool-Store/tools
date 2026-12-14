"""Take the old background's colour out of see-through edge pixels (hair strands) before they go on white.

Uses blur fusion (Forte and Pitie, 2021): each edge pixel's own colour is estimated from the nearby person and
background colours. Solid person pixels and pure background pixels are returned unchanged.
"""

import cv2
import numpy as np

# Two passes: a wide look for the overall colours, then a narrow one for fine strands (shares of face width).
_WIDE_PASS_SHARE = 0.5
_NARROW_PASS_SHARE = 0.03
_MIN_PASS_PX = 3
_EPSILON = 1e-5


def clean_edge_colours(pixels: np.ndarray, alpha: np.ndarray, face_width: float) -> np.ndarray:
    """`pixels` H x W x 3 and `alpha` H x W, both 0-255; returns new pixels with only the soft edge recoloured."""
    image, weight = pixels.astype(np.float32) / 255, alpha.astype(np.float32) / 255
    wide = max(_MIN_PASS_PX, int(face_width * _WIDE_PASS_SHARE))
    narrow = max(_MIN_PASS_PX, int(face_width * _NARROW_PASS_SHARE))
    person, background = _fusion_pass(image, image, image, weight, wide)
    person, _ = _fusion_pass(image, person, background, weight, narrow)
    cleaned = pixels.astype(np.float32).copy()
    soft = (alpha > 0) & (alpha < 255)
    cleaned[soft] = person[soft] * 255
    return cleaned


def _fusion_pass(
    image: np.ndarray, person: np.ndarray, background: np.ndarray, weight: np.ndarray, size: int
) -> tuple[np.ndarray, np.ndarray]:
    """Local average person and background colours, then a per-pixel correction toward the person colour."""
    kernel = (size, size)
    weight3 = weight[..., None]
    person_mean = _weighted_mean(person, weight, kernel)
    background_mean = _weighted_mean(background, 1 - weight, kernel)
    person = person_mean + weight3 * (image - weight3 * person_mean - (1 - weight3) * background_mean)
    return np.clip(person, 0, 1), background_mean


def _weighted_mean(colours: np.ndarray, weight: np.ndarray, kernel: tuple[int, int]) -> np.ndarray:
    return cv2.blur(colours * weight[..., None], kernel) / (cv2.blur(weight, kernel)[..., None] + _EPSILON)
