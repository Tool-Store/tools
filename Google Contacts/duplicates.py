"""Find duplicate contacts and build a merged contact; Google's People API has neither."""

from collections import defaultdict
from typing import Any, Callable, Dict, Hashable, List

from person_fields import contact_summary, identity_keys, phone_key, values


def _text(field: str) -> Callable[[Dict[str, Any]], Hashable]:
    return lambda entry: " ".join(str(entry.get(field) or "").lower().split())


# Repeated fields combined on merge, each with the key that says two entries are the same.
MERGED_LIST_FIELDS: Dict[str, Callable[[Dict[str, Any]], Hashable]] = {
    "emailAddresses": _text("value"),
    "phoneNumbers": lambda entry: phone_key(str(entry.get("value") or "")),
    "addresses": _text("formattedValue"),
    "organizations": lambda entry: (_text("name")(entry), _text("title")(entry)) if entry.get("name") or entry.get("title") else None,
    "urls": _text("value"),
    "nicknames": _text("value"),
    "relations": _text("person"),
    "events": lambda entry: (tuple(sorted(entry["date"].items())), entry.get("type")) if entry.get("date") else None,
    "memberships": lambda entry: (entry.get("contactGroupMembership") or {}).get("contactGroupResourceName"),
}
# Single-value fields: the kept contact's value wins, otherwise the first merged contact that has one.
MERGED_SINGLE_FIELDS = ("names", "birthdays")


def duplicate_groups(people: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Groups of contacts that share an email, phone number or name, with what they share."""
    holders: Dict[tuple, List[int]] = defaultdict(list)
    for index, person in enumerate(people):
        for key in identity_keys(person, with_name=True):
            holders[key].append(index)
    parent = list(range(len(people)))

    def root(index: int) -> int:
        while parent[index] != index:
            index = parent[index]
        return index

    shared = {key: indexes for key, indexes in holders.items() if len(indexes) > 1}
    for indexes in shared.values():
        for index in indexes[1:]:
            parent[root(index)] = root(indexes[0])
    groups: Dict[int, Dict[str, Any]] = {}
    for (kind, value), indexes in sorted(shared.items()):
        group = groups.setdefault(root(indexes[0]), {"matched_on": [], "members": set()})
        group["matched_on"].append(f"{kind}: {value}")
        group["members"].update(indexes)
    return [
        {"matched_on": group["matched_on"], "contacts": [contact_summary(people[index]) for index in sorted(group["members"])]}
        for group in groups.values()
    ]


def merged_fields(keep: Dict[str, Any], others: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The fields of `keep` that change when `others` are merged into it, ready for updateContact."""
    everyone = [keep, *others]
    changes: Dict[str, Any] = {}
    for field, key in MERGED_LIST_FIELDS.items():
        combined = _combined(field, everyone, key)
        if combined != _combined(field, [keep], key):
            changes[field] = combined
    for field in MERGED_SINGLE_FIELDS:
        if not keep.get(field):
            source = next((person for person in others if person.get(field)), None)
            if source:
                changes[field] = [_clean(field, source[field][0])]
    notes = list(dict.fromkeys(note for person in everyone for note in values(person, "biographies")))
    if len(notes) > len(values(keep, "biographies")):
        changes["biographies"] = [{"value": "\n\n".join(notes)}]
    return changes


def _combined(field: str, people: List[Dict[str, Any]], key: Callable[[Dict[str, Any]], Hashable]) -> List[Dict[str, Any]]:
    seen = set()
    combined = []
    for person in people:
        for entry in person.get(field) or []:
            entry_key = key(entry)
            if entry_key and entry_key not in seen:
                seen.add(entry_key)
                combined.append(_clean(field, entry))
    return combined


def _clean(field: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    """Drop the read-only parts Google sends back so the entry can be written."""
    if field == "memberships":
        return {"contactGroupMembership": {"contactGroupResourceName": entry["contactGroupMembership"]["contactGroupResourceName"]}}
    return {name: value for name, value in entry.items() if name != "metadata"}
