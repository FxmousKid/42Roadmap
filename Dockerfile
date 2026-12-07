FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=4242 \
    ROADMAP_DB=/data/roadmap.sqlite

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only the app and the generic data: no tests, docs or scripts.
COPY server/ server/
COPY web/ web/
COPY data/*.json data/

RUN adduser -D -u 1000 roadmap \
    && mkdir -p /data/backups \
    && chown -R 1000:1000 /data
USER 1000

EXPOSE 4242
VOLUME /data

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://127.0.0.1:4242/healthz || exit 1

CMD ["python", "-m", "server"]
