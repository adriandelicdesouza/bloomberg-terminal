#!/usr/bin/env bash
# Local CI gate: runs the same checks as .github/workflows/ci.yml and tests.yml on this machine.
#
# Usage:
#   scripts/ci_local.sh [--pr N] [--all]
#     (no args)  check the current checkout against bloomberg-terminal/main
#     --pr N     check PR N as it would merge: a throwaway worktree of main with the PR merged in
#     --all      run every job even when its paths did not change
#
# Needs: python3.12, node 24 + npm, docker (for a throwaway Postgres 17 on 127.0.0.1:55432).
# Uses its own virtualenv (~/.cache/bbt-ci-venv), never the shared dev venv.
# Exit code 0 only when every job that ran passed. A summary is printed at the end and, with
# --pr, written to $CI_LOCAL_SUMMARY (default /tmp/ci_local_<pr>.md) for a PR comment.
set -uo pipefail

REMOTE=${CI_REMOTE:-bloomberg-terminal}
VENV=${CI_VENV:-$HOME/.cache/bbt-ci-venv}
PG_URL_BASE=${CI_PG:-postgresql://platform:throwaway@127.0.0.1:55432}
PR=""; ALL=0
while [ $# -gt 0 ]; do
  case $1 in
    --pr) PR=$2; shift 2 ;;
    --all) ALL=1; shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done

REPO=$(git rev-parse --show-toplevel)
git -C "$REPO" fetch -q "$REMOTE" main
WT=""
cleanup() { [ -n "$WT" ] && git -C "$REPO" worktree remove --force "$WT" >/dev/null 2>&1; [ -n "${DB:-}" ] && dropdb_ >/dev/null 2>&1; }
trap cleanup EXIT

if [ -n "$PR" ]; then
  head_ref=$(gh pr view "$PR" --json headRefName --jq .headRefName) || exit 2
  git -C "$REPO" fetch -q "$REMOTE" "$head_ref"
  WT=$(mktemp -d /tmp/ci-local-XXXXXX)
  rmdir "$WT"
  git -C "$REPO" worktree add -q --detach "$WT" "$REMOTE/main"
  if ! git -C "$WT" -c user.name=ci-local -c user.email=ci-local@localhost \
      merge -q --no-ff --no-edit "$REMOTE/$head_ref"; then
    echo "PR $PR does not merge cleanly into main"; exit 1
  fi
  cd "$WT"
else
  cd "$REPO"
fi
BASE=$(git merge-base HEAD "$REMOTE/main")
[ -n "$PR" ] && BASE="$REMOTE/main"
CHANGED=$(git diff --name-only "$BASE"...HEAD 2>/dev/null; git diff --name-only HEAD)

changed() {  # changed <regex>: true when any changed path matches, or --all
  [ $ALL = 1 ] && return 0
  echo "$CHANGED" | grep -Eq "$1"
}

# ---- virtualenv (created once, packages re-pointed at this tree each run) ----
if [ ! -x "$VENV/bin/python" ]; then python3.12 -m venv "$VENV"; fi
PY=$VENV/bin/python
$PY -m pip install -q --upgrade pip >/dev/null
$PY -m pip install -q ruff import-linter pytest httpx pandas \
  alembic==1.13.3 sqlalchemy==2.0.36 "psycopg[binary]==3.2.3" >/dev/null
PKGS=(engine geometry options forex portfolio data geo dcf-oracle)
args=(); for p in "${PKGS[@]}"; do args+=(-e "packages/$p[test]"); done
$PY -m pip install -q "${args[@]}" -r requirements.txt -r app/worker/requirements.txt >/dev/null \
  || { echo "dependency install failed"; exit 1; }
export PATH="$VENV/bin:$PATH"

# ---- throwaway database ----
if ! docker ps --format '{{.Names}}' | grep -qx bbt-pgtest; then
  docker run --rm -d --name bbt-pgtest -p 127.0.0.1:55432:5432 -e POSTGRES_USER=platform \
    -e POSTGRES_PASSWORD=throwaway -e POSTGRES_DB=platform postgres:17-alpine >/dev/null
  for _ in $(seq 30); do docker exec bbt-pgtest pg_isready -U platform -q && break; sleep 1; done
fi
DB="ci_$$"
dropdb_() { docker exec bbt-pgtest dropdb -U platform --if-exists "$DB"; }
docker exec bbt-pgtest createdb -U platform "$DB"
PG_HOST_PATH=${PG_URL_BASE#postgresql+psycopg://}
PG_HOST_PATH=${PG_HOST_PATH#postgresql://}
export PF_TEST_DATABASE_URL="postgresql+psycopg://$PG_HOST_PATH/$DB"
export DATABASE_URL="postgresql+psycopg://$PG_HOST_PATH/$DB"

# ---- jobs ----
RESULTS=(); FAILED=0
run() {  # run <name> <command...>
  local name=$1; shift
  local log; log=$(mktemp)
  local t0=$SECONDS
  if "$@" >"$log" 2>&1; then RESULTS+=("pass  $name ($((SECONDS - t0))s)")
  else RESULTS+=("FAIL  $name ($((SECONDS - t0))s)"); FAILED=1
    echo "---- $name (last 40 lines) ----"; tail -n 40 "$log"; fi
  rm -f "$log"
}
skip() { RESULTS+=("skip  $1 (no relevant changes)"); }

run "ruff check" ruff check .
run "ruff format --check" ruff format --check .
run "secrets" python scripts/check_forbidden.py
run "engine version" python scripts/check_engine_version.py --base "$REMOTE/main"
run "migrations upgrade head" alembic -c app/migrations/alembic.ini upgrade head
for p in "${PKGS[@]}"; do
  if changed "^packages/|^pyproject.toml"; then run "pytest ($p)" pytest -q "packages/$p"
  else skip "pytest ($p)"; fi
done
if changed "^packages/|^pyproject.toml"; then
  run "import-linter" env PYTHONPATH=packages/engine/tests lint-imports
else skip "import-linter"; fi
if changed "^app/migrations/|^app/api/db/"; then
  run "migrations round trip" bash -c 'alembic -c app/migrations/alembic.ini upgrade head &&
    alembic -c app/migrations/alembic.ini downgrade base && alembic -c app/migrations/alembic.ini upgrade head'
else skip "migrations round trip"; fi
if changed "^backend/|^tests/|^app/|^packages/|^requirements"; then
  run "pytest (root: tests app)" pytest -q -p no:cacheprovider tests app
else skip "pytest (root: tests app)"; fi
if changed "^app/web/|^scripts/.*\.mjs"; then
  run "web" bash -c 'cd app/web && npm ci --silent && node ../../scripts/gen_contrast_pairs.mjs --check &&
    npm run -s typecheck && npm run -s lint && npm test --silent && npm run -s build &&
    node ../../scripts/check_bundle.mjs'
else skip "web"; fi

# ---- summary ----
SUMMARY="### Local CI ($(date -u +%Y-%m-%dT%H:%MZ), $(git rev-parse --short HEAD)${PR:+, PR #$PR merged into main})"$'\n```\n'
for r in "${RESULTS[@]}"; do SUMMARY+="$r"$'\n'; done
SUMMARY+=$'```\n'"GitHub Actions is off (spending limit); this replaces it. See docs/ci-policy.md."
echo; echo "$SUMMARY"
if [ -n "$PR" ]; then echo "$SUMMARY" > "${CI_LOCAL_SUMMARY:-/tmp/ci_local_$PR.md}"; fi
exit $FAILED
