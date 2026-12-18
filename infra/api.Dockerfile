# Platform API (FastAPI, uvicorn on 8080, O14). Build context is the repository root.
# Stage 1 builds the React app; the API serves its dist folder (#135, app/api/spa.py).
FROM node:24-slim AS web
WORKDIR /web
COPY app/web/package.json app/web/package-lock.json ./
RUN npm ci
COPY app/web ./
RUN npm run build

# The API imports the platform packages, so they are installed from the copied tree
# (not as editable installs, which need the source tree at run time).
FROM python:3.12-slim AS api

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv
COPY requirements.txt /srv/requirements.txt
RUN grep -v '^-e' /srv/requirements.txt > /srv/requirements.lock.txt \
    && pip install -r /srv/requirements.lock.txt \
    && pip install "sqlalchemy==2.0.36" "psycopg[binary]==3.2.3"

COPY packages /srv/packages
RUN pip install /srv/packages/engine /srv/packages/options /srv/packages/geometry /srv/packages/forex \
        /srv/packages/dcf-oracle /srv/packages/data /srv/packages/portfolio /srv/packages/geo

COPY app/api /srv/app/api
# alerts router imports app.notify (rules and outbound switch); it is self-contained.
COPY app/notify /srv/app/notify
# HEAT market cache store (app/api/market_cache.py, app/worker/market_warm.py).
COPY app/market_store.py /srv/app/market_store.py
# MKT index, crypto and sector symbol sets (#661); imported by app/worker/prices.py.
COPY app/market_symbols.py /srv/app/market_symbols.py
# On-demand loaders (app/worker/ondemand.py): a search loads its company in the API process.
# They use the worker's stage code and its requirements (procrastinate, croniter).
COPY app/worker/requirements.txt /srv/worker-requirements.txt
RUN pip install -r /srv/worker-requirements.txt
COPY app/worker /srv/app/worker
# The React build, served at / with SPA fallback (#135).
COPY --from=web /web/dist /srv/app/web/dist

RUN useradd --system --uid 10003 api
USER api
EXPOSE 8080
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
