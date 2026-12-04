import io

import numpy as np
import pytest
from conftest import PAPER, signed_paper, signed_paper_image, to_bytes
from PIL import Image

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


def test_keeps_real_paper_when_white_background_is_under_minimum_kb() -> None:
    # One thin signature on a white 400x500 image compresses below UPSC's 20 KB minimum.
    preset = signature_preset("in_upsc_signature")

    result = prepare_signature(signed_paper(lines=1, size=(1600, 2000)), preset)

    assert preset.min_kb * 1024 <= len(result.data) <= preset.max_kb * 1024
    gray = _open(result.data)
    assert ((gray > 200) & (gray < 245)).mean() > 0.05  # the real grey paper is still there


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


def test_ink_colour_is_kept() -> None:
    result = prepare_signature(signed_paper(ink=(30, 50, 160)), signature_preset("in_ssc_signature"))

    rgb = np.asarray(Image.open(io.BytesIO(result.data)).convert("RGB")).astype(int)
    ink = rgb.sum(axis=2) < 450
    assert (rgb[ink][:, 2] - rgb[ink][:, 0]).mean() > 40


def test_real_paper_fallback_is_padded_with_paper_colour() -> None:
    result = prepare_signature(signed_paper(lines=1, size=(1600, 2000)), signature_preset("in_upsc_signature"))

    corner = np.asarray(Image.open(io.BytesIO(result.data)).convert("RGB"))[3, 3]
    assert corner.mean() < 245


def test_refuses_blank_paper() -> None:
    blank = to_bytes(Image.new("RGB", (1200, 800), PAPER))

    with pytest.raises(ValueError, match="No signature found"):
        prepare_signature(blank, signature_preset("in_ssc_signature"))


def test_refuses_signature_photographed_too_small() -> None:
    with pytest.raises(ValueError, match="smaller than"):
        prepare_signature(signed_paper(size=(400, 260)), signature_preset("in_ssc_signature"))
