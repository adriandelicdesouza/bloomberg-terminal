# Platform worker: scheduler and job runner (procrastinate on Postgres, D26).
# Build context is the repository root (see infra/compose.yaml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=America/Toronto

# pg_dump/pg_restore 17 to match the server (PGDG repository).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt $VERSION_CODENAME-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-17 \
    && apt-get purge -y curl && rm -rf /var/lib/apt/lists/*

COPY app/worker/requirements.txt /tmp/worker-requirements.txt
RUN pip install -r /tmp/worker-requirements.txt

# Jobs read the ledger and write market and NAV rows (#138-#140): the portfolio ledger,
# the ORM models and the data adapters are installed from the copied tree.
COPY packages /srv/packages
RUN pip install /srv/packages/engine /srv/packages/options /srv/packages/portfolio /srv/packages/data /srv/packages/forex

WORKDIR /srv
COPY app/worker /srv/app/worker
COPY app/notify /srv/app/notify
# HEAT market cache store (app/api/market_cache.py, app/worker/market_warm.py).
COPY app/market_store.py /srv/app/market_store.py
# MKT index, crypto and sector symbol sets (#661); imported by app/worker/prices.py.
COPY app/market_symbols.py /srv/app/market_symbols.py
COPY app/api/db /srv/app/api/db
# Options expiry (app/worker/options_expiry.py) runs the API-side rules; these two modules only
# import app.api.db, so they are copied alone and app/api/deps is not needed.
COPY app/api/option_expiry.py /srv/app/api/option_expiry.py
COPY app/api/integrity.py /srv/app/api/integrity.py
# Intraday TP/SL check (app/worker/tp_sl_check.py) and revalue_rescore
# (app/worker/revalue.py, app/worker/rescore.py) run the API-side valuation and CIK rules.
COPY app/api/valuation /srv/app/api/valuation
COPY app/api/cik.py /srv/app/api/cik.py
COPY app/api/__init__.py /srv/app/api/__init__.py
# Option chain marks (app/api/chains.py imports option_marks and market_hours; #674 worker refresh).
COPY app/api/option_marks.py /srv/app/api/option_marks.py
COPY app/api/market_hours.py /srv/app/api/market_hours.py

RUN useradd --system --uid 10001 worker && mkdir -p /backups && chown worker /backups
USER worker

CMD ["python", "-m", "app.worker"]
