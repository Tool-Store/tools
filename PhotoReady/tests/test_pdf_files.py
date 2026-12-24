import io

import img2pdf
import pikepdf
import pytest
from conftest import noise_image, to_bytes
from PIL import Image

from pdf_files import PageSize, compress_pdf, photos_to_pdf

A4_POINTS = (595.3, 841.9)


def _named(photos: list[bytes]) -> list[tuple[str, bytes]]:
    return [(f"uploads/page{n}.jpg", photo) for n, photo in enumerate(photos, 1)]


def _page_sizes(pdf: bytes) -> list[tuple[float, float]]:
    with pikepdf.open(io.BytesIO(pdf)) as doc:
        boxes = [[float(v) for v in page.mediabox] for page in doc.pages]
    return [(round(b[2] - b[0], 1), round(b[3] - b[1], 1)) for b in boxes]


def test_photos_to_pdf_keeps_order() -> None:
    photos = [to_bytes(Image.new("RGB", size, "white")) for size in ((300, 600), (600, 300), (400, 400))]

    pdf, pages = photos_to_pdf(_named(photos), PageSize.FIT)
    sizes = _page_sizes(pdf)

    assert len(sizes) == pages == 3
    (w0, h0), (w1, h1), (w2, h2) = sizes
    assert w0 < h0 and w1 > h1 and w2 == h2


def test_photos_to_pdf_a4_pages() -> None:
    pdf, _ = photos_to_pdf(_named([to_bytes(noise_image(500, 700))]), PageSize.A4)

    assert _page_sizes(pdf)[0] == pytest.approx(A4_POINTS, abs=1)


def test_photos_to_pdf_meets_max_kb() -> None:
    photos = [to_bytes(noise_image(1500, 2000, seed=n)) for n in range(2)]

    pdf, _ = photos_to_pdf(_named(photos), PageSize.A4, max_kb=400)

    assert len(pdf) <= 400 * 1024
    assert len(_page_sizes(pdf)) == 2


def test_photos_to_pdf_refuses_unreachable_max_kb() -> None:
    with pytest.raises(ValueError, match="these 1 files under 5 KB"):
        photos_to_pdf(_named([to_bytes(noise_image(2000, 2000))]), PageSize.FIT, max_kb=5)


def test_photos_to_pdf_refuses_too_many_pages() -> None:
    page = to_bytes(Image.new("RGB", (60, 60), "white"))

    with pytest.raises(ValueError, match="at most 20"):
        photos_to_pdf(_named([page] * 21), PageSize.FIT)


def test_photos_to_pdf_needs_a_photo() -> None:
    with pytest.raises(ValueError, match="at least one"):
        photos_to_pdf([], PageSize.FIT)


def test_compress_pdf_shrinks_scanned_pages() -> None:
    scan = img2pdf.convert(to_bytes(noise_image(2000, 2000), quality=95))
    target_kb = len(scan) // 1024 // 3

    small = compress_pdf(scan, target_kb)

    assert len(small) <= target_kb * 1024
    with pikepdf.open(io.BytesIO(small)) as pdf:
        assert len(pdf.pages) == 1
        assert len(list(pdf.pages[0].images)) == 1


def test_compress_pdf_keeps_trying_when_first_step_cannot_shrink() -> None:
    # A page saved at quality 40 only grows when re-encoded at 85, so later steps must still be tried.
    scan = img2pdf.convert(to_bytes(noise_image(1500, 1500), quality=40))
    target_kb = len(scan) // 1024 // 2

    small = compress_pdf(scan, target_kb)

    assert len(small) <= target_kb * 1024


def test_compress_pdf_returns_small_pdf_unchanged() -> None:
    scan = img2pdf.convert(to_bytes(Image.new("RGB", (100, 100), "white")))

    assert compress_pdf(scan, 500) == scan


def test_compress_pdf_refuses_pdf_without_shrinkable_images() -> None:
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.pages[0].Contents = pdf.make_stream(noise_image(200, 200).tobytes())
    buf = io.BytesIO()
    pdf.save(buf)

    with pytest.raises(ValueError, match="under 10 KB. It is mostly text"):
        compress_pdf(buf.getvalue(), 10)


def test_compress_pdf_explains_when_images_cannot_get_small_enough() -> None:
    scan = img2pdf.convert(to_bytes(noise_image(1500, 1500), quality=95))

    with pytest.raises(ValueError, match="lowest quality and resolution"):
        compress_pdf(scan, 5)


def test_compress_pdf_rejects_non_pdf() -> None:
    with pytest.raises(ValueError, match="not a PDF"):
        compress_pdf(b"\xff\xd8 not a pdf" * 100, 1)


def test_photos_to_pdf_merges_pdfs_with_photos() -> None:
    two_pages = img2pdf.convert([to_bytes(noise_image(100, 100, seed=n)) for n in range(2)])
    photo = to_bytes(Image.new("RGB", (300, 600), "white"))

    pdf, pages = photos_to_pdf([("uploads/form.pdf", two_pages), ("uploads/id.jpg", photo)], PageSize.FIT)

    assert pages == 3
    assert len(_page_sizes(pdf)) == 3


def test_photos_to_pdf_names_the_file_it_cannot_read() -> None:
    page = to_bytes(Image.new("RGB", (60, 60), "white"))

    with pytest.raises(ValueError, match="uploads/notes.txt: This file is not a photo"):
        photos_to_pdf([("uploads/page1.jpg", page), ("uploads/notes.txt", b"plain text")], PageSize.FIT)


def _locked_pdf() -> bytes:
    buf = io.BytesIO()
    with pikepdf.open(io.BytesIO(img2pdf.convert(to_bytes(noise_image(100, 100))))) as pdf:
        pdf.save(buf, encryption=pikepdf.Encryption(user="secret", owner="secret"))
    return buf.getvalue()


def test_compress_pdf_explains_password_locked_pdf() -> None:
    with pytest.raises(ValueError, match="locked with a password"):
        compress_pdf(_locked_pdf(), 5)


def test_photos_to_pdf_explains_password_locked_pdf() -> None:
    with pytest.raises(ValueError, match="uploads/locked.pdf: This PDF is locked"):
        photos_to_pdf([("uploads/locked.pdf", _locked_pdf())], PageSize.FIT)
