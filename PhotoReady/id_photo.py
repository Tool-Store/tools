"""ID photos: straighten, check, cut out, frame to the preset's rules, and lay out print sheets. Faces are never edited."""

import io
import math
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image, ImageDraw

from constants import (
    EYE_SHADE_WARNING_BELOW,
    LIGHT_WALL_MAX_SPREAD,
    LIGHT_WALL_MIN_BRIGHTNESS,
    MAX_BACKGROUND_IN_HAIR,
    MAX_BLINK_SCORE,
    MAX_BLUR_SCORE,
    MAX_KEPT_TILT_DEGREES,
    MAX_TARGET_KB,
    MAX_TILT_DEGREES,
    MAX_TURN_RATIO,
    MAX_WORKING_SIDE,
    MIN_BODY_SHARE,
    MIN_EYE_SHADE,
    MIN_STRAIGHTEN_DEGREES,
    PLAIN_BACKGROUND_MAX_SPREAD,
    PLAIN_BACKGROUND_MIN_BRIGHTNESS,
    PRINT_JPEG_QUALITY,
    PRINT_SHEET_PX,
    TIDY_HAIR_CONTRAST_FROM,
    TIDY_HAIR_FROM,
)
from cutout import (
    background_in_hair,
    hair_wall_contrast,
    person_mask,
    tidy_hair_edge,
    tidy_shoulders,
)
from edge_colour import clean_edge_colours
from face_detect import blur_score, find_face
from face_frame import (
    CropBox,
    FaceGeometry,
    crop_box,
    cut_sides,
    head_cut_off,
    head_top,
    tilt_degrees,
    turn_ratio,
)
from image_fit import WHITE, encode_jpeg, encode_jpeg_in_range, open_image
from presets import PRINT_DPI, PhotoPreset

_MM_PER_INCH = 25.4
_CUT_LINE = (200, 200, 200)
# Step for framing tighter when the target framing would run past the person at the photo edge. The
# tightest framing stays one step inside the preset's maximum head share so rounding never breaks the rule.
_HEAD_SHARE_STEP = 0.01
_PERSON_LEVEL = 128
# Band below the chin checked for clothes, in face heights below the chin.
_BODY_BAND_TOP, _BODY_BAND_BOTTOM = 0.3, 1.0
# Size of the top corners of the crop (share of its height and width) used to judge the wall when the
# original background is kept; the corners are clear of the head.
_WALL_BAND_SHARE = 0.12
_BUSY_HAIR_WARNING = (
    "Some of the background behind your hair may still show as a faint patch. For a cleaner result, retake "
    "the photo in front of a plain, light wall."
)
DARK_EYES_WARNING = (
    "Your eyes look darker than usual in this photo. If you were wearing glasses or tinted lenses, take them "
    "off and retake, because ID photos need both eyes clearly visible."
)


@dataclass(frozen=True)
class IdPhoto:
    data: bytes
    width_px: int
    height_px: int
    straightened_degrees: float
    head_ratio: float
    eye_from_bottom: float
    background_replaced: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class PrintSheet:
    data: bytes
    copies: int
    photo: IdPhoto


class ShouldersCutError(ValueError):
    """The person runs off the photo's edge, so the form's framing cannot fit them."""


def make_id_photo(data: bytes, preset: PhotoPreset) -> IdPhoto:
    photo = _working_copy(open_image(data))
    image, face, angle, photo_area = _upright(photo)
    try:
        return _id_photo(image, face, angle, photo_area, preset)
    except ShouldersCutError:
        if photo_area is None or abs(angle) > MAX_KEPT_TILT_DEGREES:
            raise
        # A slight tilt looks better than the white cut straightening left beside the shoulder.
        return _id_photo(photo, find_face(photo), 0.0, None, preset)


