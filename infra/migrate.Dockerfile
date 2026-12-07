# One-shot migration runner for the platform database.
# Build context is the repository root (see infra/compose.yaml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN pip install alembic==1.13.3 sqlalchemy==2.0.36 "psycopg[binary]==3.2.3"

COPY app/migrations /migrations

# env.py imports the ORM models (app.api.db). That package needs only sqlalchemy.
# app/ and app/api/ are namespace packages (no __init__.py), so PYTHONPATH=/src suffices.
COPY app/api/db /src/app/api/db
ENV PYTHONPATH=/src

# Non-root runtime. The bind-mounted DB password is read through a supplementary
# group (compose group_add, PLATFORM_SECRETS_GID), not by running as root.
RUN useradd --system --uid 10002 migrate

WORKDIR /migrations
USER migrate
