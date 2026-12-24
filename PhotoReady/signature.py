"""Signatures for forms: find the ink on a photo of paper, crop to it, turn the paper white, size it. Pure."""

import math
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image

from image_fit import WHITE, FitMode, encode_jpeg_in_range, open_image, resize_exact
from presets import SignaturePreset

# More ink than this share of the photo is not a signature on paper.
_MAX_INK_SHARE = 0.4
# The biggest stroke must span at least this share of the photo's larger side; less is paper grain.
_MIN_STROKE_SHARE = 0.02
# Marks with less area than this share of (stroke width)^2 are dust; an i-dot is about 0.8.
_SPECK_SHARE = 0.25
# Strokes at least this share of the biggest stroke's area make up the body of the signature.
_BODY_SHARE = 0.1
# Edge areas thicker than this share of the photo's larger side are background (cloth, table), not page lines.
_BACKGROUND_THICK_SHARE = 0.01
# The paper is found on a copy this much smaller, where lines and strokes blur into the paper's brightness.
_PAPER_SAMPLE_SCALE = 1 / 16
# On that copy: dark lines up to the first size and bright bars up to the second are not paper edges.
_PAPER_LINE_PX = 5
_PAPER_BAR_PX = 9
_PAPER_EDGE_PX = 7
# Smaller marks count only within this share of the body's larger side (i-dots, full stops), or 3 strokes wide.
_NEAR_SHARE = 0.15
_NEAR_STROKES = 3
# Ruled paper: at least this many dark lines spanning at least this share of the photo width.
_MIN_RULED_LINES = 3
_RULED_LINE_SHARE = 2 / 3
# Lines are found in a copy thickened by this many pixels, so a slightly tilted line stays in one piece.
_RULE_TILT_PX = 3
_RULE_SEGMENT_SHARE = 1 / 15
# Space kept around the ink, as a share of the signature's larger side.
_MARGIN_SHARE = 0.08
# A signature may be enlarged at most this much to reach the form's pixels; more would look blurred.
_MAX_ENLARGE = 3.0
# Signatures stacked on one page are split by blank gaps at least this share of the ink's total height.
_LINE_GAP_SHARE = 0.04
# A band of ink counts as a signature only if it is at least this share as tall as the tallest band.
_MIN_BAND_SHARE = 0.35
# Lighting is evened out against the paper brightness measured on a copy this much smaller.
_LIGHT_SAMPLE_SCALE = 0.25
_LIGHT_KERNEL_SHARE = 0.03
# Ink edges are grown by this many pixels so strokes keep their soft edges when the paper turns white.
_STROKE_EDGE_PX = 1
# A JPEG comment block holds at most this many bytes, after its 2-byte marker and 2-byte length.
_JPEG_COMMENT_MAX = 65533

_NO_SIGNATURE = "No signature found. Sign in dark ink on plain white paper and photograph it straight on."


@dataclass(frozen=True)
class PreparedSignature:
    data: bytes
    width_px: int
    height_px: int
    signatures_found: int
    warnings: list[str] = field(default_factory=list)


def prepare_signature(data: bytes, preset: SignaturePreset) -> PreparedSignature:
    photo = np.asarray(open_image(data))
    ink = _ink_mask(cv2.cvtColor(photo, cv2.COLOR_RGB2GRAY))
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


def _ink_mask(gray: np.ndarray) -> np.ndarray:
    """Dark strokes (Otsu threshold) of the signature: no ruled lines, dust, stray marks or photo-edge areas."""
    even = _even_light(gray)
    _, dark = cv2.threshold(cv2.GaussianBlur(even, (5, 5), 0), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(_without_ruled_lines(dark))
    keep = _signature_parts(labels, stats, gray)
    ink = np.isin(labels, keep)
    if not keep.size or ink.mean() > _MAX_INK_SHARE:
        raise ValueError(_NO_SIGNATURE)
    return ink


def _without_ruled_lines(dark: np.ndarray) -> np.ndarray:
    """Remove notebook lines, so strokes that touch them are not dropped with them as part of the page."""
    width = dark.shape[1]
    thick = cv2.dilate(dark, np.ones((2 * _RULE_TILT_PX + 1, 1), np.uint8))
    segment = cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, int(width * _RULE_SEGMENT_SHARE)), 1))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(thick, cv2.MORPH_OPEN, segment))
    rules = np.flatnonzero(stats[1:, cv2.CC_STAT_WIDTH] >= width * _RULED_LINE_SHARE) + 1
    if rules.size < _MIN_RULED_LINES:
        return dark
    lines = np.isin(labels, rules) & (dark > 0)
    cleaned = np.where(lines, 0, dark).astype(np.uint8)
    # Strokes crossing a line were cut there; close those cuts with ink from just above and below.
    bridge = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, np.ones((4 * _RULE_TILT_PX + 3, 1), np.uint8))
    return np.where(lines, bridge, cleaned).astype(np.uint8)


