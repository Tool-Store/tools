import json
import logging
import os
from typing import Any, Callable, Dict, List, Optional

from dotenv import load_dotenv

from contact_answers import birthdays_answer, duplicates_answer, filtered_answer, search_answer
from contact_files import decode_vcf_text, people_to_csv, people_to_vcf, read_vcards
from contact_filters import ContactFilter, contact_filter_from_inputs
from contact_import import import_vcards
from date_inputs import birthday_window, today_in
from google_contacts import SEARCH_PAGE_SIZE_MAX, GooglePeopleClient
from safe_fetch import fetch_public_url
from toolstore_client import ToolStoreClient

# MCP server library (Model Context Protocol)
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Context
from mcp.types import TextContent

MAX_IMPORT_BYTES = 10 * 1024 * 1024


def _setup_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO))


def _people_client(ts: ToolStoreClient) -> GooglePeopleClient:
    """People API client that refreshes the Google token once if Google rejects it."""
    return GooglePeopleClient(
        ts.get_oauth_access_token("google"),
        refresh_token=lambda: ts.get_oauth_access_token("google", force_refresh=True),
    )


def _json_text(data: Any) -> List[TextContent]:
    return [TextContent(type="text", text=json.dumps(data, ensure_ascii=False, default=str))]


def _upload_export(ts: ToolStoreClient, file_name: str, content: bytes, content_type: str) -> dict:
    """Upload an export and return its storage path plus a download link."""
    info = ts.upload_file(file_name=file_name, content=content, content_type=content_type)
    return {
        "storage_path": info.get("storage_path"),
        "file_name": file_name,
        "content_type": content_type,
        "download_url": ts.get_download_url(file_name),
    }


def _export(
    ts: ToolStoreClient,
    contact_filter: ContactFilter,
    applied: Dict[str, Any],
    file_name: str,
    content_type: str,
    to_bytes: Callable[[List[Dict[str, Any]]], bytes],
) -> Dict[str, Any]:
    """Export the matching contacts and return a download link, or say that nothing matched."""
    people = _people_client(ts).find_contacts(contact_filter)
    if not people:
        return {"contacts": 0, "filters": applied, "note": "No contacts matched these filters, so no file was created."}
    info = _upload_export(ts, file_name, to_bytes(people), content_type)
    return {**info, "contacts": len(people), "filters": applied}


