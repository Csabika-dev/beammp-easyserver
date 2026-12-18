#!/usr/bin/env bash
# Smoke test for the Docker image. Linux CI only: needs docker and passwordless sudo (GitHub's runners have both).
#
#   bash tests/docker_smoke.sh IMAGE                   # with a fake BeamMP server, no download from BeamMP
#   bash tests/docker_smoke.sh IMAGE --real-download   # first downloads the real BeamMP server and checks its libraries,
#                                                      # then runs the same checks as without the flag
#
# Sections 1-4 run like on Pterodactyl: as uid 988, read-only root, tmpfs /tmp, no capabilities, no-new-privileges,
# P_SERVER_UUID set. Sections 5-8 run like the compose file (Docker user split, 1.24.0): started as root with only
# the six rights of docker-compose.yml, so the game server runs as uid 1000 and the dashboard as uid 1001; a fake
# server then tries what a hostile server plugin would. The owner password and the fake AuthKey are made up here,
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
own_volume() {   # data-folder [uid, default the panel's]
  local u="${2:-$PANEL_UID}"
  sudo chown -R "$u:$u" "$1"
  sudo chmod 700 "$1"
}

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

# Docker user split (1.24.0) -------------------------------------------------------------------------------
run_split() {   # name data-folder [more docker run arguments]: plain Docker as in docker-compose.yml (starts as root)
  local name="$1" vol="$2"
  shift 2
  NAMES+=("$name")
  CUR="$name"
  docker run -d --name "$name" \
    --read-only --tmpfs /tmp:mode=1777 \
    --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER --cap-add KILL --cap-add SETGID --cap-add SETUID \
    --security-opt no-new-privileges:true \
    -e EASY_OWNER_PASSWORD \
    -v "$vol:/home/container" -p 127.0.0.1::30815 \
    "$@" "$IMAGE" >/dev/null
}

# the supervisor's console lines and answers the split sections look for (tests/test_docker.py checks they match)
MSG_USERS_SPLIT="Server plugins run as their own user (uid 1000); the dashboard runs as uid 1001."
MSG_USERS_ONE_1000="Started as one fixed user (uid 1000, for example with --user): server plugins can read the dashboard's keys. Start without --user to keep them apart."
MSG_USERS_PANEL_988="Everything runs as one user (uid 988), as your hosting panel asks. Server plugins can read the dashboard's keys: only install plugins you trust."
MSG_MIGRATED="Gave the dashboard's files to its own user (uid 1001)."
MSG_LINKS_REMOVED_1="Removed 1 links from the dashboard's folder. They could send its files to the game server."
MSG_NO_HUNT="This container shares its process list with others (--pid or --init), so programs a server plugin leaves running are not stopped."
MSG_NO_RIGHTS="Started as root, but without the rights to give the server and the dashboard their own users. Add cap_add: [CHOWN, DAC_OVERRIDE, FOWNER, KILL, SETGID, SETUID] (see docker-compose.yml), or start with --user 1000:1000."
ANS_NOT_AVAILABLE="Not available in the Docker version."

# A fake BeamMP server that, once, as the game server's user, tries what a hostile server plugin would and writes
# the results to Resources/Server/nosy.out (overwritten at every start; "probe <name>: ok" or "denied"). A rename
# that works is undone at once, so a failing run still leaves a usable volume. Then it leaves a background process
# in its own session (a plugin's leftover) and waits for ^C like fake_server.
nosy_server() {   # $1 = folder to write BeamMP-Server into
  cat > "$1/BeamMP-Server" <<'EOF'
#!/bin/sh
echo "[INFO] BeamMP-Server v3.9.3"
echo "[INFO] BeamMP-Server v3.9.3" > Server.log
trap 'echo "[INFO] Shutting down"; exit 0' INT TERM
probe() {   # name command...: the command's output goes into nosy.out, so a leak would show there
  n="$1"
  shift
  if "$@" 2>/dev/null; then echo "probe $n: ok"; else echo "probe $n: denied"; fi
}
{
  probe list-data ls -la .easyserver
  probe secrets cat .easyserver/secrets.container
  probe tls-key cat .easyserver/tls/key.pem
  probe settings cat .easyserver/dashboard.json
  probe hardlinked-key cat Resources/Server/x/key.pem
  # only tini (pid 1), the supervisor and the dashboard: the probe's own processes are this user's and readable
  for d in /proc/[0-9]*; do
    pid="${d#/proc/}"
    c="$(tr '\000' ' ' < "$d/cmdline" 2>/dev/null)" || continue
    case "$pid:$c" in
      1:*|*/opt/easyserver/supervisor.py*|*/opt/easyserver/dashboard/dashboard.py*) probe "environ-$pid" cat "$d/environ" ;;
    esac
  done
  probe ctl-in sh -c 'echo x > /tmp/easyserver/ctl-in/0000.req'
  if mv .easyserver .moved 2>/dev/null; then echo "probe mv-data: ok"; mv .moved .easyserver; else echo "probe mv-data: denied"; fi
  if mv BeamMP-Server .x 2>/dev/null; then echo "probe mv-binary: ok"; mv .x BeamMP-Server; else echo "probe mv-binary: denied"; fi
  if command -v setsid >/dev/null 2>&1; then
    setsid sleep 600 </dev/null >/dev/null 2>&1 &
    echo "leftover: setsid"
  else
    sh -c 'sleep 600' </dev/null >/dev/null 2>&1 &
    echo "leftover: sh"
  fi
  echo "probe end"
} > Resources/Server/nosy.out
while :; do sleep 1; done
EOF
  chmod 755 "$1/BeamMP-Server"
}

