# ARCHITECTURE_INDEX.md (Tool Architecture Map)

## Canonical tool tree

```text
.
├─ server.py                    # MCP server entrypoint, tool registration, request handling
├─ google_contacts.py           # Google People API client: requests, token retry, contact CRUD, listing
├─ contact_files.py             # CSV/VCF export and vCard parsing for import
├─ contact_import.py            # VCF import flow: duplicate skipping, failure report, rate-limit stop
├─ contact_filters.py           # list/export filters: last-updated dates, missing fields, company, city, label
├─ contact_answers.py           # Reply shapes: match counts, date field used, none-matched and cut-off notes
├─ person_fields.py             # Reading and building contact fields (names, emails, phones, company, address)
├─ date_inputs.py               # User date and timezone inputs
├─ duplicates.py                # Duplicate groups and the merged contact (Google's API has no merge)
├─ birthdays.py                 # Birthday parsing, formatting and date matching
├─ safe_fetch.py                # Downloads user links: public https only, size-capped
├─ toolstore_client.py          # Tool Store Developer API client (auth, user data, storage, OAuth refresh)
├─ tool-data.yaml               # MCP contract: metadata, functions, resources, activation, pricing
├─ icon.png                     # Catalog logo; Tool Store publishes it on upload
├─ .env / .env.example          # Environment configuration for local development
├─ Dockerfile                   # Container runtime definition
├─ README.md                    # Tool-specific usage documentation
├─ prompts/                     # LLM prompts for tool behavior
│  └─ usage.md                  # Guidance for AIs using the tool
└─ tests/                       # pytest, one test_<file>.py per code file; Google and Tool Store mocked
```

## Service ownership map

- **MCP server lifecycle**: `server.py` - initializes FastMCP, registers tools/resources, handles requests
- **Google API integration**: `google_contacts.py` - all Google People API calls
- **File formats**: `contact_files.py` - CSV/VCF conversion; `birthdays.py` - birthday rules
- **Import flow**: `contact_import.py` - turns parsed vCards into contacts
- **Contact data**: `person_fields.py` - field reading and request bodies; `contact_filters.py` - filter matching
- **Duplicates and merge**: `duplicates.py` - grouping by shared email/phone/name and combining fields
- **Replies and inputs**: `contact_answers.py` - what each answer says; `date_inputs.py` - date and timezone parsing
- **Outbound downloads**: `safe_fetch.py` - every fetch of a user-supplied link
- **Platform integration**: `toolstore_client.py` - Tool Store auth, user data CRUD, storage operations, token refresh
- **Contract definition**: `tool-data.yaml` - single source of truth for MCP interface and marketplace metadata
- **Runtime environment**: `Dockerfile` + `.env` - container and configuration

## Ownership boundaries

- `server.py` owns request routing and MCP protocol handling
- `google_contacts.py` owns all external Google API interactions
- `toolstore_client.py` owns all Tool Store platform interactions
- Each module validates inputs at its boundary before calling external services
- No module reaches directly into another's implementation details

## Where changes belong

- Add new MCP tools/resources → `server.py` (registration) + the role file that owns the logic
- Change CSV/VCF format handling → `contact_files.py`; birthday rules → `birthdays.py`
- Add a list/export filter → `contact_filters.py`; change reply wording → `contact_answers.py`
- Download any user-supplied URL → always through `safe_fetch.py`
- Change Google API interactions → `google_contacts.py` only
- Change platform integration → `toolstore_client.py` only
- Change activation/pricing/metadata → `tool-data.yaml` only
- Change environment requirements → `.env.example` + `Dockerfile` if needed

## Dependencies

- External: Google People API v1, Tool Store Developer API
- Internal: `server.py` passes `toolstore_client.py`'s token refresh into `google_contacts.py`; exports and imports use its storage calls
- Runtime extras: `vobject` (vCard), `tzdata` (timezone names in the slim image)
- Runtime: MCP SDK, `requests`, `python-dotenv`

## Update rule

If file/module locations change, update this file in the same patch.
