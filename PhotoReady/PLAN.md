# PLAN.md

## Tool goal

Turn a normal phone photo or scan into a file an official form accepts (US and India), with the
person's face never changed, using only open-source libraries running in the tool's own container.

## Current state

- Phases 1 and 2 done and checked against the local backend; quality round mostly done (see below): 9 MCP functions, 155 unit tests,
  `ruff check` clean. Next: phase 3 (upload link, storage owner check).
- Blur cut-off is set cautiously from measurements; tune it on original full-size camera photos.
- Full pipeline tried on 5 photos (straightening, window face search, ISNet + snap + largest region):
  tilts of 3-12 degrees levelled, 0 person pixels changed, chat-compressed photos correctly flagged as
  too small. Seen: people or plants touching the person in busy backgrounds stay attached; MediaPipe
  misses small faces in tall photos unless square windows are searched (done in `face_detect.py`).
- Model chosen: ISNet (`isnet-general-use`). Compared on 3 real photos (CPU):

  | Model | Time / photo | Peak memory | Result |
  |---|---|---|---|
  | u2net_human_seg | 0.5 s | 1.2 GB | Background blobs left around curly hair |
  | isnet-general-use | 1.2 s | 1.8 GB | Hair close to BiRefNet; small stray bits on busy backgrounds |
  | birefnet-general-lite | 11-15 s | 11.8 GB | No better than ISNet |
  | birefnet-portrait | 21-24 s | 12.4 GB | Best hair; too slow and heavy for the container |

- ISNet's mask peaks at 254 over the face, so values >= 230 are snapped to fully opaque; with that,
  0 person pixels change.
- Eye line at 62% from the bottom (US rule 56-69%) and head at 60% of the height gave correct framing.
- Refusals needed: source smaller than the output, shoulders cut off at the photo edge, more than one
  face, blurry photo. Hats, glasses and expression are left to the AI (`prompts/usage.md`).

## Files

See `ARCHITECTURE_INDEX.md` for every file and what it does.

## Working rules per phase

- Tests first (happy path, failure path, edge cases), confirm they fail, then the smallest code that
  passes them.
- `pytest` and `ruff check` pass before a task is ticked; docs updated in the same change.

## Phases

### Phase 0 - Quality check (scratch environment, no repo code)
- [ ] Confirm each v1 preset from its official page; record URL and check date
- [x] Compare rembg models on real photos: edge quality, time per photo, memory use (ISNet chosen)
- [x] MediaPipe landmarks for chin, crown (top of mask) and eye line; framing checked against the US visa rule
- [x] Minimum source size: the crop area must be at least the output size; smaller sources are refused
- [ ] Full pipeline (ISNet + snap + largest-region cleanup + tilt straightening + blur check) on 1-2
      original full-size camera photos
- Check: side-by-side outputs reviewed; person-pixel check reports 0 changed (done on 3 photos)

### Phase 1 - Tool skeleton, storage and file actions
- [x] `constants.py`, `toolstore_client.py`, `file_store.py`, `conversions.py`, `server.py`
- [x] `list_my_files`, `delete_my_files`, `resize_to_spec`, `compress_pdf`, `photos_to_pdf`
- [x] `image_fit.py`: exact pixels + highest JPEG quality within the KB range (binary search); EXIF
      rotation applied, wide-gamut photos converted to sRGB, all metadata (including GPS) removed;
      upscaling refused
- [x] `pdf_files.py`: shrink a PDF (lossless re-save first, then image re-encoding by quality, then
      resolution); photos merged into one PDF (fit, A4 or Letter)
- [x] 24-hour cleanup of uploads and results whenever files are listed or a result is saved
- [x] Safety: file names limited to `uploads/` and `results/` with plain characters; the JWT is never
      sent to signed storage URLs; files over 15 MB refused before download; image work off the event loop
- [x] Local run: server on localhost:8011 against the local backend (localhost:5000, real storage).
      Over MCP: 2 photos uploaded, listed, resized to 400x400 under 60 KB (no EXIF), upscale refused,
      merged into a 2-page A4 PDF, PDF compressed from 77.5 KB to 24.7 KB, unsafe name refused, all
      files deleted. 8/8 checks passed; test files removed.