def _signature_parts(labels: np.ndarray, stats: np.ndarray, gray: np.ndarray) -> np.ndarray:
    """Labels of the signature: its main strokes plus small marks close to them, never dust or far-off marks."""
    shape = height, width = gray.shape
    left, top = stats[:, cv2.CC_STAT_LEFT], stats[:, cv2.CC_STAT_TOP]
    right, bottom = left + stats[:, cv2.CC_STAT_WIDTH], top + stats[:, cv2.CC_STAT_HEIGHT]
    area = stats[:, cv2.CC_STAT_AREA]
    # Dark areas touching the photo edge are the table or the page edge, not ink.
    on_edge = (left == 0) | (top == 0) | (right == width) | (bottom == height)
    on_edge[0] = False
    candidates = np.flatnonzero(~on_edge)
    candidates = candidates[candidates != 0]
    candidates = candidates[~_off_paper(gray, labels, area, on_edge)[candidates]]
    if not candidates.size:
        return candidates
    biggest = candidates[np.argmax(area[candidates])]
    if max(right[biggest] - left[biggest], bottom[biggest] - top[biggest]) < max(shape) * _MIN_STROKE_SHARE:
        return candidates[:0]
    stroke = _stroke_width(labels, stats, biggest)
    candidates = candidates[area[candidates] >= max(4, _SPECK_SHARE * stroke**2)]
    body = candidates[area[candidates] >= area[biggest] * _BODY_SHARE]
    box = (left[body].min(), top[body].min(), right[body].max(), bottom[body].max())
    reach = max(_NEAR_STROKES * stroke, _NEAR_SHARE * max(box[2] - box[0], box[3] - box[1]))
    gap_x = np.maximum(0, np.maximum(box[0] - right[candidates], left[candidates] - box[2]))
    gap_y = np.maximum(0, np.maximum(box[1] - bottom[candidates], top[candidates] - box[3]))
    return candidates[np.hypot(gap_x, gap_y) <= reach]


def _off_paper(gray: np.ndarray, labels: np.ndarray, area: np.ndarray, on_edge: np.ndarray) -> np.ndarray:
    """Per label: lies mostly off the sheet of paper, like pieces of a patterned cloth or table around it."""
    background = cv2.morphologyEx(on_edge[labels].astype(np.uint8), cv2.MORPH_OPEN, _disc(gray.shape))
    if not background.any():
        return np.zeros(area.size, bool)
    # Raw brightness: evening out the light would also brighten a dark table to the paper's level.
    small = cv2.resize(gray, None, fx=_PAPER_SAMPLE_SCALE, fy=_PAPER_SAMPLE_SCALE, interpolation=cv2.INTER_AREA)
    # Close away thin dark page lines and strokes, then open away thin bright bars such as a cloth's pattern.
    small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, np.ones((_PAPER_LINE_PX, _PAPER_LINE_PX), np.uint8))
    _, bright = cv2.threshold(small, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright = cv2.morphologyEx(bright, cv2.MORPH_OPEN, np.ones((_PAPER_BAR_PX, _PAPER_BAR_PX), np.uint8))
    _, regions, region_stats, _ = cv2.connectedComponentsWithStats(bright)
    paper = (regions == 1 + np.argmax(region_stats[1:, cv2.CC_STAT_AREA])).astype(np.uint8)
    # Fill the paper's holes (a big stamp or dark scribble) so only what lies outside it is dropped.
    outline, _ = cv2.findContours(paper, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(paper, outline, -1, 1, cv2.FILLED)
    # The shrunk copy blurs the paper's edge into the background; marks right at the edge are not ink.
    paper = cv2.erode(paper, np.ones((_PAPER_EDGE_PX, _PAPER_EDGE_PX), np.uint8))
    paper = cv2.resize(paper, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
    on_paper = np.bincount(labels[paper], minlength=area.size)
    return on_paper < area / 2


def _disc(shape: tuple[int, int]) -> np.ndarray:
    side = max(3, int(max(shape) * _BACKGROUND_THICK_SHARE) | 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))


def _stroke_width(labels: np.ndarray, stats: np.ndarray, label: int) -> float:
    """Pen width of one stroke: its area over half its outline length."""
    x, y, w, h = stats[label, :4]
    mask = (labels[y : y + h, x : x + w] == label).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    outline = sum(cv2.arcLength(contour, closed=True) for contour in contours)
    return max(1.0, 2 * stats[label, cv2.CC_STAT_AREA] / max(outline, 1.0))


def _encode(page: np.ndarray, ink: np.ndarray, preset: SignaturePreset) -> bytes:
    """Ink on white at the form's pixels and KB range."""
    strokes = cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=_STROKE_EDGE_PX) > 0
    on_white = Image.fromarray(np.where(strokes[..., None], page, 255).astype(np.uint8))
    sized = resize_exact(_enlarged_to_fit(on_white, preset), preset.width_px, preset.height_px, FitMode.PAD, WHITE)
    jpeg, _ = encode_jpeg_in_range(sized, preset.max_kb, 0, preset.dpi)
    return _padded_to(jpeg, preset.min_kb * 1024)


def _enlarged_to_fit(image: Image.Image, preset: SignaturePreset) -> Image.Image:
    """Enlarge a small signature up to the form's pixels, within the limit that still looks sharp."""
    scale = min(preset.width_px / image.width, preset.height_px / image.height)
    if scale <= 1:
        return image
    if scale > _MAX_ENLARGE:
        raise ValueError(
            "The signature is too small in the photo. Sign larger, or hold the phone closer so the signature "
            "fills most of the photo."
        )
    size = (math.ceil(image.width * scale), math.ceil(image.height * scale))
    return image.resize(size, Image.Resampling.LANCZOS)


def _padded_to(jpeg: bytes, min_bytes: int) -> bytes:
    """Bring a JPEG up to the form's minimum file size with comment blocks; the picture itself is unchanged."""
    blocks = []
    missing = min_bytes - len(jpeg)
    while missing > 0:
        payload = max(0, min(missing - 4, _JPEG_COMMENT_MAX))
        blocks.append(b"\xff\xfe" + (payload + 2).to_bytes(2, "big") + b" " * payload)
        missing -= payload + 4
    # Comment blocks go right after the start-of-image marker, where every JPEG reader expects them.
    return jpeg[:2] + b"".join(blocks) + jpeg[2:]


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
