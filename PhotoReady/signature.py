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
# Strokes at least this share of the biggest stroke's area make up the body of the signature; a doodle elsewhere
# on a used page is smaller, and counted in the body it would stretch the crop to it.
_BODY_SHARE = 0.25
# Edge areas thicker than this share of the photo's larger side are background (cloth, table), not page lines.
_BACKGROUND_THICK_SHARE = 0.01
# The paper is found on a copy this much smaller, where lines and strokes blur into the paper's brightness.
_PAPER_SAMPLE_SCALE = 1 / 16
# On that copy: dark lines up to the first size and bright bars up to the second are not paper edges.
_PAPER_LINE_PX = 5
_PAPER_BAR_PX = 9
_PAPER_EDGE_PX = 7
# The area around the paper is a table or cloth only if it is darker than this share of the paper's brightness;
# a shadow on the page itself stays above it (a table measures about 0.3, a shadow about 0.7-0.9).
_BACKGROUND_DARK_SHARE = 0.6
# A mark is from the signature's pen only if its darkest part (this percentile) is at least this share as dark
# as the main stroke's, and its colour is within the ink colour distance: dirt, pencil and shaded paper grain
# are fainter, and dust differs in colour from red or blue ink.
_PEN_DARKNESS_PERCENTILE = 90
_SAME_PEN_DARKNESS_SHARE = 0.7
# Smaller marks count only within this share of the body's larger side (i-dots, full stops), or 3 strokes wide.
_NEAR_SHARE = 0.15
_NEAR_STROKES = 3
# Ruled paper: at least this many dark lines spanning at least this share of the photo width.
_MIN_RULED_LINES = 3
# A notebook margin is one or two upright lines spanning the same share of the photo height.
_MIN_MARGIN_LINES = 1
_RULED_LINE_SHARE = 2 / 3
# Lines are found as straight pieces this share of the photo long, in a copy thickened by this share of a piece
# (at least the pixels), so a tilted line or one bowed by a curled page stays in one piece.
_RULE_SEGMENT_SHARE = 1 / 15
_RULE_TILT_SHARE = 0.035
_RULE_TILT_PX = 3
# Gaps up to this share of a piece along a line are closed before lines are found.
_RULE_GAP_SHARE = 0.25
# A line's darkness is read at this percentile of its pixels: its soft edges are lighter than its middle.
_LINE_LEVEL_PERCENTILE = 75
# Ink on a line is this much darker than the line itself (0-255 scale), or this share darker, whichever is more.
_INK_OVER_LINE = 25
_INK_OVER_LINE_SHARE = 0.25
# Ink differs from the line by at least this much in colour (Lab a*, b* on OpenCV's 0-255 scale), so red or
# blue ink is told from a black line even where it is lighter than the line.
_INK_COLOUR_DISTANCE = 20
# Line pixels with pen ink on both sides within this share of the photo's larger side lie under a stroke; they
# are repainted in the ink's colour instead of being cut out, so the stroke stays whole.
_UNDER_STROKE_SHARE = 0.003
# A pen with at least the ink colour distance of colour (red, blue) keeps only pixels leaning at least this share
# of its colour away from grey, so black line bits, grey smudges and dust stuck to the strokes are left out.
_PEN_COLOUR_SHARE = 0.4
# A mark is the same colour as a red or blue pen only if it leans at most this far (Lab a*, b*) off the line from
# grey to the pen's colour: ink paled by the paper stays on that line, a pink margin or other pen does not.
_PEN_HUE_SIDEWAYS = 8
# Per pixel, a red or blue pen's ink is no darker than the pen's own darkest tenth plus the line margin, and leans
# at most this far off its colour line (single pixels are noisier than whole marks); darker or off-colour pixels
# are line showing through, repainted when inside a stroke.
_PEN_PIXEL_SIDEWAYS = 12
# A single pixel must carry at least this share of a red or blue pen's colour (a whole mark only the colour share):
# black line showing at a stroke's edge carries about half, the pen's own ink nearly all of it.
_PEN_PIXEL_SHARE = 0.6
_PEN_DARKEST_PERCENTILE = 90
# Lab a*, b* of a colourless (grey, black or white) pixel on OpenCV's scale.
_NEUTRAL = 128
# Dark runs across a line longer than this many times the line's own thickness are a stroke crossing it, so they
# stay whole even where ink and line blend to a colour between the two (red ink over a pink margin).
_CROSSING_RUN_TIMES = 2
# If this share of a line looks like ink, the line is as dark as the ink and the two cannot be told apart.
_LINE_LIKE_INK_SHARE = 0.5
# Kept ink wider than this share of the photo is a leftover piece of line, not a stroke.
_LEFTOVER_LINE_SHARE = 0.5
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
    pen_ink, under_ink = _ink_mask(photo)
    ink = pen_ink | under_ink
    top, bottom, left, right = _ink_bounds(ink)
    crop = np.s_[top:bottom, left:right]
    page = _repainted(photo[crop], pen_ink[crop], under_ink[crop])
    page_ink = ink[crop]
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