def _id_photo(
    image: Image.Image, face: FaceGeometry, angle: float, photo_area: np.ndarray | None, preset: PhotoPreset
) -> IdPhoto:
    eye_warnings = _check_pose(image, face)
    alpha = person_mask(image, face)
    # Wall or clutter the cutout took for the person would show as a coloured patch or haze on the new background.
    wall_in_hair = background_in_hair(image, alpha, face) > TIDY_HAIR_FROM
    if wall_in_hair or hair_wall_contrast(image, alpha, face) >= TIDY_HAIR_CONTRAST_FROM:
        alpha = tidy_shoulders(tidy_hair_edge(image, alpha, face), face)
    top_of_head = head_top(alpha, face)
    box = _fitting_box(face, top_of_head, preset, alpha, photo_area)
    _check_size(box, preset)
    if _body_share(alpha, face) < MIN_BODY_SHARE:
        framed, replaced = _original_frame(image, box), False
    else:
        framed, replaced = frame_person(image, alpha, box, face.width)
    # Only a replaced background can leave old background behind as a patch in the hair.
    busy_hair = replaced and background_in_hair(image, alpha, face) > MAX_BACKGROUND_IN_HAIR
    warnings = eye_warnings + ((_BUSY_HAIR_WARNING,) if busy_hair else ())
    sized = framed.resize((preset.width_px, preset.height_px), Image.Resampling.LANCZOS)
    jpeg, _ = encode_jpeg_in_range(sized, preset.max_kb, preset.min_kb, preset.dpi)
    return IdPhoto(
        data=jpeg, width_px=preset.width_px, height_px=preset.height_px, straightened_degrees=round(angle, 1),
        head_ratio=round((face.chin_y - top_of_head) / box.height, 3),
        eye_from_bottom=round((box.bottom - face.eye_y) / box.height, 3), background_replaced=replaced,
        warnings=warnings,
    )


def make_print_sheet(data: bytes, preset: PhotoPreset) -> PrintSheet:
    """Copies of the ID photo at true print size on a 6 x 4 inch sheet with light cut lines."""
    size = print_px(preset)
    photo = make_id_photo(data, replace(preset, width_px=size[0], height_px=size[1], min_kb=0, max_kb=MAX_TARGET_KB))
    copy = Image.open(io.BytesIO(photo.data))
    sheet = Image.new("RGB", PRINT_SHEET_PX, WHITE)
    draw = ImageDraw.Draw(sheet)
    positions = sheet_positions(PRINT_SHEET_PX, size)
    for x, y in positions:
        sheet.paste(copy, (x, y))
        draw.rectangle((x, y, x + size[0] - 1, y + size[1] - 1), outline=_CUT_LINE)
    return PrintSheet(encode_jpeg(sheet, PRINT_JPEG_QUALITY, PRINT_DPI), len(positions), photo)


def print_px(preset: PhotoPreset) -> tuple[int, int]:
    """The preset's printed size in pixels at print resolution."""
    if preset.print_mm is None:
        raise ValueError(f"{preset.label} is for upload only and has no printed size. Use us_passport or in_passport.")
    width_mm, height_mm = preset.print_mm
    return round(width_mm / _MM_PER_INCH * PRINT_DPI), round(height_mm / _MM_PER_INCH * PRINT_DPI)


def sheet_positions(sheet_px: tuple[int, int], photo_px: tuple[int, int]) -> list[tuple[int, int]]:
    """Top-left corners for as many copies as fit, spread evenly across the sheet."""
    cols, rows = sheet_px[0] // photo_px[0], sheet_px[1] // photo_px[1]
    gap_x = (sheet_px[0] - cols * photo_px[0]) // (cols + 1)
    gap_y = (sheet_px[1] - rows * photo_px[1]) // (rows + 1)
    return [
        (gap_x + col * (photo_px[0] + gap_x), gap_y + row * (photo_px[1] + gap_y))
        for row in range(rows) for col in range(cols)
    ]


