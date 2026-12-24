"""PDFs for upload forms: merge photos and PDFs into one PDF and shrink a PDF under a size limit."""

import io
from contextlib import ExitStack
from enum import StrEnum

import img2pdf
import pikepdf
from PIL import Image

from constants import MAX_PDF_PAGE_SIDE_PX, MAX_PDF_PAGES
from image_fit import encode_jpeg, open_image

# Lower quality first, then resolution, so pages stay as sharp as the limit allows.
SHRINK_STEPS: tuple[tuple[float, int], ...] = tuple(
    (scale, quality) for scale in (1.0, 0.75, 0.5, 0.35) for quality in (85, 70, 55, 40)
)
# Icons and logos this small cost almost nothing and blur badly when re-encoded.
MIN_IMAGE_SIDE_TO_SHRINK = 64
PDF_SIGNATURE = b"%PDF"


class PageSize(StrEnum):
    FIT = "fit"
    A4 = "a4"
    LETTER = "letter"


_PAGE_POINTS = {
    PageSize.A4: (img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297)),
    PageSize.LETTER: (img2pdf.in_to_pt(8.5), img2pdf.in_to_pt(11)),
}


def check_page_count(count: int) -> None:
    if count < 1:
        raise ValueError("Give at least one photo or PDF to put in the PDF.")
    if count > MAX_PDF_PAGES:
        raise ValueError(f"A PDF can be made from at most {MAX_PDF_PAGES} files; {count} were given.")


def photos_to_pdf(files: list[tuple[str, bytes]], page_size: PageSize, max_kb: int | None = None) -> tuple[bytes, int]:
    """One PDF from (name, bytes) files in order: a page per photo, every page of a PDF. Returns bytes and pages."""
    check_page_count(len(files))
    parts = [_read_part(name, data) for name, data in files]
    steps = SHRINK_STEPS if max_kb else SHRINK_STEPS[:1]
    for step_number, (scale, quality) in enumerate(steps):
        pdf, pages = _merge(parts, page_size, scale, quality, shrink_pdfs=step_number > 0)
        if max_kb is None or len(pdf) <= max_kb * 1024:
            return pdf, pages
    raise ValueError(f"Could not get these {len(files)} files under {max_kb} KB. Allow more KB or use fewer files.")


def compress_pdf(data: bytes, max_kb: int) -> bytes:
    """Smallest change that brings the PDF under max_kb: lossless re-save first, then image re-encoding."""
    _open_pdf(data).close()
    if len(data) <= max_kb * 1024:
        return data
    for step in (None, *SHRINK_STEPS):
        shrunk, image_count = _rewrite(data, step)
        if len(shrunk) <= max_kb * 1024:
            return shrunk
        if step is not None and image_count == 0:
            raise ValueError(
                f"Could not get this PDF under {max_kb} KB. It is mostly text or drawings, which cannot be shrunk "
                "much; allow more KB or split the file."
            )
    raise ValueError(
        f"Could not get this PDF under {max_kb} KB even at the lowest quality and resolution that stays readable. "
        "Allow more KB or split the file."
    )


def _read_part(name: str, data: bytes) -> Image.Image | bytes:
    """A photo decoded once (it is re-encoded at each shrink step), or a PDF checked and kept as it is.
    Errors name the file so the user knows which one to fix."""
    try:
        if data.startswith(PDF_SIGNATURE):
            _open_pdf(data).close()
            return data
        return _limit_page_size(open_image(data))
    except ValueError as err:
        raise ValueError(f"{name}: {err}") from err


def _merge(
    parts: list[Image.Image | bytes], page_size: PageSize, scale: float, quality: int, shrink_pdfs: bool
) -> tuple[bytes, int]:
    layout = img2pdf.get_layout_fun(_PAGE_POINTS[page_size]) if page_size in _PAGE_POINTS else None
    with ExitStack() as opened, pikepdf.new() as merged:
        for part in parts:
            if isinstance(part, bytes):
                pdf = opened.enter_context(pikepdf.open(io.BytesIO(part)))
                if shrink_pdfs:
                    _reencode_images(pdf, scale, quality)
            else:
                page = img2pdf.convert(encode_jpeg(_scaled(part, scale), quality), layout_fun=layout or img2pdf.default_layout_fun)
                pdf = opened.enter_context(pikepdf.open(io.BytesIO(page)))
            merged.pages.extend(pdf.pages)
        return _save(merged), len(merged.pages)


def _limit_page_size(page: Image.Image) -> Image.Image:
    page.thumbnail((MAX_PDF_PAGE_SIDE_PX, MAX_PDF_PAGE_SIDE_PX), Image.Resampling.LANCZOS)
    return page


def _scaled(image: Image.Image, scale: float) -> Image.Image:
    if scale >= 1:
        return image
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.Resampling.LANCZOS)


def _open_pdf(data: bytes) -> pikepdf.Pdf:
    try:
        return pikepdf.open(io.BytesIO(data))
    except pikepdf.PasswordError as err:
        raise ValueError(
            "This PDF is locked with a password. Save an unlocked copy (e.g. print it to PDF) and upload that."
        ) from err
    except pikepdf.PdfError as err:
        raise ValueError("This file is not a PDF PhotoReady can read.") from err


def _save(pdf: pikepdf.Pdf) -> bytes:
    out = io.BytesIO()
    pdf.save(out, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()


def _rewrite(data: bytes, step: tuple[float, int] | None) -> tuple[bytes, int]:
    """Re-save the PDF compactly; with a step, also re-encode its images. Returns the bytes and images found."""
    with pikepdf.open(io.BytesIO(data)) as pdf:
        image_count = _reencode_images(pdf, *step) if step else 0
        return _save(pdf), image_count


def _reencode_images(pdf: pikepdf.Pdf, scale: float, quality: int) -> int:
    """Swap in a smaller JPEG wherever one helps; returns how many images could be re-encoded at all."""
    image_count = 0
    for stream in pdf.objects:
        image = _decode(stream) if _is_shrinkable_image(stream) else None
        if image is None:
            continue
        image_count += 1
        smaller = _scaled(image, scale)
        jpeg = encode_jpeg(smaller, quality)
        # A step that would grow this image (e.g. it was saved at low quality) skips it; later steps may still help.
        if len(jpeg) < len(stream.read_raw_bytes()):
            _replace_image(stream, jpeg, smaller)
    return image_count


def _is_shrinkable_image(obj: object) -> bool:
    if not isinstance(obj, pikepdf.Stream) or obj.get("/Subtype") != pikepdf.Name.Image:
        return False
    if obj.get("/ImageMask") or "/SMask" in obj:
        return False
    return min(int(obj.get("/Width", 0)), int(obj.get("/Height", 0))) >= MIN_IMAGE_SIDE_TO_SHRINK


def _decode(stream: pikepdf.Stream) -> Image.Image | None:
    try:
        image = pikepdf.PdfImage(stream).as_pil_image()
    except (pikepdf.UnsupportedImageTypeError, pikepdf.InvalidPdfImageError, pikepdf.PdfError, NotImplementedError):
        return None
    return image if image.mode in ("RGB", "L") else image.convert("RGB")


def _replace_image(stream: pikepdf.Stream, jpeg: bytes, image: Image.Image) -> None:
    stream.write(jpeg, filter=pikepdf.Name.DCTDecode)
    stream.Width, stream.Height = image.width, image.height
    stream.ColorSpace = pikepdf.Name.DeviceGray if image.mode == "L" else pikepdf.Name.DeviceRGB
    stream.BitsPerComponent = 8
    for key in ("/DecodeParms", "/Decode"):
        if key in stream:
            del stream[key]
