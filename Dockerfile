FROM python:3.13-slim

# Non-root runtime. No third-party packages: stdlib only backend.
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