def frame_person(
    image: Image.Image, alpha: np.ndarray, box: CropBox, face_width: float
) -> tuple[Image.Image, bool]:
    """The crop box filled from the photo. A plain light background is kept; otherwise it becomes white.

    Wherever the mask is solid the original pixels are copied unchanged; see-through edge pixels lose the old
    background's colour before going on white. Returns the frame and whether the background was replaced.
    """
    left, top, right, bottom = box.rounded()
    inside = (max(0, left), max(0, top), min(image.width, right), min(image.height, bottom))
    pixels = np.asarray(image.crop(inside), dtype=np.float64)
    weight = alpha[inside[1]:inside[3], inside[0]:inside[2], None] / 255.0
    background = pixels[weight[..., 0] == 0]
    plain = _is_plain(background)
    if plain:
        filled, fill = pixels, tuple(int(v) for v in np.median(background, axis=0))
    else:
        person = clean_edge_colours(pixels, weight[..., 0] * 255, face_width)
        filled, fill = person * weight + 255.0 * (1 - weight), WHITE
    frame = Image.new("RGB", (right - left, bottom - top), fill)
    frame.paste(Image.fromarray(np.rint(filled).astype(np.uint8)), (inside[0] - left, inside[1] - top))
    return frame, not plain


def _body_share(alpha: np.ndarray, face: FaceGeometry) -> float:
    """Share of the area just below the chin that the mask counts as the person (clothes, neck)."""
    face_height = face.chin_y - (face.eye_y - face.width * 0.5)
    top = int(face.chin_y + face_height * _BODY_BAND_TOP)
    bottom = int(min(alpha.shape[0], face.chin_y + face_height * _BODY_BAND_BOTTOM))
    left, right = int(max(0, face.center_x - face.width)), int(min(alpha.shape[1], face.center_x + face.width))
    band = alpha[top:bottom, left:right]
    return float((band > _PERSON_LEVEL).mean()) if band.size else 0.0


def _original_frame(image: Image.Image, box: CropBox) -> Image.Image:
    """The crop with the original background, used when the cutout lost the clothes (e.g. a white shirt on a
    light wall). Only allowed when the wall is light and plain enough to pass as an ID photo background."""
    left, top, right, bottom = box.rounded()
    inside = (max(0, left), max(0, top), min(image.width, right), min(image.height, bottom))
    crop = np.asarray(image.crop(inside), dtype=np.float64)
    band, side = max(1, int(crop.shape[0] * _WALL_BAND_SHARE)), max(1, int(crop.shape[1] * _WALL_BAND_SHARE))
    wall = np.concatenate([crop[:band, :side].reshape(-1, 3), crop[:band, -side:].reshape(-1, 3)])
    if wall.mean() < LIGHT_WALL_MIN_BRIGHTNESS or wall.std() > LIGHT_WALL_MAX_SPREAD:
        raise ValueError("Your clothes blend into the background, so they cannot be told apart. Stand in front of a "
                         "plain, light wall or wear clothes that contrast with it, then retake.")
    frame = Image.new("RGB", (right - left, bottom - top), tuple(int(v) for v in np.median(wall, axis=0)))
    frame.paste(Image.fromarray(crop.astype(np.uint8)), (inside[0] - left, inside[1] - top))
    return frame


def _upright(image: Image.Image) -> tuple[Image.Image, FaceGeometry, float, np.ndarray | None]:
    """Find the face and level the eyes by rotating the whole photo when it is slightly tilted.

    The canvas grows so no corner is lost; the returned area marks which pixels came from the photo (None when
    nothing was rotated).
    """
    face = find_face(image)
    angle = tilt_degrees(face)
    if abs(angle) > MAX_TILT_DEGREES:
        raise ValueError(f"Your head is tilted about {abs(angle):.0f} degrees. Keep your head straight, hold the "
                         "camera level and retake.")
    if abs(angle) < MIN_STRAIGHTEN_DEGREES:
        return image, face, 0.0, None
    level = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=WHITE)
    photo_area = np.asarray(Image.new("L", image.size, 255).rotate(angle, expand=True, fillcolor=0)) > 128
    # The one-person rule already passed on the original photo; afterwards just follow this person's face.
    face_after = find_face(level, near=rotated_point((face.center_x, face.eye_y), image.size, angle))
    return level, face_after, angle, photo_area