def create_server() -> FastMCP:
    """Create the MCP server and register tools for Google Contacts management."""
    load_dotenv()
    _setup_logging()
    mcp_host = os.getenv("MCP_HOST", "0.0.0.0")
    mcp_port = int(os.getenv("MCP_PORT", "8080"))
    server = FastMCP("google-contacts", host=mcp_host, port=mcp_port)

    ts = ToolStoreClient()

    def _toolstore_client_for_request(ctx: Optional[Context] = None) -> ToolStoreClient:
        """Build ToolStore client with per-request auth context when available."""
        if not ctx:
            return ts
        try:
            req = getattr(ctx.request_context, "request", None)
            headers = getattr(req, "headers", {}) if req is not None else {}
            jwt = (
                headers.get("x-toolstore-jwt")
                or (
                    (headers.get("authorization") or "").split(" ", 1)[1]
                    if (headers.get("authorization") or "").lower().startswith("bearer ")
                    else None
                )
            )
            user_id = headers.get("x-toolstore-user-id")
            user_slug = headers.get("x-toolstore-user-slug")
            if jwt or user_id or user_slug:
                return ToolStoreClient(jwt=jwt, user_id=user_id, user_slug=user_slug)
        except Exception:
            pass
        return ts

    @server.tool()
    def create_contact(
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
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Create one contact. At least one field is required; use create_contacts for several."""
        client = _people_client(_toolstore_client_for_request(ctx))
        created = client.create_contact(
            given_name=given_name,
            family_name=family_name,
            email=email,
            phone=phone,
            birthday=birthday,
            photo_url=photo_url,
            note=note,
            emails=emails,
            phones=phones,
            company=company,
            job_title=job_title,
            address=address,
        )
        return _json_text(created)

    @server.tool()
    def create_contacts(contacts: List[Dict[str, Any]], ctx: Optional[Context] = None) -> List[TextContent]:
        """Create up to 200 contacts in one call; each item takes the same fields as create_contact except photo_url."""
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(client.create_contacts(contacts))

    @server.tool()
    def search_contacts(query: str, page_size: int = 30, ctx: Optional[Context] = None) -> List[TextContent]:
        """Search contacts by the start of a name, nickname, email, phone or company (Google returns at most 30)."""
        client = _people_client(_toolstore_client_for_request(ctx))
        data = client.search_contacts(query=query, page_size=page_size)
        return _json_text(search_answer(data, min(page_size, SEARCH_PAGE_SIZE_MAX)))

    @server.tool()
    def list_contacts(
        page_size: int = 100,
        page_token: Optional[str] = None,
        sort_by: str = "first_name",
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
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """List contacts page by page, or every contact matching filters in one reply.

        Filters: updated_from/updated_to (YYYY-MM-DD, by last-updated date in `timezone`; Google has no
        created date), has_email/has_phone/has_name, company, title, city, label. Without filters,
        pass the returned nextPageToken as page_token for the next page.
        """
        contact_filter, applied = contact_filter_from_inputs(
            updated_from=updated_from,
            updated_to=updated_to,
            timezone=timezone,
            has_email=has_email,
            has_phone=has_phone,
            has_name=has_name,
            company=company,
            title=title,
            city=city,
            label=label,
        )
        if not contact_filter.is_empty() and page_token:
            raise ValueError("page_token cannot be used with filters; filtered results come back in one reply.")
        client = _people_client(_toolstore_client_for_request(ctx))
        if contact_filter.is_empty():
            return _json_text(client.list_contacts(page_size=page_size, page_token=page_token, sort_by=sort_by))
        people = client.find_contacts(contact_filter, sort_by)
        nearest = client.nearest_updated_after(contact_filter) if not people and contact_filter.updated_end else None
        return _json_text(filtered_answer(people, applied, contact_filter.uses_dates(), nearest))

    @server.tool()
    def get_contact_details(resource_name: str, ctx: Optional[Context] = None) -> List[TextContent]:
        """Read every field of one known contact, including addresses, events and label names.

        To find contacts by name use search_contacts; to filter many use list_contacts.
        """
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(client.get_contact_with_labels(resource_name))

    @server.tool()
    def update_contact(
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
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Update selected fields for a contact and return it with the new values. Fields not provided are left unchanged.

        email/phone replace the primary one and keep the others; add_email/add_phone add one more.
        """
        client = _people_client(_toolstore_client_for_request(ctx))
        updated = client.update_contact(
            resource_name=resource_name,
            given_name=given_name,
            family_name=family_name,
            email=email,
            phone=phone,
            birthday=birthday,
            photo_url=photo_url,
            note=note,
            add_email=add_email,
            add_phone=add_phone,
            company=company,
            job_title=job_title,
            address=address,
            remove_photo=remove_photo,
        )
        return _json_text(updated)

    @server.tool()
    def delete_contact(resource_name: str, ctx: Optional[Context] = None) -> List[TextContent]:
        """Delete a contact by resource name."""
        client = _people_client(_toolstore_client_for_request(ctx))
        client.delete_contact(resource_name)
        return _json_text({"deleted": resource_name})

    @server.tool()
    def delete_contacts(resource_names: List[str], confirm: bool = False, ctx: Optional[Context] = None) -> List[TextContent]:
        """Delete several contacts (up to 200). Without confirm it only returns the list that would be deleted.

        Show that list to the user and call again with confirm: true only after they agree.
        """
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(client.delete_contacts(resource_names, confirm))

    @server.tool()
    def find_duplicates(ctx: Optional[Context] = None) -> List[TextContent]:
        """Groups of contacts that share an email, phone number or name. Read-only; merging is merge_contacts."""
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(duplicates_answer(client.find_duplicates()))

    @server.tool()
    def merge_contacts(keep: str, merge: List[str], confirm: bool = False, ctx: Optional[Context] = None) -> List[TextContent]:
        """Merge contacts into `keep`: their emails, phones, addresses, companies, notes and labels are copied, then they are deleted.

        Without confirm it only returns a preview of the merged contact. Call again with confirm: true after the user agrees.
        """
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(client.merge_contacts(keep, merge, confirm))

    @server.tool()
    def list_labels(ctx: Optional[Context] = None) -> List[TextContent]:
        """The user's labels (contact groups) with how many contacts each has. Use list_contacts with label to see who is in one."""
        client = _people_client(_toolstore_client_for_request(ctx))
        labels = client.list_labels()
        answer: Dict[str, Any] = {"count": len(labels), "labels": labels}
        if not labels:
            answer["note"] = "No labels yet."
        return _json_text(answer)

    @server.tool()
    def manage_label(action: str, label: str, new_name: Optional[str] = None, ctx: Optional[Context] = None) -> List[TextContent]:
        """Create, rename or delete a label. action is create, rename (needs new_name) or delete. Deleting keeps the contacts."""
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(client.manage_label(action, label, new_name))

    @server.tool()
    def update_label_members(
        label: str,
        add: Optional[List[str]] = None,
        remove: Optional[List[str]] = None,
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Add contacts to a label and/or remove them, by resource name (people/...)."""
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(client.update_label_members(label, add, remove))

    @server.tool()
    def find_other_contacts(
        query: Optional[str] = None,
        page_size: int = 100,
        page_token: Optional[str] = None,
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Other contacts: people the user emailed but never saved. With query, search them (max 30); without, list a page."""
        client = _people_client(_toolstore_client_for_request(ctx))
        if query:
            limit = min(page_size, SEARCH_PAGE_SIZE_MAX)
            return _json_text(search_answer(client.search_other_contacts(query, limit), limit))
        page = client.list_other_contacts(page_size, page_token)
        if not page.get("otherContacts"):
            page["note"] = "No Other contacts found."
        return _json_text(page)

    @server.tool()
    def save_other_contact(resource_name: str, ctx: Optional[Context] = None) -> List[TextContent]:
        """Save one Other contact (otherContacts/...) into the user's contacts and return the new contact."""
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(client.save_other_contact(resource_name))

    @server.tool()
    def get_todays_birthdays(timezone: Optional[str] = None, ctx: Optional[Context] = None) -> List[TextContent]:
        """Return contacts whose birthday is today in the given IANA timezone (default UTC).

        Pass the user's timezone, e.g. "Asia/Kolkata", so "today" matches their date.
        """
        today = today_in(timezone)
        client = _people_client(_toolstore_client_for_request(ctx))
        matches = client.birthdays_on(today)
        answer: Dict[str, Any] = {"date": today.isoformat(), "count": len(matches), "people": matches}
        if not matches:
            answer["note"] = "No birthdays today."
        return _json_text(answer)

    @server.tool()
    def get_upcoming_birthdays(
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        timezone: Optional[str] = None,
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Birthdays between from_date and to_date (YYYY-MM-DD, inclusive; default today to 30 days ahead), soonest first.

        Each entry has the name, the date it falls on, and the age turned when the birth year is known.
        """
        start, end = birthday_window(from_date, to_date, timezone)
        client = _people_client(_toolstore_client_for_request(ctx))
        return _json_text(birthdays_answer(client.upcoming_birthdays(start, end), start, end, timezone))

    @server.tool()
    def export_contacts(
        file_name: Optional[str] = None,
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
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Export all contacts, or those matching list_contacts filters, to CSV and return a download link (about 1 hour)."""
        contact_filter, applied = contact_filter_from_inputs(
            updated_from=updated_from,
            updated_to=updated_to,
            timezone=timezone,
            has_email=has_email,
            has_phone=has_phone,
            has_name=has_name,
            company=company,
            title=title,
            city=city,
            label=label,
        )
        ts_client = _toolstore_client_for_request(ctx)
        name = file_name or "contacts-export.csv"
        return _json_text(_export(ts_client, contact_filter, applied, name, "text/csv", people_to_csv))

    @server.tool()
    def export_contacts_vcf(
        file_name: Optional[str] = None,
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
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Export all contacts, or those matching list_contacts filters, to VCF and return a download link (about 1 hour)."""
        contact_filter, applied = contact_filter_from_inputs(
            updated_from=updated_from,
            updated_to=updated_to,
            timezone=timezone,
            has_email=has_email,
            has_phone=has_phone,
            has_name=has_name,
            company=company,
            title=title,
            city=city,
            label=label,
        )
        ts_client = _toolstore_client_for_request(ctx)
        name = file_name or "contacts-export.vcf"
        return _json_text(_export(ts_client, contact_filter, applied, name, "text/vcard", people_to_vcf))

    @server.tool()
    def import_contacts_vcf(
        file_url: Optional[str] = None,
        storage_file_name: Optional[str] = None,
        limit: Optional[int] = None,
        ctx: Optional[Context] = None,
    ) -> List[TextContent]:
        """Import contacts from a VCF file. Provide either a public https file_url or a storage_file_name.

        Contacts that already exist (same email, phone, or name when neither is set) are skipped.
        Returns counts of created, skipped and failed cards, and why any failed.
        """
        if bool(file_url) == bool(storage_file_name):
            raise ValueError("Provide exactly one of file_url or storage_file_name.")
        if limit is not None and limit < 1:
            raise ValueError("limit must be at least 1.")
        ts_client = _toolstore_client_for_request(ctx)
        source_url = file_url or ts_client.get_download_url(storage_file_name)
        if not source_url:
            raise RuntimeError(f"Could not get a download link for '{storage_file_name}' from Tool Store storage.")
        cards = read_vcards(decode_vcf_text(fetch_public_url(source_url, max_bytes=MAX_IMPORT_BYTES)))
        summary = import_vcards(_people_client(ts_client), cards, limit)
        return _json_text({"cards_in_file": len(cards), **summary})

    return server


def main() -> None:
    server = create_server()
    transport = os.getenv("MCP_TRANSPORT", "stdio").strip().lower()
    if transport not in {"stdio", "sse", "streamable-http"}:
        transport = "stdio"
    server.run(transport)


if __name__ == "__main__":
    main()
