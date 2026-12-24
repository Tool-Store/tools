# PROJECT.md (Tool Definition)

PhotoReady is an MCP tool that turns a normal phone photo or scan into a file an official form
accepts: ID photos, exam signatures and PDFs at the exact pixel size, file size and background the
form asks for. The person in the photo is never redrawn or retouched.

AI image editors redraw the whole picture, so the face changes slightly, which ID photos do not
allow. PhotoReady only crops, resizes and compresses, and replaces the background with white only
when it is not already plain and light (official rules ask for unaltered photos, so the background
is left alone whenever it can be). Every pixel of the person stays the original pixel.

All processing runs inside the tool's own container with open-source Python libraries. No
third-party or paid image API is called.

## It should

- Give the user a one-time upload link for photos and PDFs (phone or computer).
- Make ID photos for a named form: face centred, head sized and eyes placed to the form's rule,
  plain light background (kept if already plain, otherwise replaced with white), exact pixels, file
  size within the form's KB range.
- Straighten a slightly tilted head (up to 15 degrees) by rotating the whole photo so the eyes are level.
- Refuse, with a clear retake message, photos that are too small, blurry, tilted too far, show a
  turned head, have closed eyes or eyes hidden or covered (sunglasses, a hand, a phone), have the
  shoulders cut off at the edge, show clothes that blend into a busy background, or show no face or
  more than one person of similar size (small faces far behind are ignored and removed with the
  background).
- Never produce a photo with the clothes missing: if the cutout loses them (e.g. a white shirt on a
  light wall), the original background is kept when it is light and plain, otherwise the photo is
  refused.
- Lay out copies of an ID photo on a 4x6 sheet for cheap printing.
- Find, crop and clean a signature photographed on paper; for UPSC, count the three signatures and
  warn if the count is wrong. The result is always on white; a file under the form's minimum KB is
  padded to it without changing the picture.
- Resize any image to custom pixels and KB range for forms not in the presets, keeping a face whole when
  cropping; with no pixels given, only compress or convert it (e.g. HEIC to JPG) at its own size.
- Compress a PDF under a size limit and merge photos and PDFs into one PDF.
- Say plainly what happened: no files, already under the size limit, which file failed, locked PDFs.
- List, and let the user delete, their files at any time.

## It should not

- Change the face or body in any way (no smoothing, sharpening, relighting, beautifying or AI
  generation). Straightening rotates the whole photo; it never edits the face.
- Promise acceptance. Results say the issuing office makes the final decision.
- Call any outside image or AI API, or send files anywhere except Tool Store storage.
- Keep files longer than needed: uploads and results are deleted after 24 hours (sooner if the user
  asks). Uploads are kept that long so one photo can serve several forms.
- Enlarge photos that are too small for the form; it asks for a better photo instead.

## MCP functions (v1)

Files
- `get_upload_link` - One-time link (15 minutes, up to 10 files, 15 MB each) the user opens on any
  device to upload photos or PDFs; files land in their `uploads/` folder.
- `list_my_files` - Uploaded and finished files with size and age.
- `delete_my_files` - Delete one file or all of them now.

Forms
- `list_presets` - Supported forms and their rules, optionally for one country.

Photos
- `make_id_photo` - ID photo for a preset (e.g. `us_visa`, `us_passport`, `in_passport`).
- `make_print_sheet` - Copies of an ID photo on a 4x6 sheet.
- `prepare_signature` - Signature cropped, cleaned and sized for a preset.
- `resize_to_spec` - Any image to given pixels (optional) and KB range.

PDFs
- `compress_pdf` - PDF under a size limit.
- `photos_to_pdf` - Photos and PDFs merged into one PDF, in the given order.

## Presets (v1)

Every number comes from the official page linked in `presets.py` (checked 2026-12-04).

| Preset | Rules |
|---|---|
| `us_passport` | 2 x 2 in print, head 1-1 3/8 in (50-69%), eyes 56-69% up |
| `us_passport_online` | 54 KB-10 MB; no pixel size published (1200 x 1200 used) |
| `us_visa`, `us_dv_lottery` | 600 x 600, up to 240 KB, head 50-69%, eyes 56-69% up |
| `in_passport` | 630 x 810, white, face 80-85% of the photo (35 x 45 mm print) |
| `in_upsc_photo` | 20-200 KB, white, face at least 75% (600 x 600 used) |
| `in_upsc_signature` | Three signatures one below the other, 350-500 px, 20-100 KB |
| `in_ssc_signature` | About 6.0 x 2.0 cm (709 x 236 at 300 dpi), 10-20 KB |

- Not in v1: PAN. The official PAN pages give only paper sizes and the two PAN agencies disagree, so
  there is no confirmed digital rule to build to. SSC photos are taken live on the SSC portal.
- India's "face covers 80-85% / 75%" is read as head height (chin to top of head) over photo height,
  at the lower end of each range.

## Technical stack

- Python 3.12, MCP Python SDK
- Three local models, all Apache 2.0, none generative (they only label pixels):
  - ISNet (`isnet-general-use.onnx`, run with onnxruntime): fine person outline
  - MediaPipe Face Landmarker (`face_landmarker.task`): face points, blink scores
  - MediaPipe multi-class selfie segmenter (`selfie_multiclass_256x256.tflite`): cross-check of what
    is the person (fills in light clothes, clears people behind and objects away from the person)
- pymatting (MIT): closed-form alpha matting of the hair edge, no model, works from the photo's colours
- OpenCV (masks, blur score), Pillow + pillow-heif (resize, compress, iPhone photos),
  img2pdf + pikepdf (PDFs)
- Model files live in `models/` (not committed) and are baked into the image at build time;
  nothing is downloaded at runtime, and a missing model fails with a clear error
- Tool Store Developer API storage for uploads and results (presigned links)

## Constraints

- Never log images, face data or file contents.
- Download links are short AiToolStore links that work for 24 hours (until the file is deleted); upload links are single use and expire after 15 minutes.
- Upload limits: images (JPEG, PNG, HEIC) and PDF only, 15 MB per file, 10 files per link.
- Uploads go through the Tool Store upload page and backend (`/dev_api/v1/tool-upload-links`); chat apps
  cannot pass files to the tool directly.
- Local testing points `TOOLSTORE_API_BASE` at the local backend, never the production API.