def rotated_point(point: tuple[float, float], size: tuple[int, int], angle: float) -> tuple[float, float]:
    """Where a point ends up after Image.rotate(angle, expand=True), which turns the photo anticlockwise."""
    radians = math.radians(angle)
    cos, sin = math.cos(radians), math.sin(radians)
    width, height = size
    new_width, new_height = abs(width * cos) + abs(height * sin), abs(width * sin) + abs(height * cos)
    dx, dy = point[0] - width / 2, point[1] - height / 2
    return new_width / 2 + cos * dx + sin * dy, new_height / 2 - sin * dx + cos * dy


def check_eyes(face: FaceGeometry) -> tuple[str, ...]:
    """Refuse covered eyes; warn when they are only darker than usual, as dark bare eyes and tinted lenses overlap."""
    if face.eye_shade < MIN_EYE_SHADE:
        raise ValueError("Your eyes are hidden or covered, for example by sunglasses, tinted glasses, a hand or a "
                         "phone. Uncover both eyes and retake.")
    return (DARK_EYES_WARNING,) if face.eye_shade < EYE_SHADE_WARNING_BELOW else ()


def _working_copy(image: Image.Image) -> Image.Image:
    """Shrink very large photos so the cutout fits in the tool's memory; the result is far smaller anyway."""
    if max(image.size) > MAX_WORKING_SIDE:
        image.thumbnail((MAX_WORKING_SIDE, MAX_WORKING_SIDE), Image.Resampling.LANCZOS)
    return image


def _check_pose(image: Image.Image, face: FaceGeometry) -> tuple[str, ...]:
    """Refuse photos an office would reject; returns warnings for borderline eyes."""
    if turn_ratio(face) > MAX_TURN_RATIO:
        raise ValueError("Your head is turned to one side. Turn your face straight towards the camera (not just your eyes), then retake.")
    warnings = check_eyes(face)
    if face.blink > MAX_BLINK_SCORE:
        raise ValueError("Your eyes look closed. Keep both eyes open and look at the camera, then retake.")
    if blur_score(image, face) > MAX_BLUR_SCORE:
        raise ValueError("The photo is blurry. Hold the phone steady in good light and retake.")
    return warnings


def _fitting_box(
    face: FaceGeometry, top_of_head: int, preset: PhotoPreset, alpha: np.ndarray, photo_area: np.ndarray | None
) -> CropBox:
    """Target framing first; if the person runs off the photo edge there, frame tighter within the allowed range."""
    if head_cut_off(alpha, face, photo_area):
        raise ValueError("The top of your head is cut off in the photo. Retake with some space above your hair.")
    head_share = preset.head_target
    while head_share <= preset.head_ratio[1] - _HEAD_SHARE_STEP + 1e-9:
        box = crop_box(face, top_of_head, replace(preset, head_target=head_share))
        if not cut_sides(alpha, box, photo_area):
            return box
        head_share += _HEAD_SHARE_STEP
    # Filling the missing strip was tried and looked edited (straight cuts or streaks), so ask for a retake.
    raise ShouldersCutError(
        f"Your shoulders run off the edge of the photo, and {preset.label} needs space around them. Hold the "
        "phone further away, or ask someone to take the photo, so your head and the top of your shoulders fit "
        "with space on all sides, then retake."
    )


def _check_size(box: CropBox, preset: PhotoPreset) -> None:
    if box.height < preset.height_px:
        raise ValueError(
            f"The photo is too small for {preset.label}: your head area is {int(box.height)} px tall but "
            f"{preset.height_px} px are needed. Send the original camera photo (not a screenshot or chat-app copy) "
            "or step closer."
        )


def _is_plain(background: np.ndarray) -> bool:
    if background.size == 0:
        return False
    return bool(background.mean() >= PLAIN_BACKGROUND_MIN_BRIGHTNESS and background.std() <= PLAIN_BACKGROUND_MAX_SPREAD)
