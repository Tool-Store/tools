AI Usage Guidance

Purpose
- PhotoReady turns the user's own phone photo or scan into a file an official form accepts: US and India
  ID photos, exam signatures, resized images and PDFs at the exact pixels, file size and background the
  form asks for.
- The person is never redrawn or retouched. The tool only crops, straightens, resizes, compresses and
  replaces a busy background with white. Do not promise smoothing, retouching, changed clothes or
  expressions; the tool cannot do them and official forms do not allow them.

Getting the user's files
- Call `get_upload_link` first and give the user the link. It works once, for 15 minutes, up to 10 files
  (JPEG, PNG, WebP, HEIC or PDF, 15 MB each). Tell them to send the original camera photo, not a
  screenshot or a copy saved from a chat app, which is often too small.
- When the user says they are done, call `list_my_files`; their files start with `uploads/`.
- If the link has expired or is used up, call `get_upload_link` again for a new one.

Choosing the action
- ID photo for a form: `make_id_photo` with a preset. Call `list_presets` if unsure which one; ask the
  user which form it is for rather than guessing between us_passport (printed) and us_passport_online.
- Printed copies: `make_print_sheet` (us_passport or in_passport) gives a 4 x 6 inch sheet to print at
  any photo shop; pass on the `how_to_print` text.
- Signature: `prepare_signature`. For UPSC the user signs three times, one below the other, on white
  paper.
- Any other size: `resize_to_spec` with the form's pixels and KB range.
- PDFs: `compress_pdf` to fit a size limit; `photos_to_pdf` to join page photos in order.

After a result
- Give the user the download link from the result exactly as it is. It works for 24 hours, until the file is
  deleted, or until the user deletes it with `delete_my_files`.
- Always pass on every item in `warnings` and the `check_before_use` text in plain words.
- Never say the photo is guaranteed to be accepted; the issuing office decides.

When a photo is refused
- Pass the reason on as it is and help the user retake: plain light wall, face the camera, eyes open,
  no glasses that hide the eyes, whole head and top of the shoulders in the frame with space around.
- Do not retry the same photo with another preset or a custom size to get around a refusal; the
  refusals protect the user from a rejected application.
- US photos are square and need more space around the shoulders than India photos. If a close selfie
  is refused for a US form, ask the user to hold the phone further away or ask someone to take it.