- Found in the local run: `compress_pdf` gave up when the first shrink step could not make an image
  smaller (pages already at about quality 85) and blamed "mostly text". Now it stops early only when
  the PDF has no re-encodable images, and each failure gives its real reason. Regression test added.
- Check: 64 unit tests pass (`pytest`), `ruff check` clean
- Check: unit tests per file with fake storage; `ruff check` clean

### Phase 2 - ID photos, print sheet, signatures
- [x] Presets confirmed from official pages (State Department, Passport Seva ICAO guideline, UPSC
      instructions, SSC notice of 1 Dec 2025); PAN dropped (no official digital rule, agencies disagree)
- [x] `presets.py`, `face_detect.py`, `face_frame.py`, `cutout.py`, `id_photo.py`, `signature.py`
- [x] `list_presets`, `make_id_photo`, `make_print_sheet`, `prepare_signature`
- [x] ISNet run directly with onnxruntime (same preprocessing as rembg; rembg and its scipy/numba
      stack not needed)
- [x] Tilt straightening up to 15 degrees; mask keeps only the region containing the face
- [x] Background kept when already plain and light, otherwise replaced with white
- [x] Refusals: no face, people of similar size, head turned, tilted over 15 degrees, blurry, too small,
      shoulders cut off; signature not found; UPSC signature count warning
- [x] Test fixtures: three public-domain NASA portraits (`tests/fixtures/README.md`)
- [x] Local backend run (localhost:5000, real storage) over MCP: presets listed; US visa from a
      public-domain 960 x 1200 portrait tilted 4.4 degrees (600 x 600, 156 KB, head 0.60, eyes 0.625,
      background replaced); US passport print sheet 1800 x 1200 with 6 copies; SSC signature 709 x 236,
      19 KB; group photo and unknown preset refused; all files deleted. 8/8 passed.
- Found in the local run:
  - A tightly cropped portrait was refused as "shoulders cut off". Framing now starts at the target head
    share and, only if the person would run off the photo edge, frames tighter within the preset's range.
  - Straightening kept the canvas size and silently dropped the corners. The canvas now grows, the
    pixels that came from the photo are tracked, and a person running into the rotation fill counts as
    cut off (a corner sliver under 0.1% of the crop is ignored).
  - US print size was written as 51 mm; 2 in is 50.8 mm, so copies were 602 px and only 2 fit on the
    sheet instead of 6. Fixed, with a test through the real presets.
  - Faint mask haze along the straightened photo's old edge showed as a grey streak on the white
    background. Soft mask values are now kept only next to the person.
- Found while building:
  - The group photo had 0 faces found on the whole image and 1 in the first window, so all windows
    are searched and faces counted; a group photo would otherwise have been accepted.
  - People far behind the person counted as a second person; only faces at least 60% of the main
    face's size count now.
  - Edge-strength blur scores depend on photo contrast (a sharp photo scored below a blurred one), so
    the re-blur method (Crete et al.) is used: sharp 0.28-0.57, blurred by 3% of face width 0.68-0.84;
    cut-off 0.72.
  - Head turn measured after straightening: facing the camera 0.01-0.09, slight turn 0.15-0.17,
    angled pose 0.26; cut-off 0.20.
  - A single thin signature on white is under UPSC's 20 KB minimum; the file is padded to it.
- Check: 136 unit tests (including "person pixels unchanged") pass, `ruff check` clean; rendered
  results checked by eye for US visa (head 0.60, eyes 0.62), India passport (head 0.81) and UPSC
  (head 0.76)

### Quality round (before phase 3)
- Test set in `quality_check/` (git-ignored): 45 people photos from Wikimedia Commons categories
  (selfies, passport photographs, sunglasses, children, backlit, low light, profiles, face masks),
  licences checked automatically and listed in `quality_check/sources.md`, plus 6 generated signature
  photos. Results per photo in `quality_check/results/`, overview in `REPORT.md` and `contact_sheet.jpg`.
  Photos not suitable for an office (revealing clothing, weapons, people in bed) were removed.
