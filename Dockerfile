FROM python:3.13-slim

# Free media toolchain (R3): Pillow for raster images and animated GIF,
# ffmpeg for MP4 assembly/verification. Both are free open-source components.
RUN pip install --no-cache-dir pillow==13.0.0 && \
    apt-get update && apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Playwright headless Chromium for the safe web_control module (module 6).
# The engine itself imports playwright lazily and reports an honest refusal
# when the browser cannot run in the current deployment.
RUN pip install --no-cache-dir playwright==1.63.0 && \
    playwright install --with-deps chromium-headless-shell

# Web Push for the Background Job Engine completion notifications (free,
# open-source). The notification module degrades to in-app records when these
# are absent; nothing secret reaches the frontend.
RUN pip install --no-cache-dir 'pywebpush>=1.14' 'py-vapid>=1.9'

# Non-root runtime user for file ownership; process runs as root (see below).
RUN useradd --create-home --uid 10001 vision
WORKDIR /app
COPY backend/ /app/backend/
COPY sandbox/ /app/sandbox/

# NOTE: the container runs as root on purpose — platform volume mounts
# (e.g. Railway /data) are root-owned and the process must be able to
# create the SQLite store there. Untrusted execution stays disabled.
RUN mkdir -p /data && chown -R vision:vision /data /app
ENV PYTHONUNBUFFERED=1

# Non-secret defaults (overridable by platform variables). The secret
# VISION_BACKEND_TOKEN is NEVER baked into the image — it is provided
# only as a protected platform variable.
ENV VISION_ALLOWED_ORIGINS=https://loorgkt.github.io \
    VISION_RATE_LIMIT=120
VOLUME ["/data"]
EXPOSE 8766

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python3 -c "import urllib.request,os,sys;port=os.environ.get('PORT','8766');sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/',timeout=4).status==200 else 1)"

CMD ["sh", "-c", "python3 /app/backend/vision_backend.py --data-dir /data --port ${PORT:-8766} --bind 0.0.0.0"]
