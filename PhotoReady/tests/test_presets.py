import pytest

from presets import (
    PHOTO_PRESETS,
    SIGNATURE_PRESETS,
    describe_presets,
    photo_preset,
    signature_preset,
)

EXPECTED_PHOTO_IDS = {"us_passport", "us_passport_online", "us_visa", "us_dv_lottery", "in_passport", "in_upsc_photo"}
EXPECTED_SIGNATURE_IDS = {"in_upsc_signature", "in_ssc_signature"}


def test_v1_presets_are_present() -> None:
    assert set(PHOTO_PRESETS) == EXPECTED_PHOTO_IDS
    assert set(SIGNATURE_PRESETS) == EXPECTED_SIGNATURE_IDS


@pytest.mark.parametrize("preset", PHOTO_PRESETS.values(), ids=lambda p: p.id)
def test_photo_presets_are_consistent(preset) -> None:
    low, high = preset.head_ratio
    assert 0 < low <= preset.head_target <= high < 1
    if preset.eye_from_bottom:
        assert preset.eye_from_bottom[0] < preset.eye_from_bottom[1]
    assert preset.min_kb < preset.max_kb
    assert preset.source_url.startswith("https://")


@pytest.mark.parametrize("preset", SIGNATURE_PRESETS.values(), ids=lambda p: p.id)
def test_signature_presets_are_consistent(preset) -> None:
    assert preset.min_kb < preset.max_kb
    assert preset.signature_count in (1, 3)
    assert preset.source_url.startswith("https://")


def test_official_numbers() -> None:
    visa = photo_preset("us_visa")
    assert (visa.width_px, visa.height_px, visa.max_kb) == (600, 600, 240)
    assert visa.head_ratio == (0.50, 0.69) and visa.eye_from_bottom == (0.56, 0.69)
    assert (photo_preset("in_passport").width_px, photo_preset("in_passport").height_px) == (630, 810)
    assert photo_preset("us_passport_online").min_kb == 54
    assert (photo_preset("in_upsc_photo").min_kb, photo_preset("in_upsc_photo").max_kb) == (20, 200)
    assert signature_preset("in_upsc_signature").signature_count == 3
    assert (signature_preset("in_ssc_signature").min_kb, signature_preset("in_ssc_signature").max_kb) == (10, 20)


def test_unknown_preset_lists_valid_ids() -> None:
    with pytest.raises(ValueError, match="us_visa"):
        photo_preset("uk_passport")
    with pytest.raises(ValueError, match="in_ssc_signature"):
        signature_preset("us_visa")


def test_describe_filters_by_country() -> None:
    india = describe_presets("in")

    assert {p["id"] for p in india} == {"in_passport", "in_upsc_photo", "in_upsc_signature", "in_ssc_signature"}
    assert all({"id", "label", "kind", "size_px", "file_kb", "source_url", "checked_on"} <= set(p) for p in india)


def test_describe_rejects_unknown_country() -> None:
    with pytest.raises(ValueError, match="'us' or 'in'"):
        describe_presets("uk")
