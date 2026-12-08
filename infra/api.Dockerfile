# Platform API (FastAPI, uvicorn on 8080, O14). Build context is the repository root.
# The API imports the platform packages, so they are installed from the copied tree
# (not as editable installs, which need the source tree at run time).
FROM python:3.12-slim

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
RUN pip install /srv/packages/engine /srv/packages/options /srv/packages/geometry \
        /srv/packages/dcf-oracle /srv/packages/data /srv/packages/portfolio /srv/packages/geo

COPY app/api /srv/app/api
# alerts router imports app.notify (rules and outbound switch); it is self-contained.
COPY app/notify /srv/app/notify

RUN useradd --system --uid 10003 api
USER api
EXPOSE 8080
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
