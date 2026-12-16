FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY backend /app/backend
COPY scripts /app/scripts
COPY database /app/database
COPY data /app/data

FROM postgres:17.11-alpine AS db-admin

RUN apk add --no-cache python3 py3-pip \
    && python3 -m venv /opt/db-admin \
    && /opt/db-admin/bin/pip install --no-cache-dir "psycopg[binary]==3.2.12"

ENV PATH="/opt/db-admin/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY scripts/db_admin.py /app/scripts/db_admin.py
RUN mkdir -p /app/backups

ENTRYPOINT ["python3", "/app/scripts/db_admin.py"]

FROM base AS runtime

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app app \
    && chown -R app:app /app

COPY deploy/entrypoint.sh /usr/local/bin/seqtrack-entrypoint
RUN chmod 0755 /usr/local/bin/seqtrack-entrypoint

USER app
WORKDIR /app/backend

EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/seqtrack-entrypoint"]
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--timeout", "60", "--access-logfile", "-", "--error-logfile", "-", "wsgi:app"]
