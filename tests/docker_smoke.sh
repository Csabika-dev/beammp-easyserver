#!/usr/bin/env bash
# Smoke test for the Docker image. Linux CI only: needs docker and passwordless sudo (GitHub's runners have both).
#
#   bash tests/docker_smoke.sh IMAGE                   # with a fake BeamMP server, no download from BeamMP
#   bash tests/docker_smoke.sh IMAGE --real-download   # first downloads the real BeamMP server and checks its libraries,
#                                                      # then runs the same checks as without the flag
#
# Every container runs like on Pterodactyl and like the compose file: as uid 988, read-only root, tmpfs /tmp,
# no capabilities, no-new-privileges, P_SERVER_UUID set. The owner password and the fake AuthKey are made up here,
# handed to docker through the environment (never on a command line) and never printed. Never add "set -x".
set -euo pipefail

IMAGE="${1:?usage: bash tests/docker_smoke.sh IMAGE [--real-download]}"
REAL=0
case "${2:-}" in
  "") ;;
  --real-download) REAL=1 ;;
  *) echo "usage: bash tests/docker_smoke.sh IMAGE [--real-download]"; exit 2 ;;
esac

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
PANEL_UID=988                       # the uid Wings usually runs servers as (not 1000, the image's own user)
READY="EasyServer is ready"
WORK="$(mktemp -d)"
NAMES=()
CUR=""

# made-up secrets (the password needs 12+ characters and no space; the key looks like a real AuthKey)
EASY_OWNER_PASSWORD="Smoke-$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 20)"
FAKE_KEY="$(cat /proc/sys/kernel/random/uuid)"
export EASY_OWNER_PASSWORD
SECRETS_FILE="$WORK/secrets.pat"     # grep -F patterns, so the values never sit on a command line
printf '%s\n%s\n' "$EASY_OWNER_PASSWORD" "$FAKE_KEY" > "$SECRETS_FILE"
KEY_FILE="$WORK/key.pat"             # the key alone (the dashboard does get the owner password, as on Linux)
printf '%s\n' "$FAKE_KEY" > "$KEY_FILE"
chmod 600 "$SECRETS_FILE" "$KEY_FILE"

cleanup() {
  local n
  for n in "${NAMES[@]}"; do docker rm -f "$n" >/dev/null 2>&1 || true; done
  sudo rm -rf "$WORK"
}
trap cleanup EXIT

# docker logs with the made-up secrets masked (only used to show a failure)
masked_logs() {
  docker logs "$1" 2>&1 | SMOKE_PAT="$SECRETS_FILE" python3 -c '
import os, sys
d = sys.stdin.read()
for s in open(os.environ["SMOKE_PAT"]).read().split():
    d = d.replace(s, "****")
sys.stdout.write(d)'
}

fail() {
  echo "FAIL: $*"
  if [[ -n "$CUR" ]]; then
    echo "--- last 80 lines of $CUR (secrets masked) ---"
    masked_logs "$CUR" | tail -n 80 || true
  fi
  exit 1
}
ok() { echo "ok - $*"; }

logs() { docker logs "$1" 2>&1; }
# The log is read whole into a variable first: "docker logs | grep -q" can end in SIGPIPE, which pipefail turns
# into "not found" - and a leaked secret would then pass unnoticed.
log_has() { local l; l="$(logs "$1")"; grep -qF -- "$2" <<<"$l"; }                 # name text
log_leaks() { local l; l="$(logs "$1")"; grep -qaF -f "$SECRETS_FILE" <<<"$l"; }    # the password or the key is in it
file_leaks() { sudo grep -qaF -f "$SECRETS_FILE" "$1"; }

# a fresh data folder owned by the panel uid, like a new Pterodactyl server
new_volume() {
  local d="$WORK/$1"
  mkdir -p "$d"
  echo "$d"
}
own_volume() { sudo chown -R "$PANEL_UID:$PANEL_UID" "$1"; sudo chmod 700 "$1"; }

fake_server() {   # $1 = data folder
  cat > "$1/BeamMP-Server" <<'EOF'
#!/bin/sh
# Fake BeamMP server for the smoke test: prints a version line, writes Server.log, stops cleanly on ^C.
echo "[INFO] BeamMP-Server v3.9.3"
echo "[INFO] BeamMP-Server v3.9.3" > Server.log
trap 'echo "[INFO] Shutting down"; exit 0' INT TERM
while :; do sleep 1; done
EOF
  chmod 755 "$1/BeamMP-Server"
}

