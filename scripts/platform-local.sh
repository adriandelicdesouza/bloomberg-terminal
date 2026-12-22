#!/usr/bin/env bash
# One-command local start of the platform (Docker Compose) on a fresh checkout.
#
#   scripts/platform-local.sh            # same as "up"
#   scripts/platform-local.sh up         # create local config and secrets, build, start, wait for healthy
#   scripts/platform-local.sh down       # stop the stack (keeps the database volume)
#   scripts/platform-local.sh reset      # stop and DELETE the database volume (asks first)
#   scripts/platform-local.sh config     # validate the Compose files with the generated config
#
# Everything local goes to git-ignored paths under the checkout:
#   infra/env/local.env   copied from infra/env/local.env.example, paths and gid filled in
#   secrets/platform/     postgres_password (random, generated once, mode 600)
#   data/forex-data/      empty FX data directory
# Ports stay on 127.0.0.1. No sudo, no system or network configuration is changed.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${PLATFORM_LOCAL_PROJECT:-platform-local}"
ENV_FILE="$REPO/infra/env/local.env"
SECRETS_DIR="$REPO/secrets/platform"
FOREX_DIR="$REPO/data/forex-data"

die() { echo "error: $*" >&2; exit 1; }

check_tools() {
  command -v docker >/dev/null 2>&1 || die "docker is not installed (see README, 'Install with Docker')"
  docker compose version >/dev/null 2>&1 || die "'docker compose' (Compose v2) is not available"
  docker info >/dev/null 2>&1 || die "cannot reach the Docker daemon; is it running and does this user have access?"
}

# Writes infra/env/local.env once. Existing values are kept so local edits survive.
ensure_env() {
  if [ ! -f "$ENV_FILE" ]; then
    local gid
    gid="$(id -g)"
    sed -e "s#^PLATFORM_SECRETS_DIR=.*#PLATFORM_SECRETS_DIR=$SECRETS_DIR#" \
        -e "s#^PLATFORM_SECRETS_GID=.*#PLATFORM_SECRETS_GID=$gid#" \
        -e "s#^FOREX_DATA_HOST_DIR=.*#FOREX_DATA_HOST_DIR=$FOREX_DIR#" \
        "$REPO/infra/env/local.env.example" > "$ENV_FILE"
    echo "created infra/env/local.env (git-ignored)"
  fi
}

# Creates the database password once. The file is never printed or committed.
ensure_secrets() {
  mkdir -p "$SECRETS_DIR" "$FOREX_DIR"
  chmod 700 "$REPO/secrets" "$SECRETS_DIR"
  if [ ! -s "$SECRETS_DIR/postgres_password" ]; then
    (umask 077 && head -c 32 /dev/urandom | base64 | tr -d '\n' > "$SECRETS_DIR/postgres_password")
    echo "generated secrets/platform/postgres_password"
  fi
  # migrate and worker read the secret through the group in PLATFORM_SECRETS_GID.
  chmod 640 "$SECRETS_DIR/postgres_password"
}

compose() {
  docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" \
    -f "$REPO/infra/compose.yaml" "$@"
}

cmd="${1:-up}"
cd "$REPO"
case "$cmd" in
  up)
    check_tools
    ensure_env
    ensure_secrets
    compose up -d --build --wait
    port="$(sed -n 's/^API_HOST_PORT=//p' "$ENV_FILE" | tail -n1)"
    echo "platform is up: http://127.0.0.1:${port:-8197}/  (stop with: scripts/platform-local.sh down)"
    ;;
  down)
    check_tools
    ensure_env
    compose down
    ;;
  reset)
    check_tools
    ensure_env
    read -r -p "This deletes the local database volume for project $PROJECT. Type 'yes' to continue: " answer
    [ "$answer" = "yes" ] || die "aborted"
    compose down -v
    ;;
  config)
    ensure_env
    ensure_secrets
    compose config --quiet
    echo "compose config ok (project $PROJECT)"
    ;;
  *)
    die "unknown command '$cmd' (use up, down, reset or config)"
    ;;
esac
