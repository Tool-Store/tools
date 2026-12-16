# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8080 \
    NUMBA_CACHE_DIR=/app/.numba_cache \
    NUMBA_NUM_THREADS=1

WORKDIR /app

# OpenCV needs libGL and GLib; MediaPipe's face and segmentation models also load libEGL and libGLESv2.
RUN apt-get update -y && apt-get install -y --no-install-recommends \
    ca-certificates curl libgl1 libglib2.0-0 libegl1 libgles2 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install -r requirements.txt

# Models are fetched at build time (the upload zip must stay small) and checked against known checksums,
# so a changed or tampered file stops the build. All three are Apache 2.0.
RUN mkdir -p models && cd models \
    && curl -fsSL --retry 3 -o isnet-general-use.onnx \
       https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx \
    && curl -fsSL --retry 3 -o face_landmarker.task \
       https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task \
    && curl -fsSL --retry 3 -o selfie_multiclass_256x256.tflite \
       https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite \
    && printf '%s\n' \
       "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a  isnet-general-use.onnx" \
       "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff  face_landmarker.task" \
       "c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0  selfie_multiclass_256x256.tflite" \
       | sha256sum -c -

COPY *.py ./

RUN useradd --create-home --uid 10001 photoready && chown -R photoready /app
USER photoready

# pymatting compiles its code on first import (about 27 s); doing it here keeps that off the first photo.
RUN python -c "import pymatting"

EXPOSE 8080
CMD ["python", "server.py"]
