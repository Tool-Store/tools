# Smart UI

See [PROJECT.md](PROJECT.md) for what it does and [ARCHITECTURE_INDEX.md](ARCHITECTURE_INDEX.md) for the code map.

## Run it locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
.venv/bin/python server.py
```

Start the Dev API first, from the backend folder: `PORT=5001 .venv/bin/python -m apps.dev_api.main`. Put the sign-in token of
your local test user in `TOOLSTORE_JWT`; it lasts 24 hours.

The server runs at `http://localhost:8000/mcp`. To see the UI, connect the `basic-host` test page from
[ext-apps](https://github.com/modelcontextprotocol/ext-apps) to that address.

## Change the UI

```bash
cd ui
npm ci
npm run build
```

This rebuilds `ui_dist/index.html`. Restart the server to use it.

## Test

```bash
.venv/bin/python -m pytest
```

## Package it for Tool Store

Build the UI first, then run this from the tool folder:

```bash
rm -f ../smart-ui.zip
zip -r ../smart-ui.zip . -x ".venv/*" "ui/node_modules/*" ".env" "*.db" "*__pycache__*" ".pytest_cache/*" ".ruff_cache/*"
```

Release the backend's `/smart-ui` routes before the tool, because it saves everything through them.
