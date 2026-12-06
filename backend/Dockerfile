FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl \
        libglib2.0-0 \
        libpq5 \
        postgresql-client \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --system --gid 1000 appuser \
    && adduser --system --uid 1000 --ingroup appuser --home /home/appuser appuser

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --upgrade pip \
    && pip install -r /app/requirements.txt

COPY backend/alembic.ini /app/alembic.ini
COPY backend/pyproject.toml /app/pyproject.toml
COPY backend/alembic /app/alembic
COPY backend/app /app/app
COPY backend/scripts /app/scripts

RUN mkdir -p /app/uploads /app/backups \
    && chmod +x /app/scripts/docker-entrypoint.sh /app/scripts/backup_db.sh /app/scripts/restore_db.sh \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
