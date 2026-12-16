FROM python:3.13-slim

# Non-root runtime. No third-party packages: stdlib only backend.
RUN useradd --create-home --uid 10001 vision
WORKDIR /app
COPY backend/ /app/backend/
COPY sandbox/ /app/sandbox/

RUN mkdir -p /data && chown -R vision:vision /data /app
USER vision
ENV PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8766

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python3 -c "import urllib.request,os,sys;port=os.environ.get('PORT','8766');sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/health',timeout=4).status==200 else 1)"

CMD ["sh", "-c", "python3 /app/backend/vision_backend.py --data-dir /data --port ${PORT:-8766} --bind 0.0.0.0"]