- Every refusal reviewed by eye: no good photo wrongly refused apart from the open items below.
- [x] Sunglasses and covered eyes refused (darker eye over cheek brightness; bare eyes and clear
      glasses 0.43-0.81, camera over an eye 0.02, dark glasses about 0.2; cut-off 0.35)
- [x] Closed eyes refused (MediaPipe blink score; open eyes 0.01-0.37; cut-off 0.6). No real
      closed-eye photo in the test set yet.
- [x] Signatures: underline no longer counted as a second signature (only tall bands count), shadows
      evened out before finding ink, table and page edges ignored, ink colour kept, real-paper
      fallback padded with the paper's colour
- [x] Clothes lost by the cutout (white shirt on a light wall gave a "floating head"): body below the
      chin is checked; original background kept if light and plain, otherwise refused
- [x] Selfie segmenter cross-check (`cutout.py`): fills in light clothes the cutout doubted, clears
      people behind and objects away from the person. Runs on a square window around the face, padded
      with grey so narrow photos are not distorted.
- [x] People behind the person no longer cause "Found 2 people" after straightening: the one-person
      rule runs on the original photo, then the same face is followed (`rotated_point`)
- Open:
  - Busy background showing through gaps in curly or loose hair leaves a faint tint
  - Someone standing directly behind and overlapping the person can leave a faint trace
  - Tightly cropped photos are refused for the square US formats ("step back")
  - Blur and blink cut-offs to be confirmed on original camera photos and a real closed-eye photo
- Check: 155 unit tests pass, `ruff check` clean; batch run of all test photos reviewed by eye

### Phase 3 - Upload link and page
- [x] Backend (`feature/adity/tool-upload-links`): `apps/dev_api/tool_upload_links/` creates a link with
      the user's JWT (own folder only), and the page reads it and uploads one file at a time with the
      token alone; 15 minutes, 10 files, 15 MB, JPEG/PNG/WebP/HEIC/PDF checked by content; only a hash of
      the token is stored. Files land in `uploads/<name>-<6 hex>.<ext>` in the user's PhotoReady folder.
      The upload goes through the backend, so no bucket CORS change is needed.
- [x] Backend: `/tool-storage` and `/tool-user-data` refuse another user's files and records
      (`core/auth/ownership.py`); listing all users of a tool needs the tool's developer or an admin
- [x] Webapp (`feature/adity/tool-upload-links-ui`): public `/upload/{token}` page (not indexed, no
      referrer), per-file progress, every link and file state handled
- [x] `get_upload_link` in the tool (`toolstore_client.create_upload_link`, `FileStore.upload_link`):
      returns the link plus the next step for the AI (call `list_my_files` when the user is done)
- [x] Live check (2026-12-04, laptop browser, local backend and Webapp): `get_upload_link` over MCP →
      upload page → `uploads/passss-76d383.jpg` listed by `list_my_files` → `make_id_photo` refused it
      as too small (26 KB, head 390 px of the 600 px needed) with the retake message; a 960 x 1200 portrait
      uploaded through the same link → US visa 600 x 600, 149 KB, head 0.60, eyes 0.625, straightened
      4.4 degrees, background replaced; `make_print_sheet` → 1800 x 1200 at 300 dpi with 6 copies.
      Found and fixed on the backend: `upload_file` never set the content type, so storage refused photos.
- [x] Review fixes: backend refuses names with "/" or ".." in storage paths (a tool slug like
      `photoready/victim/uploads` reached another user's folder) and makes links only for published tools;
      user-facing errors say AiToolStore; the server test's fake files are dated with the real clock (a fixed
      date made `test_list_and_delete` fail once a day had passed)