def _ink_mask(photo: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Dark strokes (Otsu threshold) of the signature: no page lines, dust, stray marks or photo-edge areas.

    Returns the pen's own pixels, and the line pixels lying under its strokes, which need repainting.
    """
    gray = cv2.cvtColor(photo, cv2.COLOR_RGB2GRAY)
    even = _even_light(gray)
    _, dark = cv2.threshold(cv2.GaussianBlur(even, (5, 5), 0), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # Kept as 8-bit; only the pixels a check looks at are turned into floats, which saves time on a big photo.
    colour = np.ascontiguousarray(cv2.cvtColor(photo, cv2.COLOR_RGB2LAB)[..., 1:])
    without_rules = _without_page_lines(dark, even, colour, _MIN_RULED_LINES)
    # A margin is the same kind of line standing upright, so it is found on the photo turned on its side.
    # Only the mask needs a real copy for OpenCV; the other two are only read in small boxes, so views will do.
    turned_even, turned_colour = np.swapaxes(even, 0, 1), np.swapaxes(colour, 0, 1)
    turned = _without_page_lines(cv2.transpose(without_rules), turned_even, turned_colour, _MIN_MARGIN_LINES)
    without_margin = cv2.transpose(turned)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(without_margin)
    darkness = 255 - even.astype(np.float32)
    keep = _signature_parts(labels, stats, gray, darkness, colour)
    ink = _members(labels, keep)
    if not keep.size or ink.mean() > _MAX_INK_SHARE:
        raise ValueError(_NO_SIGNATURE)
    pen_ink = ink & _pen_coloured(ink, colour, darkness)
    side = max(3, int(max(ink.shape) * _UNDER_STROKE_SHARE) | 1)
    # Closing only reaches side pixels, so doing it around the signature gives the same result much faster.
    rows, cols = np.nonzero(ink)
    box = np.s_[
        max(0, rows.min() - side) : rows.max() + side + 1, max(0, cols.min() - side) : cols.max() + side + 1
    ]
    closed = np.zeros(ink.shape, bool)
    closed[box] = cv2.morphologyEx(pen_ink[box].astype(np.uint8), cv2.MORPH_CLOSE, np.ones((side, side), np.uint8)) > 0
    return pen_ink, ink & ~pen_ink & closed


def _repainted(page: np.ndarray, pen_ink: np.ndarray, under_ink: np.ndarray) -> np.ndarray:
    """Line pixels under the strokes painted with the average colour of the pen's ink around them; for a red or blue
    pen, pixels at the strokes' edges that are not its colour become white, so no black line shows along a stroke."""
    painted = _white_edges(page, pen_ink | under_ink, pen_ink)
    if not under_ink.any():
        return painted
    side = 2 * max(3, int(max(page.shape[:2]) * _UNDER_STROKE_SHARE)) + 1
    weight = cv2.boxFilter(pen_ink.astype(np.float32), -1, (side, side), normalize=False)
    total = cv2.boxFilter(page.astype(np.float32) * pen_ink[..., None], -1, (side, side), normalize=False)
    painted[under_ink] = (total / np.maximum(weight, 1)[..., None])[under_ink].astype(np.uint8)
    return painted


def _pen_coloured(ink: np.ndarray, colour: np.ndarray, darkness: np.ndarray) -> np.ndarray:
    """Ink pixels in the pen's colour and no darker than its ink; all of the ink for a black or grey pen."""
    rows, cols = np.nonzero(ink)
    offset = colour[rows, cols].astype(np.float32) - _NEUTRAL
    pen = np.median(offset, axis=0)
    strength = float(np.linalg.norm(pen))
    if strength < _INK_COLOUR_DISTANCE:
        return ink.copy()
    direction = pen / strength
    along = offset @ direction
    sideways = np.abs(offset[:, 0] * direction[1] - offset[:, 1] * direction[0])
    ink_darkness = darkness[rows, cols]
    darkest = float(np.percentile(ink_darkness, _PEN_DARKEST_PERCENTILE)) + _INK_OVER_LINE
    keep = (along >= _PEN_PIXEL_SHARE * strength) & (sideways <= _PEN_PIXEL_SIDEWAYS) & (ink_darkness <= darkest)
    pen_ink = np.zeros(ink.shape, bool)
    pen_ink[rows[keep], cols[keep]] = True
    return pen_ink


def _without_page_lines(dark: np.ndarray, even: np.ndarray, colour: np.ndarray, min_lines: int) -> np.ndarray:
    """Remove page-wide lines running across the photo but keep the ink written over them, so strokes survive."""
    width = dark.shape[1]
    piece = max(15, int(width * _RULE_SEGMENT_SHARE))
    tilt = max(_RULE_TILT_PX, int(piece * _RULE_TILT_SHARE))
    thick = cv2.dilate(dark, np.ones((2 * tilt + 1, 1), np.uint8))
    # A faint or shaded line breaks into dashes; join short gaps along it so it is found as one line.
    thick = cv2.morphologyEx(thick, cv2.MORPH_CLOSE, np.ones((1, max(3, int(piece * _RULE_GAP_SHARE))), np.uint8))
    segment = cv2.getStructuringElement(cv2.MORPH_RECT, (piece, 1))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(thick, cv2.MORPH_OPEN, segment))
    rules = np.flatnonzero(stats[1:, cv2.CC_STAT_WIDTH] >= width * _RULED_LINE_SHARE) + 1
    if rules.size < min_lines:
        return dark
    # Each line fills only a thin strip, so its pixels are marked strip by strip instead of over the whole photo.
    lines = np.zeros(dark.shape, bool)
    for rule in rules:
        left, top, width, height = stats[rule, :4]
        box = np.s_[top : top + height, left : left + width]
        lines[box] |= (labels[box] == rule) & (dark[box] > 0)
    # Average thickness of each line: its dark pixels over its length.
    thickness = np.bincount(labels[lines], minlength=len(stats))[rules] / stats[rules, cv2.CC_STAT_WIDTH]
    ink = _ink_on_lines(labels, stats, rules, thickness, dark, even, colour)
    erase = lines & ~ink
    cleaned = np.where(erase, 0, dark).astype(np.uint8)
    # Ink as light as the line was erased with it; close those cuts with ink from just above and below.
    line_px = np.median(thickness)
    reach = max(4 * _RULE_TILT_PX + 3, int(2 * line_px) + 3)
    bridge = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, np.ones((reach, 1), np.uint8))
    return np.where(erase, bridge, cleaned).astype(np.uint8)