run_box() {   # name data-folder [more docker run arguments]
  local name="$1" vol="$2"
  shift 2
  NAMES+=("$name")
  CUR="$name"
  docker run -d --name "$name" --user "$PANEL_UID:$PANEL_UID" \
    --read-only --tmpfs /tmp:mode=1777 \
    --cap-drop ALL --security-opt no-new-privileges:true \
    -e EASY_OWNER_PASSWORD -e P_SERVER_UUID=smoke-test \
    -v "$vol:/home/container" -p 127.0.0.1::30815 \
    "$@" "$IMAGE" >/dev/null
}

wait_log() {   # name text [seconds]
  local n="$1" text="$2" t="${3:-60}" i
  for ((i = 0; i < t; i++)); do
    if log_has "$n" "$text"; then return 0; fi
    [[ "$(docker inspect -f '{{.State.Running}}' "$n" 2>/dev/null)" == true ]] || break
    sleep 1
  done
  log_has "$n" "$text"
}

# the game server's pid inside the container (its command line has the runtime config; python's own does not)
PIDPY='import os
for p in os.listdir("/proc"):
    if not p.isdigit():
        continue
    try:
        c = open("/proc/%s/cmdline" % p, "rb").read()
    except OSError:
        continue
    if b"--config=/tmp/easyserver/main/ServerConfig.toml" in c and b"python" not in c:
        print(p)
        break'
# the dashboard's pid inside the container
DASHPY='import os
for p in os.listdir("/proc"):
    if not p.isdigit():
        continue
    try:
        c = open("/proc/%s/cmdline" % p, "rb").read()
    except OSError:
        continue
    if b"/opt/easyserver/dashboard/dashboard.py" in c:
        print(p)
        break'
# the program files: owned by root, writable by nobody else (the container user can't change the code it runs)
OPTPY='import os, re, stat
bad = []
for d, dirs, files in os.walk("/opt/easyserver"):
    for n in [d] + [os.path.join(d, f) for f in files]:
        s = os.lstat(n)
        if s.st_uid != 0 or s.st_mode & 0o022 or stat.S_ISLNK(s.st_mode):
            bad.append(n)
a = open("/opt/easyserver/asset").read().strip()
if not re.fullmatch(r"BeamMP-Server\.debian\.12\.(x86_64|arm64)", a):
    bad.append("asset: " + a)
for need in ("supervisor.py", "dashboard/dashboard.py", "dashboard/webui.html", "dashboard/EasyServerStats/main.lua",
             "dashboard/lang/hu.json", "dashboard/whatsnew.json", "dashboard/modpacks.json",
             "dashboard/styles.json"):
    if not os.path.isfile("/opt/easyserver/" + need):
        bad.append("missing: " + need)
if os.path.exists("/opt/easyserver/dashboard/lang/README.md"):
    bad.append("lang/README.md is in the image")
print("\n".join(bad))'
server_pid() {
  local i p
  for ((i = 0; i < 15; i++)); do
    p="$(docker exec "$1" python3 -I -c "$PIDPY" 2>/dev/null || true)"
    if [[ -n "$p" ]]; then echo "$p"; return 0; fi
    sleep 1
  done
  return 1
}

session() {   # GET /api/session over HTTPS (self-signed certificate)
  local hp port i out
  hp="$(docker port "$1" 30815/tcp | head -n 1)"
  port="${hp##*:}"
  for ((i = 0; i < 60; i++)); do
    if out="$(curl -ks --max-time 5 "https://127.0.0.1:$port/api/session")" && [[ "$out" == "{"* ]]; then
      printf '%s' "$out"
      return 0
    fi
    sleep 1
  done
  return 1
}

stop_box() {   # name how(int|stop) -> checks exit code 0 and "Stopped." at the end
  local n="$1" how="$2" code t0 t1
  t0=$(date +%s)
  if [[ "$how" == int ]]; then
    docker kill -s INT "$n" >/dev/null
    code="$(timeout 30 docker wait "$n")" || fail "$n did not stop within 30 s after ^C"
  else
    docker stop "$n" >/dev/null          # default: STOPSIGNAL (SIGINT), SIGKILL after 10 s
    code="$(docker inspect -f '{{.State.ExitCode}}' "$n")"
  fi
  t1=$(date +%s)
  [[ "$code" == 0 ]] || fail "$n exited with $code (137 = killed after the stop timeout)"
  [[ "$(logs "$n" | sed '/^[[:space:]]*$/d' | tail -n 1)" == "Stopped." ]] || fail "$n: the log does not end with Stopped."
  ok "$n stopped cleanly with docker $how in $((t1 - t0)) s (exit 0, Stopped.)"
  # every container's whole console, shutdown included: neither secret, no AuthKey line
  if log_leaks "$n"; then fail "$n: the console shows the password or the key"; fi
  if log_has "$n" 'AuthKey = "'; then fail "$n: the console shows an AuthKey line"; fi
  ok "$n: the console shows neither the password nor the key"
}

