PhotoReady MCP Tool

Overview
- Turns a phone photo or scan into a file an official form accepts: US and India ID photos, 4 x 6 print
  sheets, exam signatures, exact-size images and PDFs.
- Only crops, straightens, resizes, compresses and replaces a busy background with white; the person is
  never redrawn. Photos that would be rejected are refused with a reason to retake.
- Runs fully inside the container with open-source models (ISNet, MediaPipe Face Landmarker and selfie
  segmenter, all Apache 2.0) plus pymatting (MIT) for soft hair edges. No outside image service is called.

Files
- `tool-data.yaml`: Tool Store listing, functions and the memory and CPU the tool needs.
- `Dockerfile`: image with the dependencies; downloads the three models at build time and checks their
  SHA-256, so a changed file stops the build.
- `.dockerignore`: keeps `.env`, local models, tests and test photos out of the image.
- `server.py`: MCP functions (thin; each one validates input and hands over to the modules below).
- `ARCHITECTURE_INDEX.md`: what each module does. `PROJECT.md`: what the tool must and must not do.
  `PLAN.md`: work done and next steps.
- `prompts/usage.md`: guidance for AIs using the tool.
- `tests/`: pytest suite; fixture photos are public domain (see `tests/fixtures/README.md`).

Runtime
- Streamable HTTP MCP on `MCP_HOST`:`MCP_PORT` at `/mcp` (the image defaults to `0.0.0.0:8080`).
- Needs 2 GB memory and 1 CPU (`runtime_resources` in `tool-data.yaml`): the cutout model alone uses
  about 850 MB and one photo peaks at about 1.3 GB. A 12 MP photo takes about 9 s of CPU.
- The signed-in user comes from the host's request headers (JWT first, then `X-Toolstore-User-Id`);
  files live in that user's Tool Store storage folder and are deleted after 24 hours.
- No secrets are needed beyond what the Tool Store host provides.

Run locally
1. `python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt`
2. Put the three model files in `models/` (URLs and checksums are in the `Dockerfile`), or set
   `PHOTOREADY_MODELS_DIR`.
3. Copy `.env.example` to `.env`; point `TOOLSTORE_API_BASE` at a local backend, never production.
4. `.venv/bin/python server.py`
5. Checks: `.venv/bin/python -m pytest -q tests/` and `.venv/bin/ruff check .`

Package for upload
- From this folder, zip the code only (about 60 KB; the platform's limit is 200 MB unpacked):
  `zip -r ../photoready.zip . -x '.env' '.env.*' '.venv/*' 'models/*' 'quality_check/*' 'tests/*' '*__pycache__/*' '.pytest_cache/*' '.ruff_cache/*'`
- The backend must support `runtime_resources` before publishing, or the tool gets the default 1 GB
  and is stopped when a photo needs more.