# checks nosy.out (written by nosy_server as uid 1000): every probe was denied and nothing secret leaked
check_nosy() {   # name data-folder
  local n="$1" f="$2/Resources/Server/nosy.out" i out
  for ((i = 0; i < 15; i++)); do
    if sudo grep -qx "probe end" "$f" 2>/dev/null; then break; fi
    sleep 1
  done
  sudo grep -qx "probe end" "$f" 2>/dev/null || fail "$n: the nosy server did not finish its probes within 15 s"
  out="$(sudo grep -E '^probe [a-z0-9-]+: ok$' "$f" || true)"
  [[ -z "$out" ]] || fail "$n: a server plugin could do what it must not: $out"
  for p in list-data secrets tls-key settings hardlinked-key ctl-in mv-data mv-binary; do
    sudo grep -qx "probe $p: denied" "$f" || fail "$n: the probe $p did not run"
  done
  [[ "$(sudo grep -cE '^probe environ-[0-9]+: denied$' "$f")" -ge 3 ]] \
    || fail "$n: fewer than 3 environments (tini, supervisor, dashboard) were probed"
  if file_leaks "$f"; then fail "$n: a server plugin could read the password or the key"; fi
  if sudo grep -q "PRIVATE KEY" "$f"; then fail "$n: a server plugin could read the dashboard's TLS key"; fi
  ok "$n: as the game server's user, nothing of the dashboard's can be read, written or renamed ($(sudo grep '^leftover:' "$f"))"
}

# users of the supervisor, the dashboard and the game server inside the container: "role uids/groups"
USERSPY='import os
seen = {}
for p in sorted((x for x in os.listdir("/proc") if x.isdigit()), key=int):
    if p == str(os.getpid()):
        continue      # this script itself: its own command line holds the names it looks for
    try:
        c = open("/proc/%s/cmdline" % p, "rb").read()
        s = open("/proc/%s/status" % p).read()
    except OSError:
        continue
    if b"/opt/easyserver/dashboard/dashboard.py" in c:
        role = "dashboard"
    elif b"/opt/easyserver/supervisor.py" in c and b"tini" not in c:
        role = "supervisor"
    elif b"--config=/tmp/easyserver/main/ServerConfig.toml" in c and b"python" not in c:
        role = "server"
    else:
        continue
    d = dict(x.split(":", 1) for x in s.splitlines() if ":" in x)
    seen.setdefault(role, ",".join(d["Uid"].split()) + "/" + ",".join(d["Groups"].split()))
for r in ("supervisor", "dashboard", "server"):
    print(r, seen.get(r, "missing"))'
# every live process whose real or effective uid is the game server's (1000): "pid command line"
LEFTPY='import os
for p in os.listdir("/proc"):
    if not p.isdigit():
        continue
    try:
        s = open("/proc/%s/status" % p).read()
        c = open("/proc/%s/cmdline" % p, "rb").read()
    except OSError:
        continue
    d = dict(x.split(":", 1) for x in s.splitlines() if ":" in x)
    if d.get("State", "").strip()[:1] in ("Z", "X"):
        continue
    if "1000" in d["Uid"].split()[:2]:
        print(p, c.replace(b"\0", b" ").decode("utf-8", "replace").strip())'