echo "Image: $IMAGE ($(docker image inspect -f '{{.Size}}' "$IMAGE" | awk '{printf "%.0f MB", $1/1048576}'))"

out="$(docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges:true --entrypoint python3 \
       "$IMAGE" -I -c "$OPTPY" 2>&1)" || fail "could not check the program files: $out"
[[ -z "$out" ]] || fail "program files in the image: $out"
[[ "$(docker image inspect -f '{{.Config.User}}' "$IMAGE")" == "1000:1000" ]] || fail "the image does not run as 1000:1000"
ok "program files are root's and read-only for the container user; the asset name is right; runs as 1000:1000"

# ------------------------------------------------------------------ 0. real BeamMP download (release builds only)
if [[ "$REAL" == 1 ]]; then
  V0="$(new_volume real)"
  own_volume "$V0"
  run_box smoke-real "$V0"
  wait_log smoke-real "$READY" 300 || fail "no '$READY' within 300 s (real download)"
  log_has smoke-real "BeamMP server downloaded." || fail "the real BeamMP server was not downloaded"
  log_has smoke-real "No AuthKey yet" || fail "without an AuthKey the console does not say so"
  [[ -z "$(docker exec smoke-real python3 -I -c "$PIDPY" 2>/dev/null || true)" ]] || fail "the server started without an AuthKey"
  ok "real BeamMP server downloaded; without an AuthKey it is not started and the console says so"
  stop_box smoke-real int
  out="$(docker run --rm --user "$PANEL_UID:$PANEL_UID" --read-only --cap-drop ALL \
         --security-opt no-new-privileges:true --entrypoint ldd \
         -v "$V0:/home/container" "$IMAGE" /home/container/BeamMP-Server 2>&1)" || fail "ldd failed: $out"
  if grep -q "not found" <<<"$out"; then echo "$out"; fail "the BeamMP server needs a library the image lacks"; fi
  ok "ldd: every library the real BeamMP server needs is in the image"
  CUR=""
fi

# ------------------------------------------------------------------ 1. first start (fake server, key pasted into ServerConfig.toml)
V1="$(new_volume data)"
fake_server "$V1"
cat > "$V1/ServerConfig.toml" <<EOF
# written by the smoke test, the way a panel user pastes the key in the file manager
[General]
Name = "Smoke test"
Port = 1234
AuthKey = "$FAKE_KEY"
IP = "0.0.0.0"
Private = true
MaxPlayers = 8
Map = "/levels/gridmap_v2/info.json"
Description = "Smoke test"
ResourceFolder = "Resources"
Debug = false
LogChat = true
EOF
own_volume "$V1"

run_box smoke-1 "$V1"
wait_log smoke-1 "$READY" 60 || fail "no '$READY' within 60 s"
ok "ready line"
log_has smoke-1 "Moved the AuthKey out of ServerConfig.toml into the dashboard's key store." \
  || fail "the AuthKey in ServerConfig.toml was not moved"
log_has smoke-1 "Owner password set from EASY_OWNER_PASSWORD." || fail "owner password not set from the panel"
# printed right after the ready line, so it may not be in the log yet at the moment the ready line is seen
wait_log smoke-1 "Dashboard: https://<server address>:30815" 10 || fail "no dashboard address line (Pterodactyl)"

S1="$(session smoke-1)" || fail "/api/session did not answer over HTTPS"
python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["container"] == "pterodactyl", d["container"]
assert d["needs_setup"] is False, "needs_setup"
assert d["https"] is True, "https"
assert d["logged_in"] is False, "logged_in"
' "$S1" || fail "/api/session is not what a fresh Pterodactyl container should say"
ok "/api/session over HTTPS: container=pterodactyl, needs_setup=false"

P1="$(server_pid smoke-1)" || fail "the (fake) BeamMP server is not running"
docker exec smoke-1 cat "/proc/$P1/environ" > "$WORK/env1" || fail "could not read the server's environment"
if file_leaks "$WORK/env1"; then fail "the BeamMP server's environment holds the password or the key"; fi
ENV_NAMES="$(tr '\0' '\n' < "$WORK/env1" | cut -d= -f1 | tr '\n' ' ')"
if grep -qE '(^| )(EASY_OWNER_PASSWORD|BEAMMP_AUTH_KEY|P_SERVER_|MODS_PASSWORD|EASY_RESET_LOGIN|EASY_CTL_)' <<<"$ENV_NAMES"; then
  fail "the BeamMP server's environment has panel or secret variables: $ENV_NAMES"
fi
ok "the BeamMP server's environment has no secret and no panel variable ($ENV_NAMES)"

