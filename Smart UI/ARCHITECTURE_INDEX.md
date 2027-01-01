# Smart UI: Architecture

| File | Owns |
|---|---|
| `server.py` | MCP functions, the UI page resource and startup |
| `apps.py` | What a user can do with their apps, and the text version of an app |
| `sharing.py` | Making and stopping links, and what a visitor sees |
| `share_page.py` | Web page and calls behind a link |
| `guide.py` | What the assistant is told about building an app |
| `recipe.py` | A whole app, and rules that connect its blocks |
| `blocks.py` | Allowed blocks and their own rules |
| `formulas.py` | Parses and checks formulas |
| `answers.py` | Checks what people enter |
| `storage.py` | Saves and reads apps and entries through the Dev API |
| `toolstore_client.py` | Calls the Dev API with the user's sign-in, or as a visitor without one |
| `constants.py` | Limits and fixed names |
| `ui/src/main.tsx` | Picks the chat page or the shared page |
| `ui/src/SmartApp.tsx` | An app inside a chat |
| `ui/src/SharedApp.tsx` | An app opened from a link |
| `ui/src/AppPage.tsx` | The page around the blocks, used by both |
| `ui/src/connection.ts` | Calls to Smart UI, through the chat app or a link |
| `ui/src/Share.tsx` | The owner's share panel |
| `ui/src/useSmartApp.ts` | Current values, button actions and saving |
| `ui/src/formulas.ts` | Works out the formula trees from `formulas.py` |
| `ui/src/Blocks.tsx` | Draws each block and the layout |
| `ui/src/InputField.tsx` | Draws each input type |
| `ui/src/Entries.tsx` | Saved entries: list, table, board, edit, remove and reset |
| `ui/src/Chart.tsx` | Charts and their number tables |
| `ui/src/Tally.tsx` | Labelled bars for counted entries, such as poll results |
| `ui/src/sheet.ts` | Turns saved entries into a file for spreadsheets |
| `ui/src/app-view.ts` | Types matching `AppView` in `apps.py` |
| `ui/src/styles.css` | Design tokens and styles |
| `ui_dist/index.html` | Built page that `server.py` serves; never edit it by hand |
| `Dockerfile` | Container that Tool Store runs |
| `tool-data.yaml` | Tool Store listing and the functions assistants see; `test_tool_data.py` checks it against the server |
| `prompts/usage.md` | Advice for assistants on choosing an action |

Data is kept by the backend module `apps/dev_api/smart_ui_apps/`, in the Firestore collections `smart_ui_apps` and
`smart_ui_responses`. It checks who owns an app and holds the limits.

Calls go one way: `server.py` → `share_page.py` → `sharing.py` → `apps.py` → `answers.py` and `storage.py` → `recipe.py` → `blocks.py` → `formulas.py`. `storage.py` also calls `toolstore_client.py`.

Tool Store shows all functions as one tool. Its results carry that tool's name in `_meta`, and `connection.ts` then calls
the functions through it. Without that name, the page calls them directly.

A new block needs a class in `blocks.py`, a type in `app-view.ts`, a case in `Blocks.tsx` and a line in `tool-data.yaml`.

## Libraries

| Choice | Compared with | Why |
|---|---|---|
| React | Preact | About 200 KB larger, but the Webapp uses React, so its pages can reuse these blocks |
| Browser inputs and our own CSS | shadcn/ui, Mantine | The browser already has these controls, so no extra library is needed |
| Chart.js | Recharts, uPlot | Less than half the size of Recharts, and uPlot has no pie chart |
| `httpx` | `requests` | Already installed with the MCP SDK, and its test transport needs no extra library |
| `ext-apps` | Writing the messages by hand | Official library for MCP Apps |
