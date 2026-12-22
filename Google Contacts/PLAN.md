# PLAN.md

## Tool goal
Maintain and enhance the Google Contacts MCP tool with reliable contact management capabilities through the Google People API, integrated with the Tool Store platform.

## Current state
- MCP server operational with 20 functions and no resources
- `list_contacts` lists every contact page by page, or returns every contact matching filters (last-updated dates, has/missing email, phone or name, company, title, city, label) with a `matched` count; Google has no created date, so "added on a date" questions use last-updated and show the nearest later days when the date has none
- Search says when Google's 30-result cap may have cut the list off
- Create and update handle several emails/phones, company, title and address; update can add an email or phone without replacing, and remove a photo
- `create_contacts` creates up to 200 at once; `get_upcoming_birthdays` lists birthdays in a date range with age
- Exports take the same filters as `list_contacts`
- Labels: list, create, rename, delete, add and remove members; Other contacts: find and save (needs contacts.other.readonly, so existing users reconnect)
- `find_duplicates`, `merge_contacts` and `delete_contacts`; merge and bulk delete only act when called with `confirm: true` after a preview
- OAuth activation flow configured
- Basic CRUD operations for contacts implemented
- CSV/VCF export and import supported
- Birthday retrieval feature working, in the user's timezone
- Export and import handle one-word names, text birthdays, multiple emails/phones and common vCard birthday formats
- Import skips duplicates, reports failed cards, and stops cleanly on Google rate limits
- Google token is refreshed once and the call retried when Google rejects it
- Unit tests in `tests/` (mocked Google and Tool Store): `python -m pytest tests`

## Task backlog

### Medium priority
- [ ] Improve error messages with context-specific suggestions

### Documentation
- [ ] Add inline code documentation for complex transformations
- [ ] Create usage examples for each MCP function
- [ ] Document rate limiting and quota considerations

## Definition of done

- New features have test coverage with mock Google API responses
- All functions validate inputs before external API calls
- OAuth tokens refresh automatically when expired
- Changes to `tool-data.yaml` are validated against runtime
- Tool passes local verification with `server.py --test`

## Verification commands

```bash
# Unit tests (no network)
python -m pytest tests

# Run MCP server locally
python server.py

# Test with MCP inspector (if available)
npx @anthropics/mcp-inspector

# Validate tool-data.yaml
# (Validation happens at Tool Store upload time)
```
