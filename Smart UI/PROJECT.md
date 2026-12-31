# Smart UI

Smart UI lets someone ask an AI assistant for a small working app and use it right in the chat: a form, tracker, to-do
list, poll, calculator, dashboard, quiz, board or simple game.
Entries are saved, so they are still there after a refresh or the next day.

## How it works

1. The assistant picks blocks and sends them as a recipe. It never writes UI code.
2. Smart UI checks the recipe and saves the app.
3. The chat app shows Smart UI's page, which draws the blocks in one shared style.
4. The button on the page saves the entry and updates the list.

It uses MCP Apps, the open standard for showing UI in chat apps. A chat app without it gets the same content as text.

## What works now

- Showing things: text, stat, progress, table, chart (bar, line, pie)
- Inputs: text, long text, number, email, phone, date, time, dropdown, choice, multi choice, slider, rating, switch
- Layout: row, card, tabs
- Saved entries as a list, table or board, with edit and remove
- Formulas that update live, blocks that show or hide, and buttons that change values
- Functions for assistants: `create_app`, `update_app`, `open_app`, `list_my_apps`, `reset_app`, `delete_app`,
  `submit_response`, `update_response`, `remove_response`, `share_app`, `stop_sharing`
- Share links: anyone with the link can use the app in a browser, without an account or a chat app
- Six accent colours
- Light and dark mode, and phone width

## Rules

- Fields for passwords, one-time codes and card details are refused.
- A user keeps up to 5 apps, with up to 1,000 entries each.
- Only its owner can change, share, reset or delete an app.
- A visitor with the link can only add entries. They see other entries only if the owner allows it; otherwise those
  entries, and anything worked out from them, never leave the server. Only the number of entries is shown, so a form
  can close when it is full.
- A new link stops the old one. Only a hash of each link is stored.
- Visitors can add up to 30 entries a minute to one app.
- Formulas are parsed into a tree of allowed operations. Nothing an assistant or user sends is run as code.
- Text from users is always shown as plain text, never as HTML.

## Not included

Images, outside data, payments, games that need a computer opponent or hidden cards, and apps where the assistant writes
its own code.
