# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8080

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY *.py ./
# Built before upload with `npm run build`, so the image needs no Node.js.
COPY ui_dist/index.html ./ui_dist/index.html

RUN useradd --create-home --uid 10001 smartui
USER smartui

EXPOSE 8080
CMD ["python", "server.py"]
