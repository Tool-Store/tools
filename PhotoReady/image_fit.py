"""Exact-size JPEGs from phone photos: safe decode, crop or pad to pixels, highest quality within a KB range."""

import io
from dataclasses import dataclass
from enum import StrEnum

from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

import face_detect
from constants import MAX_IMAGE_PIXELS

register_heif_opener()

WHITE = (255, 255, 255)
JPEG_MIN_QUALITY = 1
JPEG_MAX_QUALITY = 100
_SRGB_PROFILE = ImageCms.createProfile("sRGB")


class BelowMinimumSizeError(ValueError):
    """Even the best quality JPEG is smaller than the form's minimum file size."""


class FitMode(StrEnum):
    CROP = "crop"
    PAD = "pad"


@dataclass(frozen=True)
class SizeSpec:
    width_px: int | None
    height_px: int | None
    max_kb: int
    min_kb: int = 0

    def __post_init__(self) -> None:
        if self.min_kb > self.max_kb:
            raise ValueError(f"min_kb ({self.min_kb}) cannot be larger than max_kb ({self.max_kb}).")

    def pixels_for(self, width: int, height: int) -> tuple[int, int]:
        """Output pixels for a photo of this size: a missing side keeps the photo's shape, none keeps its size."""
        if self.width_px and self.height_px:
            return self.width_px, self.height_px
        if self.width_px:
            return self.width_px, max(1, round(height * self.width_px / width))
        if self.height_px:
            return max(1, round(width * self.height_px / height)), self.height_px
        return width, height


@dataclass(frozen=True)
class FittedImage:
    data: bytes
    width_px: int
    height_px: int
    quality: int

    @property
    def size_kb(self) -> float:
        return round(len(self.data) / 1024, 1)


def open_image(data: bytes) -> Image.Image:
    """Decode a JPEG, PNG, WebP or HEIC upload into upright sRGB RGB pixels on white."""
    try:
        with Image.open(io.BytesIO(data)) as raw:
            _check_pixel_count(raw.size)
            upright = ImageOps.exif_transpose(raw)
            return _flatten_to_rgb(_to_srgb(upright))
    except Image.DecompressionBombError as err:
        raise ValueError(_too_large_message()) from err
    except (UnidentifiedImageError, OSError) as err:
        raise ValueError("This file is not a photo PhotoReady can read. Use a JPEG, PNG, WebP or HEIC image.") from err


def resize_exact(
    image: Image.Image,
    width_px: int,
    height_px: int,
    mode: FitMode,
    pad_colour: tuple[int, int, int] = WHITE,
    focus: tuple[float, float] | None = None,
) -> Image.Image:
    """Scale down, then crop around `focus` (the middle by default) or pad to exactly width x height. Never scales up."""
    pick_scale = max if mode is FitMode.CROP else min
    scale = pick_scale(width_px / image.width, height_px / image.height)
    if scale > 1:
        raise ValueError(
            f"The photo is {image.width}x{image.height} px, smaller than the {width_px}x{height_px} px needed. "
            "Send the original camera photo, not a screenshot or a chat-app copy."
        )
    size = (width_px, height_px)
    if mode is FitMode.PAD:
        return ImageOps.pad(image, size, Image.Resampling.LANCZOS, color=pad_colour)
    return image.resize(size, Image.Resampling.LANCZOS, box=_crop_around(image.size, size, scale, focus))


def encode_jpeg(image: Image.Image, quality: int, dpi: int | None = None) -> bytes:
    """JPEG with no EXIF, GPS or colour profile attached; dpi only sets the print resolution in the header."""
    buf = io.BytesIO()
    extra = {"dpi": (dpi, dpi)} if dpi else {}
    image.save(buf, "JPEG", quality=quality, optimize=True, icc_profile=None, exif=b"", **extra)
    return buf.getvalue()


def encode_jpeg_in_range(image: Image.Image, max_kb: int, min_kb: int = 0, dpi: int | None = None) -> tuple[bytes, int]:
    """Highest JPEG quality that fits under max_kb (binary search over quality)."""
    low, high = JPEG_MIN_QUALITY, JPEG_MAX_QUALITY
    best: tuple[bytes, int] | None = None
    while low <= high:
        quality = (low + high) // 2
        data = encode_jpeg(image, quality, dpi)
        if len(data) <= max_kb * 1024:
            best, low = (data, quality), quality + 1
        else:
            high = quality - 1
    if best is None:
        raise ValueError(f"Even at the lowest quality this image is over {max_kb} KB. Allow more KB or use fewer pixels.")
    if len(best[0]) < min_kb * 1024:
        raise BelowMinimumSizeError(
            f"At full quality this image is only {len(best[0]) // 1024} KB, below the minimum of {min_kb} KB. "
            "Use a more detailed photo or more pixels."
        )
    return best


def fit_image(data: bytes, spec: SizeSpec, mode: FitMode) -> FittedImage:
    image = open_image(data)
    width, height = spec.pixels_for(*image.size)
    trims = mode is FitMode.CROP and width * image.height != height * image.width
    resized = resize_exact(image, width, height, mode, focus=_face_middle(image) if trims else None)
    jpeg, quality = encode_jpeg_in_range(resized, spec.max_kb, spec.min_kb)
    return FittedImage(data=jpeg, width_px=width, height_px=height, quality=quality)


def _face_middle(image: Image.Image) -> tuple[float, float] | None:
    """Middle of the head (the eyes sit about halfway down it), so a crop keeps the whole head; None if no one face."""
    try:
        face = face_detect.find_face(image)
    except ValueError:
        return None
    return face.center_x, face.eye_y


def _crop_around(
    image_size: tuple[int, int], size: tuple[int, int], scale: float, focus: tuple[float, float] | None
) -> tuple[float, float, float, float]:
    """Source box with the output's shape, centred on focus but kept inside the photo."""
    crop_w, crop_h = size[0] / scale, size[1] / scale
    focus_x, focus_y = focus or (image_size[0] / 2, image_size[1] / 2)
    left = min(max(focus_x - crop_w / 2, 0), image_size[0] - crop_w)
    top = min(max(focus_y - crop_h / 2, 0), image_size[1] - crop_h)
    return left, top, left + crop_w, top + crop_h


def _check_pixel_count(size: tuple[int, int]) -> None:
    if size[0] * size[1] > MAX_IMAGE_PIXELS:
        raise ValueError(_too_large_message())


def _too_large_message() -> str:
    return f"This image is too large to process (over {MAX_IMAGE_PIXELS // 1_000_000} megapixels)."


def _to_srgb(image: Image.Image) -> Image.Image:
    # Phone photos often use wide-gamut profiles (e.g. Display P3); forms expect sRGB.
    icc = image.info.get("icc_profile")
    if not icc or image.mode not in ("RGB", "RGBA"):
        return image
    source = ImageCms.ImageCmsProfile(io.BytesIO(icc))
    converted = ImageCms.profileToProfile(image, source, _SRGB_PROFILE, outputMode=image.mode)
    converted.info.pop("icc_profile", None)
    return converted


def _flatten_to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, WHITE)
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")
