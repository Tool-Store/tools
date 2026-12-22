# PROJECT.md (Tool Definition)

Google Contacts is an MCP tool that provides contact management capabilities through the Google People API. It allows users to create, read, update, delete, search, and export contacts, as well as retrieve birthday information.

This tool runs as an MCP server and integrates with the Tool Store platform for authentication, user data storage, and file management.

## It should

- Allow users to create, search, read, update, and delete Google Contacts.
- Find duplicate contacts and merge them, and delete several contacts at once, always after a preview the user confirms.
- Find contacts by text, last-updated date, missing fields, company, title, city or label.
- Retrieve today's and upcoming birthdays from Google Contacts.
- Export all or filtered contacts to CSV or VCF formats.
- Say plainly when nothing matched, when a list may be cut off, and when Google does not keep the information asked for.
- Import contacts from VCF files via public URLs or Tool Store storage.
- Upload exported files to Tool Store storage.
- Use OAuth-based activation to connect a user's Google account securely.

## Capabilities

### MCP Functions
- `create_contact` - Create a contact with names, several emails/phones, company, title, address, birthday, note and photo
- `create_contacts` - Create up to 200 contacts in one call, reporting any that failed
- `search_contacts` - Search contacts by the start of a name, nickname, email, phone or company (Google returns at most 30; the reply says when the list may be cut off)
- `list_contacts` - List all contacts page by page, or every contact matching filters (last-updated dates, has/missing email, phone or name, company, title, city, label)
- `get_contact_details` - Retrieve every field of one contact, including addresses, events, label names and last-updated time
- `update_contact` - Update a contact; replace or add emails and phones, change company, title or address, set or remove the photo
- `delete_contact` - Remove a contact by resource name
- `delete_contacts` - Delete up to 200 contacts; previews the list until called with confirm
- `find_duplicates` - Groups of contacts sharing an email, phone or name
- `merge_contacts` - Copy duplicates' details into one contact and delete the rest; previews until called with confirm
- `list_labels` / `manage_label` / `update_label_members` - List, create, rename and delete labels, and add or remove contacts
- `find_other_contacts` / `save_other_contact` - Search or list people emailed but never saved, and save one
- `get_todays_birthdays` - List contacts whose birthday is today in the user's timezone
- `get_upcoming_birthdays` - Birthdays in a date range with the age turned when the year is known
- `export_contacts` - Export all or filtered contacts to CSV in Tool Store storage and return a download link
- `export_contacts_vcf` - Export all or filtered contacts to VCF in Tool Store storage and return a download link
- `import_contacts_vcf` - Import contacts from a VCF file (public https link or storage path), skipping duplicates and reporting failures

### MCP Resources
- None

## Technical stack

- Python 3.x runtime
- MCP Python SDK (FastMCP server)
- Google People API v1
- Tool Store Developer API for user data and storage
- HTTP/REST clients via `requests` library

## Activation requirements

- OAuth 2.0 flow for Google account authorization
- Required scopes: `https://www.googleapis.com/auth/contacts`, `contacts.readonly`, and `contacts.other.readonly` (Other contacts; users connected before 1.0.6 must reconnect)
- Per-user OAuth tokens stored in Tool Store user data

## Configuration

- `tool-data.yaml` - MCP contract, metadata, activation steps, pricing
- `.env` / `.env.example` - Environment variables for local development
- `Dockerfile` - Container runtime definition

## Quality constraints

- Validate all user inputs before Google API calls
- Handle OAuth token refresh automatically via Tool Store platform
- Log errors explicitly with actionable messages
- Keep user data and storage operations within Tool Store platform boundaries
- Fail fast on missing credentials or invalid activation state
- Download user-supplied links (VCF files, photos) only from public https hosts, max 10 MB

## Open questions

- Additional export formats beyond CSV/VCF
- Bulk contact operations performance limits
- Extended contact fields support (addresses, organizations, etc.)
