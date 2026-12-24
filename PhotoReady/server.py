"""PhotoReady MCP server: registers the MCP functions; each one validates input and delegates."""

import logging
import os
from collections.abc import Callable
from typing import Annotated, Any, Literal

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from constants import (
    MAX_PDF_PAGES,
    MAX_SIDE_PX,
    MAX_TARGET_KB,
    MIN_SIDE_PX,
    MIN_TARGET_KB,
)
from conversions import Conversions
from file_store import FileStore
from image_fit import FitMode, SizeSpec
from pdf_files import PageSize
from presets import (
    PHOTO_PRESETS,
    SIGNATURE_PRESETS,
    describe_presets,
    photo_preset,
    signature_preset,
)
from toolstore_client import StorageClient, current_identity

FileNameArg = Annotated[str, Field(description="A file name exactly as list_my_files shows it, e.g. 'uploads/photo.jpg'.")]
PixelsArg = Annotated[int, Field(ge=MIN_SIDE_PX, le=MAX_SIDE_PX)]
MaxKbArg = Annotated[int, Field(ge=MIN_TARGET_KB, le=MAX_TARGET_KB, description="Largest allowed file size in KB.")]
PhotoPresetArg = Annotated[str, Field(description=f"Form to make the photo for: {', '.join(PHOTO_PRESETS)}.")]
SignaturePresetArg = Annotated[str, Field(description=f"Form to make the signature for: {', '.join(SIGNATURE_PRESETS)}.")]


def _setup_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO))


def _register_file_tools(server: FastMCP, files: Callable[[], FileStore]) -> None:
    @server.tool()
    async def get_upload_link() -> dict[str, Any]:
        """Start here when the user wants a photo, signature or PDF prepared: returns a one-time link (15 minutes,
        up to 10 files) the user opens on their phone or computer to upload their files. Chat apps cannot pass
        files to this tool directly."""
        return await files().upload_link()

    @server.tool()
    async def list_my_files() -> dict[str, Any]:
        """List the user's uploaded photos/PDFs and finished results, with size, age and when each is deleted."""
        return await files().list_files()

    @server.tool()
    async def delete_my_files(
        file_name: Annotated[str | None, Field(description="One file to delete, as list_my_files shows it.")] = None,
        delete_all: Annotated[bool, Field(description="True deletes every PhotoReady file of the user.")] = False,
    ) -> dict[str, Any]:
        """Delete one file, or all of the user's PhotoReady files now (they are deleted after 24 hours anyway)."""
        return await files().delete(file_name=file_name, delete_all=delete_all)


def _register_conversion_tools(server: FastMCP, files: Callable[[], FileStore]) -> None:
    @server.tool()
    async def resize_to_spec(
        file_name: FileNameArg,
        max_kb: MaxKbArg,
        width_px: Annotated[PixelsArg | None, Field(description="Exact output width in pixels; leave out to keep the shape.")]
        = None,
        height_px: Annotated[
            PixelsArg | None, Field(description="Exact output height in pixels; leave out to keep the shape.")
        ] = None,
        min_kb: Annotated[int, Field(ge=0, le=MAX_TARGET_KB, description="Smallest allowed file size in KB (0 = none).")] = 0,
        fit: Annotated[
            FitMode,
            Field(description="'crop' fills the frame, trimming edges but keeping a face whole; 'pad' keeps the whole "
                  "photo on white."),
        ] = FitMode.CROP,
    ) -> dict[str, Any]:
        """Make a JPEG of an uploaded photo within a KB range: exact pixels for a form not covered by a preset, or
        leave both sizes out to just compress or convert it (e.g. HEIC to JPG) at its own size. A plain resize: it
        does not check or frame the face or change the background. Never enlarges or changes the person."""
        spec = SizeSpec(width_px=width_px, height_px=height_px, max_kb=max_kb, min_kb=min_kb)
        return await Conversions(files()).resize_to_spec(file_name, spec, fit)

    @server.tool()
    async def compress_pdf(file_name: FileNameArg, max_kb: MaxKbArg) -> dict[str, Any]:
        """Make a smaller copy of an uploaded PDF that fits under max_kb, keeping every page. Password-locked PDFs
        are refused."""
        return await Conversions(files()).compress_pdf(file_name, max_kb)

    @server.tool()
    async def photos_to_pdf(
        file_names: Annotated[
            list[FileNameArg], Field(description=f"Uploaded photos and PDFs in page order (1-{MAX_PDF_PAGES} files).")
        ],
        page_size: Annotated[
            PageSize,
            Field(description="Photo pages only: 'fit' sizes each page to its photo; 'a4' or 'letter' for paper. "
                  "PDF pages keep their own size."),
        ] = PageSize.FIT,
        max_kb: Annotated[int | None, Field(ge=MIN_TARGET_KB, le=MAX_TARGET_KB, description="Optional size limit in KB.")]
        = None,
    ) -> dict[str, Any]:
        """Combine uploaded photos and PDFs into one PDF in the given order: a page per photo (e.g. a document
        photographed page by page) and every page of each PDF, so it also merges PDFs."""
        return await Conversions(files()).photos_to_pdf(file_names, page_size, max_kb)


def _register_form_tools(server: FastMCP, files: Callable[[], FileStore]) -> None:
    @server.tool()
    async def list_presets(
        country: Annotated[Literal["us", "in"] | None, Field(description="'us' or 'in'; leave out for all.")] = None,
    ) -> dict[str, Any]:
        """List the forms PhotoReady makes photos and signatures for, with each form's official rules and source."""
        return {"presets": describe_presets(country)}

    @server.tool()
    async def make_id_photo(file_name: FileNameArg, preset: PhotoPresetArg) -> dict[str, Any]:
        """Turn an uploaded photo into an ID photo that meets the form's rules: face centred, head and eyes at the
        required height, plain background, exact pixels and file size. The face is never edited; a slightly tilted
        photo is straightened. Refuses blurry, tilted, too small or group photos with a clear reason to fix."""
        return await Conversions(files()).make_id_photo(file_name, photo_preset(preset))

    @server.tool()
    async def make_print_sheet(file_name: FileNameArg, preset: PhotoPresetArg) -> dict[str, Any]:
        """Make a 4 x 6 inch print sheet with as many copies of the ID photo as fit, at true printed size
        (us_passport: 2 x 2 in, in_passport: 35 x 45 mm), to print cheaply at any photo shop."""
        return await Conversions(files()).make_print_sheet(file_name, photo_preset(preset))

    @server.tool()
    async def prepare_signature(file_name: FileNameArg, preset: SignaturePresetArg) -> dict[str, Any]:
        """Turn a photo of a signature on paper into the form's signature file: cropped to the ink, paper turned
        white, exact pixels and file size. UPSC needs three signatures one below the other on one page."""
        return await Conversions(files()).prepare_signature(file_name, signature_preset(preset))


def create_server(http: httpx.AsyncClient | None = None) -> FastMCP:
    load_dotenv()
    _setup_logging()
    server = FastMCP("photoready", host=os.getenv("MCP_HOST", "127.0.0.1"), port=int(os.getenv("MCP_PORT", "8000")))
    client = http or httpx.AsyncClient()

    def files() -> FileStore:
        return FileStore(StorageClient(current_identity(), client))

    _register_file_tools(server, files)
    _register_conversion_tools(server, files)
    _register_form_tools(server, files)
    return server


def main() -> None:
    create_server().run(transport=os.getenv("MCP_TRANSPORT", "streamable-http"))


if __name__ == "__main__":
    main()