def _ink_on_lines(
    labels: np.ndarray, stats: np.ndarray, rules: np.ndarray, thickness: np.ndarray, dark: np.ndarray,
    even: np.ndarray, colour: np.ndarray,
) -> np.ndarray:
    """Pixels on the page lines that are clearly darker than the line, another colour, or part of a stroke crossing it."""
    ink = np.zeros(dark.shape, bool)
    for rule, line_thickness in zip(rules, thickness, strict=True):
        left, top, width, height = stats[rule, :4]
        box = np.s_[top : top + height, left : left + width]
        rows, cols = np.nonzero((labels[box] == rule) & (dark[box] > 0))
        darkness = 255 - even[box][rows, cols].astype(np.float32)
        level = float(np.percentile(darkness, _LINE_LEVEL_PERCENTILE))
        darker = darkness > level + max(_INK_OVER_LINE, _INK_OVER_LINE_SHARE * level)
        line_colour = colour[box][rows, cols].astype(np.float32)
        other_colour = np.linalg.norm(line_colour - np.median(line_colour, axis=0), axis=-1) > _INK_COLOUR_DISTANCE
        runs = _runs_across_line(dark, top, height, left, width, line_thickness)[rows, cols]
        crossing = runs > _CROSSING_RUN_TIMES * np.median(runs) + 2
        found = darker | other_colour | crossing
        if np.count_nonzero(found) < _LINE_LIKE_INK_SHARE * rows.size:
            ink[box][rows[found], cols[found]] = True
    # Single grainy pixels are noise in the line, not ink.
    ink = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    # A page-wide piece is what is left of a line; kept, it would tie the ink to the photo edge.
    _, pieces, piece_stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(ink, np.ones((3, 3), np.uint8)))
    leftovers = np.flatnonzero(piece_stats[1:, cv2.CC_STAT_WIDTH] >= dark.shape[1] * _LEFTOVER_LINE_SHARE) + 1
    return (ink > 0) & ~_members(pieces, leftovers)


def _members(labels: np.ndarray, chosen: np.ndarray) -> np.ndarray:
    """Pixels whose label is one of the chosen labels (a lookup table, much faster than np.isin on a big photo)."""
    if not len(chosen):
        return np.zeros(labels.shape, bool)
    table = np.zeros(int(labels.max()) + 1, bool)
    table[chosen] = True
    return table[labels]


