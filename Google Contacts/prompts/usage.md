AI Usage Guidance

Purpose
- This tool manages Google Contacts. Use it to find, filter, create, update and delete contacts, list birthdays, and import or export contacts as CSV or VCF files stored in Tool Store Storage.

Pick the function by the question
- Find by text (a name, email, phone or company): `search_contacts`. If `matched` is 30 the list may be cut off; say so, or use `list_contacts` with a filter.
- Find by date (added or changed on a date, this week, between two dates): `list_contacts` with `updated_from` and `updated_to` (YYYY-MM-DD; the same day for one date) and the user's `timezone`. Google stores no created date, so tell the user last updated was used. If `matched` is 0, say none matched and show `nearest_after` if present. Most recently changed: `list_contacts` with `sort_by: last_modified`.
- Find by field (no email, no phone, no name, job title, company, city, label): `list_contacts` with `has_email`, `has_phone`, `has_name`, `title`, `company`, `city` or `label`. Filtered replies list up to 200 contacts in short form; `matched` is the full count, and for more use `export_contacts` with the same filters.
- Count or list everything: `list_contacts` with no filters; `totalItems` is the count, and keep passing `nextPageToken` as `page_token` for the next page.
- One contact by name: `search_contacts`, then `get_contact_details` with its `resourceName`. If more than one person matches, list them and ask which one. Do not guess.
- Birthdays: today → `get_todays_birthdays`; this week, this month or the next 30 days → `get_upcoming_birthdays` with `from_date`/`to_date`. Always pass the user's `timezone`.
- Create: one → `create_contact`; several → `create_contacts` (up to 200).
- Update: `update_contact` with only the fields to change. `email`/`phone` replace the primary one; `add_email`/`add_phone` add one more and keep the rest. `remove_photo: true` removes the photo.
- Delete: one → show the contact, wait for the user to confirm, then `delete_contact`. Several (e.g. all with no email) → find them with `list_contacts`, call `delete_contacts` without `confirm` to get the list, show it, and only after the user agrees call it again with the same `resource_names` and `confirm: true`. Never delete from a guessed match.
- Duplicates: `find_duplicates` lists groups sharing an email, phone or name. For a group, ask the user which contact to keep, call `merge_contacts` without `confirm` to show the merged result, and only after they agree call it again with `confirm: true`. Photos are not copied.
- Labels: `list_labels` to list them; `manage_label` to create, rename or delete one (confirm before deleting; contacts are kept); `update_label_members` to add or remove contacts; `list_contacts` with `label` to see who is in one.
- Other contacts (people emailed but never saved): `find_other_contacts`, with `query` to search; `save_other_contact` to save one. If Google refuses, tell the user to reconnect their Google account in the Tool Store.
- Export: `export_contacts` (CSV) or `export_contacts_vcf`, optionally with the same filters as `list_contacts`. Give the user the `download_url` (valid about 1 hour) and the `contacts` count.
- Import: `import_contacts_vcf` with `file_url` (public https VCF link) or `storage_file_name`. Tell the user how many were created, skipped and failed, and why; if `stopped_early` is set, tell them to run it again later.

What Google does not keep
- Who added a contact, when it was first created, calls or texts, when the user last spoke to someone, and where someone is now. Answer in one line that the tool cannot see this and offer what it can show, such as the last-updated time from `get_contact_details`. Do not call functions again and again looking for it.

General rules
- Resource names (e.g. `people/c123`) are required for `get_contact_details`, `update_contact` and `delete_contact`.
- Links given to the tool (`photo_url`, `file_url`) must be public https:// links, max 10 MB.
- Every reply includes `matched` or a count, and a `note` when nothing matched or the list may be cut off: pass that on to the user.

Authentication
- If the action fails due to missing/expired credentials, the tool attempts an automatic refresh via the Tool Store endpoint when configured. Otherwise, prompt the user to run activation and re-connect their Google account.
