"""Import vCards into Google Contacts: skip duplicates, report failures, stop cleanly on rate limits."""

from typing import Any, Dict, List, Optional, Set

import vobject

from contact_files import vcard_to_person
from google_contacts import GooglePeopleClient, PeopleApiError
from person_fields import ContactKey, identity_keys


def import_vcards(
    client: GooglePeopleClient,
    cards: List[vobject.base.Component],
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Create a contact per card and return what was created, skipped and failed."""
    known = set().union(*(identity_keys(person) for person in client.list_all_connections()))
    summary: Dict[str, Any] = {
        "created": 0,
        "skipped_duplicates": 0,
        "failed": [],
        "resource_names": [],
        "stopped_early": None,
    }
    for number, card in enumerate(cards[:limit] if limit else cards, start=1):
        try:
            _import_card(client, card, known, summary)
        except PeopleApiError as exc:
            if exc.status_code == 429:
                summary["stopped_early"] = (
                    f"Google's rate limit was reached at card {number}. Run the same import again later: "
                    "contacts already added are skipped as duplicates."
                )
                break
            summary["failed"].append({"card": number, "error": str(exc)})
        except ValueError as exc:
            summary["failed"].append({"card": number, "error": str(exc)})
    return summary


def _import_card(
    client: GooglePeopleClient,
    card: vobject.base.Component,
    known: Set[ContactKey],
    summary: Dict[str, Any],
) -> None:
    person, photo_url = vcard_to_person(card)
    keys = identity_keys(person)
    if keys & known:
        summary["skipped_duplicates"] += 1
        return
    created = client.create_person(person, photo_url)
    known.update(keys)
    summary["created"] += 1
    summary["resource_names"].append(created.get("resourceName"))