# what the dashboard user (uid 1001, group 1000) can do: switches users the way the supervisor starts the dashboard
# (root keeps SETUID/SETGID in the container), then writes files and control requests as dashboard.py does.
# Argument "check" (default) or "stop" (asks the supervisor to stop the game server).
ASDASH='import json, os, sys, time, uuid
os.setgroups([1000])
os.setgid(1001)
os.setuid(1001)
os.chdir("/home/container")
def ask(action):
    rid = uuid.uuid4().hex
    p = "/tmp/easyserver/ctl-in/" + rid
    fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"id": rid, "action": action}, f)
    os.replace(p + ".tmp", p + ".req")
    out = "/tmp/easyserver/ctl-out/" + rid + ".json"
    for _ in range(240):
        if os.path.exists(out):
            time.sleep(0.05)
            with open(out, encoding="utf-8") as f:
                return json.load(f)
        time.sleep(0.25)
    raise SystemExit("no answer to " + action)
if (sys.argv[1:] or ["check"])[0] == "stop":
    r = ask("stop")
    if r.get("ok") is not True:
        raise SystemExit("stop: " + json.dumps(r))
    print("ok")
    raise SystemExit(0)
# ServerConfig.toml rewritten in place with the same bytes and exactly the flags of open_shared(create=False):
# no O_CREAT, so a host with fs.protected_regular=2 lets the dashboard save the config in the sticky top folder
nf = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
fd = os.open("ServerConfig.toml", os.O_RDONLY | nf)
data = b""
while True:
    b = os.read(fd, 65536)
    if not b:
        break
    data += b
os.close(fd)
fd = os.open("ServerConfig.toml", os.O_WRONLY | os.O_TRUNC | nf)
os.write(fd, data)
os.close(fd)
for name in ("Resources/Client/smoke.zip", "Resources/Server/EasyServerStats/smoke.txt"):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | nf, 0o664)
    os.write(fd, b"smoke")
    os.close(fd)
    os.unlink(name)
with open("Server.log", "rb") as f:
    if b"BeamMP-Server v3.9.3" not in f.read():
        raise SystemExit("Server.log: no version line")
r = ask("nothing")
print(json.dumps(r))
print("ok")'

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
             "dashboard/styles.json", "dashboard/maps.json"):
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
# Docker user split (1.24.0): no USER in the image; it starts as root and gives the server and the dashboard users
[[ -z "$(docker image inspect -f '{{.Config.User}}' "$IMAGE")" ]] || fail "the image has a USER: it must start as root and switch users"
ok "program files are root's and read-only for the container user; the asset name is right; starts as root and switches users"
echo "fs.protected_regular on this runner: $(cat /proc/sys/fs/protected_regular 2>/dev/null || echo unknown)"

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
write_config() {   # data folder: the config with the key pasted in
  cat > "$1/ServerConfig.toml" <<EOF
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
}
V1="$(new_volume data)"
fake_server "$V1"
write_config "$V1"
own_volume "$V1"

run_box smoke-1 "$V1"
wait_log smoke-1 "$READY" 60 || fail "no '$READY' within 60 s"
ok "ready line"
log_has smoke-1 "$MSG_USERS_PANEL_988" || fail "the console does not say that the panel runs everything as one user"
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

# ------------------------------------------------------------------ 5. a 1.23-style volume in one-user plain Docker
# (Docker user split, 1.24.0) plain fake_server here: in one-user mode the nosy server's renames would work
V5="$(new_volume split)"
fake_server "$V5"
write_config "$V5"
own_volume "$V5" 1000
run_split smoke-5a "$V5" --user 1000:1000
wait_log smoke-5a "$READY" 60 || fail "no '$READY' within 60 s (one user, --user 1000:1000)"
log_has smoke-5a "$MSG_USERS_ONE_1000" || fail "the console does not say that --user runs everything as one user"
S5A="$(session smoke-5a)" || fail "/api/session did not answer over HTTPS (one user)"
[[ "$(sudo stat -c '%u' "$V5/.easyserver")" == 1000 ]] || fail ".easyserver is not owned by 1000 with --user 1000:1000"
[[ "$(sudo stat -c '%u' "$V5/.easyserver/secrets.container")" == 1000 ]] || fail "secrets.container is not owned by 1000 with --user 1000:1000"
sudo test -f "$V5/.easyserver/tls/key.pem" || fail "the dashboard made no TLS key (one user)"
ok "--user 1000:1000: one user, the volume looks like a 1.23 one"
stop_box smoke-5a int
# what a 1.23 plugin (same uid as the dashboard then) could have planted: a hard link to the TLS key in Resources and
# a link in .easyserver that points the dashboard's files at the server's folder. Made with sudo, then given to 1000:
# the runner's temp folder is 0700, so uid 1000 itself can't reach the volume from the host.
sudo mkdir -p "$V5/Resources/Server/x"
sudo chown 1000:1000 "$V5/Resources/Server/x"
sudo ln "$V5/.easyserver/tls/key.pem" "$V5/Resources/Server/x/key.pem"
sudo ln -s ../Resources "$V5/.easyserver/planted"
sudo chown -h 1000:1000 "$V5/.easyserver/planted"
# (1.24.0 final pass) ACLs for uid 1000 on .easyserver and tls, also as default ACLs for files made later: chmod
# alone would keep them in force, so the nosy probes list-data and settings would work
ACL5=0
if command -v setfacl >/dev/null 2>&1; then
  sudo setfacl -m u:1000:rwx -m d:u:1000:rwx "$V5/.easyserver" "$V5/.easyserver/tls" || fail "could not plant the ACLs"
  ACL5=1
