import numpy as np

from edge_colour import clean_edge_colours

HAIR = np.array([60.0, 40.0, 30.0])
LEAVES = np.array([40.0, 160.0, 40.0])
FACE_WIDTH = 100.0


def _hair_on_leaves() -> tuple[np.ndarray, np.ndarray]:
    """Dark hair on the left, green leaves on the right, a half-see-through band of strands between them."""
    pixels = np.empty((120, 120, 3), dtype=np.float32)
    alpha = np.zeros((120, 120), dtype=np.float32)
    pixels[:, :60], alpha[:, :60] = HAIR, 255
    pixels[:, 60:], alpha[:, 60:] = LEAVES, 0
    pixels[:, 58:62] = 0.5 * HAIR + 0.5 * LEAVES
    alpha[:, 58:62] = 128
    return pixels, alpha


def test_background_colour_is_taken_out_of_soft_hair_edges() -> None:
    pixels, alpha = _hair_on_leaves()

    cleaned = clean_edge_colours(pixels, alpha, FACE_WIDTH)

    edge_before = np.linalg.norm(pixels[60, 59] - HAIR)
    edge_after = np.linalg.norm(cleaned[60, 59] - HAIR)
    assert edge_after < edge_before / 3


def test_solid_person_and_background_pixels_are_unchanged() -> None:
    pixels, alpha = _hair_on_leaves()

    cleaned = clean_edge_colours(pixels, alpha, FACE_WIDTH)

    untouched = (alpha == 0) | (alpha == 255)
    assert np.array_equal(cleaned[untouched], pixels[untouched])
