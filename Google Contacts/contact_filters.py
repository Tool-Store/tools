"""Filters for listing and exporting contacts; Google cannot filter connections itself."""

import dataclasses
import datetime as dt
from typing import Any, Dict, Iterable, Optional, Tuple

from date_inputs import updated_range
from person_fields import first, label_resource_names, last_updated, values


@dataclasses.dataclass(frozen=True)
class ContactFilter:
    """Every set field must match. Text fields match case-insensitively anywhere in the value.

    `label` is a contact group resource name; GooglePeopleClient.find_contacts turns a label name into it.
    """

    updated_start: Optional[dt.datetime] = None
    updated_end: Optional[dt.datetime] = None
    has_email: Optional[bool] = None
    has_phone: Optional[bool] = None
    has_name: Optional[bool] = None
    company: Optional[str] = None
    title: Optional[str] = None
    city: Optional[str] = None
    label: Optional[str] = None

    def is_empty(self) -> bool:
        return all(getattr(self, field.name) is None for field in dataclasses.fields(self))

    def uses_dates(self) -> bool:
        return self.updated_start is not None or self.updated_end is not None

    def matches(self, person: Dict[str, Any]) -> bool:
        organizations = person.get("organizations") or []
        addresses = person.get("addresses") or []
        return (
            self._updated_matches(person)
            and _presence_matches(self.has_email, values(person, "emailAddresses"))
            and _presence_matches(self.has_phone, values(person, "phoneNumbers"))
            and _presence_matches(self.has_name, [value for value in first(person, "names").values() if isinstance(value, str)])
            and _text_matches(self.company, (org.get("name") for org in organizations))
            and _text_matches(self.title, (org.get("title") for org in organizations))
            and _text_matches(self.city, (part for address in addresses for part in (address.get("city"), address.get("formattedValue"))))
            and (self.label is None or self.label in label_resource_names(person))
        )

    def _updated_matches(self, person: Dict[str, Any]) -> bool:
        if not self.uses_dates():
            return True
        moment = last_updated(person)
        if moment is None:
            return False
        return (self.updated_start is None or moment >= self.updated_start) and (
            self.updated_end is None or moment < self.updated_end
        )


def contact_filter_from_inputs(
    *,
    updated_from: Optional[str] = None,
    updated_to: Optional[str] = None,
    timezone: Optional[str] = None,
    has_email: Optional[bool] = None,
    has_phone: Optional[bool] = None,
    has_name: Optional[bool] = None,
    company: Optional[str] = None,
    title: Optional[str] = None,
    city: Optional[str] = None,
    label: Optional[str] = None,
) -> Tuple[ContactFilter, Dict[str, Any]]:
    """Build a filter from tool inputs and return it with the inputs that were applied, for the reply."""
    texts = {name: (value.strip() or None) if value else None for name, value in (("company", company), ("title", title), ("city", city), ("label", label))}
    start, end = updated_range(updated_from, updated_to, timezone)
    contact_filter = ContactFilter(
        updated_start=start,
        updated_end=end,
        has_email=has_email,
        has_phone=has_phone,
        has_name=has_name,
        **texts,
    )
    applied = {
        "updated_from": updated_from or None,
        "updated_to": updated_to or None,
        "timezone": (timezone or "UTC") if contact_filter.uses_dates() else None,
        "has_email": has_email,
        "has_phone": has_phone,
        "has_name": has_name,
        **texts,
    }
    return contact_filter, {name: value for name, value in applied.items() if value is not None}


def _presence_matches(wanted: Optional[bool], found: Iterable[Any]) -> bool:
    return wanted is None or wanted == any(str(item).strip() for item in found)


def _text_matches(wanted: Optional[str], candidates: Iterable[Optional[str]]) -> bool:
    if wanted is None:
        return True
    needle = wanted.strip().lower()
    return any(needle in str(candidate).lower() for candidate in candidates if candidate)
