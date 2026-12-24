import io

import numpy as np
import pytest
from conftest import PAPER, signed_paper, signed_paper_image, to_bytes
from PIL import Image, ImageDraw

import signature
from presets import signature_preset
from signature import prepare_signature


def _open(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("L"))


def test_ssc_signature_meets_size_and_kb() -> None:
    preset = signature_preset("in_ssc_signature")

    result = prepare_signature(signed_paper(), preset)

    assert Image.open(io.BytesIO(result.data)).size == (709, 236)
    assert preset.min_kb * 1024 <= len(result.data) <= preset.max_kb * 1024
    assert Image.open(io.BytesIO(result.data)).info.get("dpi") == pytest.approx((300, 300), abs=1)


def test_paper_becomes_white_and_ink_stays_dark() -> None:
    gray = _open(prepare_signature(signed_paper(), signature_preset("in_ssc_signature")).data)

    assert np.median(gray) > 245
    assert gray.min() < 80


def test_signature_is_cropped_to_the_ink() -> None:
    gray = _open(prepare_signature(signed_paper(), signature_preset("in_ssc_signature")).data)

    ink_columns = np.flatnonzero((gray < 128).any(axis=0))
    assert ink_columns[0] < 709 * 0.15 and ink_columns[-1] > 709 * 0.85


def test_upsc_counts_three_signatures() -> None:
    result = prepare_signature(signed_paper(lines=3, size=(1600, 2000)), signature_preset("in_upsc_signature"))

    assert result.signatures_found == 3
    assert result.warnings == []


def test_upsc_warns_when_not_three_signatures() -> None:
    result = prepare_signature(signed_paper(lines=1, size=(1600, 2000)), signature_preset("in_upsc_signature"))

    assert result.signatures_found == 1
    assert "three signatures" in result.warnings[0]


def _ink_columns(data: bytes) -> np.ndarray:
    return np.flatnonzero((_open(data) < 128).any(axis=0))


def test_stays_on_white_when_it_compresses_under_minimum_kb() -> None:
    # One thin signature on a white 400x500 image compresses below UPSC's 20 KB minimum.
    preset = signature_preset("in_upsc_signature")

    result = prepare_signature(signed_paper(lines=1, size=(1600, 2000)), preset)

    assert preset.min_kb * 1024 <= len(result.data) <= preset.max_kb * 1024
    assert np.median(_open(result.data)) > 245


def test_file_padding_leaves_the_picture_unchanged() -> None:
    small = to_bytes(Image.new("RGB", (40, 20), "white"))

    padded = signature._padded_to(small, 20 * 1024)

    assert len(padded) >= 20 * 1024
    assert np.array_equal(_open(padded), _open(small))


def test_stray_dot_far_from_the_signature_is_ignored() -> None:
    page = signed_paper_image()
    ImageDraw.Draw(page).ellipse((2250, 150, 2270, 170), fill=(25, 25, 35))

    result = prepare_signature(to_bytes(page), signature_preset("in_ssc_signature"))

    columns = _ink_columns(result.data)
    assert columns[0] < 709 * 0.15 and columns[-1] > 709 * 0.85
    assert np.median(_open(result.data)) > 245


def test_dot_over_a_letter_is_kept() -> None:
    page = signed_paper_image()
    ImageDraw.Draw(page).ellipse((1190, 590, 1198, 598), fill=(25, 25, 35))
    gray = np.asarray(page.convert("L"))

    ink = signature._ink_mask(gray)

    assert ink[588:601, 1188:1201].any()


def test_signature_touching_dark_ruled_lines_is_found() -> None:
    page = signed_paper_image()
    draw = ImageDraw.Draw(page)
    for y in range(100, 1600, 110):
        draw.line([(0, y), (2400, y)], fill=(90, 100, 140), width=5)

    result = prepare_signature(to_bytes(page), signature_preset("in_ssc_signature"))

    columns = _ink_columns(result.data)
    assert columns[0] < 709 * 0.15 and columns[-1] > 709 * 0.85
    assert np.median(_open(result.data)) > 245


def test_underline_is_part_of_the_signature() -> None:
    result = prepare_signature(signed_paper(underline=True), signature_preset("in_ssc_signature"))

    assert result.signatures_found == 1
    assert result.warnings == []


def test_three_underlined_signatures_count_as_three() -> None:
    result = prepare_signature(signed_paper(lines=3, size=(1600, 2400), underline=True),
                               signature_preset("in_upsc_signature"))

    assert result.signatures_found == 3


def test_shadow_across_the_page_still_finds_the_signature() -> None:
    page = np.asarray(signed_paper_image()).astype(np.float64)
    shaded = page * np.linspace(0.5, 1.0, page.shape[1])[None, :, None]

    result = prepare_signature(to_bytes(Image.fromarray(shaded.astype(np.uint8))), signature_preset("in_ssc_signature"))

    gray = _open(result.data)
    assert np.median(gray) > 245 and gray.min() < 80


def test_table_and_page_edges_are_ignored() -> None:
    page = signed_paper_image().rotate(9, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(80, 70, 60))

    gray = _open(prepare_signature(to_bytes(page), signature_preset("in_ssc_signature")).data)

    ink_columns = np.flatnonzero((gray < 128).any(axis=0))
    assert ink_columns[0] < 709 * 0.15 and ink_columns[-1] > 709 * 0.85


def test_patterned_cloth_above_the_paper_is_ignored() -> None:
    page = signed_paper_image()
    draw = ImageDraw.Draw(page)
    # Dark cloth cut into tall pieces by a light pattern, so most pieces do not touch the photo edge.
    draw.rectangle((0, 0, page.width, 330), fill=(35, 30, 25))
    for x in range(0, page.width, 40):
        draw.line([(x, 0), (x, 330)], fill=(200, 170, 90), width=8)
    draw.rectangle((0, 0, page.width, 10), fill=(200, 170, 90))
    draw.rectangle((0, 320, page.width, 330), fill=(200, 170, 90))

    result = prepare_signature(to_bytes(page), signature_preset("in_ssc_signature"))

    assert result.signatures_found == 1
    columns = _ink_columns(result.data)
    assert columns[0] < 709 * 0.15 and columns[-1] > 709 * 0.85


def test_ink_colour_is_kept() -> None:
    result = prepare_signature(signed_paper(ink=(30, 50, 160)), signature_preset("in_ssc_signature"))

    rgb = np.asarray(Image.open(io.BytesIO(result.data)).convert("RGB")).astype(int)
    ink = rgb.sum(axis=2) < 450
    assert (rgb[ink][:, 2] - rgb[ink][:, 0]).mean() > 40


def test_refuses_blank_paper() -> None:
    blank = to_bytes(Image.new("RGB", (1200, 800), PAPER))

    with pytest.raises(ValueError, match="No signature found"):
        prepare_signature(blank, signature_preset("in_ssc_signature"))


def test_small_signature_is_enlarged_to_the_form_size() -> None:
    preset = signature_preset("in_ssc_signature")

    result = prepare_signature(signed_paper(size=(600, 400)), preset)

    assert Image.open(io.BytesIO(result.data)).size == (709, 236)
    columns = _ink_columns(result.data)
    assert columns[0] < 709 * 0.15 and columns[-1] > 709 * 0.85


def test_refuses_signature_photographed_too_small() -> None:
    with pytest.raises(ValueError, match="too small in the photo"):
        prepare_signature(signed_paper(size=(240, 160)), signature_preset("in_ssc_signature"))