# the dashboard gets its stored keys (as on Linux), but never the AuthKey or the panel's own variables
D1="$(docker exec smoke-1 python3 -I -c "$DASHPY" 2>/dev/null || true)"
[[ -n "$D1" ]] || fail "the dashboard is not running"
docker exec smoke-1 cat "/proc/$D1/environ" > "$WORK/denv1" || fail "could not read the dashboard's environment"
if sudo grep -qaF -f "$KEY_FILE" "$WORK/denv1"; then fail "the dashboard's environment holds the AuthKey"; fi
DENV_NAMES="$(tr '\0' '\n' < "$WORK/denv1" | cut -d= -f1 | tr '\n' ' ')"
if grep -qE '(^| )(EASY_OWNER_PASSWORD|BEAMMP_AUTH_KEY|P_SERVER_|EASY_RESET_LOGIN)' <<<"$DENV_NAMES"; then
  fail "the dashboard's environment has panel variables: $DENV_NAMES"
fi
ok "the dashboard's environment has neither the AuthKey nor a panel variable"

sudo grep -qx 'Port = 30814' "$V1/ServerConfig.toml" || fail "ServerConfig.toml does not have Port = 30814"
sudo grep -qE '^AuthKey = ""' "$V1/ServerConfig.toml" || fail "the AuthKey line in ServerConfig.toml is not blank"
if file_leaks "$V1/ServerConfig.toml"; then fail "the key is still in ServerConfig.toml"; fi
ok "ServerConfig.toml: Port = 30814, AuthKey line blank"
sudo cmp -s "$V1/Resources/Server/EasyServerStats/main.lua" "$ROOT/dashboard/EasyServerStats/main.lua" \
  || fail "the plugin in the volume differs from the repo's main.lua"
ok "plugin installed (same bytes as the repo)"
sudo grep -qxF ".easyserver/secrets.container" "$V1/.pteroignore" || fail ".pteroignore does not list the key file"
ok ".pteroignore keeps the key file out of panel backups"
[[ "$(sudo stat -c '%a %u' "$V1/.easyserver/secrets.container")" == "600 $PANEL_UID" ]] \
  || fail "secrets.container is not mode 600 owned by $PANEL_UID: $(sudo stat -c '%a %u' "$V1/.easyserver/secrets.container")"
ok "secrets.container: mode 600, owned by the container's uid"
sudo grep -q "BeamMP-Server v3.9.3" "$V1/Server.log" || fail "the fake server did not run in the data folder"

changes="$(docker diff smoke-1 | grep -vE '^[ACD] /tmp(/|$)' || true)"
[[ -z "$changes" ]] || fail "files written outside the data folder and /tmp: $changes"
ok "nothing written outside the data folder and /tmp"

if log_leaks smoke-1; then fail "the console shows the password or the key"; fi
if log_has smoke-1 'AuthKey = "'; then fail "the console shows an AuthKey line"; fi
ok "the console shows neither the password nor the key"

stop_box smoke-1 int

# ------------------------------------------------------------------ 2. login reset from the panel (and docker stop)
run_box smoke-2 "$V1" -e EASY_RESET_LOGIN=1
wait_log smoke-2 "$READY" 60 || fail "no '$READY' within 60 s (reset run)"
log_has smoke-2 "Owner login was reset from EASY_OWNER_PASSWORD. Set EASY_RESET_LOGIN back to 0." \
  || fail "EASY_RESET_LOGIN=1 did not reset the login"
sudo test -f "$V1/.easyserver/login-reset.done" || fail "no reset marker after the reset"
if log_leaks smoke-2; then fail "the console shows the password or the key (reset run)"; fi
ok "EASY_RESET_LOGIN=1 resets the owner login once, the value is never printed"
server_pid smoke-2 >/dev/null || fail "the server did not start with the stored key (reset run)"
stop_box smoke-2 stop

# ------------------------------------------------------------------ 3. reset still switched on: no second reset
run_box smoke-3 "$V1" -e EASY_RESET_LOGIN=1
wait_log smoke-3 "$READY" 60 || fail "no '$READY' within 60 s (second reset run)"
if log_has smoke-3 "Owner login was reset"; then fail "the login was reset a second time"; fi
log_has smoke-3 "Set EASY_RESET_LOGIN back to 0." || fail "no reminder to switch EASY_RESET_LOGIN off"
ok "EASY_RESET_LOGIN=1 again: no second reset, only the reminder"
stop_box smoke-3 stop

# ------------------------------------------------------------------ 4. reset switched off: the marker goes
run_box smoke-4 "$V1" -e EASY_RESET_LOGIN=0
wait_log smoke-4 "$READY" 60 || fail "no '$READY' within 60 s (reset off)"
if sudo test -e "$V1/.easyserver/login-reset.done"; then fail "the reset marker is still there with EASY_RESET_LOGIN=0"; fi
ok "EASY_RESET_LOGIN=0 removes the reset marker"
stop_box smoke-4 stop

CUR=""
echo "All Docker smoke tests passed."
