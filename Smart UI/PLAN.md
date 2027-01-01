# Smart UI: Plan

## Done

- [x] 1. Local demo: text, input and button blocks, saved entries, reset and delete.
  - Checked with unit tests and in Chrome on the MCP Apps test page: saving, limits, server restart, reset, dark mode and phone width.
- [x] 2. Blocks that combine into most small apps: 13 input types, stats, progress, tables, charts, layout, live formulas,
  show and hide rules, button actions, list, table and board views, and `update_app`.
  - Checked with unit tests and in Chrome with a loan calculator, poll, to-do list, job board, quiz, tic-tac-toe and
    dashboard. The first version was also checked in Claude: it picked suitable blocks and found saved data in a new chat.
- [x] 3. Share links that work locally: private or visible entries, stop or replace a link, and a limit on entries a minute.
  - Checked with unit tests and in Chrome with an owner and separate visitors, at phone width and in dark mode.
- [x] 4. Apps are saved in Firestore through the Dev API, using the signed-in user's identity.
  - Checked with unit tests in both repositories and in Chrome against the dev project.
- [x] 5. Shorter instructions for assistants: patterns to pick from, and `update_app` no longer repeats the block list.
  - Checked by giving only the instructions to an assistant: six different requests gave six valid apps on the first try.
- [x] 6. Tool Store package: `Dockerfile`, `tool-data.yaml` and `prompts/usage.md`. The container runs and saves locally.
- [x] 7. Tool Store passes UI through to chat apps. Custom GPTs still get plain text.
  - Checked with unit tests and in Chrome, through the Tool Store MCP server and Tool Router running locally.

## Next

- [ ] 8. Test the new blocks in Claude, and the tool in ChatGPT.
- [x] 9. Shared page on the Tool Store website (`/apps/...`): the app runs in a locked frame, visitors get a copy without private parts, a limit per visitor, and a way to report an app and turn it off.
  - After every UI change, copy `ui_dist/index.html` to `Webapp/public/smart-ui/app.html`.
  - [x] The owner can download entries and get an email about new ones. The review team gets an email about an app's first report.
  - [x] Unused apps are removed after 30 days, with a warning 7 days before: `python -m apps.dev_api.smart_ui_apps.cleanup_job --apply` in the backend.
  - [ ] Run that script once a day on each environment.
- [ ] 10. Import the tool and test everything again.

## Known limits

- Images are not possible yet: chat apps only load them from sites a tool lists in advance.
- An open app doesn't refresh by itself when someone else adds an entry; open it again to see new ones.
- The secret-field check knows English wording only.
