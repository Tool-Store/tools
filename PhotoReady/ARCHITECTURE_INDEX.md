# ARCHITECTURE_INDEX.md (Tool Architecture Map)

Files are added phase by phase (see PLAN.md); this map is updated whenever a file is added or
renamed.

## Tool tree

```text
.
├─ server.py             # MCP functions only: validate input, call the owning file, return
├─ constants.py          # Env names, limits, storage layout, photo check thresholds, model file lookup
├─ presets.py            # Official form rules per preset (pixels, KB, head and eye ranges, print size, source URL)
├─ toolstore_client.py   # Current user identity + Tool Store calls: storage (upload/download, list, delete), upload and download links
├─ file_store.py         # User files: safe names, read, save result + link, list, delete, 24 h cleanup
├─ conversions.py        # Every file action: read file -> convert in a worker thread -> save result -> report
├─ image_fit.py          # Safe decode (HEIC, rotation, sRGB, no metadata) + pixels (crop kept around a face) + JPEG quality search for a KB range
├─ pdf_files.py          # Merge photos and PDFs into one PDF; shrink a PDF (lossless first, then image re-encoding)
├─ face_detect.py        # MediaPipe face points (window search for small faces), one-person rule, blink, eye shade, blur
├─ face_frame.py         # Tilt, head turn, top of head, crop box for a preset, "person cut off at photo edge or by straightening fill" (pure)
├─ cutout.py             # ISNet outline + selfie segmenter cross-check (fills light clothes, clears what is not the person), fades ghost patches, trims wall from the hair core, tidies the shoulder outline
├─ hair_matte.py         # alpha matting (pymatting) of the head outline: soft strands kept, wall between them removed, face kept solid
├─ edge_colour.py        # takes the old background's colour out of see-through hair edges before they go on white
├─ id_photo.py           # ID photo pipeline (straighten -> checks -> mask -> frame -> fit) and 4x6 print sheets
├─ signature.py          # Find ink, drop ruled/margin lines and other-pen marks, crop, paper to white, size; UPSC line count
├─ models/               # Model files, not committed: isnet-general-use.onnx, face_landmarker.task,
│                        #   selfie_multiclass_256x256.tflite (the image downloads them, see Dockerfile)
├─ prompts/usage.md      # Guidance for AIs: upload flow, which function, pass on warnings, never work around refusals
├─ tests/                # One test_<file>.py per code file; fake storage + generated images in conftest.py;
│  └─ fixtures/          # Public-domain NASA portraits (sources and licences in fixtures/README.md)
├─ tool-data.yaml        # Tool Store listing, functions, runtime_resources (2 GB, 1 CPU)
├─ icon.png              # Catalog logo (512 x 512); the Tool Store publishes it from the upload zip
├─ Dockerfile            # Python 3.12 slim + libGL; models downloaded at build and SHA-256 checked; non-root
├─ .dockerignore         # Keeps .env, models/, tests/, quality_check/ out of the image
├─ README.md             # Overview, runtime needs, local run, packaging the upload zip
├─ requirements.txt      # Pinned direct dependencies
├─ .env.example          # Local settings (local backend URL)
├─ .gitignore            # models/, quality_check/ (local test photos and results, never committed)
└─ PROJECT.md / PLAN.md / ARCHITECTURE_INDEX.md
```

## Request flow

1. AI client -> `server.py` function -> preset or input checked -> current user from Tool Store
   headers (`.env` locally).
2. `conversions.py` reads the file through `file_store.py` and runs the work in a worker thread, one job at a
   time so two big photos never share the tool's memory.
3. ID photo: `id_photo.py` -> `face_detect.py` (find face, straighten, blur) -> `face_frame.py`
   (tilt, turn, crop box from `presets.py`) -> `cutout.py` (mask) -> `hair_matte.py` (head outline)
   -> frame (`edge_colour.py` on hair edges when the background is replaced) -> `image_fit.py`
   (exact pixels and KB).
4. `file_store.py` saves the result and returns a short 24-hour download link; files older than 24 hours
   are deleted whenever files are listed or a result is saved.

Getting files in: `get_upload_link` -> `toolstore_client.create_upload_link` -> backend
`POST /dev_api/v1/tool-upload-links` (user's JWT, own folder only) -> the user opens the Tool Store
`/upload/{token}` page on any device -> each file goes through the backend into `uploads/` of the user's
PhotoReady folder -> `list_my_files` shows it.

## Ownership boundaries

- Only `file_store.py` reads or writes storage, through `toolstore_client.py`.
- Only `cutout.py` loads the cutout and segmenter models and only `face_detect.py` loads the face model, each once
  per process. Model files are found through `constants.model_path`, which never downloads.
- `presets.py`, `face_frame.py`, `image_fit.py`, `pdf_files.py` and `signature.py` are pure (no
  network or storage).
- Image and PDF work runs in a worker thread so one large file never blocks other users' calls; the
  face landmarker is guarded by a lock because it is not thread-safe.
- File names from the AI are checked against `uploads/` or `results/` plus a plain-character pattern
  before any storage call. The user's JWT is only sent to the Tool Store API, never to signed URLs.
- Person pixels are never modified: the mask only decides which pixels are the person, and wherever
  it is solid the original pixels are copied unchanged (tested). The background is replaced only when
  it is not already plain and light. The only geometric change is a whole-photo rotation to level
  the eyes.
- `server.py` holds no business logic.

## Where changes belong

- New form -> one entry in `presets.py`, with its official source URL.
- Thresholds (blur, turn, tilt, plain background) -> `constants.py`, with the measurements behind them.
- New output type -> its own role file + a method in `conversions.py` + registration in `server.py`.
- Size or compression rules -> `image_fit.py`.

## Dependencies

- External: Tool Store Developer API (storage) only.
- Runtime: `mcp`, `httpx`, `anyio`, `pillow`, `pillow-heif`, `img2pdf`, `pikepdf`, `numpy`,
  `onnxruntime`, `mediapipe`, `opencv-contrib-python` (brought by mediapipe; needs `libGL` in the
  container). Pinned in `requirements.txt`.
- Local development: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest ruff`,
  put the three model files in `models/` (or set `PHOTOREADY_MODELS_DIR`), then
  `.venv/bin/python -m pytest -q tests/` and `.venv/bin/ruff check .`.