fi
# and a FIFO where the dashboard writes its state (it would hang the dashboard)
sudo mkfifo -m 666 "$V5/.easyserver/state.json.tmp"
sudo chown 1000:1000 "$V5/.easyserver/state.json.tmp"
mkdir -p "$WORK/nosy"
nosy_server "$WORK/nosy"
sudo install -m 755 -o 1000 -g 1000 "$WORK/nosy/BeamMP-Server" "$V5/BeamMP-Server"

# ------------------------------------------------------------------ 6. the same volume in plain Docker (split)
run_split smoke-5 "$V5"
wait_log smoke-5 "$READY" 60 || fail "no '$READY' within 60 s (separate users)"
log_has smoke-5 "$MSG_USERS_SPLIT" || fail "the console does not say that the users are split"
log_has smoke-5 "$MSG_MIGRATED" || fail "the 1.23 volume was not given to the dashboard's user"
log_has smoke-5 "$MSG_LINKS_REMOVED_1" || fail "the planted link in .easyserver was not reported as removed"
if log_has smoke-5 "$MSG_NO_HUNT"; then fail "the leftover hunt is off although tini is PID 1"; fi
if sudo test -L "$V5/.easyserver/planted" || sudo test -e "$V5/.easyserver/planted"; then
  fail "the planted link in .easyserver is still there"
