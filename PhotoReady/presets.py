"""Official form rules for ID photos and signatures. Every number comes from the linked official page."""

from dataclasses import dataclass

CHECKED_ON = "2026-12-04"
PRINT_DPI = 300
COUNTRIES = ("us", "in")

_US_PASSPORT_PAGE = "https://travel.state.gov/en/passports/apply/help/photos.html"
_US_RENEWAL_PAGE = "https://travel.state.gov/en/passports/renew-replace/online/upload-digital-photo.html"
_US_VISA_PAGE = "https://travel.state.gov/content/travel/en/us-visas/visa-information-resources/photos/digital-image-requirements.html"
_IN_PASSPORT_PAGE = "https://mportal.passportindia.gov.in/pdf/Guidelines_for_ICAO_Compliant_Photographs_for_Passport_Applications.pdf"
_UPSC_PAGE = "https://upsconline.nic.in/caf/assets/PDF/instruction-photo-signature-upload-upsc.pdf"
_SSC_PAGE = "https://ssc.gov.in/api/attachment/uploads/masterData/NoticeBoards/notice_01122025.pdf"

# US rule: head 1 to 1 3/8 in on a 2 in photo, eyes 1 1/8 to 1 3/8 in up from the bottom.
_US_HEAD = (0.50, 0.69)
_US_EYES = (0.56, 0.69)


@dataclass(frozen=True)
class PhotoPreset:
    id: str
    label: str
    country: str
    width_px: int
    height_px: int
    min_kb: int
    max_kb: int
    head_ratio: tuple[float, float]  # chin to top of head, as a share of the photo height
    head_target: float
    eye_from_bottom: tuple[float, float] | None
    print_mm: tuple[float, float] | None
    dpi: int | None
    source_url: str
    note: str = ""


@dataclass(frozen=True)
class SignaturePreset:
    id: str
    label: str
    country: str
    width_px: int
    height_px: int
    min_kb: int
    max_kb: int
    signature_count: int
    dpi: int | None
    source_url: str
    note: str = ""


PHOTO_PRESETS: dict[str, PhotoPreset] = {
    p.id: p
    for p in (
        PhotoPreset("us_passport", "US passport photo for a paper application (2 x 2 in, printed)", "us", 600, 600,
                    0, 2000, _US_HEAD, 0.60, _US_EYES, (50.8, 50.8), PRINT_DPI, _US_PASSPORT_PAGE),
        PhotoPreset("us_passport_online", "US passport online renewal upload", "us", 1200, 1200, 54, 10_000,
                    _US_HEAD, 0.60, _US_EYES, None, None, _US_RENEWAL_PAGE,
                    "No pixel size is published; 1200 x 1200 keeps it sharp."),
        PhotoPreset("us_visa", "US visa (DS-160) photo upload", "us", 600, 600, 0, 240, _US_HEAD, 0.60, _US_EYES,
                    None, None, _US_VISA_PAGE),
        PhotoPreset("us_dv_lottery", "US Diversity Visa (green card lottery) photo", "us", 600, 600, 0, 240,
                    _US_HEAD, 0.60, _US_EYES, None, None, _US_VISA_PAGE),
        PhotoPreset("in_passport", "Indian passport photo (35 x 45 mm)", "in", 630, 810, 0, 250, (0.80, 0.85), 0.81,
                    None, (35, 45), PRINT_DPI, _IN_PASSPORT_PAGE,
                    "No file size limit is published; 250 KB keeps it within what upload portals accept."),
        PhotoPreset("in_upsc_photo", "UPSC application photo", "in", 600, 600, 20, 200, (0.75, 0.85), 0.76, None,
                    None, None, _UPSC_PAGE, "No pixel size is published; the face must cover at least 75%."),
    )
}

SIGNATURE_PRESETS: dict[str, SignaturePreset] = {
    p.id: p
    for p in (
        SignaturePreset("in_upsc_signature", "UPSC signature (three signatures, one below the other)", "in", 400,
                        500, 20, 100, 3, None, _UPSC_PAGE, "Sign three times on white paper in black ink."),
        SignaturePreset("in_ssc_signature", "SSC signature (about 6.0 x 2.0 cm)", "in", 709, 236, 10, 20, 1,
                        PRINT_DPI, _SSC_PAGE),
    )
}


def photo_preset(preset_id: str) -> PhotoPreset:
    if preset_id not in PHOTO_PRESETS:
        raise ValueError(f"Unknown photo preset '{preset_id}'. Use one of: {', '.join(PHOTO_PRESETS)}.")
    return PHOTO_PRESETS[preset_id]


def signature_preset(preset_id: str) -> SignaturePreset:
    if preset_id not in SIGNATURE_PRESETS:
        raise ValueError(f"Unknown signature preset '{preset_id}'. Use one of: {', '.join(SIGNATURE_PRESETS)}.")
    return SIGNATURE_PRESETS[preset_id]


def describe_presets(country: str | None = None) -> list[dict]:
    """Presets as the AI sees them, optionally for one country."""
    if country is not None and country not in COUNTRIES:
        raise ValueError("country must be 'us' or 'in'.")
    presets = [*PHOTO_PRESETS.values(), *SIGNATURE_PRESETS.values()]
    return [_describe(p) for p in presets if country in (None, p.country)]


def _describe(preset: PhotoPreset | SignaturePreset) -> dict:
    described = {
        "id": preset.id,
        "label": preset.label,
        "kind": "photo" if isinstance(preset, PhotoPreset) else "signature",
        "size_px": f"{preset.width_px}x{preset.height_px}",
        "file_kb": f"{preset.min_kb}-{preset.max_kb}",
        "source_url": preset.source_url,
        "checked_on": CHECKED_ON,
    }
    if isinstance(preset, PhotoPreset) and preset.print_mm:
        described["print_mm"] = f"{preset.print_mm[0]}x{preset.print_mm[1]}"
    if preset.note:
        described["note"] = preset.note
    return described
