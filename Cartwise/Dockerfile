# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CARTWISE_INSTAMART_MCP_URL=https://mcp.swiggy.com/im \
    CARTWISE_ZEPTO_MCP_URL=https://mcp.zepto.co.in/mcp

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# No .env is copied: Tool Store injects identity per request and shop logins live in encrypted user data.
COPY *.py ./
COPY shops/ ./shops/

CMD ["python", "server.py"]
