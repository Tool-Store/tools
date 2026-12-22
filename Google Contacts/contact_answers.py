"""Replies that answer the user's question: what matched, how many, and what Google could not tell."""

import datetime as dt
from typing import Any, Dict, List, Optional

from person_fields import contact_summary

DATE_FIELD = "last updated (Google Contacts has no created date)"
FILTERED_REPLY_MAX = 200


def search_answer(data: Dict[str, Any], limit: int) -> Dict[str, Any]:
    """Search results with a count, and a note when nothing matched or Google's cap may have cut the list."""
    results = data.get("results") or []
    answer: Dict[str, Any] = {"matched": len(results)}
    if not results:
        answer["note"] = (
            "No contacts matched this search. Search matches the start of names, nicknames, emails, phones "
            "and companies; use list_contacts filters for other questions."
        )
    elif len(results) >= limit:
        answer["note"] = (
            f"Google returns at most {limit} search results, so this list may be cut off. "
            "Use list_contacts with filters (for example company or has_email) to get every match."
        )
    answer["results"] = results
    return answer


def filtered_answer(
    people: List[Dict[str, Any]],
    applied: Dict[str, Any],
    uses_dates: bool,
    nearest_after: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Filtered contacts with the filters used, a count, and a note when the date field or an empty result needs saying."""
    answer: Dict[str, Any] = {"filters": applied, "matched": len(people)}
    if uses_dates:
        answer["date_field"] = DATE_FIELD
    notes = []
    if len(people) > FILTERED_REPLY_MAX:
        notes.append(f"Showing {FILTERED_REPLY_MAX} of {len(people)}. Use export_contacts with the same filters for the full list.")
    if people and uses_dates:
        notes.append("A contact edited after it was added shows its latest edit date.")
    elif nearest_after:
        notes.append("No contacts matched these filters. The contacts updated soonest after that date range are in nearest_after.")
        answer["nearest_after"] = [contact_summary(person) for person in nearest_after]
    elif nearest_after is not None:
        notes.append("No contacts matched these filters, and none were updated after that date range either.")
    elif not people:
        notes.append("No contacts matched these filters.")
    if notes:
        answer["note"] = " ".join(notes)
    answer["contacts"] = [contact_summary(person) for person in people[:FILTERED_REPLY_MAX]]
    return answer


def duplicates_answer(groups: List[Dict[str, Any]]) -> Dict[str, Any]:
    """find_duplicates reply: the groups, and what to do next."""
    if not groups:
        return {"groups": 0, "duplicates": [], "note": "No duplicate contacts found (same email, phone or name)."}
    note = "Nothing has been merged. Ask the user which contact to keep in each group, then call merge_contacts."
    return {"groups": len(groups), "duplicates": groups, "note": note}


def birthdays_answer(hits: List[Dict[str, Any]], start: dt.date, end: dt.date, timezone_name: Optional[str]) -> Dict[str, Any]:
    answer: Dict[str, Any] = {
        "from_date": start.isoformat(),
        "to_date": end.isoformat(),
        "timezone": timezone_name or "UTC",
        "matched": len(hits),
    }
    if not hits:
        answer["note"] = "No birthdays in this date range."
    answer["birthdays"] = hits
    return answer