fi
sudo test -d "$V5/Resources" || fail "the planted link's target (Resources) was removed instead of the link"
read -r m u <<<"$(sudo stat -c '%a %u' "$V5/.easyserver/tls/key.pem")"
(( (8#$m & 8#077) == 0 )) && [[ "$u" == 1001 ]] || fail "tls/key.pem (hard-linked into Resources) is $m owned by $u"
ok "split start: users split, volume migrated, planted link removed, hard-linked TLS key locked ($m, uid $u)"
for want in ". 1770 0 1000" ".easyserver 750 1001 1001" ".easyserver/secrets.container 600 0 0" \
            "ServerConfig.toml 660 1000 1000" "Resources/Client 2770 1000 1000" "BeamMP-Server 755 0 0"; do
  path="${want%% *}"
  got="$path $(sudo stat -c '%a %u %g' "$V5/$path")"
  [[ "$got" == "$want" ]] || fail "owner/mode: want '$want', got '$got'"
done
ok "owners and modes: top 1770 root:1000, .easyserver 750 1001, key store root 600, config 660, Resources/Client 2770, BeamMP-Server root 755"
if [[ $ACL5 == 1 ]]; then
  acl="$(sudo getfacl -p --skip-base "$V5/.easyserver" "$V5/.easyserver/tls" 2>/dev/null || true)"
  [[ -z "$acl" ]] || fail "planted ACLs are still on the dashboard's folders: $acl"
  ok "the planted ACLs were removed"
else
  echo "note - setfacl is not installed here: the planted-ACL check was skipped"
fi
if sudo test -p "$V5/.easyserver/state.json.tmp"; then fail "the planted FIFO in .easyserver is still there"; fi
log_has smoke-5 "Removed 1 pipes or sockets from the dashboard's folder." || fail "the planted FIFO was not reported as removed"
ok "the planted FIFO in .easyserver was removed"
users="$(docker exec smoke-5 python3 -I -c "$USERSPY")" || fail "could not read the process users"
grep -qx "supervisor 0,0,0,0/.*" <<<"$users" || fail "the supervisor does not run as root: $users"
grep -qx "dashboard 1001,1001,1001,1001/1000" <<<"$users" || fail "the dashboard is not uid 1001 in group 1000: $users"
grep -qx "server 1000,1000,1000,1000/" <<<"$users" || fail "the game server is not uid 1000 without extra groups: $users"
ok "processes: supervisor root, dashboard 1001 (+ group 1000), game server 1000 (no extra groups)"
check_nosy smoke-5 "$V5"
out="$(docker exec smoke-5 python3 -I -c "$ASDASH" 2>&1)" || fail "the dashboard's user could not do its work: $out"
grep -qF "\"msg\": \"$ANS_NOT_AVAILABLE\"" <<<"$out" || fail "the control request of the dashboard's user got no answer: $out"
[[ "$(tail -n 1 <<<"$out")" == ok ]] || fail "the dashboard's user check did not finish: $out"
ok "as uid 1001: config saved in place without O_CREAT, mod and plugin files written, Server.log read, control request answered"
S5="$(session smoke-5)" || fail "/api/session did not answer over HTTPS (separate users)"
python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["container"] == "docker", d["container"]
assert d["https"] is True, "https"
assert d["needs_setup"] is False, "needs_setup"
' "$S5" || fail "/api/session is not what a plain Docker container should say"
ok "/api/session over HTTPS as uid 1001: container=docker"
left="$(docker exec smoke-5 python3 -I -c "$LEFTPY")" || fail "could not list the game server user's processes"
grep -q "sleep 600" <<<"$left" || fail "the nosy server left no background process to hunt: $left"
out="$(docker exec smoke-5 python3 -I -c "$ASDASH" stop 2>&1)" || fail "the stop request failed: $out"
for ((i = 0; i < 10; i++)); do
  left="$(docker exec smoke-5 python3 -I -c "$LEFTPY")" || fail "could not list the game server user's processes"
  [[ -z "$left" ]] && break
  sleep 1
done
[[ -z "$left" ]] || fail "processes of the game server's user outlived the stop: $left"
ok "after a stop no process of the game server's user is left (the plugin's leftover was ended)"
changes="$(docker diff smoke-5 | grep -vE '^[ACD] /tmp(/|$)' || true)"
[[ -z "$changes" ]] || fail "files written outside the data folder and /tmp (separate users): $changes"
ok "nothing written outside the data folder and /tmp (separate users)"
stop_box smoke-5 int

# ------------------------------------------------------------------ 7. second start: nothing more to change
sudo rm -f "$V5/Resources/Server/nosy.out"
run_split smoke-6 "$V5"
wait_log smoke-6 "$READY" 60 || fail "no '$READY' within 60 s (second split start)"
log_has smoke-6 "$MSG_USERS_SPLIT" || fail "the console does not say that the users are split (second start)"
if log_has smoke-6 "$MSG_MIGRATED"; then fail "the second start moved the dashboard's files again"; fi
if log_has smoke-6 "links from the dashboard's folder"; then fail "the second start removed links again"; fi
ok "second start: no migration, no links removed"
check_nosy smoke-6 "$V5"
stop_box smoke-6 stop

# ------------------------------------------------------------------ 8. root without the six rights (1.23 compose file)
V8="$(new_volume norights)"
fake_server "$V8"
write_config "$V8"
own_volume "$V8" 1000
sudo find "$V8" -printf '%U:%G %m %p\n' | sort > "$WORK/v8.before"
NAMES+=(smoke-norights)
CUR=smoke-norights
docker run -d --name smoke-norights --read-only --tmpfs /tmp:mode=1777 --cap-drop ALL \
  --security-opt no-new-privileges:true -e EASY_OWNER_PASSWORD -v "$V8:/home/container" "$IMAGE" >/dev/null
code="$(timeout 30 docker wait smoke-norights)" || fail "smoke-norights did not stop within 30 s"
[[ "$code" == 1 ]] || fail "smoke-norights exited with $code, not 1"
log_has smoke-norights "$MSG_NO_RIGHTS" || fail "without the six rights the console does not say what to add"
if log_leaks smoke-norights; then fail "smoke-norights: the console shows the password or the key"; fi
sudo find "$V8" -printf '%U:%G %m %p\n' | sort > "$WORK/v8.after"
cmp -s "$WORK/v8.before" "$WORK/v8.after" || fail "without the rights the volume was changed: $(diff "$WORK/v8.before" "$WORK/v8.after" || true)"
ok "root without the six rights: exit 1, says what to add, the volume is untouched"

CUR=""
echo "All Docker smoke tests passed."
