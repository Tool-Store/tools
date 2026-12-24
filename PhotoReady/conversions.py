"""MCP actions on the user's files: read the file, convert it off the event loop, save the result and report."""

import asyncio
from collections.abc import Callable

import anyio

import id_photo
import pdf_files
import signature
from constants import JPEG_CONTENT_TYPE, PDF_CONTENT_TYPE
from file_store import FileStore, result_name, to_kb
from image_fit import FitMode, SizeSpec, fit_image
from pdf_files import PageSize
from presets import PhotoPreset, SignaturePreset

CHECK_BEFORE_USE = (
    "Look at the photo before using it: eyes open and visible, no glasses, no hat or head covering (unless worn "
    "for religious reasons), natural expression, even light without shadows. Final acceptance is up to the issuing "
    "office."
)
HOW_TO_PRINT = (
    "Print as a 4 x 6 inch (10 x 15 cm) photo at 100% scale (no 'fit to page'), then cut along the light grey lines."
)
PLAIN_RESIZE_NOTE = (
    "Only resized and compressed: the face was not checked or framed and the background was not changed. For a "
    "form's ID photo use make_id_photo with a preset if one fits (list_presets)."
)


# One photo or file at a time: a 12 MP photo needs about 1.4 GB of the tool's 2 GB, so a second call (often an
# AI retrying) waits for the first instead of getting the container killed.
_ONE_AT_A_TIME = anyio.CapacityLimiter(1)


async def _run[T](work: Callable[..., T], *args: object) -> T:
    """Run image or PDF work off the event loop, one job at a time."""
    return await anyio.to_thread.run_sync(work, *args, limiter=_ONE_AT_A_TIME)


class Conversions:
    def __init__(self, files: FileStore) -> None:
        self._files = files

    async def resize_to_spec(self, file_name: str, spec: SizeSpec, mode: FitMode) -> dict:
        source = await self._files.read(file_name)
        fitted = await _run(fit_image, source, spec, mode)
        name = result_name(file_name, f"{fitted.width_px}x{fitted.height_px}", "jpg")
        saved = await self._files.save_result(name, fitted.data, JPEG_CONTENT_TYPE)
        return {**saved, "width_px": fitted.width_px, "height_px": fitted.height_px, "note": PLAIN_RESIZE_NOTE}

    async def compress_pdf(self, file_name: str, max_kb: int) -> dict:
        source = await self._files.read(file_name)
        smaller = await _run(pdf_files.compress_pdf, source, max_kb)
        name = result_name(file_name, f"under-{max_kb}kb", "pdf")
        report = {**await self._files.save_result(name, smaller, PDF_CONTENT_TYPE), "original_kb": to_kb(len(source))}
        if smaller is source:
            report["note"] = f"This PDF was already under {max_kb} KB, so it was not changed."
        return report

    async def photos_to_pdf(self, file_names: list[str], page_size: PageSize, max_kb: int | None) -> dict:
        # Check the page count before downloading anything.
        pdf_files.check_page_count(len(file_names))
        contents = await asyncio.gather(*(self._files.read(name) for name in file_names))
        merged, pages = await _run(pdf_files.photos_to_pdf, list(zip(file_names, contents, strict=True)), page_size, max_kb)
        saved = await self._files.save_result(result_name(file_names[0], f"{pages}-pages", "pdf"), merged, PDF_CONTENT_TYPE)
        return {**saved, "pages": pages}

    async def make_id_photo(self, file_name: str, preset: PhotoPreset) -> dict:
        source = await self._files.read(file_name)
        photo = await _run(id_photo.make_id_photo, source, preset)
        saved = await self._files.save_result(result_name(file_name, preset.id, "jpg"), photo.data, JPEG_CONTENT_TYPE)
        return {**saved, **_photo_report(photo, preset)}

    async def make_print_sheet(self, file_name: str, preset: PhotoPreset) -> dict:
        source = await self._files.read(file_name)
        sheet = await _run(id_photo.make_print_sheet, source, preset)
        name = result_name(file_name, f"{preset.id}-print-4x6", "jpg")
        saved = await self._files.save_result(name, sheet.data, JPEG_CONTENT_TYPE)
        return {**saved, "copies": sheet.copies, "photo_size_mm": preset.print_mm, "how_to_print": HOW_TO_PRINT,
                **_photo_report(sheet.photo, preset)}

    async def prepare_signature(self, file_name: str, preset: SignaturePreset) -> dict:
        source = await self._files.read(file_name)
        signed = await _run(signature.prepare_signature, source, preset)
        saved = await self._files.save_result(result_name(file_name, preset.id, "jpg"), signed.data, JPEG_CONTENT_TYPE)
        return {**saved, "preset": preset.label, "width_px": signed.width_px, "height_px": signed.height_px,
                "signatures_found": signed.signatures_found, "warnings": signed.warnings}


def _photo_report(photo: id_photo.IdPhoto, preset: PhotoPreset) -> dict:
    return {
        "preset": preset.label,
        "width_px": photo.width_px,
        "height_px": photo.height_px,
        "straightened_degrees": photo.straightened_degrees,
        "head_share_of_height": photo.head_ratio,
        "eyes_up_from_bottom": photo.eye_from_bottom,
        "background": "replaced with white" if photo.background_replaced else "kept (already plain and light)",
        "check_before_use": CHECK_BEFORE_USE,
        "warnings": list(photo.warnings),
    }
