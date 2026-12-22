"""Convert contacts to and from CSV and vCard (VCF) files."""

import csv
import io
from typing import Any, Dict, List, Optional, Tuple

import vobject

from birthdays import birthday_body, format_birthday, parse_birthday
from person_fields import first, values

CSV_HEADERS = [
    "given_name",
    "family_name",
    "emails",
    "phones",
    "organization",
    "title",
    "birthday",
    "photo_url",
    "resource_name",
    "notes",
]


# ------------------------
# Export
# ------------------------
def people_to_csv(people: List[Dict[str, Any]]) -> bytes:
    """Build CSV bytes with one row per People API person."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADERS)
    writer.writerows(_csv_row(person) for person in people)
    return buffer.getvalue().encode("utf-8")


def _csv_row(person: Dict[str, Any]) -> List[str]:
    name = first(person, "names")
    organization = first(person, "organizations")
    return [
        name.get("givenName") or "",
        name.get("familyName") or "",
        ";".join(values(person, "emailAddresses")),
        ";".join(values(person, "phoneNumbers")),
        organization.get("name") or "",
        organization.get("title") or "",
        format_birthday(person),
        first(person, "photos").get("url") or "",
        person.get("resourceName") or "",
        first(person, "biographies").get("value") or "",
    ]


def people_to_vcf(people: List[Dict[str, Any]]) -> bytes:
    """Build vCard 3.0 bytes with one card per People API person."""
    return "".join(_person_to_vcard(person).serialize() for person in people).encode("utf-8")


def _person_to_vcard(person: Dict[str, Any]) -> vobject.base.Component:
    card = vobject.vCard()
    name = first(person, "names")
    given, family = name.get("givenName") or "", name.get("familyName") or ""
    organization = first(person, "organizations")
    card.add("n").value = vobject.vcard.Name(family=family, given=given)
    card.add("fn").value = (
        f"{given} {family}".strip() or name.get("displayName") or organization.get("name") or "Unnamed"
    )
    for email in values(person, "emailAddresses"):
        entry = card.add("email")
        entry.value, entry.type_param = email, "INTERNET"
    for phone in values(person, "phoneNumbers"):
        entry = card.add("tel")
        entry.value, entry.type_param = phone, "CELL"
    if organization.get("name"):
        card.add("org").value = [organization["name"]]
    if organization.get("title"):
        card.add("title").value = organization["title"]
    # Free-text birthdays ("15 Aug") are not valid BDAY values, so only real dates are written.
    birthday_date = first(person, "birthdays").get("date") or {}
    if birthday_date.get("month") and birthday_date.get("day"):
        card.add("bday").value = format_birthday(person)
    photo_url = first(person, "photos").get("url")
    if photo_url:
        entry = card.add("photo")
        entry.value, entry.value_param = photo_url, "URI"
    note = first(person, "biographies").get("value")
    if note:
        card.add("note").value = note
    return card


# ------------------------
# Import
# ------------------------
def decode_vcf_text(raw: bytes) -> str:
    """Decode VCF bytes as UTF-8 (BOM allowed), falling back to Windows-1252 for older exports."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def read_vcards(text: str) -> List[vobject.base.Component]:
    """Parse every card in a VCF file; raises ValueError if the file itself is not valid vCard."""
    try:
        cards = [card for card in vobject.readComponents(io.StringIO(text)) if card.name == "VCARD"]
    except Exception as exc:  # vobject raises several unrelated types for malformed files
        raise ValueError(f"The file could not be read as vCard (VCF): {exc}") from exc
    if not cards:
        raise ValueError("The file has no contacts (no BEGIN:VCARD entries).")
    return cards


def vcard_to_person(card: vobject.base.Component) -> Tuple[Dict[str, Any], Optional[str]]:
    """Convert one vCard into a People API person body and an optional https photo URL.

    Raises ValueError when the card has nothing to import or a field is invalid.
    """
    person: Dict[str, Any] = {}
    name = _vcard_name(card)
    if name:
        person["names"] = [name]
    emails, phones = _card_values(card, "email"), _card_values(card, "tel")
    if emails:
        person["emailAddresses"] = [{"value": email} for email in emails]
    if phones:
        person["phoneNumbers"] = [{"value": phone} for phone in phones]
    organization = _vcard_organization(card)
    if organization:
        person["organizations"] = [organization]
    if "bday" in card.contents:
        person["birthdays"] = [_vcard_birthday(card.bday)]
    notes = _card_values(card, "note")
    if notes:
        person["biographies"] = [{"value": notes[0]}]
    if not person:
        raise ValueError("Card has no name, email, phone or other details to import.")
    return person, _vcard_photo_url(card)


def _vcard_name(card: vobject.base.Component) -> Dict[str, str]:
    if "n" in card.contents:
        given, family = _joined(card.n.value.given), _joined(card.n.value.family)
        if given or family:
            return {"givenName": given, "familyName": family}
    full_name = _card_values(card, "fn")
    return {"givenName": full_name[0]} if full_name else {}


def _vcard_organization(card: vobject.base.Component) -> Dict[str, str]:
    organization: Dict[str, str] = {}
    if "org" in card.contents:
        name = _joined(card.org.value[:1] if isinstance(card.org.value, list) else card.org.value)
        if name:
            organization["name"] = name
    titles = _card_values(card, "title")
    if titles:
        organization["title"] = titles[0]
    return organization


def _vcard_photo_url(card: vobject.base.Component) -> Optional[str]:
    # Embedded base64 photos are skipped; only linked images can be set on Google.
    value = card.photo.value if "photo" in card.contents else None
    return value if isinstance(value, str) and value.lower().startswith("https://") else None


def _vcard_birthday(line: vobject.base.ContentLine) -> Dict[str, Any]:
    value = line.value
    text = value.isoformat() if hasattr(value, "isoformat") else str(value)
    # iPhone exports write year 1604 plus X-APPLE-OMIT-YEAR when the year is unknown.
    if "X-APPLE-OMIT-YEAR" in line.params:
        _, month, day = parse_birthday(text)
        text = f"--{month:02d}-{day:02d}"
    return birthday_body(text)


# ------------------------
# Shared field access
# ------------------------
def _card_values(card: vobject.base.Component, key: str) -> List[str]:
    return [str(line.value).strip() for line in card.contents.get(key, []) if str(line.value or "").strip()]


def _joined(value: Any) -> str:
    return " ".join(value).strip() if isinstance(value, list) else str(value or "").strip()
