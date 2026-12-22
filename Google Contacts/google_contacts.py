import base64
import dataclasses
import datetime as dt
import logging
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

import requests

from birthdays import birthday_body, birthdays_between
from contact_filters import ContactFilter
from duplicates import duplicate_groups, merged_fields
from person_fields import contact_summary, display_name, first, last_updated, merged_organization, person_body, updated_list
from safe_fetch import fetch_public_url

log = logging.getLogger(__name__)

PEOPLE_BASE = "https://people.googleapis.com/v1"
CONNECTIONS_PAGE_SIZE_MAX = 1000
# Google caps searchContacts at 30 results and offers no paging for it.
SEARCH_PAGE_SIZE_MAX = 30
BATCH_CREATE_MAX = 200
BATCH_GET_MAX = 200
MERGE_MAX = 10
OTHER_CONTACT_FIELDS = ["names", "emailAddresses", "phoneNumbers"]
NEAREST_UPDATED_COUNT = 5
# People API has no created date; last-modified is the closest it offers.
LIST_SORT_ORDERS = {
    "first_name": "FIRST_NAME_ASCENDING",
    "last_modified": "LAST_MODIFIED_DESCENDING",
}
SUMMARY_FIELDS = ["names", "emailAddresses", "phoneNumbers", "photos", "birthdays"]
DETAIL_FIELDS = SUMMARY_FIELDS + ["organizations", "biographies"]
FILTER_FIELDS = DETAIL_FIELDS + ["metadata", "addresses", "memberships"]
CONTACT_FIELDS = FILTER_FIELDS + ["events", "nicknames", "urls", "relations"]
UPDATABLE_FIELDS = ["names", "emailAddresses", "phoneNumbers", "birthdays", "biographies", "organizations", "addresses"]
CONFIRM_NOTE = "Nothing has changed yet. Show this to the user; only after they agree, call {action} again with the same contacts and confirm: true."
RETRYABLE_STATUSES = {429, 500, 503}
MAX_RETRIES = 3
MAX_RETRY_DELAY_SECONDS = 10
MAX_PHOTO_BYTES = 10 * 1024 * 1024


class PeopleApiError(RuntimeError):
    """A People API call failed; `status_code` lets callers react to rate limits."""

    def __init__(self, action: str, resp: requests.Response) -> None:
        self.status_code = resp.status_code
        hint = " Please re-connect your Google account." if resp.status_code in (401, 403) else ""
        super().__init__(f"{action} failed: {resp.status_code} {resp.text[:500]}{hint}")


