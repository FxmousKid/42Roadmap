#!/usr/bin/env bash
# Publish main: pull, test, push, deploy on Coolify, wait for the deploy, check the live site.
#
#   scripts/publish.sh               the whole thing
#   scripts/publish.sh --check       pull, test and check the Coolify token and app; no push, no deploy
#   scripts/publish.sh --skip-tests  don't run the tests
#
# Run it on a host that can reach Coolify (the Coolify server itself, or any machine on its network).
# Settings come from the environment or from ~/.config/42roadmap/publish.env:
#
#   COOLIFY_URL         Coolify's address, default http://localhost:8000 (Coolify on this machine)
#   COOLIFY_APP_UUID    the application's uuid (in its Coolify URL, after /application/)
#   SITE_URL            the public site, e.g. https://roadmap.example.org
#   COOLIFY_TOKEN_FILE  file holding a Coolify API token with the "read" and "deploy" permissions,
#                       default ~/.config/42roadmap/coolify-token (must not be readable by others)
#   DEPLOY_TIMEOUT      seconds to wait for the deploy, default 900
#
# The token is only ever read from its file into curl's headers: it is never printed or put on a command line.
set -euo pipefail

CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/42roadmap"
# The file fills in what the environment doesn't set.
if [ -f "$CONF_DIR/publish.env" ]; then
  given=$(declare -p COOLIFY_URL COOLIFY_APP_UUID SITE_URL COOLIFY_TOKEN_FILE DEPLOY_TIMEOUT 2>/dev/null || true)
  # shellcheck disable=SC1091
  . "$CONF_DIR/publish.env"
  eval "$given"
fi

COOLIFY_URL="${COOLIFY_URL:-http://localhost:8000}"
COOLIFY_URL="${COOLIFY_URL%/}"
COOLIFY_TOKEN_FILE="${COOLIFY_TOKEN_FILE:-$CONF_DIR/coolify-token}"
DEPLOY_TIMEOUT="${DEPLOY_TIMEOUT:-900}"
BRANCH=main
# Cloudflare refuses curl's default User-Agent.
UA="Mozilla/5.0 (X11; Linux x86_64) 42roadmap-publish"

CHECK_ONLY=0
SKIP_TESTS=0
for arg in "$@"; do
  case "$arg" in
    --check) CHECK_ONLY=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    -h|--help) sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $arg (see --help)" >&2; exit 2 ;;
  esac
done

step() { printf '\n== %s\n' "$*"; }
die() { printf 'publish: %s\n' "$*" >&2; exit 1; }

# ---- settings ---------------------------------------------------------------
[ -n "${COOLIFY_APP_UUID:-}" ] || die "COOLIFY_APP_UUID is not set (env or $CONF_DIR/publish.env)"
[ -n "${SITE_URL:-}" ] || die "SITE_URL is not set (env or $CONF_DIR/publish.env)"
SITE_URL="${SITE_URL%/}"
[ -f "$COOLIFY_TOKEN_FILE" ] || die "no token file at $COOLIFY_TOKEN_FILE"
perms=$(stat -c %a "$COOLIFY_TOKEN_FILE" 2>/dev/null || stat -f %Lp "$COOLIFY_TOKEN_FILE")
case "$perms" in
  ?00) ;;
  *) die "$COOLIFY_TOKEN_FILE is readable by others (mode $perms): run chmod 600 on it" ;;
esac
[ -s "$COOLIFY_TOKEN_FILE" ] || die "$COOLIFY_TOKEN_FILE is empty"
for tool in git curl python3; do command -v "$tool" >/dev/null || die "$tool is not installed"; done

# One publish at a time.
if command -v flock >/dev/null; then
  exec 9>"${TMPDIR:-/tmp}/42roadmap-publish.lock"
  flock -n 9 || die "another publish is running"
fi

