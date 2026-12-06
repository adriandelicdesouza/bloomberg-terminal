# Platform worker: scheduler and job runner (procrastinate on Postgres, D26).
# Build context is the repository root (see infra/compose.yaml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=America/Toronto

COPY app/worker/requirements.txt /tmp/worker-requirements.txt
RUN pip install -r /tmp/worker-requirements.txt

WORKDIR /srv
COPY app/worker /srv/app/worker

RUN useradd --system --uid 10001 worker
USER worker

CMD ["python", "-m", "app.worker"]