class GooglePeopleClient:
    """Google People API client using a bearer access token from Tool Store activation.

    When `refresh_token` is given, a 401 triggers one token refresh and a single retry.
    """

    def __init__(self, access_token: str, refresh_token: Optional[Callable[[], str]] = None) -> None:
        if not access_token:
            raise ValueError("access_token is required")
        self._refresh_token = refresh_token
        self.session = requests.Session()
        self._set_token(access_token)

    def _set_token(self, access_token: str) -> None:
        self.session.headers.update({"Authorization": f"Bearer {access_token}"})

    @staticmethod
    def _read_mask(fields: Iterable[str]) -> str:
        return ",".join(sorted(set(fields)))

    def _request(self, method: str, url: str, action: str, **kwargs: Any) -> Dict[str, Any]:
        """Send a People API request, refreshing the token once on 401 and backing off on 429/5xx."""
        kwargs.setdefault("timeout", 30)
        refreshed = False
        retries = 0
        while True:
            resp = self.session.request(method, url, **kwargs)
            if resp.status_code == 401 and self._refresh_token and not refreshed:
                self._set_token(self._refresh_token())
                refreshed = True
                continue
            if resp.status_code in RETRYABLE_STATUSES and retries < MAX_RETRIES:
                retries += 1
                time.sleep(_retry_delay(resp, retries))
                continue
            break
        if not resp.ok:
            raise PeopleApiError(action, resp)
        return resp.json() if resp.content else {}

    # ------------------------
    # Read
    # ------------------------
    def search_contacts(self, query: str, page_size: int = SEARCH_PAGE_SIZE_MAX) -> Dict[str, Any]:
        """Search contacts by name, nickname, email, phone or organization (People API `people.searchContacts`)."""
        return self._search(f"{PEOPLE_BASE}/people:searchContacts", query, page_size, SUMMARY_FIELDS)

    def search_other_contacts(self, query: str, page_size: int = SEARCH_PAGE_SIZE_MAX) -> Dict[str, Any]:
        """Search Other contacts (people emailed but never saved) by name, email or phone."""
        return self._search(f"{PEOPLE_BASE}/otherContacts:search", query, page_size, OTHER_CONTACT_FIELDS)

    def _search(self, url: str, query: str, page_size: int, fields: List[str]) -> Dict[str, Any]:
        if not query or not query.strip():
            raise ValueError("query is required")
        if page_size <= 0:
            raise ValueError("page_size must be at least 1")
        # Google needs an empty warm-up search first, or recently added contacts are missed.
        self._request("GET", url, "search warm-up", params={"query": "", "readMask": "names"})
        params = {"query": query.strip(), "readMask": self._read_mask(fields), "pageSize": min(page_size, SEARCH_PAGE_SIZE_MAX)}
        return self._request("GET", url, "search", params=params)

    def list_other_contacts(self, page_size: int = 100, page_token: Optional[str] = None) -> Dict[str, Any]:
        """One page of Other contacts with nextPageToken."""
        if not 1 <= page_size <= CONNECTIONS_PAGE_SIZE_MAX:
            raise ValueError(f"page_size must be between 1 and {CONNECTIONS_PAGE_SIZE_MAX}")
        params: Dict[str, Any] = {"pageSize": page_size, "readMask": self._read_mask(OTHER_CONTACT_FIELDS)}
        if page_token:
            params["pageToken"] = page_token
        return self._request("GET", f"{PEOPLE_BASE}/otherContacts", "list other contacts", params=params)

    def save_other_contact(self, resource_name: str) -> Dict[str, Any]:
        """Copy an Other contact (otherContacts/...) into the user's contacts; returns the new contact."""
        if not resource_name or not resource_name.startswith("otherContacts/"):
            raise ValueError("resource_name must be an Other contact, e.g. otherContacts/c123.")
        url = f"{PEOPLE_BASE}/{resource_name}:copyOtherContactToMyContactsGroup"
        return self._request("POST", url, "save other contact", json={"copyMask": ",".join(OTHER_CONTACT_FIELDS)})

    def get_contact(self, resource_name: str) -> Dict[str, Any]:
        """Get every field of a contact by resource name (e.g., people/c123)."""
        if not resource_name:
            raise ValueError("resource_name is required")
        params = {"personFields": self._read_mask(CONTACT_FIELDS)}
        return self._request("GET", f"{PEOPLE_BASE}/{resource_name}", "getContact", params=params)

    def get_contact_with_labels(self, resource_name: str) -> Dict[str, Any]:
        """The contact plus `labels`: the names of the labels (contact groups) it belongs to."""
        contact = self.get_contact(resource_name)
        names = self.label_names()
        groups = [membership.get("contactGroupMembership") or {} for membership in contact.get("memberships") or []]
        contact["labels"] = [names.get(group.get("contactGroupResourceName"), "") for group in groups if group]
        return contact

    def list_contacts(
        self,
        page_size: int = 100,
        page_token: Optional[str] = None,
        sort_by: str = "first_name",
    ) -> Dict[str, Any]:
        """List one page of the user's contacts, sorted by first name or by last modified (newest first).

        Returns `connections`, `nextPageToken` and `totalItems` from People API `people.connections.list`.
        Each contact's last-modified time is in `metadata.sources[].updateTime`.
        """
        if page_size <= 0 or page_size > CONNECTIONS_PAGE_SIZE_MAX:
            raise ValueError(f"page_size must be between 1 and {CONNECTIONS_PAGE_SIZE_MAX}")
        _require_sort(sort_by)
        return self._fetch_connections_page(
            SUMMARY_FIELDS + ["metadata"],
            page_size,
            page_token,
            sort_order=LIST_SORT_ORDERS[sort_by],
        )

    def list_all_connections(self) -> Iterable[Dict[str, Any]]:
        """Iterate over all connections for people/me with selected fields."""
        return self._iterate_connections(DETAIL_FIELDS)

    def find_contacts(self, contact_filter: ContactFilter, sort_by: str = "first_name") -> List[Dict[str, Any]]:
        """Every contact that matches the filter, in `sort_by` order."""
        _require_sort(sort_by)
        if contact_filter.label:
            contact_filter = dataclasses.replace(contact_filter, label=self._label_resource(contact_filter.label))
        people = self._iterate_connections(FILTER_FIELDS, LIST_SORT_ORDERS[sort_by])
        return [person for person in people if contact_filter.matches(person)]

    def nearest_updated_after(self, contact_filter: ContactFilter) -> List[Dict[str, Any]]:
        """The few contacts updated soonest after the filter's date range, for when the range had none."""
        later = dataclasses.replace(contact_filter, updated_start=contact_filter.updated_end, updated_end=None)
        return sorted(self.find_contacts(later), key=last_updated)[:NEAREST_UPDATED_COUNT]

    def label_names(self) -> Dict[str, str]:
        """Map each label (contact group) resource name to its display name."""
        params = {"pageSize": 1000, "groupFields": "name"}
        groups = self._request("GET", f"{PEOPLE_BASE}/contactGroups", "list contact groups", params=params)
        return {
            group["resourceName"]: group.get("formattedName") or group.get("name") or ""
            for group in groups.get("contactGroups") or []
        }

    def list_labels(self) -> List[Dict[str, Any]]:
        """The user's own labels with how many contacts each has."""
        params = {"pageSize": 1000, "groupFields": "name,groupType,memberCount"}
        groups = self._request("GET", f"{PEOPLE_BASE}/contactGroups", "list contact groups", params=params)
        return [
            {"resource_name": group["resourceName"], "name": group.get("name"), "contacts": group.get("memberCount", 0)}
            for group in groups.get("contactGroups") or []
            if group.get("groupType") == "USER_CONTACT_GROUP"
        ]

    def manage_label(self, action: str, label: str, new_name: Optional[str] = None) -> Dict[str, Any]:
        """Create, rename or delete a label. Deleting a label keeps its contacts."""
        if not label or not label.strip():
            raise ValueError("label is required")
        if action == "create":
            body = {"contactGroup": {"name": label.strip()}}
            return self._request("POST", f"{PEOPLE_BASE}/contactGroups", "create label", json=body)
        if action not in ("rename", "delete"):
            raise ValueError("action must be create, rename or delete")
        url = f"{PEOPLE_BASE}/{self._label_resource(label)}"
        if action == "delete":
            self._request("DELETE", url, "delete label")
            return {"deleted": label, "note": "The label was removed; its contacts were kept."}
        if not new_name or not new_name.strip():
            raise ValueError("new_name is required to rename a label")
        group = self._request("GET", url, "get label")
        body = {"contactGroup": {"etag": group.get("etag"), "name": new_name.strip()}, "updateGroupFields": "name"}
        return self._request("PUT", url, "rename label", json=body)

    def update_label_members(self, label: str, add: Optional[List[str]] = None, remove: Optional[List[str]] = None) -> Dict[str, Any]:
        """Add contacts to a label and/or remove them; reports any that were not found."""
        add, remove = add or [], remove or []
        if not add and not remove:
            raise ValueError("Give contacts to add or remove.")
        resource_name = self._label_resource(label)
        body = {"resourceNamesToAdd": add, "resourceNamesToRemove": remove}
        result = self._request("POST", f"{PEOPLE_BASE}/{resource_name}/members:modify", "update label members", json=body)
        skipped = set(result.get("notFoundResourceNames") or []) | set(result.get("canNotRemoveLastContactGroupResourceNames") or [])
        changed = {"added": sum(name not in skipped for name in add), "removed": sum(name not in skipped for name in remove)}
        return {"label": label, **changed, **result}

    def _label_resource(self, label: str) -> str:
        if label.startswith("contactGroups/"):
            return label
        names = self.label_names()
        wanted = label.strip().lower()
        for resource_name, name in names.items():
            if name.lower() == wanted or resource_name.split("/", 1)[-1].lower() == wanted:
                return resource_name
        raise ValueError(f"No label named '{label}'. Labels: {', '.join(sorted(names.values())) or 'none'}.")

    def birthdays_on(self, day: dt.date) -> List[Dict[str, Any]]:
        """Return contacts with a birthday on `day` (Feb 29 birthdays show on Feb 28 in other years)."""
        return [person for person in self.list_all_connections() if birthdays_between(person, day, day)]

    def upcoming_birthdays(self, start: dt.date, end: dt.date) -> List[Dict[str, Any]]:
        """Every birthday between start and end (inclusive), soonest first, with age when the year is known."""
        hits = [
            {"name": display_name(person), "resource_name": person.get("resourceName"), **hit}
            for person in self.list_all_connections()
            for hit in birthdays_between(person, start, end)
        ]
        return sorted(hits, key=lambda hit: hit["date"])

    def find_duplicates(self) -> List[Dict[str, Any]]:
        """Groups of contacts sharing an email, phone or name (Google's API has no duplicate list)."""
        return duplicate_groups(list(self._iterate_connections(FILTER_FIELDS)))

    def _get_people(self, resource_names: List[str], person_fields: List[str]) -> Dict[str, Dict[str, Any]]:
        """Read several contacts in one call, keyed by resource name; any that no longer exist is an error."""
        if not resource_names:
            raise ValueError("Give at least one contact resource name.")
        if len(resource_names) > BATCH_GET_MAX:
            raise ValueError(f"At most {BATCH_GET_MAX} contacts per call.")
        params = {"resourceNames": resource_names, "personFields": self._read_mask(person_fields)}
        data = self._request("GET", f"{PEOPLE_BASE}/people:batchGet", "batch get contacts", params=params)
        found = {item["requestedResourceName"]: item["person"] for item in data.get("responses") or [] if item.get("person")}
        missing = [name for name in resource_names if name not in found]
        if missing:
            raise ValueError(f"Contact(s) not found: {', '.join(missing)}. Search or list again for current resource names.")
        return found

    # ------------------------
    # Write
    # ------------------------
    def delete_contact(self, resource_name: str) -> None:
        """Delete a contact by resource name."""
        if not resource_name:
            raise ValueError("resource_name is required")
        self._request("DELETE", f"{PEOPLE_BASE}/{resource_name}:deleteContact", "deleteContact")

    def delete_contacts(self, resource_names: List[str], confirm: bool = False) -> Dict[str, Any]:
        """Preview the contacts to delete; delete them only when confirm is true."""
        names = list(dict.fromkeys(resource_names or []))
        preview = [contact_summary(person) for person in self._get_people(names, FILTER_FIELDS).values()]
        if not confirm:
            return {"confirmed": False, "count": len(preview), "will_delete": preview, "note": CONFIRM_NOTE.format(action="delete_contacts")}
        self._batch_delete(names)
        return {"deleted": len(names), "contacts": preview}

    def merge_contacts(self, keep: str, merge: List[str], confirm: bool = False) -> Dict[str, Any]:
        """Preview merging `merge` into `keep`; when confirmed, copy their details into `keep` and delete them."""
        merge = list(dict.fromkeys(merge or []))
        if not keep or not merge:
            raise ValueError("Give keep and at least one contact in merge.")
        if keep in merge:
            raise ValueError("keep cannot also be in merge.")
        if len(merge) > MERGE_MAX:
            raise ValueError(f"Merge at most {MERGE_MAX} contacts at a time.")
        people = self._get_people([keep, *merge], CONTACT_FIELDS)
        kept, others = people[keep], [people[name] for name in merge]
        changes = merged_fields(kept, others)
        if not confirm:
            return {
                "confirmed": False,
                "merged_contact": contact_summary({**kept, **changes}),
                "will_delete": [contact_summary(person) for person in others],
                "note": CONFIRM_NOTE.format(action="merge_contacts") + " Photos are not copied.",
            }
        if changes:
            params = {"updatePersonFields": ",".join(changes)}
            body = {"etag": kept.get("etag"), **changes}
            kept = self._request("PATCH", f"{PEOPLE_BASE}/{keep}:updateContact", "updateContact", params=params, json=body)
        self._batch_delete(merge)
        return {"merged": True, "contact": contact_summary(kept), "deleted": merge}

    def _batch_delete(self, resource_names: List[str]) -> None:
        url = f"{PEOPLE_BASE}/people:batchDeleteContacts"
        self._request("POST", url, "batchDeleteContacts", json={"resourceNames": resource_names})

    def create_contact(
        self,
        given_name: Optional[str] = None,
        family_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        birthday: Optional[str] = None,
        photo_url: Optional[str] = None,
        note: Optional[str] = None,
        emails: Optional[List[str]] = None,
        phones: Optional[List[str]] = None,
        company: Optional[str] = None,
        job_title: Optional[str] = None,
        address: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a contact from simple fields, optionally with a photo."""
        fields = {
            "given_name": given_name,
            "family_name": family_name,
            "email": email,
            "emails": emails,
            "phone": phone,
            "phones": phones,
            "birthday": birthday,
            "note": note,
            "company": company,
            "job_title": job_title,
            "address": address,
        }
        return self.create_person(person_body({key: value for key, value in fields.items() if value is not None}), photo_url)

    def create_contacts(self, contacts: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Create several contacts in one Google call; entries that are not valid are reported and skipped."""
        if not contacts:
            raise ValueError("contacts must list at least one contact.")
        if len(contacts) > BATCH_CREATE_MAX:
            raise ValueError(f"At most {BATCH_CREATE_MAX} contacts can be created at once; got {len(contacts)}.")
        bodies, failed = [], []
        for number, fields in enumerate(contacts, start=1):
            try:
                if not isinstance(fields, dict):
                    raise ValueError("Each contact must be an object of contact fields.")
                bodies.append(person_body(fields))
            except ValueError as exc:
                failed.append({"contact": number, "error": str(exc)})
        created: List[Dict[str, Any]] = []
        if bodies:
            payload = {"contacts": [{"contactPerson": body} for body in bodies], "readMask": self._read_mask(DETAIL_FIELDS)}
            response = self._request("POST", f"{PEOPLE_BASE}/people:batchCreateContacts", "batchCreateContacts", json=payload)
            created = [item.get("person") or {} for item in response.get("createdPeople") or []]
        return {"created": len(created), "people": created, "failed": failed}

    def create_person(self, person: Dict[str, Any], photo_url: Optional[str] = None) -> Dict[str, Any]:
        """Create a contact from a People API person body.

        A photo that cannot be set does not undo the contact; the reason is returned in `photo_error`.
        """
        created = self._request("POST", f"{PEOPLE_BASE}/people:createContact", "createContact", json=person)
        if not photo_url:
            return created
        resource_name = created.get("resourceName", "")
        try:
            self.update_contact_photo(resource_name, photo_url)
            return self.get_contact(resource_name)
        except (ValueError, RuntimeError, requests.RequestException) as exc:
            log.warning("Photo not set for %s: %s", resource_name, exc)
            return {**created, "photo_error": f"Contact created, but the photo could not be set: {exc}"}

    def update_contact(
        self,
        resource_name: str,
        given_name: Optional[str] = None,
        family_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        birthday: Optional[str] = None,
        photo_url: Optional[str] = None,
        note: Optional[str] = None,
        add_email: Optional[str] = None,
        add_phone: Optional[str] = None,
        company: Optional[str] = None,
        job_title: Optional[str] = None,
        address: Optional[str] = None,
        remove_photo: bool = False,
    ) -> Dict[str, Any]:
        """Update the given fields of a contact; fields left out stay as they are.

        `email`/`phone` replace the primary value and keep the others; `add_email`/`add_phone` add one more.
        """
        if not resource_name:
            raise ValueError("resource_name is required")
        if photo_url and remove_photo:
            raise ValueError("Use either photo_url or remove_photo, not both.")
        changes = {
            "given_name": given_name,
            "family_name": family_name,
            "email": email,
            "add_email": add_email,
            "phone": phone,
            "add_phone": add_phone,
            "birthday": birthday,
            "note": note,
            "company": company,
            "job_title": job_title,
            "address": address,
        }
        current = self.get_contact(resource_name)
        etag = current.get("etag") or current.get("metadata", {}).get("sources", [{}])[0].get("etag")
        if not etag:
            raise RuntimeError("Contact ETag not found; cannot perform update.")
        person = {"etag": etag, **_update_body(current, {key: value for key, value in changes.items() if value is not None})}
        return self._apply_update(resource_name, current, person, photo_url, remove_photo)

    def _apply_update(
        self,
        resource_name: str,
        current: Dict[str, Any],
        person: Dict[str, Any],
        photo_url: Optional[str],
        remove_photo: bool,
    ) -> Dict[str, Any]:
        update_fields = [field for field in UPDATABLE_FIELDS if field in person]
        updated = current
        if update_fields:
            updated = self._request(
                "PATCH",
                f"{PEOPLE_BASE}/{resource_name}:updateContact",
                "updateContact",
                params={"updatePersonFields": ",".join(update_fields)},
                json=person,
            )
        # Photo calls run after the field update so the ETag used above is still valid.
        if photo_url:
            self.update_contact_photo(resource_name, photo_url)
        elif remove_photo:
            self._request("DELETE", f"{PEOPLE_BASE}/{resource_name}:deleteContactPhoto", "deleteContactPhoto")
        if photo_url or remove_photo:
            updated = self.get_contact(resource_name)
        return updated

    def update_contact_photo(self, resource_name: str, photo_url: str) -> Dict[str, Any]:
        """Set a contact's photo from a public https image link."""
        if not resource_name:
            raise ValueError("resource_name is required")
        if not photo_url:
            raise ValueError("photo_url is required")
        image = fetch_public_url(photo_url, max_bytes=MAX_PHOTO_BYTES)
        payload = {"photoBytes": base64.b64encode(image).decode("ascii")}
        url = f"{PEOPLE_BASE}/{resource_name}:updateContactPhoto"
        return self._request("PATCH", url, "updateContactPhoto", json=payload)

    # ------------------------
    # Paging
    # ------------------------
    def _iterate_connections(
        self,
        person_fields: List[str],
        sort_order: Optional[str] = None,
        page_size: int = 500,
    ) -> Iterable[Dict[str, Any]]:
        page_token: Optional[str] = None
        while True:
            data = self._fetch_connections_page(person_fields, page_size, page_token, sort_order)
            yield from data.get("connections", []) or []
            page_token = data.get("nextPageToken")
            if not page_token:
                break

    def _fetch_connections_page(
        self,
        person_fields: List[str],
        page_size: int,
        page_token: Optional[str] = None,
        sort_order: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fetch a single page from People API `people.connections.list`."""
        params: Dict[str, Any] = {"pageSize": page_size, "personFields": self._read_mask(person_fields)}
        if page_token:
            params["pageToken"] = page_token
        if sort_order:
            params["sortOrder"] = sort_order
        url = f"{PEOPLE_BASE}/people/me/connections"
        return self._request("GET", url, "list connections", params=params)


def _update_body(current: Dict[str, Any], changes: Dict[str, Any]) -> Dict[str, Any]:
    """The updateContact fields for `changes`; values not changed keep what the contact has now."""
    person: Dict[str, Any] = {}
    if "given_name" in changes or "family_name" in changes:
        name = first(current, "names")
        person["names"] = [
            {
                "givenName": changes.get("given_name") or name.get("givenName"),
                "familyName": changes.get("family_name") or name.get("familyName"),
            }
        ]
    if "email" in changes or "add_email" in changes:
        person["emailAddresses"] = updated_list(current.get("emailAddresses"), changes.get("email"), changes.get("add_email"))
    if "phone" in changes or "add_phone" in changes:
        person["phoneNumbers"] = updated_list(current.get("phoneNumbers"), changes.get("phone"), changes.get("add_phone"))
    if "birthday" in changes:
        person["birthdays"] = [birthday_body(changes["birthday"])]
    if "note" in changes:
        person["biographies"] = [{"value": changes["note"]}]
    if "company" in changes or "job_title" in changes:
        others = (current.get("organizations") or [])[1:]
        person["organizations"] = [merged_organization(first(current, "organizations"), changes.get("company"), changes.get("job_title"))] + [
            merged_organization(org, None, None) for org in others
        ]
    if "address" in changes:
        others = (current.get("addresses") or [])[1:]
        person["addresses"] = [{"formattedValue": changes["address"]}] + [
            {"formattedValue": address["formattedValue"]} for address in others if address.get("formattedValue")
        ]
    return person


def _require_sort(sort_by: str) -> None:
    if sort_by not in LIST_SORT_ORDERS:
        raise ValueError(f"sort_by must be one of: {', '.join(LIST_SORT_ORDERS)}")


def _retry_delay(resp: requests.Response, attempt: int) -> float:
    retry_after = resp.headers.get("Retry-After", "")
    if retry_after.isdigit():
        return min(float(retry_after), MAX_RETRY_DELAY_SECONDS)
    return min(2.0 ** attempt, MAX_RETRY_DELAY_SECONDS)
