# syntax=docker/dockerfile:1
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# System deps
RUN apt-get update -y && apt-get install -y --no-install-recommends \
    ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

# Copy files
COPY server.py toolstore_client.py google_contacts.py contact_files.py contact_import.py contact_filters.py contact_answers.py person_fields.py date_inputs.py birthdays.py duplicates.py safe_fetch.py ./

# Install deps
RUN pip install --no-cache-dir \
    "mcp<2" \
    python-dotenv \
    requests \
    vobject \
    tzdata \
    google-api-python-client \
    google-auth \
    google-auth-oauthlib

# Default command runs the MCP server over stdio
CMD ["python", "server.py"]
