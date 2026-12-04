"""Signatures for forms: find the ink on a photo of paper, crop to it, turn the paper white, size it. Pure."""

from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image

from image_fit import (
    WHITE,
    BelowMinimumSizeError,
    FitMode,
    encode_jpeg_in_range,
    open_image,
    resize_exact,
)
from presets import SignaturePreset

# Ink covering less than this share of the photo is noise, more is not a signature on paper.
_MIN_INK_SHARE = 0.0005
_MAX_INK_SHARE = 0.4
# Dots smaller than this share of the photo are dust or paper grain, not ink.
_MIN_SPECK_SHARE = 0.00002
# Space kept around the ink, as a share of the signature's larger side.
_MARGIN_SHARE = 0.08
# Signatures stacked on one page are split by blank gaps at least this share of the ink's total height.
_LINE_GAP_SHARE = 0.04
# A band of ink counts as a signature only if it is at least this share as tall as the tallest band.
_MIN_BAND_SHARE = 0.35
# Lighting is evened out against the paper brightness measured on a copy this much smaller.
_LIGHT_SAMPLE_SCALE = 0.25
_LIGHT_KERNEL_SHARE = 0.03
# Ink edges are grown by this many pixels so strokes keep their soft edges when the paper turns white.
_STROKE_EDGE_PX = 1


@dataclass(frozen=True)
class PreparedSignature:
    data: bytes
    width_px: int
    height_px: int
    signatures_found: int
    warnings: list[str] = field(default_factory=list)


def prepare_signature(data: bytes, preset: SignaturePreset) -> PreparedSignature:
    photo = np.asarray(open_image(data))
    ink = _ink_mask(_even_light(cv2.cvtColor(photo, cv2.COLOR_RGB2GRAY)))
    top, bottom, left, right = _ink_bounds(ink)
    page, page_ink = photo[top:bottom, left:right], ink[top:bottom, left:right]
    jpeg = _encode(page, page_ink, preset)
    found = _count_lines(page_ink)
    warnings = []
    if found != preset.signature_count:
        warnings.append(
            f"{preset.label} needs {_count_words(preset.signature_count)} one below the other; found {found}. "
            "Sign again on white paper and upload a new photo."
        )
    return PreparedSignature(jpeg, preset.width_px, preset.height_px, found, warnings)


def _even_light(gray: np.ndarray) -> np.ndarray:
    """Divide out shadows and uneven light so the paper is evenly bright and only ink stays dark."""
    small = cv2.resize(gray, None, fx=_LIGHT_SAMPLE_SCALE, fy=_LIGHT_SAMPLE_SCALE, interpolation=cv2.INTER_AREA)
    side = max(3, int(max(small.shape) * _LIGHT_KERNEL_SHARE) | 1)
    paper = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side)))
    paper = cv2.resize(paper, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
    return np.clip(gray.astype(np.float32) / np.maximum(paper, 1) * 255, 0, 255).astype(np.uint8)


def _ink_mask(even: np.ndarray) -> np.ndarray:
    """Dark strokes (Otsu threshold) without dust specks or dark areas touching the photo edge (table, page edge)."""
    _, dark = cv2.threshold(cv2.GaussianBlur(even, (5, 5), 0), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    height, width = even.shape
    min_area = max(4, int(even.size * _MIN_SPECK_SHARE))
    left, top = stats[:, cv2.CC_STAT_LEFT], stats[:, cv2.CC_STAT_TOP]
    right, bottom = left + stats[:, cv2.CC_STAT_WIDTH], top + stats[:, cv2.CC_STAT_HEIGHT]
    inside = (left > 0) & (top > 0) & (right < width) & (bottom < height)
    keep = np.flatnonzero((stats[:, cv2.CC_STAT_AREA] >= min_area) & inside)
    ink = np.isin(labels, keep[keep != 0])
    if not _MIN_INK_SHARE <= ink.mean() <= _MAX_INK_SHARE:
        raise ValueError("No signature found. Sign in dark ink on plain white paper and photograph it straight on.")
    return ink


def _encode(page: np.ndarray, ink: np.ndarray, preset: SignaturePreset) -> bytes:
    """Ink on white first; if that falls under the form's minimum KB, keep the real paper instead."""
    strokes = cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=_STROKE_EDGE_PX) > 0
    on_white = np.where(strokes[..., None], page, 255).astype(np.uint8)
    try:
        return _sized_jpeg(on_white, preset, WHITE)
    except BelowMinimumSizeError:
        paper_colour = tuple(int(v) for v in np.median(page[~strokes], axis=0))
        return _sized_jpeg(page, preset, paper_colour)


def _sized_jpeg(rgb: np.ndarray, preset: SignaturePreset, pad_colour: tuple[int, int, int]) -> bytes:
    sized = resize_exact(Image.fromarray(rgb), preset.width_px, preset.height_px, FitMode.PAD, pad_colour)
    return encode_jpeg_in_range(sized, preset.max_kb, preset.min_kb, preset.dpi)[0]


def _ink_bounds(ink: np.ndarray) -> tuple[int, int, int, int]:
    rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
    margin = int(max(rows[-1] - rows[0], cols[-1] - cols[0]) * _MARGIN_SHARE)
    height, width = ink.shape
    return (max(0, rows[0] - margin), min(height, rows[-1] + margin + 1),
            max(0, cols[0] - margin), min(width, cols[-1] + margin + 1))


def _count_lines(ink: np.ndarray) -> int:
    """Signatures stacked vertically: bands of ink rows split by blank gaps, counting only tall bands.

    Thin bands such as an underline or a dot over a letter are part of a signature, not a new one.
    """
    rows = np.flatnonzero(ink.any(axis=1))
    min_gap = max(2, int((rows[-1] - rows[0]) * _LINE_GAP_SHARE))
    breaks = np.flatnonzero(np.diff(rows) > min_gap)
    starts, ends = np.r_[rows[0], rows[breaks + 1]], np.r_[rows[breaks], rows[-1]]
    heights = ends - starts + 1
    return int((heights >= heights.max() * _MIN_BAND_SHARE).sum())


def _count_words(count: int) -> str:
    return "one signature" if count == 1 else f"{('two', 'three')[count - 2]} signatures"
