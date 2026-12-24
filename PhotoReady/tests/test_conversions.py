import io
import time
from dataclasses import replace
from pathlib import Path

import anyio
import img2pdf
import pikepdf
import pytest
from conftest import NOW, FakeStorage, noise_image, signed_paper, to_bytes
from PIL import Image

import id_photo
from conversions import Conversions
from file_store import FileStore
from image_fit import FitMode, SizeSpec
from pdf_files import PageSize
from presets import photo_preset, signature_preset
from toolstore_client import StorageClient

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"
SMALL_VISA = replace(photo_preset("us_visa"), width_px=150, height_px=150, max_kb=60)


@pytest.fixture
def conversions(storage: StorageClient) -> Conversions:
    return Conversions(FileStore(storage, now=lambda: NOW))


async def test_resize_to_spec_saves_exact_jpeg(conversions: Conversions, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", to_bytes(noise_image(1200, 900)))

    result = await conversions.resize_to_spec("uploads/me.jpg", SizeSpec(600, 600, max_kb=150), FitMode.CROP)

    assert (result["file_name"], result["width_px"], result["height_px"]) == ("results/me-600x600.jpg", 600, 600)
    assert "not checked" in result["note"]
    saved = fake_storage.files["results/me-600x600.jpg"]
    assert saved.content_type == "image/jpeg"
    assert len(saved.data) <= 150 * 1024
    assert Image.open(io.BytesIO(saved.data)).size == (600, 600)


async def test_resize_to_spec_without_sizes_keeps_the_photo_size(
    conversions: Conversions, fake_storage: FakeStorage
) -> None:
    fake_storage.add("uploads/me.png", to_bytes(noise_image(900, 600), "PNG"), "image/png")

    result = await conversions.resize_to_spec("uploads/me.png", SizeSpec(None, None, max_kb=300), FitMode.CROP)

    assert result["file_name"] == "results/me-900x600.jpg"
    assert Image.open(io.BytesIO(fake_storage.files[result["file_name"]].data)).size == (900, 600)


async def test_resize_to_spec_rejects_pdf(conversions: Conversions, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/form.pdf", img2pdf.convert(to_bytes(noise_image(100, 100))), "application/pdf")

    with pytest.raises(ValueError, match="not a photo"):
        await conversions.resize_to_spec("uploads/form.pdf", SizeSpec(60, 60, max_kb=50), FitMode.CROP)


async def test_compress_pdf_saves_smaller_copy(conversions: Conversions, fake_storage: FakeStorage) -> None:
    scan = img2pdf.convert(to_bytes(noise_image(1500, 1500), quality=95))
    fake_storage.add("uploads/scan.pdf", scan, "application/pdf")
    target_kb = len(scan) // 1024 // 2

    result = await conversions.compress_pdf("uploads/scan.pdf", target_kb)

    assert result["file_name"] == f"results/scan-under-{target_kb}kb.pdf"
    assert len(fake_storage.files[result["file_name"]].data) <= target_kb * 1024
    assert result["original_kb"] == round(len(scan) / 1024, 1)
    assert "note" not in result


async def test_compress_pdf_says_when_no_change_was_needed(conversions: Conversions, fake_storage: FakeStorage) -> None:
    scan = img2pdf.convert(to_bytes(Image.new("RGB", (100, 100), "white")))
    fake_storage.add("uploads/scan.pdf", scan, "application/pdf")

    result = await conversions.compress_pdf("uploads/scan.pdf", 500)

    assert result["note"] == "This PDF was already under 500 KB, so it was not changed."
    assert fake_storage.files[result["file_name"]].data == scan


async def test_make_id_photo_saves_photo_with_report(conversions: Conversions, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", (FIXTURES / "one_person_frontal.jpg").read_bytes())

    result = await conversions.make_id_photo("uploads/me.jpg", SMALL_VISA)

    assert result["file_name"] == "results/me-us_visa.jpg"
    assert (result["width_px"], result["height_px"]) == (150, 150)
    assert result["background"] == "replaced with white"
    assert "issuing office" in result["check_before_use"]
    assert result["warnings"] == []
    assert Image.open(io.BytesIO(fake_storage.files[result["file_name"]].data)).size == (150, 150)


async def test_make_print_sheet_saves_sheet(conversions: Conversions, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", (FIXTURES / "one_person_frontal.jpg").read_bytes())
    small_print = replace(photo_preset("us_passport"), print_mm=(12.7, 12.7))

    result = await conversions.make_print_sheet("uploads/me.jpg", small_print)

    assert result["file_name"] == "results/me-us_passport-print-4x6.jpg"
    assert result["copies"] == 96
    assert "100%" in result["how_to_print"]


async def test_prepare_signature_saves_signature(conversions: Conversions, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/sign.jpg", signed_paper())

    result = await conversions.prepare_signature("uploads/sign.jpg", signature_preset("in_ssc_signature"))

    assert result["file_name"] == "results/sign-in_ssc_signature.jpg"
    assert (result["width_px"], result["height_px"]) == (709, 236)
    assert result["warnings"] == []


async def test_photos_to_pdf_merges_uploads_in_order(conversions: Conversions, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/page1.jpg", to_bytes(Image.new("RGB", (300, 600), "white")))
    fake_storage.add("uploads/page2.jpg", to_bytes(Image.new("RGB", (600, 300), "white")))

    result = await conversions.photos_to_pdf(["uploads/page1.jpg", "uploads/page2.jpg"], PageSize.FIT, max_kb=None)

    assert result["file_name"] == "results/page1-2-pages.pdf"
    assert result["pages"] == 2
    with pikepdf.open(io.BytesIO(fake_storage.files[result["file_name"]].data)) as pdf:
        first_box = [float(v) for v in pdf.pages[0].mediabox]
    assert first_box[2] < first_box[3]


async def test_photos_are_processed_one_at_a_time(conversions: Conversions, fake_storage: FakeStorage, monkeypatch) -> None:
    # Two photos at once would each need over 1 GB of the tool's 2 GB, so a retry must wait its turn.
    fake_storage.add("uploads/a.jpg", to_bytes(noise_image(200, 200)))
    fake_storage.add("uploads/b.jpg", to_bytes(noise_image(200, 200)))
    running, most = 0, 0

    def slow_photo(data: bytes, preset) -> None:
        nonlocal running, most
        running += 1
        most = max(most, running)
        time.sleep(0.2)
        running -= 1
        raise ValueError("stop after timing")

    monkeypatch.setattr(id_photo, "make_id_photo", slow_photo)

    async def attempt(name: str) -> None:
        with pytest.raises(ValueError, match="stop after timing"):
            await conversions.make_id_photo(name, SMALL_VISA)

    async with anyio.create_task_group() as group:
        group.start_soon(attempt, "uploads/a.jpg")
        group.start_soon(attempt, "uploads/b.jpg")

    assert most == 1
