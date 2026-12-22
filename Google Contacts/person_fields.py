"""Build and read People API person objects."""

import datetime as dt
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from birthdays import birthday_body

ContactKey = Tuple[str, str]
PHONE_MATCH_DIGITS = 10

CONTACT_FIELD_NAMES = (
    "given_name",
    "family_name",
    "email",
    "emails",
    "phone",
    "phones",
    "birthday",
    "note",
    "company",
    "job_title",
    "address",
)


def first(person: Dict[str, Any], key: str) -> Dict[str, Any]:
    entries = person.get(key) or []
    return entries[0] if entries else {}


def values(person: Dict[str, Any], key: str) -> List[str]:
    """Non-empty `value` strings of a list field such as emailAddresses or phoneNumbers."""
    return [str(entry["value"]).strip() for entry in person.get(key) or [] if str(entry.get("value") or "").strip()]


def display_name(person: Dict[str, Any]) -> str:
    name = first(person, "names")
    full_name = f"{name.get('givenName') or ''} {name.get('familyName') or ''}".strip()
    return full_name or name.get("displayName") or name.get("unstructuredName") or ""


def label_resource_names(person: Dict[str, Any]) -> List[str]:
    return [
        membership["contactGroupMembership"]["contactGroupResourceName"]
        for membership in person.get("memberships") or []
        if (membership.get("contactGroupMembership") or {}).get("contactGroupResourceName")
    ]


def phone_key(phone: str) -> str:
    """Last 10 digits, so +91 98765 43210 and 09876543210 match."""
    return re.sub(r"\D", "", phone)[-PHONE_MATCH_DIGITS:]


def identity_keys(person: Dict[str, Any], *, with_name: bool = False) -> Set[ContactKey]:
    """Keys that mark the same person: emails and phones, plus the name when asked or when neither is set."""
    keys = {("email", email.lower()) for email in values(person, "emailAddresses")}
    keys.update(("phone", key) for key in map(phone_key, values(person, "phoneNumbers")) if key)
    full_name = " ".join(display_name(person).lower().split())
    if full_name and (with_name or not keys):
        keys.add(("name", full_name))
    return keys


def last_updated(person: Dict[str, Any]) -> Optional[dt.datetime]:
    """When the contact itself was last changed; Google stores no created date."""
    sources = (person.get("metadata") or {}).get("sources") or []
    times = [
        dt.datetime.fromisoformat(source["updateTime"].replace("Z", "+00:00"))
        for source in sources
        if source.get("type") == "CONTACT" and source.get("updateTime")
    ]
    return max(times) if times else None


def person_body(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Build a createContact body from simple fields (see CONTACT_FIELD_NAMES).

    Raises ValueError for unknown fields, a bad birthday, or when no field is set.
    """
    unknown = sorted(set(fields) - set(CONTACT_FIELD_NAMES))
    if unknown:
        raise ValueError(f"Unknown contact field(s): {', '.join(unknown)}. Allowed: {', '.join(CONTACT_FIELD_NAMES)}.")
    emails = _present([fields.get("email"), *_as_list("emails", fields.get("emails"))])
    phones = _present([fields.get("phone"), *_as_list("phones", fields.get("phones"))])
    person: Dict[str, Any] = {}
    if fields.get("given_name") or fields.get("family_name"):
        person["names"] = [{"givenName": fields.get("given_name") or "", "familyName": fields.get("family_name") or ""}]
    if emails:
        person["emailAddresses"] = [{"value": email} for email in emails]
    if phones:
        person["phoneNumbers"] = [{"value": phone} for phone in phones]
    if fields.get("birthday"):
        person["birthdays"] = [birthday_body(fields["birthday"])]
    if fields.get("note"):
        person["biographies"] = [{"value": fields["note"]}]
    if fields.get("company") or fields.get("job_title"):
        person["organizations"] = [merged_organization({}, fields.get("company"), fields.get("job_title"))]
    if fields.get("address"):
        person["addresses"] = [{"formattedValue": fields["address"]}]
    if not person:
        raise ValueError("Provide at least one of name, email, phone, birthday, note, company, job title or address.")
    return person


def updated_list(
    entries: Optional[List[Dict[str, Any]]],
    replace: Optional[str] = None,
    add: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Existing values (value and type only) with the first one replaced and/or a new one added at the end."""
    kept = [{key: entry[key] for key in ("value", "type") if key in entry} for entry in entries or []]
    if replace is not None:
        kept = [{"value": replace}] + kept[1:]
    if add is not None:
        kept.append({"value": add})
    return kept


def merged_organization(current: Dict[str, Any], company: Optional[str], job_title: Optional[str]) -> Dict[str, Any]:
    """The organization with the given company and/or title; parts not given keep their current value."""
    name = company if company is not None else current.get("name")
    title = job_title if job_title is not None else current.get("title")
    return {key: value for key, value in (("name", name), ("title", title)) if value}


def contact_summary(person: Dict[str, Any]) -> Dict[str, Any]:
    """Short view of a contact for lists and previews."""
    updated = last_updated(person)
    return {
        "resource_name": person.get("resourceName"),
        "name": display_name(person),
        "emails": values(person, "emailAddresses"),
        "phones": values(person, "phoneNumbers"),
        "companies": [org["name"] for org in person.get("organizations") or [] if org.get("name")],
        "last_updated": updated.isoformat() if updated else None,
    }


def _as_list(field: str, value: Any) -> List[Any]:
    # AI clients often send one value as plain text; spreading it would split it into letters.
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return value
    raise ValueError(f'{field} must be a list of text, e.g. ["a@x.com"].')


def _present(items: Iterable[Optional[str]]) -> List[str]:
    return [str(item).strip() for item in items if item and str(item).strip()]