# coolify [-X METHOD] PATH: call Coolify's API (GET by default). Prints the body; fails with a readable
# message on an HTTP error.
coolify() {
  local method=GET path out code body
  if [ "$1" = -X ]; then method=$2; shift 2; fi
  path=$1
  out=$(curl -sS -X "$method" -w '\n%{http_code}' -H @<(printf 'Authorization: Bearer %s\nAccept: application/json\n' \
        "$(tr -d '\r\n' <"$COOLIFY_TOKEN_FILE")") "$COOLIFY_URL/api/v1$path") \
    || die "can't reach Coolify at $COOLIFY_URL"
  code=${out##*$'\n'}
  body=${out%$'\n'*}
  case "$code" in
    2??) printf '%s' "$body" ;;
    401) die "Coolify refused the token (401): check $COOLIFY_TOKEN_FILE" ;;
    403) die "Coolify said 403: turn on API access (Settings > Advanced) and give the token the read and deploy permissions" ;;
    404) die "Coolify said 404 for $path: check COOLIFY_APP_UUID" ;;
    *) die "Coolify said $code for $path: $body" ;;
  esac
}

# Reads JSON on stdin and prints one field (a dotted path, numbers index lists), or nothing.
json() {
  python3 -c '
import json, sys
v = json.load(sys.stdin)
for k in sys.argv[1].split("."):
    v = v[int(k)] if isinstance(v, list) else (v or {}).get(k)
print("" if v is None else v)' "$1"
}

# ---- the repository ---------------------------------------------------------
cd "$(dirname "$0")/.."

step "git: $BRANCH"
[ "$(git rev-parse --abbrev-ref HEAD)" = "$BRANCH" ] || die "not on $BRANCH"
if ! git diff --quiet || ! git diff --cached --quiet; then
  die "uncommitted changes: commit or stash them first"
fi
git pull --ff-only origin "$BRANCH"
commit=$(git rev-parse HEAD)
echo "at $(git log -1 --format='%h %s')"

if [ "$SKIP_TESTS" = 0 ]; then
  step "tests"
  python3 -m unittest discover -s tests
  if command -v node >/dev/null; then
    node --test web/js/*.test.js
  else
    echo "node is not installed: skipping the front-end tests"
  fi
fi

step "Coolify: $COOLIFY_URL"
app=$(coolify "/applications/$COOLIFY_APP_UUID")
app_name=$(printf '%s' "$app" | json name)
echo "token works, application: ${app_name:-?}"

if [ "$CHECK_ONLY" = 1 ]; then
  echo
  echo "check passed: nothing pushed, nothing deployed"
  exit 0
fi

# ---- push and deploy ---------------------------------------------------------
step "push"
git push origin "$BRANCH"
git fetch -q origin "$BRANCH"
[ "$(git rev-parse "origin/$BRANCH")" = "$commit" ] || die "origin/$BRANCH is not at ${commit:0:7} after the push"

step "deploy ${commit:0:7}"
queued=$(coolify -X POST "/deploy?uuid=$COOLIFY_APP_UUID&force=false")
deployment=$(printf '%s' "$queued" | json deployments.0.deployment_uuid)
[ -n "$deployment" ] || die "Coolify didn't return a deployment id"
echo "deployment $deployment"

start=$SECONDS
last=""
while :; do
  info=$(coolify "/deployments/$deployment")
  status=$(printf '%s' "$info" | json status)
  if [ "$status" != "$last" ]; then
    printf '  %4ss  %s\n' "$((SECONDS - start))" "$status"
    last=$status
  fi
  case "$status" in
    finished) break ;;
    failed|cancelled*) die "the deploy ended as '$status': read its log in Coolify" ;;
  esac
  [ $((SECONDS - start)) -lt "$DEPLOY_TIMEOUT" ] || die "no result after ${DEPLOY_TIMEOUT}s; the deploy may still be running in Coolify"
  sleep 5
done

deployed=$(printf '%s' "$info" | json commit)
case "$deployed" in
  "$commit"|"") ;;
  HEAD) ;;
  *) echo "warning: Coolify deployed ${deployed:0:7}, not ${commit:0:7}" ;;
esac

# ---- the live site -----------------------------------------------------------
step "live site: $SITE_URL"
code=$(curl -sS -o /dev/null -w '%{http_code}' -A "$UA" "$SITE_URL/healthz") || code=000
[ "$code" = 200 ] || die "$SITE_URL/healthz answered $code"
echo "healthz 200"

printf '\npublished %s in %ss\n' "$(git log -1 --format='%h %s')" "$((SECONDS - start))"