- [ ] Local link testing now needs a published `tools` record for PhotoReady in the dev database
- [ ] Upload from a phone (needs the laptop's LAN address in the local settings)
- Check: 97 backend Dev API tests (ownership, upload links, storage content type), Webapp `tsc`/`eslint`/`next build` clean,
  159 PhotoReady tests, `ruff check` clean

### Quality round 2 - make photo results solid before dev
Stage 1 runs locally; nothing is published until A-C are done.
- A. Busy backgrounds (faint tint between curly or loose hair, traces of a person standing behind)
  - [x] A1. Focused test set in `quality_check/` (office-safe): curly or loose hair in front of trees,
        cafes, crowds; a person standing right behind
        - 15 new photos in `quality_check/busy/` (licences in `sources.md`) plus the earlier selfies and
          real phone photos; 19 of them pass the pose and one-person checks and are measured
  - [x] A2. Measure the problem with numbers so fixes can be compared: background colour left inside
        the hair area, leftover pieces not joined to the person; baseline recorded
        - tint: background-coloured soft pixels in the head zone, weighted by visibility and distance
          from white, per 1000 head pixels; loose: mask not joined to the face; bridge: mask joined
          only through a thin neck (both per 1000 crop pixels)
        - Baseline (`quality_check/busy_measure/baseline.csv`): tint 0.4-12.0, worst on real phone
          photos (8.0, 9.4, 12.0 against a mirror frame, plants and a dark wall); stock portraits 1.5-4.3;
          loose at most 0.2 and bridge 0 everywhere, so the existing clean-up already removes stray
          shapes. Fixes target tint first
        - Close-ups match the numbers: grey haze or green tint beside loose hair; light-wall rims are
          invisible and score low
  - [x] A3. Try one fix at a time, measured on the set: colour clean-up of soft hair-edge pixels (solid
        person pixels untouched); cutting shapes joined to the person only by a thin bridge; the
        BiRefNet portrait model on a small crop around the hair only (time and memory measured)
        - Blur fusion colour clean-up (Forte and Pitie, 2021): tint down on every photo, most by 40-75%
        - Fading see-through mask far from the solid person: ghost patches gone (haze 2.2-2.9 to 0),
          no change on other photos
        - Colour trim in the hair zone: dropped, mixed numbers and a ragged look
        - BiRefNet: dropped; phase 0 outputs keep the same patch above curly hair as ISNet, and the
          selfie segmenter's hair class covers it too, so a bigger model would not fix it
        - Thin-bridge cutting: not needed, bridge was 0 everywhere
  - [x] A4. Keep the best, with tests, and the "person pixels unchanged" check still passing
        - `edge_colour.py` (blur fusion, used only when the background is replaced) and
          `cutout.fade_far_soft_edges`; 3 new tests, 162 pass
        - Shipped code: tint before -> after 12.0 -> 3.9, 9.4 -> 4.5, 8.0 -> 4.1 on the worst phone
          photos, every photo lower, haze 0; full quality set gives the same results and the same
          average time (0.87 s)
        - Blurred leaves directly behind curly hair can be marked solid by every model and stay as a
          pale patch. The photo is still made, with a warning asking for a plain wall:
          `cutout.background_in_hair` vs `MAX_BACKGROUND_IN_HAIR` (0.23), passed to the AI in
          `warnings`. Only the leafy-curls photo is flagged (0.28); a cap against snow scored 0.18 and
          all others 0.00-0.10. One real case so far, so the cut-off is re-checked in C3
- B. Tight selfies refused for the square US formats
  - [x] B1. Count refusals on real selfies; try extending a plain background beside the shoulders
        instead of refusing; side-by-side results for a decision
        - At the tightest allowed framing 4 of 23 usable photos are refused for the US formats, 1 for
          India; three are shoulders or the straightening corner, one is the top of the head
        - Filling the missing strip was tried: white fill leaves straight cut lines, extending the
          edge leaves streaks; both look edited, so the refusal stays (decided)
        - Clearer messages instead: the shoulders message names the format and says to hold the phone
          further away or ask someone; hair touching the top of the photo or the straightening fill
          (`face_frame.head_cut_off`) now says the top of the head is cut off
- C. Check thresholds (blur, closed eyes, head turn, dark glasses)
  - [ ] C1. Original camera photos through the upload link: sharp, slightly blurry, eyes closed,
        glasses, sunglasses, low light
  - [ ] C2. Re-measure and set the cut-offs in `constants.py`, with the measurements in the comments
  - [ ] C3. Rerun the full test set plus the new photos: no wrong refusals, no bad photos accepted
- Then: phase 4 (packaging, deployment checks, publish to dev), then testing through ChatGPT, Claude and
  other AI apps with many photos, logging every result; each problem gets a test, a fix and a re-check.

### Phase 4 - Package and publish to dev
- [x] `tool-data.yaml`, `Dockerfile` (models baked in), `requirements.txt`, `.env.example`,
      `README.md`, `prompts/usage.md`
      - The platform builds the image from the uploaded zip (Cloud Build), runs it on Kubernetes with
        streamable HTTP on port 8080 at `/mcp`, and caps uploads at 200 MB unpacked, so the Dockerfile
        downloads the three models at build time and checks their SHA-256 (the segmenter URL pinned to
        version 1 instead of `latest`); the zip is about 60 KB
      - `.dockerignore` keeps `.env`, local models, tests and test photos out of the image; the image
        runs as a non-root user
      - `tool-data.yaml` functions and parameters checked against the server's own schemas (all match)
- [x] Container memory check (model size and peak use)
      - Default tool limit is 1 GB memory and half a CPU, with 45 s per call. Measured: the cutout
        model alone about 850 MB; one 12 MP photo peaked at 2.1 GB and used 63 s of CPU
      - Fixed in the tool: no onnxruntime memory pool and one thread (ISNet 19 s -> 3 s of CPU), hair
        check on a scaled copy (35 s -> under 0.4 s, same scores). Now about 1.3 GB and 9 s of CPU
      - Still over 1 GB, so the backend now lets a tool ask for up to 2 GB and 1 CPU
        (`runtime_resources`); PhotoReady asks for both. That backend change must be deployed first
- [ ] Publish from the dev console; end-to-end run from ChatGPT and Claude
      - 1.0.0 on dev: uploads failed because dev's `TOOL_DATA_STORAGE_BUCKET` named a bucket that does
        not exist (fixed in dev's environment), then every photo failed with `libEGL.so.1` missing:
        MediaPipe also needs `libegl1` and `libgles2`, which the laptop had but the slim image did not
      - 1.0.1 on dev: real 12 MP OnePlus photos (2600x4624) peaked at 2.48 GB and the container was
        killed at 2 GB (the 1.3 GB above was measured on smaller test photos). A clear photo of a boy
        with dark eyes narrowed by a smile was refused as "eyes covered" (0.333 against 0.35)
      - 1.0.2: photos are worked on at 3000 px at most (`MAX_WORKING_SIDE`; same photo now 1.37 GB,
        6 s), and image work runs one job at a time so an AI retry waits instead of doubling memory.
        Eyes: below 0.28 refused, 0.28-0.35 accepted with a "remove tinted glasses" warning (bare eyes
        0.315 and up, covered 0.02-0.26, light tinted sunglasses 0.31). Quality set: same accept or
        refuse decision on all 90 photo runs; the boy's photo now gives a clean US visa photo
      - 1.0.2 on dev: the photo worked; ChatGPT appended `utm_source=chatgpt.com` to the signed download
        link, which breaks its signature (see "Short download links" below). The result still showed
        pink wall above and beside the hair, a grey bin through loose hair and cables by the shoulder:
        the cutout marked a band of wall as solid hair, so the soft-pixel fixes never reached it
      - 1.0.3: photos whose hair check scores above `TIDY_HAIR_FROM` (0.15) get their outline tidied
        (`cutout.tidy_hair_edge`, `cutout.tidy_shoulders`): above the ears, wall-coloured edge pixels,
        flyaway strands and a thin solid band are trimmed and the edge softened; down to the chin,
        see-through fringe beyond a hair's width fades; below the chin, thin strips and see-through
        clutter go. The face oval is never trimmed and mask is only ever removed. Tried first and
        dropped: trimming every photo (blonde hair notched, curls looked cut), colour-only removal
        (notched an ear), a guided filter (blurred, left the pink). The pink-wall photo now comes out
        clean in US and India formats at 1.32 GB and 6-9 s; every other test photo scores 0.08 or
        less and is unchanged; quality set gives the same accept or refuse on all 90 runs
      - 1.0.4: results hand out the short download link (see "Short download links" below)
      - 1.0.4 on dev: a selfie on a light grey wall kept a grey haze around dark hair (hair check
        0.054, so the tidy never ran) and a white wedge beside the shoulder from straightening 3.4
        degrees. The fill check measured area, so a long thin cut passed (0.0003 of the crop)
      - 1.0.5: the tidy also runs when the hair stands out from the wall (`cutout.hair_wall_contrast`
        >= `TIDY_HAIR_CONTRAST_FROM`, 200): dark hair on light walls measured 230-400 and came out
        without haze or notches; fair hair close to the wall (10-66) is left alone. The person counts
        as cut by straightening fill when the contact runs along more than 5% of the crop and the fill
        beside it is wider than 2%. Then, up to `MAX_KEPT_TILT_DEGREES` (5), the photo is framed
        unrotated instead of refused. All photos in all 6 formats against 1.0.4: 26 of 468 runs
        changed. The 3 dev uploads are now unrotated with no wedge; 3 stock selfies (tilts 2.1, 9.6
        and 11 degrees) whose 1.0.4 results showed a white cut are refused with the step-back
        message; one dev photo that only just passed India (817 px for 810) is now 802 px, as the
        trimmed loose hair lowers the measured top of the head
      - 1.0.5 on dev: long, tied-up and short dark hair on light walls came out looking cut out: loose
        strands chopped into floating dashes, white specks inside shiny hair, jagged bun and side hair, a
        hard sticker-like outline, and a small step where long hair passed the chin. All three ran the
        contrast tidy; a keep-or-drop decision per pixel always looks scissor-cut. Without the tidy the
        grey haze came back, so neither was acceptable
      - 1.0.6: the head outline is worked out by alpha matting (`hair_matte.matte_hair`, pymatting's
        closed-form matting, MIT, the method rembg uses for hair). The tidy now only picks the sure-hair
        core; a band of 3% of face width around it is decided from the photo's own colours, on a copy of
        at most 900 px, so strands stay soft and the wall between them goes. It runs on every photo, down
        to the chin; clothes keep the cutout's outline (matting there blurred a shirt into the wall).
        Solid face pixels never change. The shoulder tidy eases in over 15% of face width below the
        chin, which removed the step. The contrast gate and `TIDY_HAIR_FROM` are gone. The 5 dev photos:
        natural strands, no pink patch, no grey haze, no dashes or step; 5-12 s, 1.6 GB peak. Known
        leftover: a faint cable shape beside one neck, inside the eased band. pymatting compiles with
        numba on first import (27 s cold), so the image warms its cache at build time
      - A local Docker build was not possible on this network, so each release is checked on dev
- Check: real photo -> US visa file (600x600, <= 240 KB, white, no halo) through Tool Store

## Later (not in v1)

### Direct photo handoff (no upload page where the AI app allows it)
- Goal: where the AI app can pass the user's photo on by itself, the user just attaches or names the
  photo; everywhere else the upload link stays the way in.
- Which apps can and cannot:
  - ChatGPT: can, through the Apps SDK file inputs (`openai/fileParams`): the tool declares a file
    input and ChatGPT passes the attached file as a temporary download URL
  - Desktop agents that run commands (Claude Code, Cursor, Claude Desktop with file access): can upload
    a file from the user's computer themselves
  - Claude.ai chat, mobile apps and other chat apps: cannot; they never hand files to outside tools, so
    the upload link remains
- Part A, desktop agents:
  - [ ] Backend: new setting `DEV_API_PUBLIC_URL` (the Dev API's public address); `POST /tool-upload-links`
        also returns `api_upload_url` (`DEV_API_PUBLIC_URL` + `/v1/tool-upload-links/{token}/files`), left
        out when the setting is not set so nothing breaks before deployment config has it
  - [ ] Deployment config: set `DEV_API_PUBLIC_URL` per environment (local `http://127.0.0.1:5000/dev_api`,
        dev k8s `https://dev-api.thetoolstore.ai`); a deployment change, done by whoever manages deployments
  - [ ] PhotoReady: `get_upload_link` passes `api_upload_url` on; the next step tells an AI that can run
        commands and has the photo as a local file to upload it itself (one file per request, form field
        `file`) instead of asking the user to open the page
  - Check: Claude Code uploads a local photo through `api_upload_url` and runs `make_id_photo` without the
    user opening a page; without the setting the field is absent and the page flow still works
- Part B, ChatGPT direct attach:
  - [ ] Research first: current Apps SDK reference for file inputs (exact `_meta` shape on the tool
        definition, what ChatGPT sends: download URL, file id, size and type, how long the URL works,
        whether it is the original file or a resized copy); sources found so far disagree
  - [ ] MCP API: let the tool definition's `_meta` file declaration through to ChatGPT (today tool
        definitions and results are reduced to plain fields); scoped so other clients see no change
  - [ ] PhotoReady: optional file input on `make_id_photo`, `make_print_sheet`, `prepare_signature`,
        `resize_to_spec`, `compress_pdf`; the tool downloads the file from the URL ChatGPT gives (same 15 MB
        limit and content checks as the upload link), stores it in `uploads/` and carries on as today
  - [ ] Safety: only download from the URL in the declared file input; never follow other URLs from the
        AI; refuse if the download is not an accepted image or PDF
  - Check: in ChatGPT, attach a photo and ask for a US visa photo; result made with no link opened; the
    same request from Claude still offers the upload link
- Plan-before-code for each part (backend and MCP API changes) is shared for approval before work starts.

### Short download links
- [x] ChatGPT adds `utm_source=chatgpt.com` to links it shows, which broke the signed storage link. Results
  now hand the AI a short Dev API link (`POST /tool-download-links`) that signs a fresh storage URL when
  opened and ignores extra tags; it works for 24 hours, the same as the file (1.0.4)
- [x] Head-turn refusal now says to turn the face, not just the eyes, towards the camera (1.0.4)

### Other
- Aadhaar masking, name and date printed on exam photos

### Clear answers for every request
- [x] `compress_pdf`: a password-locked PDF gets "locked with a password" instead of a raw error; a PDF
  already under the limit says it was not changed, and every result shows `original_kb`
- [x] `photos_to_pdf` also takes PDFs (merges them; PDF pages keep their size); an unreadable file is
  named in the error
- [x] `delete_my_files` refuses a file name that does not exist instead of reporting it deleted;
  `list_my_files` and `delete_my_files` with no files tell the AI to send an upload link
- [x] `resize_to_spec`: `width_px` and `height_px` optional (keep the photo's size or shape, for "compress
  my photo" and HEIC to JPG); crop centred on the face when there is one, so a tall photo keeps the head;
  result says it is a plain resize with no face or background check
- [x] `prompts/usage.md`: what PhotoReady cannot do (retouching, colour backgrounds, text on photos, live
  photo forms such as SSC, PDF to images)
- Not added: an SSC photo preset. SSC takes a live photo on its own site and only uploads the signature
  (SSC application notices, checked 2026-12-22)

### Signature cleanup
- [x] Always on white: a file under the form's minimum KB is padded (JPEG comment) instead of falling
      back to the raw paper photo
- [x] Stray marks far from the signature ignored, so one dot no longer shrinks the crop
- [x] Dust size based on the pen's stroke width, so dots over letters and small strokes stay
- [x] Ruled lines (3 or more page-wide lines) removed before finding ink, strokes across them rejoined
- [x] Small signatures enlarged up to 3x; smaller than that is refused with "too small in the photo"
- [x] Only ink on the sheet of paper is kept: a patterned cloth or table around it is no longer counted
      as a second signature (paper found on a 1/16 copy of the raw photo, when a thick background
      touches the photo edge)
- Check: 205 unit tests pass, `ruff check` clean; before/after compared on `quality_check/inputs` and
  generated photos (stray dot, i-dot, dark ruled lines, small and chat-app signatures)
- [x] Ink written over ruled lines is kept. Removing a line used to erase all ink on it (and 3 px
      around it) and only rejoined upright strokes, so shallow strokes and strokes along a line were
      lost, and lines thicker than about 15 px broke every stroke. Now a pixel on the line that is
      clearly darker than the line (read at its 75th percentile) stays as ink; if half the line looks
      like ink, or a kept piece spans half the photo, the line is treated as line. The rejoin reach
      grows with the line's thickness
- Check: 210 unit tests pass, `ruff check` clean; 48 generated pages (4 inks x 4 line colours x 3
  widths, blurred, noisy, JPEG): ink on lines kept went from 7-12% to 91-100% for dark ink on
  light or grey lines, no case worse than before and no line left behind. Blue ink on dark lines
  is still lost, as the two are equally dark
- [x] Used notebook pages (checked on 3 real phone photos, red pen on black-ruled paper):
  - Ink is also kept where it differs from the line in colour (Lab a*, b*), so red or blue ink lying
    along a darker black line stays; this also fixed blue ink on dark lines
  - The margin is removed like a ruled line, on the photo turned on its side (one line is enough);
    before, a signature crossing it was joined to the photo edge and dropped
  - Lines are found with a tilt allowance that grows with the photo (3.5% of a piece) and with short
    gaps closed, so a bowed margin and dashed lines in shade are found
  - A darker part of the photo counts as a table or cloth only below 60% of the paper's brightness
    (tables measure about 0.3, shade on the page 0.7-0.9); before, shade on the lower half of a page
    with a scribble at its edge was dropped as "off the paper", signature included
  - Small marks near the signature are kept only if drawn with the same pen: at least 70% as dark as
    the main stroke and within the ink colour distance, so pencil, dirt and dust specks are left out
  - Marks count as the signature's body only from 25% of the main stroke's area (was 10%), so a
    doodle elsewhere on the page no longer stretches the crop
- Check: 215 unit tests pass, `ruff check` clean; the 3 real photos compared old vs new (one had the
  signature dropped for pencil doodles, two had strokes cut at every line; now all three are clean);
  the 48 generated pages now keep 80-100% of ink on lines in every case, none worse, no line left
- [x] Red or blue pens: only pixels leaning at least 40% towards the pen's colour are kept, so black line
      bits, grey smudges and dust stuck to the strokes are left out. Line pixels inside a stroke (pen
      ink on both sides within 0.2% of the photo) are repainted with the average colour of the ink
      around them instead of being cut, so strokes crossing a black line stay whole
- [x] Same-pen check for red or blue pens uses the colour's direction: a mark must keep 40% of the pen's
      colour and lean at most 8 (Lab a*, b*) off the line from grey to it. Ink paled by the paper stays
      on that line; a pink margin (measured 12 off) does not. Black pens keep the plain distance rule
- [x] The rejoin reach across an erased line goes back to the line's thickness; tying it to the
      larger tilt allowance filled line pieces between nearby strokes
- [x] A stroke crossing a line is kept whole where the dark run across the line is over twice the line's
      own thickness, even where ink and line blend to an in-between colour (red over a pink margin)
- [x] Red or blue pens, per pixel: at least 60% of the pen's colour (black line at a stroke's edge carries
      about half), at most 12 sideways off its colour line, and no darker than the pen's darkest tenth
      plus the line margin; failing pixels inside a stroke (pen ink on both sides within 0.3% of the
      photo) are repainted, the rest dropped. Pixels just outside the strokes that are not the pen's
      colour turn white, so the soft edge no longer copies black line beside a stroke
- Check: 220 unit tests pass, `ruff check` clean; 3 real photos: photo 1 and 2 clean and unbroken,
  photo 3 keeps 2-3 small breaks where its oval runs along a line; 48 generated pages keep 80-100% of
  ink on lines (none lower than before); black-ink pages keep up to 42 px of line slivers at the edge
  of steep strokes crossing thick lines (was none); about 1.2-1.4 s per 12 MP photo (was 0.7-0.8 s; work limited to the line strips, the ink and the signature box)

## Risks

- Edge quality on busy backgrounds: ISNet can leave small stray bits; largest-region cleanup handles
  most, and the AI is told to suggest a plain wall.
- Form rules change: presets carry a last-checked date and source URL.
- Upload step adds friction until direct file attach is available.
