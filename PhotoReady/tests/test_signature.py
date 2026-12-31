import io

import cv2
import numpy as np
import pytest
from conftest import PAPER, signed_paper, signed_paper_image, to_bytes
from PIL import Image, ImageDraw, ImageFilter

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
    ink, _ = signature._ink_mask(np.asarray(page))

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


def _ruled_page(
    ink: tuple[int, int, int], line: tuple[int, int, int], line_width: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Signature plus a stroke along one line, written over ruled paper; also the ink and line pixels drawn."""
    signed = signed_paper_image(ink=ink)
    rows = list(range(100, 1600, 110))
    ImageDraw.Draw(signed).line([(1300, rows[7]), (1700, rows[7] + 2)], fill=ink, width=8)
    drawn_ink = np.asarray(signed.convert("L")) < 128
    ruled = signed_paper_image(ink=ink)
    draw = ImageDraw.Draw(ruled)
    for y in rows:
        draw.line([(0, y), (2400, y)], fill=line, width=line_width)
    # Pen ink lies on top of the printed lines.
    page = Image.fromarray(np.where(drawn_ink[..., None], np.asarray(signed), np.asarray(ruled)))
    # Phone photos are slightly soft, so line and ink edges fade into the paper.
    page = page.filter(ImageFilter.GaussianBlur(1))
    on_lines = np.zeros(drawn_ink.shape, bool)
    for y in rows:
        on_lines[y - line_width // 2 - 1 : y + line_width // 2 + 2] = True
    return np.asarray(Image.open(io.BytesIO(to_bytes(page, quality=90))).convert("RGB")), drawn_ink, on_lines


@pytest.mark.parametrize("ink", [(25, 25, 35), (30, 50, 160)], ids=["black", "blue"])
@pytest.mark.parametrize("line_width", [10, 16])
def test_ink_written_over_light_ruled_lines_is_kept(ink: tuple[int, int, int], line_width: int) -> None:
    photo, drawn_ink, on_lines = _ruled_page(ink, (150, 170, 215), line_width)

    found, _ = signature._ink_mask(photo)

    # The result keeps strokes grown by a pixel for soft edges, so compare what ends up on the page.
    shown = cv2.dilate(found.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    assert shown[drawn_ink & on_lines].mean() > 0.98
    away_from_ink = on_lines & ~cv2.dilate(drawn_ink.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    assert found[away_from_ink].mean() < 0.001


def test_light_ink_on_darker_lines_still_leaves_clean_paper() -> None:
    photo, drawn_ink, on_lines = _ruled_page((70, 110, 210), (70, 70, 70), 4)

    found, _ = signature._ink_mask(photo)

    away_from_ink = on_lines & ~cv2.dilate(drawn_ink.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    assert found[away_from_ink].mean() < 0.001


def test_red_ink_lighter_than_a_black_line_is_kept_by_its_colour() -> None:
    photo, drawn_ink, on_lines = _ruled_page((200, 30, 50), (60, 60, 60), 6)

    found, _ = signature._ink_mask(photo)

    shown = cv2.dilate(found.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    assert shown[drawn_ink & on_lines].mean() > 0.98


def test_margin_line_crossing_the_signature_is_removed() -> None:
    page = signed_paper_image(ink=(200, 30, 50))
    draw = ImageDraw.Draw(page)
    for y in range(100, 1600, 110):
        draw.line([(0, y), (2400, y)], fill=(90, 90, 100), width=4)
    # A notebook's double margin, slightly bowed like a curled page, running through the signature's start.
    for x in (560, 575):
        draw.line([(x, 0), (x + 25, 800), (x, 1600)], fill=(200, 90, 200), width=4)

    found, _ = signature._ink_mask(np.asarray(page))

    columns = np.flatnonzero(found.any(axis=0))
    assert columns[0] < 2400 * 0.25 and columns[-1] > 2400 * 0.75
    assert not found[:400].any() and not found[1200:].any()


def test_shade_on_the_page_is_not_taken_for_a_table() -> None:
    page = signed_paper_image()
    # A heavy scribble at the top edge looks like a table; the lower part of the page lies in shade.
    ImageDraw.Draw(page).line([(1900, 0), (2100, 150), (2300, 0)], fill=(70, 70, 75), width=60)
    shaded = np.asarray(page).astype(np.float64)
    shaded[500:] *= 0.8

    result = prepare_signature(to_bytes(Image.fromarray(shaded.astype(np.uint8))), signature_preset("in_ssc_signature"))

    columns = _ink_columns(result.data)
    assert columns[0] < 709 * 0.15 and columns[-1] > 709 * 0.85


def test_faint_or_differently_coloured_marks_near_the_signature_are_dropped() -> None:
    page = signed_paper_image(ink=(30, 50, 160))
    draw = ImageDraw.Draw(page)
    draw.line([(1950, 700), (2050, 760)], fill=(175, 175, 175), width=10)
    draw.ellipse((1960, 880, 1976, 896), fill=(60, 60, 60))

    found, _ = signature._ink_mask(np.asarray(page))

    assert found[690:905, 1940:2060].sum() == 0
    assert found[:, 480:1920].any(axis=0).mean() > 0.95


def test_doodle_elsewhere_on_the_page_is_not_cropped_in() -> None:
    page = signed_paper_image()
    ImageDraw.Draw(page).line([(1000, 1450), (1250, 1380), (1450, 1460)], fill=(25, 25, 35), width=14)

    found, _ = signature._ink_mask(np.asarray(page))

    assert not found[1300:].any()


def test_grey_smudge_stuck_to_red_ink_is_left_out() -> None:
    page = signed_paper_image(ink=(200, 30, 50))
    # A grey smudge touching the end of the stroke, so it is part of the same mark.
    ImageDraw.Draw(page).ellipse((1890, 740, 2010, 800), fill=(120, 120, 120))
    smudge = np.zeros((1600, 2400), bool)
    smudge[745:796, 1935:2006] = True

    found, _ = signature._ink_mask(np.asarray(page))

    assert found[smudge].mean() < 0.05
    assert found[:, 480:1900].any(axis=0).mean() > 0.95


def test_pen_colour_tells_paled_red_ink_from_a_pink_margin() -> None:
    # Lab a*, b* measured on a real red-pen photo: the main stroke, a small paled ink mark, a bit of pink margin,
    # and a grey speck. All four are equally dark.
    colours = [(158, 135), (148, 132), (146, 120), (130, 129)]
    labels = np.zeros((10, 40), np.int32)
    colour = np.zeros((10, 40, 2), np.float32)
    for label, ab in enumerate(colours, start=1):
        labels[:, label * 8 : label * 8 + 6] = label
        colour[:, label * 8 : label * 8 + 6] = ab
    stats = np.array([[0, 0, 40, 10, 0]] + [[label * 8, 0, 6, 10, 60] for label in range(1, 5)], np.int32)

    same = signature._same_pen(np.arange(1, 5), 1, labels, stats, np.full((10, 40), 150, np.float32), colour)

    assert same.tolist() == [True, True, False, False]


def test_black_line_under_red_ink_is_repainted_in_the_ink_colour() -> None:
    photo, drawn_ink, on_lines = _ruled_page((200, 30, 50), (40, 40, 40), 8)

    pen_ink, under_ink = signature._ink_mask(photo)
    painted = signature._repainted(photo, pen_ink, under_ink)

    shown = cv2.dilate((pen_ink | under_ink).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    assert shown[drawn_ink & on_lines].mean() > 0.98
    assert under_ink.any()
    red_minus_green = painted[..., 0].astype(int) - painted[..., 1].astype(int)
    assert np.median(red_minus_green[under_ink]) > 80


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


def test_stroke_crossing_a_line_of_its_own_colour_stays_whole() -> None:
    # Ink and lines alike in colour and darkness: only the stroke running past both sides of a line tells them apart.
    photo, drawn_ink, on_lines = _ruled_page((25, 25, 35), (25, 25, 35), 4)

    found, under = signature._ink_mask(photo)

    # The stroke lying exactly along a line cannot be told from it here; only strokes crossing lines are checked.
    crossing = drawn_ink & on_lines
    crossing[850:900, 1280:1720] = False
    shown = cv2.dilate((found | under).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    assert shown[crossing].mean() > 0.9
    away_from_ink = on_lines & ~cv2.dilate(drawn_ink.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    assert found[away_from_ink].mean() < 0.001


def test_black_line_at_the_edge_of_a_red_stroke_turns_white() -> None:
    page = np.full((20, 20, 3), 235, np.uint8)
    page[:, 8:12] = (200, 30, 50)
    page[10, :8] = (40, 40, 40)
    strokes = np.zeros((20, 20), bool)
    strokes[:, 8:12] = True

    cleaned = signature._white_edges(page, strokes, strokes)

    assert (cleaned[10, 7] == 255).all()
    assert (cleaned[:, 8:12] == page[:, 8:12]).all()