def _runs_across_line(dark: np.ndarray, top: int, height: int, left: int, width: int, thickness: float) -> np.ndarray:
    """Run lengths of dark pixels across one line's box, counted on a strip reaching far enough above and below
    the box that a stroke crossing the line is never cut short before it is long enough to count."""
    reach = int(2 * (_CROSSING_RUN_TIMES * thickness + 2)) + 1
    start = max(0, top - reach)
    strip = dark[start : top + height + reach, left : left + width] > 0
    return _runs_across(strip)[top - start : top - start + height]


def _runs_across(mask: np.ndarray) -> np.ndarray:
    """Per pixel: length of the unbroken run of mask pixels it lies in, counted top to bottom (0 off the mask)."""
    marked = mask.astype(np.int32)
    from_top, from_bottom = marked.copy(), marked.copy()
    for row in range(1, marked.shape[0]):
        from_top[row] *= from_top[row - 1] + 1
    for row in range(marked.shape[0] - 2, -1, -1):
        from_bottom[row] *= from_bottom[row + 1] + 1
    return np.where(mask, from_top + from_bottom - 1, 0)


def _signature_parts(
    labels: np.ndarray, stats: np.ndarray, gray: np.ndarray, darkness: np.ndarray, colour: np.ndarray,
) -> np.ndarray:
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
    near = candidates[np.hypot(gap_x, gap_y) <= reach]
    return near[_same_pen(near, biggest, labels, stats, darkness, colour)]


def _same_pen(
    marks: np.ndarray, main: int, labels: np.ndarray, stats: np.ndarray, darkness: np.ndarray, colour: np.ndarray,
) -> np.ndarray:
    """Per mark: about as dark as the main stroke and the same colour, so drawn with the same pen."""
    def ink(label: int) -> tuple[float, np.ndarray]:
        left, top, width, height = stats[label, :4]
        box = np.s_[top : top + height, left : left + width]
        inside = labels[box] == label
        return float(np.percentile(darkness[box][inside], _PEN_DARKNESS_PERCENTILE)), np.median(colour[box][inside].astype(np.float32), axis=0)

    main_darkness, main_colour = ink(main)
    pen = main_colour - _NEUTRAL
    strength = float(np.linalg.norm(pen))
    same = []
    for mark in marks:
        mark_darkness, mark_colour = ink(mark)
        if strength < _INK_COLOUR_DISTANCE:
            same_colour = np.linalg.norm(mark_colour - main_colour) <= _INK_COLOUR_DISTANCE
        else:
            along, sideways = _along_and_sideways(mark_colour - _NEUTRAL, pen / strength)
            same_colour = along >= _PEN_COLOUR_SHARE * strength and sideways <= _PEN_HUE_SIDEWAYS
        same.append(mark_darkness >= _SAME_PEN_DARKNESS_SHARE * main_darkness and same_colour)
    return np.array(same, bool)


def _along_and_sideways(colour: np.ndarray, pen_direction: np.ndarray) -> tuple[float, float]:
    """How far a colour (offset from grey) goes towards the pen's colour, and how far it leans off that line."""
    along = float(colour @ pen_direction)
    return along, abs(float(colour[0] * pen_direction[1] - colour[1] * pen_direction[0]))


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
    # No darker part at all, or one only a little darker than the paper: that is shade on the page, not a table.
    if bright.all() or not bright.any() or (
        np.median(small[bright == 0]) > _BACKGROUND_DARK_SHARE * np.median(small[bright == 1])
    ):
        return np.zeros(area.size, bool)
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


def _white_edges(page: np.ndarray, strokes: np.ndarray, pen_ink: np.ndarray) -> np.ndarray:
    """The page with pixels just outside the strokes set to white where they are not the red or blue pen's colour."""
    if not pen_ink.any():
        return page.copy()
    colour = cv2.cvtColor(page, cv2.COLOR_RGB2LAB)[..., 1:].astype(np.float32) - _NEUTRAL
    pen = np.median(colour[pen_ink], axis=0)
    strength = float(np.linalg.norm(pen))
    if strength < _INK_COLOUR_DISTANCE:
        return page.copy()
    edge = cv2.dilate(strokes.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=_STROKE_EDGE_PX) > 0
    off_colour = edge & ~strokes & (colour @ (pen / strength) < _PEN_COLOUR_SHARE * strength)
    whitened = page.copy()
    whitened[off_colour] = 255
    return whitened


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
