FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/root \
    DB_PATH=/data/kala.db \
    UPLOAD_DIR=/data/uploads \
    KALA_MODEL=opencode-go/deepseek-v4.1-flash

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git procps tzdata \
    && rm -rf /var/lib/apt/lists/*

# OpenCode CLI v2.6.6 (release tarball contains one binary: opencode)
RUN mkdir -p /opt/opencode \
    && curl -fsSL "https://github.com/anomalyco/opencode/releases/download/v2.6.6/opencode-linux-x64.tar.gz" -o /opt/opencode/oc.tgz \
    && tar -xzf /opt/opencode/oc.tgz -C /opt/opencode \
    && install -m 755 /opt/opencode/opencode /usr/local/bin/opencode \
    && rm -rf /opt/opencode \
    && opencode --version

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
RUN mkdir -p /root/.config/opencode /root/.cache/opencode /data/uploads
COPY .opencode /app/.opencode
COPY opencode.jsonc /root/.config/opencode/opencode.jsonc
COPY models.json /root/.cache/opencode/models.json

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
