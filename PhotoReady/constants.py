"""Fixed values for PhotoReady: env settings, limits, storage layout, timeouts and photo checks."""

import os
from pathlib import Path

HTTP_TIMEOUT_SECONDS = 20.0
# Moving a large photo or PDF to or from storage takes longer than a JSON call.
FILE_TRANSFER_TIMEOUT_SECONDS = 60.0

MAX_INPUT_BYTES = 15 * 1024 * 1024
# Guards against small files that decode into huge images (decompression bombs).
MAX_IMAGE_PIXELS = 60_000_000
MIN_SIDE_PX = 50
MAX_SIDE_PX = 5000
MIN_TARGET_KB = 5
MAX_TARGET_KB = 10_000
MAX_PDF_PAGES = 20
# A4 at 300 dpi; larger page photos only add file size, not readability.
MAX_PDF_PAGE_SIDE_PX = 3508

UPLOADS_PREFIX = "uploads/"
RESULTS_PREFIX = "results/"
FILE_LIFETIME_HOURS = 24
UPLOAD_LINK_NEXT_STEP = (
    "Give this link to the user to open on their phone or computer and upload their photos or PDFs. "
    "When they say they are done, call list_my_files: their files are the names starting with uploads/."
)
JPEG_CONTENT_TYPE = "image/jpeg"
PDF_CONTENT_TYPE = "application/pdf"

MODELS_DIR_ENV = "PHOTOREADY_MODELS_DIR"
FACE_MODEL_FILE = "face_landmarker.task"
CUTOUT_MODEL_FILE = "isnet-general-use.onnx"
SEGMENTER_MODEL_FILE = "selfie_multiclass_256x256.tflite"
# Face search works on a copy no larger than this; bigger photos only slow it down.
DETECTION_MAX_SIDE_PX = 1600
# Cutout mask values at or above this count as fully the person, so face pixels stay exactly original.
MASK_SNAP_FROM = 230
# Share of the solid hair area whose colour matches the nearby background rather than the hair, above which
# (checked again after tidying) the user is told a plain wall would give a cleaner result. Leaves kept as hair above curls scored 0.28;
# clean hair edges 0.00-0.10 and a cap against snow 0.18. Based on one real case; re-check on more photos.
MAX_BACKGROUND_IN_HAIR = 0.23
# Above this share the hair edge is tidied first (wall-coloured edge and flyaways trimmed above the ears).
# A phone photo against a pink wall scored 0.27; every other test photo 0.08 or less and is left as it is.
TIDY_HAIR_FROM = 0.15
# The tidy also runs when the hair stands out from the wall: dark hair on a light wall measured 230-400 and was
# cleaned of grey haze without notches; fair hair close to the wall (10-66) is where colour alone notched it.
TIDY_HAIR_CONTRAST_FROM = 200.0
# Up to this tilt the photo is straightened; beyond it the user is asked to retake.
MAX_TILT_DEGREES = 15.0
MIN_STRAIGHTEN_DEGREES = 0.5
# Up to this tilt the photo is left as taken when straightening would turn the photo's edge into a white cut
# beside the shoulder: a 3.4-degree selfie looked fine unrotated but had a white wedge when straightened.
MAX_KEPT_TILT_DEGREES = 5.0
# Nose offset from the face centre, as a share of face width, beyond which the head counts as turned.
# Facing the camera scored 0.01-0.09 and a slight turn 0.15-0.17; an angled portrait pose scored 0.26.
MAX_TURN_RATIO = 0.20
# Another face at least this share of the main face's width makes it unclear who the photo is of.
# Smaller faces are people further back and are ignored (they are removed with the background).
SIMILAR_FACE_SHARE = 0.6
# Face blur from 0 (sharp) upwards. Sharp test photos scored 0.28-0.57; blurred by 3% of face width 0.68-0.84,
# by 4% 0.76-0.85. Cautious until tuned on original camera photos.
MAX_BLUR_SCORE = 0.72
# MediaPipe blink score above which the eyes count as closed (open eyes scored 0.01-0.37 on test photos).
MAX_BLINK_SCORE = 0.6
# Darker eye area over cheek brightness. Covered eyes scored 0.02-0.26 (camera, sunglasses, tinted glasses,
# drawn covers); bare eyes 0.315 and up, but dark eyes narrowed by a smile sit at 0.31-0.33, next to light
# tinted sunglasses at 0.31. So below the first value is refused, and up to the second gets a glasses warning.
MIN_EYE_SHADE = 0.28
EYE_SHADE_WARNING_BELOW = 0.35
# Longest side a photo is worked on at. A full 12 MP phone photo needed ~2.5 GB, over the 2 GB the tool runs
# with; 3000 px needed ~1.4 GB and still gives far more detail than any 600-800 px ID photo uses.
MAX_WORKING_SIDE = 3000
# Share of the area below the chin that must be the person. Good photos scored 0.86-1.00; a white shirt on a
# light wall scored 0.00 (the cutout lost the clothes) and a partly lost one 0.45.
MIN_BODY_SHARE = 0.6
# When the cutout lost the clothes, the original background is kept only if the wall is this light and even.
LIGHT_WALL_MIN_BRIGHTNESS = 170
LIGHT_WALL_MAX_SPREAD = 30
# A background this bright and even is kept as it is; anything else is replaced with white.
PLAIN_BACKGROUND_MIN_BRIGHTNESS = 215
PLAIN_BACKGROUND_MAX_SPREAD = 15
# 6 x 4 inch print at 300 dpi.
PRINT_SHEET_PX = (1800, 1200)
PRINT_JPEG_QUALITY = 95


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required setting {name}. Set it in the environment or in .env for local runs.")
    return value


def model_path(file_name: str) -> Path:
    """Path to a bundled model file; never downloads, fails fast when it is missing."""
    folder = Path(os.getenv(MODELS_DIR_ENV) or Path(__file__).resolve().parent / "models")
    path = folder / file_name
    if not path.is_file():
        raise RuntimeError(f"Model file {file_name} is missing from {folder}. Set {MODELS_DIR_ENV} or add the file.")
    return path
