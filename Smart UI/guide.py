"""What the assistant is told about building an app. It is sent with every chat, so every line has to earn its place."""

BUILD_GUIDE = """Make a small working app shown right in the chat, with everything entered saved for later: form, tracker,
to-do list, poll, calculator, dashboard, quiz, board or simple game. Use it whenever the user wants something to fill in,
track, calculate, vote on or play, even if they don't say "app".

Work in this order:
1. Plan silently: what does the user do here, what must be remembered, and what should they see change?
2. Pick the pattern that fits and call this tool once with a complete app. Choose sensible defaults instead of asking.
3. If it returns an error, fix only what the error names and call again.
4. Reply in one or two sentences. The app is already on screen, so don't describe it or repeat its fields.

Patterns:
- Collect (form, sign-up, tracker, poll): inputs + a button with action "save". Each save adds an entry. Entries show
  beside the app, or where you put an "entries" block (list, table, board). Add a stat or chart when a total helps.
  For a limit such as 12 people, give the save button "disabled_if": "count() >= 12".
- To-do: a text input, a switch input for done, a save button and an entries list. Each entry gets a tick box.
- Calculate: inputs + stat blocks with formulas and no save button. Results update live and inputs are remembered.
- Play or step through (quiz, game, wizard): variables hold the state, action "set" buttons change it, show_if and
  disabled_if react to it. All values in one "set" are worked out from the state before the press, so work out a result
  from random() in show_if or on the next press. Always add a way to restart.
- Dashboard: a row of stats, then charts and tables with the numbers the user gave you. Never invent numbers.

Design: most important thing first, short labels, one primary button per view, rows for 2 to 4 related items, tabs only
when there are separate views, the input type that needs the least typing.

Formulas use input ids and variables as names:
- + - * / % **, == != < <= > >=, and, or, not, when(condition, a, b), text in quotes
- min, max, round(x, decimals), floor, ceil, abs, sqrt, log, length, contains(list_or_text, "x"), today(),
  days_between(start, end), random(low, high): whole number, both ends included, only inside "set"
- over entries: count(), count("field", "answer"), total("field"), average("field"), lowest("field"), highest("field")
- inside "set", text needs its own quotes: "'X'"; numbers and true or false can be given as they are
- in text, button labels and table cells, wrap them in braces: "You scored {score} of 5"

Examples:
- {"type": "stat", "label": "Monthly payment", "format": "currency", "currency": "INR", "value": "when(rate == 0,
  amount / (years * 12), amount * (rate / 1200) / (1 - (1 + rate / 1200) ** (-years * 12)))"}
- {"type": "chart", "kind": "bar", "title": "Votes", "group_by": "favourite"}
- {"type": "button", "label": "Paris", "action": "set", "set": {"score": "score + 1", "step": "2"}, "show_if":
  "step == 1"} with variables {"score": 0, "step": 1}
- {"type": "button", "label": "{a1}", "action": "set", "disabled_if": "a1 != ''", "set": {"a1": "turn", "turn":
  "when(turn == 'X', 'O', 'X')"}} with variables {"a1": "", "turn": "X"}

Entries are private to the user. share_app makes a link for others; hidden inputs are never required.
Not possible: images, outside data, passwords, one-time codes and card details. Say so instead of faking them."""
