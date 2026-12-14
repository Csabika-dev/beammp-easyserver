#!/usr/bin/env bash
# =============================================================================
#  BeamMP EasyServer - Linux installer
#  One script that preps the machine and installs a BeamMP server as a
#  background service that starts on boot.
#
#  Usage:
#    sudo bash install.sh                 # interactive wizard
#    sudo bash install.sh --key XXXX      # skip the key question
#    sudo bash install.sh --unattended --key XXXX --name "My Server"
#    sudo bash install.sh --update        # update server binary only
#    sudo bash install.sh --uninstall     # remove everything
#
#  Not affiliated with the BeamMP team. BeamMP: https://beammp.com
# =============================================================================
set -euo pipefail

EASY_VERSION="1.27.0"
INSTALL_DIR="/opt/beammp-server"
SERVICE_USER="beammp"
DASH_USER="beammp-dash"
SERVICE_NAME="beammp-server"
HELPER="/usr/local/bin/beammp"
LOGIND_DROPIN="/etc/systemd/logind.conf.d/99-beammp-easyserver.conf"
RELEASE_BASE="https://github.com/BeamMP/BeamMP-Server/releases/latest/download"
# Where the extra files (mod page, virus scanner) are downloaded from when this
# script is run with "curl ... | sudo bash" instead of from the downloaded ZIP:
REPO_RAW="https://raw.githubusercontent.com/Csabika-dev/beammp-easyserver/main"
# Root-owned locations (the "beammp" user must never be able to change these)
ES_DIR="/usr/local/lib/beammp-easyserver"     # scripts
SECRETS_KEY_DIR="/etc/beammp-easyserver"       # unlock key + settings
STATE_DIR="/var/lib/beammp-easyserver"         # encrypted keys
DATA_DIR="$INSTALL_DIR/.easyserver"            # dashboard data (owned by beammp-dash)
KEYMASTER_URL="https://keymaster.beammp.com"
# The dashboard's updater only runs an installer that knows "--self-update" (see self_update
# below), and it finds that out by looking for the next line. Keep it exactly like this.
# selfupdate-mode: 1

# ---- defaults (can be overridden by flags) ----------------------------------
OPT_KEY=""
OPT_NAME=""
OPT_MAP=""
OPT_PLAYERS=""
OPT_CARS=""
OPT_PORT=""
OPT_PRIVATE=""
OPT_LAPTOP=""        # yes / no / "" (= ask)
OPT_MODPAGE=""       # yes / no / "" (= ask)
OPT_VTKEY=""         # VirusTotal API key (optional)
OPT_IMPORT=""        # an old BeamMP server folder to bring in after the install (absolute path)
MODS_PORT=30815
OPT_UNATTENDED=0
MODE="install"
ORIG_ARGS=("$@")

# ---- pretty output -----------------------------------------------------------
if [[ -t 1 ]]; then
  C_RESET=$'\e[0m'; C_BOLD=$'\e[1m'; C_GREEN=$'\e[32m'; C_YELLOW=$'\e[33m'
  C_RED=$'\e[31m'; C_CYAN=$'\e[36m'
else
  C_RESET=""; C_BOLD=""; C_GREEN=""; C_YELLOW=""; C_RED=""; C_CYAN=""
fi
step() { echo; echo "${C_CYAN}${C_BOLD}==> $*${C_RESET}"; }
ok()   { echo "${C_GREEN}  [OK]${C_RESET} $*"; }
warn() { echo "${C_YELLOW}  [!]${C_RESET} $*"; }
die()  { echo "${C_RED}${C_BOLD}  [ERROR]${C_RESET} $*" >&2; pause_if_terminal; exit 1; }

pause_if_terminal() {
  # Keeps the window open when the script was started by double-clicking.
  # (not on a Mac: there this runs inside the VM, in the Mac's own Terminal window, which stays open)
  if [[ $OPT_UNATTENDED -eq 0 && -t 0 && "${EASY_HOST:-}" != mac ]]; then
    read -r -p "Press Enter to close..." _ </dev/tty || true
  fi
}

# Read from the real keyboard even when piped through "curl | sudo bash".
ask() { # ask "Question" "default" -> echoes answer
  local q="$1" def="${2:-}" ans=""
  if [[ $OPT_UNATTENDED -eq 1 || ! -r /dev/tty ]]; then echo "$def"; return; fi
  if [[ -n "$def" ]]; then
    read -r -p "  $q [${def}]: " ans </dev/tty || true
  else
    read -r -p "  $q: " ans </dev/tty || true
  fi
  echo "${ans:-$def}"
}
ask_yn() { # ask_yn "Question" Y|N -> returns 0 for yes
  local q="$1" def="${2:-Y}" ans
  ans=$(ask "$q (y/n)" "$def")
  [[ "$ans" =~ ^[Yy] ]]
}

usage() {
  sed -n '2,16p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'
  cat <<EOF
Options:
  --key KEY          BeamMP AuthKey (get one at $KEYMASTER_URL)
  --name NAME        Server name
  --map MAP          Map folder name, e.g. gridmap_v2, west_coast_usa, italy
  --players N        Max players (default 8)
  --cars N           Max cars per player (default 1)
  --port N           Port (default 30814)
  --public / --private   Show / hide the server in the public server list
  --laptop-mode yes|no   Keep running with the lid closed, never sleep
  --mod-page yes|no      Drag & drop mod upload web page (port $MODS_PORT)
  --virustotal KEY       VirusTotal API key for the mod virus check (optional)
  --import DIR       Bring in a BeamMP server you already run (see the dashboard after install)
  --unattended       Don't ask any questions, use defaults/flags
  --update           Only download the newest server version
  --uninstall        Remove the server, service and settings
  -h, --help         Show this help
EOF
}

# ---- parse flags -------------------------------------------------------------
while [[ $# -gt 0 ]]; do
  case "$1" in
    --key) OPT_KEY="${2:-}"; shift 2;;
    --name) OPT_NAME="${2:-}"; shift 2;;
    --map) OPT_MAP="${2:-}"; shift 2;;
    --players) OPT_PLAYERS="${2:-}"; shift 2;;
    --cars) OPT_CARS="${2:-}"; shift 2;;
    --port) OPT_PORT="${2:-}"; shift 2;;
    --public) OPT_PRIVATE="false"; shift;;
    --private) OPT_PRIVATE="true"; shift;;
    --laptop-mode) OPT_LAPTOP="${2:-}"; shift 2;;
    --mod-page) OPT_MODPAGE="${2:-}"; shift 2;;
    --virustotal) OPT_VTKEY="${2:-}"; shift 2;;
    --import) [[ -n "${2:-}" ]] || { echo "--import needs the folder of your old BeamMP server"; exit 1; }
              OPT_IMPORT=$(readlink -f -- "$2") || { echo "No such folder: $2"; exit 1; }; shift 2;;   # absolute now, before any cd
    --unattended|-y) OPT_UNATTENDED=1; shift;;
    --update) MODE="update"; shift;;
    --uninstall) MODE="uninstall"; shift;;
    --self-update) MODE="selfupdate"; OPT_UNATTENDED=1; shift;;   # not for people: see self_update
    -h|--help) usage; exit 0;;
    *) echo "Unknown option: $1"; usage; exit 1;;
  esac
done

# ---- become root -------------------------------------------------------------
if [[ $EUID -ne 0 ]]; then
  [[ "$MODE" != selfupdate ]] || exit 3     # only the updater starts that, and it is root already
  if [[ -f "${BASH_SOURCE[0]:-}" ]]; then
    echo "Administrator rights are needed. Enter your password:"
    exec sudo bash "$(readlink -f "${BASH_SOURCE[0]}")" ${ORIG_ARGS[@]+"${ORIG_ARGS[@]}"}
  fi
  die "Please run with sudo:  curl -fsSL <url>/install.sh | sudo bash"
fi

command -v systemctl >/dev/null || die "This installer needs systemd (Ubuntu, Mint, Debian, Fedora, Arch... all have it)."

# ---- detect system -----------------------------------------------------------
detect_system() {
  [[ -r /etc/os-release ]] || die "Cannot detect your Linux version (/etc/os-release missing)."
  # shellcheck disable=SC1091
  . /etc/os-release
  OS_PRETTY="${PRETTY_NAME:-Linux}"

  local pi=""
  grep -qi "raspberry pi" /proc/device-tree/model 2>/dev/null && pi=1
  case "$(uname -m)" in
    x86_64|amd64) ARCH="x86_64";;
    aarch64|arm64) ARCH="arm64";;
    *) if [[ -n "$pi" ]]; then
         die "This Raspberry Pi runs a 32-bit system. The BeamMP server needs the 64-bit Raspberry Pi OS (a Pi 3, 4 or 5) - put it on the card with Raspberry Pi Imager, then run this again."
       fi
       die "Your CPU type ($(uname -m)) has no official BeamMP server build. Needs 64-bit x86 or ARM64.";;
  esac
  # 32-bit Raspberry Pi OS on a Pi 4/5 runs a 64-bit kernel, so uname says aarch64 while the programs are 32-bit
  if [[ "$ARCH" == "arm64" ]] && { [[ "$(getconf LONG_BIT 2>/dev/null)" == "32" ]] ||
       [[ "$(dpkg --print-architecture 2>/dev/null)" == armhf ]]; }; then
    die "This system is 32-bit (only its kernel is 64-bit). The BeamMP server needs a 64-bit system${pi:+ - on a Raspberry Pi, the 64-bit Raspberry Pi OS from Raspberry Pi Imager}."
  fi
  if [[ -n "$pi" ]]; then
    local mem_mb
    mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)
    if [[ "${mem_mb:-0}" -gt 0 && "$mem_mb" -lt 1800 ]]; then
      warn "This Raspberry Pi has ${mem_mb} MB of memory. It runs, but keep it to a few players and small mods - 4 GB or more is better."
    fi
  fi

  PKG=""
  command -v apt-get >/dev/null && PKG="apt"
  [[ -z "$PKG" ]] && command -v dnf >/dev/null && PKG="dnf"
  [[ -z "$PKG" ]] && command -v pacman >/dev/null && PKG="pacman"
  [[ -z "$PKG" ]] && command -v zypper >/dev/null && PKG="zypper"

  local ubuntu_cn="${UBUNTU_CODENAME:-}" debian_cn="${DEBIAN_CODENAME:-}"
  [[ -z "$ubuntu_cn" && "${ID:-}" == "ubuntu" ]] && ubuntu_cn="${VERSION_CODENAME:-}"
  [[ -z "$debian_cn" && "${ID:-}" == "debian" ]] && debian_cn="${VERSION_CODENAME:-}"
  # LMDE and other Debian-based distros without the variables above
  if [[ -z "$ubuntu_cn" && -z "$debian_cn" && -r /etc/debian_version ]]; then
    case "$(cut -d. -f1 /etc/debian_version)" in
      12|bookworm*) debian_cn="bookworm";;
      13|trixie*) debian_cn="trixie";;
      *) debian_cn="$(cut -d/ -f1 /etc/debian_version)";;
    esac
  fi

  SUPPORT="official"
  if [[ -n "$ubuntu_cn" ]]; then
    case "$ubuntu_cn" in
      trusty|xenial|bionic|focal)
        die "$OS_PRETTY is too old for the BeamMP server. Use Ubuntu 22.04+ / Linux Mint 21+.";;
      jammy) DISTRO="ubuntu.22.04";;
      *) DISTRO="ubuntu.24.04";;   # noble and anything newer
    esac
  elif [[ -n "$debian_cn" ]]; then
    case "$debian_cn" in
      buster|bullseye|10*|11*) die "$OS_PRETTY is too old. Use Debian 12+ / LMDE 6+.";;
      bookworm) DISTRO="debian.12";;
      *) DISTRO="debian.13";;      # trixie and newer
    esac
  else
    DISTRO="ubuntu.24.04"
    SUPPORT="best-effort"
  fi
  ASSET="BeamMP-Server.${DISTRO}.${ARCH}"
}

# ---- dependencies ------------------------------------------------------------
install_deps() {
  step "Installing what the server needs"
  case "$PKG" in
    apt)
      export DEBIAN_FRONTEND=noninteractive
      apt-get update -qq || warn "apt update had problems, continuing anyway"
      apt-get install -y -qq curl ca-certificates liblua5.3-0 python3 openssl util-linux ethtool >/dev/null
      ;;
    dnf)    dnf install -y -q curl ca-certificates python3 openssl compat-lua-libs || dnf install -y -q curl python3 openssl lua;;
    pacman) pacman -Sy --noconfirm --needed curl ca-certificates python openssl lua53;;
    zypper) zypper --non-interactive install curl ca-certificates python3 openssl liblua5_3-5 || true;;
    *) warn "Unknown package manager - make sure curl and Lua 5.3 are installed.";;
  esac
  command -v curl >/dev/null || die "curl could not be installed."
  command -v openssl >/dev/null || die "openssl could not be installed (needed to encrypt your keys)."
  command -v setpriv >/dev/null || die "setpriv (util-linux) is missing."
  ok "Dependencies installed"
}

# Some distros name the Lua 5.3 library differently - make the server find it.
fix_lua_link() {
  local bin="$INSTALL_DIR/BeamMP-Server"
  command -v ldd >/dev/null || return 0
  local libs
  libs=$(ldd "$bin" 2>&1 || true)
  if [[ "$libs" == *"liblua5.3.so.0 => not found"* ]]; then
    local found
    found=$(find /usr/lib /usr/lib64 /usr/local/lib -maxdepth 3 \
      \( -name 'liblua5.3.so*' -o -name 'liblua-5.3.so*' \) 2>/dev/null | head -n1 || true)
    if [[ -n "$found" ]]; then
      ln -sf "$found" /usr/local/lib/liblua5.3.so.0
      ldconfig || true
      ok "Linked Lua library ($found)"
    fi
  fi
  libs=$(ldd "$bin" 2>&1 || true)
  if [[ "$libs" == *"not found"* ]]; then
    warn "Some libraries are missing:"
    grep "not found" <<<"$libs" | sed 's/^/      /'
    warn "The server may not start. Please open an issue on GitHub with the lines above."
  fi
}

# ---- download ----------------------------------------------------------------
download_server() {
  step "Downloading the latest BeamMP server ($ASSET)"
  local tmp
  tmp=$(mktemp)
  if ! curl -fL --retry 3 --connect-timeout 15 --progress-bar \
        -o "$tmp" "$RELEASE_BASE/$ASSET"; then
    rm -f "$tmp"
    die "Download failed. Check your internet connection."
  fi
  install -m 0755 -o "$SERVICE_USER" -g "$SERVICE_USER" "$tmp" "$INSTALL_DIR/BeamMP-Server"
  rm -f "$tmp"
  ok "Server downloaded"
}

# ---- extra files from the repo -----------------------------------------------
SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

# Files lying next to this script end up running as root (control.py) or as the
# dashboard, so they are only used when this really is the downloaded ZIP / git
# folder AND nobody but root or the person who ran sudo could have put them
# there. Anything else (for example a copy of this script saved in /tmp, where
# every account on the machine can drop a "control.py") is ignored and the
# files are downloaded instead.
# "The person who ran sudo": sudo/pkexec say so; after "su -" it is the account
# that logged in (the kernel keeps that, a service account never has one).
TRUST_UID="${SUDO_UID:-${PKEXEC_UID:-}}"
[[ -n "$TRUST_UID" ]] || TRUST_UID=$(cat /proc/self/loginuid 2>/dev/null || true)
[[ "$TRUST_UID" =~ ^[0-9]+$ && "$TRUST_UID" != 4294967295 ]] || TRUST_UID=0
# A self-update is started by root's own updater from a folder it made itself: there, only root counts.
[[ "$MODE" != selfupdate ]] || TRUST_UID=0
own_group() { # own_group GID UID - is it that user's personal group, with nobody else in it?
  local name members
  name=$(id -nu "$2" 2>/dev/null) || return 1
  [[ "$(id -g "$2" 2>/dev/null)" == "$1" ]] || return 1
  members=$(getent group "$1" | cut -d: -f4)
  [[ -z "$members" || "$members" == "$name" ]] || return 1
  # accounts that have it as their MAIN group are not in that list
  [[ "$(getent passwd | awk -F: -v g="$1" '$4 == g' | wc -l)" -le 1 ]]
}
safe_owner() { # safe_owner PATH [sticky-ok] - only root / the sudo user can change or replace it
  local u g m
  read -r u g m < <(stat -c '%u %g %a' -- "$1" 2>/dev/null) || return 1
  [[ "$u" =~ ^[0-9]+$ && "$m" =~ ^[0-7]+$ ]] || return 1
  [[ "$u" == 0 || "$u" == "$TRUST_UID" ]] || return 1
  m=$((8#$m))
  if (( m & 8#022 )); then
    # A folder ABOVE the files may be shared if it has the sticky bit (like
    # /tmp): there nobody can swap or remove somebody else's entry.
    if [[ "${2:-}" == sticky-ok && -d "$1" && ! -L "$1" ]] && (( m & 8#1000 )); then return 0; fi
    if (( m & 8#002 )); then return 1; fi          # writable by everyone
    own_group "$g" "$u" || return 1                # writable by a group: only the owner's personal one
  fi
  return 0
}
local_root() { # prints the folder that holds dashboard/ and linux/, if it can be trusted
  local root p
  [[ -n "$SCRIPT_DIR" ]] || return 1
  # the git folder (linux/install.sh, with dashboard/ beside linux/), or the release ZIP
  # (install.sh and control.py with dashboard/ right next to them)
  for root in "$SCRIPT_DIR/.." "$SCRIPT_DIR"; do
    [[ -f "$root/dashboard/dashboard.py" ]] || continue
    [[ -f "$root/linux/control.py" || ( "$root" == "$SCRIPT_DIR" && -f "$root/control.py" ) ]] || continue
    root=$(cd "$root" && pwd -P) || return 1
    safe_owner "$root" || return 1
    p=$(dirname "$root")                 # every folder above it, up to /
    while :; do
      safe_owner "$p" sticky-ok || return 1
      [[ "$p" == / ]] && break
      p=$(dirname "$p")
    done
    printf '%s\n' "$root"; return 0
  done
  return 1
}
LOCAL_ROOT=$(local_root) || LOCAL_ROOT=""
# In the release ZIP the files of linux/ lie next to install.sh, not in a linux/ folder.
LOCAL_FLAT=""
if [[ -n "$LOCAL_ROOT" && ! -f "$LOCAL_ROOT/linux/control.py" ]]; then LOCAL_FLAT=1; fi
local_file() { # local_file REPO/PATH - prints the trusted local copy, if there is one
  local rel="$1" p="$LOCAL_ROOT" part parts
  [[ -n "$LOCAL_ROOT" && "$rel" != *..* && "$rel" != /* ]] || return 1
  [[ -z "$LOCAL_FLAT" ]] || rel="${rel#linux/}"
  IFS=/ read -ra parts <<<"$rel"
  for part in "${parts[@]}"; do
    p="$p/$part"
    [[ ! -L "$p" ]] && safe_owner "$p" || return 1
  done
  [[ -f "$p" ]] || return 1
  printf '%s\n' "$p"
}
fetch_file() { # fetch_file REPO/PATH DEST - from the downloaded ZIP, or from GitHub
  local rel="$1" c t
  if c=$(local_file "$rel"); then install -m 0644 "$c" "$2"; return 0; fi
  # a self-update installs the release it was started from (the updater checked that one) - nothing else
  [[ "$MODE" != selfupdate ]] || die "$rel is not in this release - a self-update downloads nothing"
  # download to a private temp file; "install" replaces a link instead of following it
  t=$(mktemp)
  curl -fsSL --retry 3 -o "$t" "$REPO_RAW/$rel" || { rm -f "$t"; die "Could not download $rel from $REPO_RAW"; }
  install -m 0644 "$t" "$2"; rm -f "$t"
}

fetch_optional() { # like fetch_file, but a missing file is skipped instead of stopping the install
  local rel="$1" c t
  if c=$(local_file "$rel"); then install -m 0644 "$c" "$2"; return 0; fi
  [[ "$MODE" != selfupdate ]] || return 0      # (see fetch_file)
  t=$(mktemp)
  if curl -fsSL --retry 2 -o "$t" "$REPO_RAW/$rel"; then install -m 0644 "$t" "$2"; fi
  rm -f "$t"
  return 0
}

drop_links() { # paths root writes to inside the server folder must be real files/folders
  local p
  for p in "$INSTALL_DIR/ServerConfig.toml" "$INSTALL_DIR/BeamMP-Server" "$INSTALL_DIR/servers" \
           "$INSTALL_DIR/.easyserver" "$INSTALL_DIR/Resources" "$INSTALL_DIR/Resources/Client" \
           "$INSTALL_DIR/Resources/Client-disabled" "$INSTALL_DIR/Resources/Quarantine" \
           "$INSTALL_DIR/Resources/.uploading" "$INSTALL_DIR/Resources/Server" \
           "$INSTALL_DIR/Resources/Server/EasyServerStats" \
           "$INSTALL_DIR/Resources/Server/EasyServerStats/main.lua" \
           "$INSTALL_DIR/.easyserver/dashboard.json"; do
    if [[ -L "$p" ]]; then rm -f "$p"; warn "Removed an unexpected link: $p"; fi
  done
}

quiesce_users() { # nothing may run as the two service users while root works in their folders
  # "systemctl stop" ends the services, but a hacked dashboard or game server
  # could have left a timed job (cron / at) or a stray process behind that
  # swaps a folder for a link in the middle of the install. Neither account is
  # a login account, so they have no jobs of their own to lose.
  local u
  for u in "$SERVICE_USER" "$DASH_USER"; do
    id "$u" >/dev/null 2>&1 || continue
    if command -v crontab >/dev/null; then crontab -r -u "$u" 2>/dev/null || true; fi
    if command -v atq >/dev/null && command -v atrm >/dev/null; then
      atq 2>/dev/null | awk -v u="$u" '$NF == u {print $1}' | xargs -r atrm 2>/dev/null || true
    fi
    if command -v pkill >/dev/null; then pkill -KILL -u "$u" 2>/dev/null || true; fi
  done
}

# ---- encrypted key storage -----------------------------------------------------
# Your BeamMP AuthKey, VirusTotal key and mod page password are stored
# AES-256 encrypted in $STATE_DIR/secrets.enc. The unlock key is a separate
# file in $SECRETS_KEY_DIR. Both are readable by root only. Keys are only
# decrypted in memory when a program starts - never written to ServerConfig.toml.
setup_secrets() {
  mkdir -p "$ES_DIR" "$SECRETS_KEY_DIR" "$STATE_DIR" "$DATA_DIR"
  chown root:root "$ES_DIR" "$SECRETS_KEY_DIR" "$STATE_DIR"
  chmod 755 "$ES_DIR" "$SECRETS_KEY_DIR"; chmod 700 "$STATE_DIR"
  # (with what is in it: the installer edits dashboard.json as that user, see AS_DASH_USER)
  chown -R "$DASH_USER:$DASH_USER" "$DATA_DIR"; chmod 750 "$DATA_DIR"
  if [[ ! -s "$SECRETS_KEY_DIR/master.key" ]]; then
    ( umask 077; openssl rand -hex 32 >"$SECRETS_KEY_DIR/master.key" )
  fi
  chmod 600 "$SECRETS_KEY_DIR/master.key"
  write_launchers
}

put_script() { # put_script FILE MODE <text - a root-owned script, moved into place in one step
  # (a self-update runs while the servers do: a launch.sh that is just starting a server keeps
  # reading the old file instead of a half-written new one)
  cat >"$1.new"
  chown root:root "$1.new"; chmod "$2" "$1.new"
  mv -f "$1.new" "$1"
}

write_launchers() { # the key store, and the script that starts the server and the dashboard
  put_script "$ES_DIR/secrets.sh" 700 <<'SECRETS_EOF'
#!/usr/bin/env bash
# BeamMP EasyServer encrypted key store (root only).
#   secrets.sh get NAME          print a value
#   secrets.sh set NAME          read the value from stdin and store it encrypted
#   secrets.sh unset NAME
#   secrets.sh has NAME          exit 0 if set
set -euo pipefail
umask 077
KEY=/etc/beammp-easyserver/master.key
STORE=/var/lib/beammp-easyserver/secrets.enc
[[ $EUID -eq 0 ]] || { echo "secrets.sh must run as root" >&2; exit 1; }
[[ -s $KEY ]] || { echo "missing $KEY" >&2; exit 1; }
dec() { [[ -s $STORE ]] && openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:$KEY" -in "$STORE" || true; }
enc() { openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass "file:$KEY" -out "$STORE.tmp"; chmod 600 "$STORE.tmp"; mv -f "$STORE.tmp" "$STORE"; }
name_ok() { [[ "${1:-}" =~ ^[A-Z_][A-Z0-9_]*$ ]] || { echo "bad name" >&2; exit 1; }; }
case "${1:-}" in
  get)   name_ok "${2:-}"; dec | sed -n "s/^$2=//p" | head -n1 | base64 -d 2>/dev/null || true;;
  has)   name_ok "${2:-}"; dec | grep -q "^$2=";;
  set)   name_ok "${2:-}"; IFS= read -r val || true
         val="${val//$'\r'/}"
         { dec | grep -v "^$2=" || true; printf '%s=%s\n' "$2" "$(printf '%s' "$val" | base64 -w0)"; } | enc;;
  unset) name_ok "${2:-}"; { dec | grep -v "^$2=" || true; } | enc;;
  *)     echo "usage: secrets.sh get|set|unset|has NAME" >&2; exit 1;;
esac
SECRETS_EOF

  # Starts the server / mod page as the beammp user with the keys in memory only
  put_script "$ES_DIR/launch.sh" 700 <<'LAUNCH_EOF'
#!/usr/bin/env bash
# Started by systemd as root: decrypts keys into memory, then drops to an
# unprivileged user ("beammp" for the game server, "beammp-dash" for the
# dashboard). Keys never touch the disk unencrypted.
set -euo pipefail
DIR=/opt/beammp-server; ES=/usr/local/lib/beammp-easyserver
SEC() { "$ES/secrets.sh" get "$1" 2>/dev/null || true; }
AS_SERVER=(setpriv --reuid=beammp --regid=beammp --init-groups --)
AS_DASH=(setpriv --reuid=beammp-dash --regid=beammp-dash --init-groups --)
export HOME=$DIR PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 BEAMMP_DIR=$DIR
# HOME is the game server's folder. Python would load extra code from
# $HOME/.local/lib/python*/site-packages (usercustomize.py, *.pth) - a folder
# the game server user can make. Nothing started here may do that: not the
# dashboard, not the mod check, and least of all the helper that runs as root.
export PYTHONNOUSERSITE=1
export MODSCAN_CACHE=$DIR/.easyserver/scancache.json
case "${1:-}" in
  server)
    # "launch.sh server" = main server, "launch.sh server <id>" = extra server in servers/<id>
    ID="${2:-main}"; KEYNAME=BEAMMP_AUTH_KEY
    if [[ "$ID" != "main" ]]; then
      [[ "$ID" =~ ^[a-z0-9]{1,12}$ && -d "$DIR/servers/$ID" && ! -L "$DIR/servers/$ID" ]] || { echo "unknown server $ID" >&2; exit 1; }
      DIR="$DIR/servers/$ID"; KEYNAME="BEAMMP_AUTH_KEY_${ID^^}"
    elif [[ ! "$ID" =~ ^[a-z0-9]{1,12}$ ]]; then echo "bad server id" >&2; exit 1
    fi
    export HOME=$DIR
    # upload (mod download) speed limits - re-applied because the port may have changed
    # (runs as root: -I = nothing from the game server's folder on Python's search path, see above)
    python3 -I "$ES/control.py" --shape >/dev/null 2>&1 || true
    # safety check of all mods before players can download them
    v=$(SEC VT_API_KEY); [[ -n "$v" ]] && export VT_API_KEY="$v"
    # (with a time limit: a mod made to keep the check busy for ever must not keep the server off for ever)
    "${AS_DASH[@]}" timeout -k 10 3600 python3 -I "$ES/dashboard/modscan.py" --sweep "$DIR/Resources/Client" "$DIR/Resources/Quarantine" \
      || { [[ $? -ne 124 ]] || echo "The mod check took more than an hour and was stopped." >&2; }
    unset VT_API_KEY
    # The BeamMP server rewrites its config file (including the AuthKey) when
    # it starts. So it gets a copy in /run, which is RAM only and vanishes on
    # reboot - the real ServerConfig.toml never contains the key.
    # Security: the folder above is owned by root, so the game server user can
    # never swap files in it for links; root never opens a file in a folder
    # the game server controls - reading and writing is done as "beammp".
    BASE=/run/beammp-easyserver; RUN="$BASE/$ID"
    if [[ -L "$BASE" || ( -e "$BASE" && "$(stat -c %u "$BASE")" != 0 ) ]]; then rm -rf --one-file-system "$BASE"; fi
    mkdir -p "$BASE"; chown root:root "$BASE"; chmod 755 "$BASE"
    rm -rf --one-file-system "$RUN"; mkdir -m 700 "$RUN"; chown beammp:beammp "$RUN"
    cfg=$("${AS_SERVER[@]}" timeout 10 head -c 262144 -- "$DIR/ServerConfig.toml") || { echo "cannot read $DIR/ServerConfig.toml" >&2; exit 1; }
    v=$(SEC "$KEYNAME"); [[ "$v" =~ ^[A-Za-z0-9-]+$ ]] || v=""
    out=""
    while IFS= read -r line || [[ -n "$line" ]]; do
      if [[ -n "$v" && "$line" =~ ^[[:space:]]*AuthKey[[:space:]]*= ]]; then line="AuthKey = \"$v\""
      # no IPv6 on this machine? listen on IPv4 instead of "::"
      elif [[ ! -e /proc/net/if_inet6 && "$line" =~ ^[[:space:]]*IP[[:space:]]*= ]]; then line='IP = "0.0.0.0"'
      fi
      out+="$line"$'\n'
    done <<<"$cfg"
    unset v cfg
    # printf is a shell builtin: the key never shows up in a process list
    printf '%s' "$out" | "${AS_SERVER[@]}" sh -c 'umask 077; cat > "$1"' sh "$RUN/ServerConfig.toml"
    unset out
    cd "$DIR"
    exec "${AS_SERVER[@]}" /opt/beammp-server/BeamMP-Server --config="$RUN/ServerConfig.toml" ;;
  dashboard|mods)
    for n in MODS_PASSWORD VT_API_KEY DISCORD_WEBHOOK SMTP_PASSWORD TOTP_SECRET DISCORD_BOT_TOKEN DUCKDNS_TOKEN NTFY_TOPIC WAKE_TOPIC USERS_KEY TELEGRAM_TOKEN CUSTOM_WEBHOOK SUPPORTER_KEY GDRIVE_SECRET GDRIVE_REFRESH; do
      v=$(SEC "$n"); [[ -n "$v" ]] && export "$n=$v"
    done
    unset v
    # The dashboard believes what is in its data folder (settings, plugin list,
    # backups, its HTTPS key). The folder above it belongs to the game server
    # user, who could move the real folder away and put its own there - so the
    # dashboard only starts on a real folder that belongs to "beammp-dash" and
    # that nobody else can write to (the game server user can't make one).
    DATA="$DIR/.easyserver"
    if [[ -L "$DATA" || ! -d "$DATA" || "$(stat -c %U "$DATA")" != beammp-dash || $(( 8#$(stat -c %a "$DATA") & 8#022 )) -ne 0 ]]; then
      echo "The dashboard's data folder $DATA was replaced or has the wrong owner/permissions - not starting. Check it, then run the installer again." >&2
      exit 1
    fi
    if "$ES/secrets.sh" has BEAMMP_AUTH_KEY; then export HAS_AUTH_KEY=1; fi
    # request/answer folders for the root helper (RAM only)
    mkdir -p /run/beammp-easyserver-ctl /run/beammp-easyserver-ctl-out
    chown beammp-dash:beammp-dash /run/beammp-easyserver-ctl; chmod 700 /run/beammp-easyserver-ctl
    chown root:root /run/beammp-easyserver-ctl-out; chmod 755 /run/beammp-easyserver-ctl-out
    cd "$DIR"
    umask 0002
    # -I: no code from the folder it runs in or from PYTHON* settings (dashboard.py adds its own folder itself)
    exec "${AS_DASH[@]}" python3 -I "$ES/dashboard/dashboard.py" ;;
  *) echo "usage: launch.sh server|dashboard" >&2; exit 1 ;;
esac
LAUNCH_EOF
}

secret_set() { printf '%s\n' "$2" | "$ES_DIR/secrets.sh" set "$1"; }
mask() { local v="$1"; (( ${#v} > 6 )) && echo "****${v: -4}" || echo "****"; }

# Hidden input (doesn't show on screen)
ask_secret() {
  local q="$1" ans=""
  if [[ $OPT_UNATTENDED -eq 1 || ! -r /dev/tty ]]; then echo ""; return; fi
  read -r -s -p "  $q: " ans </dev/tty || true
  echo >&2
  echo "$ans"
}

# ---- configuration -----------------------------------------------------------
MAPS=(gridmap_v2 west_coast_usa east_coast_usa utah italy jungle_rock_island
      industrial small_island automation_test_track hirochi_raceway
      johnson_valley derby driver_training)

toml_escape() { local s="$1"; s="${s//\\/\\\\}"; s="${s//\"/\\\"}"; printf '%s' "$s"; }

configure() {
  local cfg="$INSTALL_DIR/ServerConfig.toml"
  # move an old plain-text AuthKey into the encrypted store
  if [[ -f "$cfg" ]]; then
    local oldkey
    oldkey=$(sed -n -E 's/^\s*AuthKey\s*=\s*"([^"]+)".*/\1/p' "$cfg" | head -n1)
    if [[ -n "$oldkey" ]]; then
      secret_set BEAMMP_AUTH_KEY "$oldkey"
      sed -i -E 's/^(\s*AuthKey\s*=\s*)".*"/\1"" # stored encrypted - change with: sudo beammp key/' "$cfg"
      ok "Moved your AuthKey out of ServerConfig.toml into encrypted storage"
    fi
  fi
  if [[ -f "$cfg" ]]; then
    if ! ask_yn "A server config already exists. Set it up again?" N; then
      ok "Keeping your existing settings"
      PORT=$(grep -E '^\s*Port\s*=' "$cfg" | head -n1 | grep -oE '[0-9]+' || echo 30814)
      return
    fi
  fi

  step "Server settings (press Enter to accept the value in [brackets])"
  local key="$OPT_KEY"
  if [[ -z "$key" ]]; then
    echo "  You need a free AuthKey so players can find and join your server."
    echo "  1) Open ${C_BOLD}$KEYMASTER_URL${C_RESET} and log in with Discord"
    echo "  2) Click 'Keys' -> '+' , give it a name, copy the key"
    echo "  (It's stored encrypted. Typing/pasting is hidden - just paste and press Enter.)"
    key=$(ask_secret "Paste your AuthKey here (or leave empty and add it later)")
  fi
  key="${key//[[:space:]]/}"
  if [[ -n "$key" && ! "$key" =~ ^[A-Za-z0-9-]+$ ]]; then
    warn "That AuthKey has unexpected characters - skipped. Add it later: sudo beammp key"; key=""
  fi
  if [[ -n "$key" ]]; then
    secret_set BEAMMP_AUTH_KEY "$key"
    ok "AuthKey saved encrypted ($(mask "$key"))"
  fi

  local name="${OPT_NAME:-$(ask "Server name" "$(hostname) BeamMP Server")}"

  local map="$OPT_MAP"
  if [[ -z "$map" ]]; then
    echo "  Maps:"
    local i=1
    for m in "${MAPS[@]}"; do printf "    %2d) %s\n" "$i" "$m"; i=$((i+1)); done
    local pick
    pick=$(ask "Pick a map number (or type a mod map folder name)" "1")
    if [[ "$pick" =~ ^[0-9]+$ ]] && (( pick >= 1 && pick <= ${#MAPS[@]} )); then
      map="${MAPS[$((pick-1))]}"
    else
      map="$pick"
    fi
  fi

  local players="${OPT_PLAYERS:-$(ask "Max players" "8")}"
  local cars="${OPT_CARS:-$(ask "Max cars per player" "1")}"
  PORT="${OPT_PORT:-$(ask "Port" "30814")}"
  local private="$OPT_PRIVATE"
  if [[ -z "$private" ]]; then
    if ask_yn "Show the server in the public BeamMP server list?" Y; then private="false"; else private="true"; fi
  fi
  [[ "$players" =~ ^[0-9]+$ ]] || players=8
  [[ "$cars" =~ ^[0-9]+$ ]] || cars=1
  [[ "$PORT" =~ ^[0-9]+$ ]] || PORT=30814

  cat >"$cfg" <<EOF
# BeamMP server settings - created by BeamMP EasyServer
# Change anything here, then run:  sudo beammp restart
# The AuthKey is NOT stored here: it is kept encrypted (sudo beammp key).

[General]
Name = "$(toml_escape "$name")"
Port = $PORT
AuthKey = "" # stored encrypted - change with: sudo beammp key
AllowGuests = true
LogChat = true
Debug = false
IP = "::"
Private = $private
InformationPacket = true
Map = "/levels/$(toml_escape "$map")/info.json"
Description = "Hosted with BeamMP EasyServer"
MaxCars = $cars
MaxPlayers = $players
ResourceFolder = "Resources"
Tags = "Freeroam"

[Misc]
ImScaredOfUpdates = false
UpdateReminderTime = "30s"
EOF
  chown -h "$SERVICE_USER:$SERVICE_USER" "$cfg"
  [[ -L "$cfg" ]] || chmod 640 "$cfg"
  if [[ -z "$key" ]] && ! "$ES_DIR/secrets.sh" has BEAMMP_AUTH_KEY; then
    warn "No AuthKey yet. Add it later with:  sudo beammp key"
  fi
  ok "Settings saved to $cfg"
}

# ---- machine prep ------------------------------------------------------------
has_battery() { compgen -G "/sys/class/power_supply/BAT*" >/dev/null; }

prep_machine() {
  step "Preparing this computer to work as a server"

  # Firewall
  local ufw_state=""
  command -v ufw >/dev/null && ufw_state=$(ufw status 2>/dev/null || true)
  if [[ "$ufw_state" == *"Status: active"* ]]; then
    ufw allow "$PORT"/tcp >/dev/null && ufw allow "$PORT"/udp >/dev/null
    ok "Opened port $PORT in the firewall (ufw)"
  elif command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
    firewall-cmd --permanent --add-port="$PORT"/tcp >/dev/null
    firewall-cmd --permanent --add-port="$PORT"/udp >/dev/null
    firewall-cmd --reload >/dev/null
    ok "Opened port $PORT in the firewall (firewalld)"
  else
    ok "No active firewall found - nothing to open"
  fi

  # Laptop: keep running with lid closed, never sleep
  local laptop="$OPT_LAPTOP"
  if [[ -z "$laptop" ]]; then
    if has_battery; then
      if ask_yn "This is a laptop. Keep the server running with the lid closed and never sleep?" Y; then
        laptop="yes"; else laptop="no"; fi
    else
      if ask_yn "Stop this computer from going to sleep (recommended for servers)?" Y; then
        laptop="yes"; else laptop="no"; fi
    fi
  fi
  if [[ "$laptop" == "yes" ]]; then
    mkdir -p "$(dirname "$LOGIND_DROPIN")"
    cat >"$LOGIND_DROPIN" <<'EOF'
# Added by BeamMP EasyServer - removed again by "beammp uninstall"
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
EOF
    systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 || true
    systemctl kill -s HUP systemd-logind >/dev/null 2>&1 || true
    ok "Sleep disabled, closing the lid won't stop the server"
  fi
}

# ---- service + helper --------------------------------------------------------
write_server_unit() {
  cat >"/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=BeamMP Server (BeamMP EasyServer)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$INSTALL_DIR
# launch.sh decrypts the AuthKey into memory, checks the mods for viruses,
# then runs the server as the unprivileged "beammp" user
ExecStart=$ES_DIR/launch.sh server
Restart=on-failure
RestartSec=5
StandardInput=null
NoNewPrivileges=true
TimeoutStartSec=infinity

[Install]
WantedBy=multi-user.target
EOF
}

write_install_env() { # write_install_env ASSET - remember what is installed here
  # ASSET: the server build "beammp update" downloads. EASY_VERSION: what the updater compares with.
  # SELF_UPDATE=1: this install has the root part of the updater, so the dashboard may offer it.
  local f="$SECRETS_KEY_DIR/install.env"
  printf 'ASSET=%s\nEASY_VERSION=%s\nSELF_UPDATE=1\n' "$1" "$EASY_VERSION" >"$f.new"
  chmod 644 "$f.new"; mv -f "$f.new" "$f"
}

install_service() {
  step "Setting up auto-start"
  write_server_unit
  systemctl daemon-reload
  systemctl enable "$SERVICE_NAME" >/dev/null 2>&1
  ok "Server will start automatically when the computer boots"

  write_install_env "$ASSET"

  cat >"$HELPER" <<'HELPER_EOF'
#!/usr/bin/env bash
# "beammp" - control command installed by BeamMP EasyServer
set -euo pipefail
DIR="/opt/beammp-server"; SVC="beammp-server"
RELEASE_BASE="https://github.com/BeamMP/BeamMP-Server/releases/latest/download"
need_root() { [[ $EUID -eq 0 ]] || exec sudo "$0" "$@"; }
# Programs come from these folders only, and every Python here runs with -I: never code from the
# folder the command is typed in (a "zipfile.py" next to a mod), from PYTHON* settings or from the
# per-user folder.
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# files in $DIR belong to the game server: root never writes them directly
AS_SERVER=(setpriv --reuid=beammp --regid=beammp --init-groups --)
AS_DASH=(setpriv --reuid=beammp-dash --regid=beammp-dash --init-groups --)
case "${1:-help}" in
  start)   need_root "$@"; systemctl start "$SVC"; echo "Started.";;
  stop)    need_root "$@"; systemctl stop "$SVC"; echo "Stopped.";;
  restart) need_root "$@"; systemctl restart "$SVC"; echo "Restarted.";;
  status)  systemctl status "$SVC" --no-pager || true;;
  logs)    need_root "$@"; journalctl -u "$SVC" -f -n 100;;
  config)  need_root "$@"
           # The editor runs as the game server user. Editors read their settings
           # from the home folder (~/.nanorc can bind a key to any command), so the
           # home must be a fresh private folder - never /tmp, where every account
           # on this computer could leave such a file.
           eh=$(mktemp -d); chown beammp:beammp "$eh"; rc=0
           "${AS_SERVER[@]}" env HOME="$eh" XDG_CONFIG_HOME="$eh/.config" "${EDITOR:-nano}" "$DIR/ServerConfig.toml" || rc=$?
           rm -rf --one-file-system "$eh"
           [[ $rc -eq 0 ]] || exit "$rc"
           systemctl restart "$SVC"; echo "Saved and restarted.";;
  mods)    echo "Installed mods:"
           found=0
           for f in "$DIR"/Resources/Client/*.zip; do [[ -e "$f" ]] && { echo "  + $(basename "$f")"; found=1; }; done
           for f in "$DIR"/Resources/Client-disabled/*.zip; do [[ -e "$f" ]] && { echo "  - $(basename "$f")  (turned off)"; found=1; }; done
           [[ $found == 1 ]] || echo "  (none yet)"
           echo
           echo "Add mods:"
           if systemctl is-active --quiet beammp-dashboard; then
             conf=/etc/beammp-easyserver/modmanager.conf
             p=$(sed -n 's/^port *= *//p' "$conf")
             # 1.24.0 owner password hashing: the password is stored as a salted hash, so it can't be printed
             echo "  Dashboard: http://$(hostname -I | awk '{print $1}'):${p:-30815}   (log in with your dashboard password)"
           fi
           echo "  Folder:    ~/BeamMP-Mods   ($DIR/Resources/Client)"
           echo "  Command:   beammp addmod file1.zip file2.zip ..."
           echo "  Server plugins (Lua) go in: $DIR/Resources/Server"
           echo "The server restarts by itself ~15 s after mods change.";;
  addmod)  shift || true
           [[ $# -gt 0 ]] || { echo "Usage: beammp addmod file.zip [more.zip ...]"; exit 1; }
           [[ $EUID -eq 0 ]] || exec sudo "$0" addmod "$@"
           up="$DIR/Resources/.uploading"
           [[ -L "$up" ]] && rm -f "$up"
           "${AS_SERVER[@]}" mkdir -p "$up"; "${AS_SERVER[@]}" chmod 2775 "$up"
           for f in "$@"; do
             if [[ "$f" != *.zip && "$f" != *.ZIP ]]; then echo "Skipped (not a .zip): $f"; continue; fi
             [[ -f "$f" ]] || { echo "Not found: $f"; continue; }
             tmp="$up/$(basename "$f")"
             # written by the dashboard user (not root) so links in the folder can't redirect it
             "${AS_DASH[@]}" sh -c 'umask 002; rm -f "$1"; cat > "$1"' sh "$tmp" < "$f"
             echo "Checking $(basename "$f") for viruses..."
             vt=$(/usr/local/lib/beammp-easyserver/secrets.sh get VT_API_KEY 2>/dev/null || true)
             if ! VT_API_KEY="$vt" MODSCAN_CACHE="$DIR/.easyserver/scancache.json" HOME="$DIR" PYTHONNOUSERSITE=1 setpriv --reuid=beammp-dash --regid=beammp-dash --init-groups -- \
                  python3 -I /usr/local/lib/beammp-easyserver/dashboard/modscan.py "$tmp"; then
               rm -f "$tmp"; echo "NOT added: $(basename "$f") failed the safety check."; continue
             fi
             unset vt
             "${AS_DASH[@]}" mv -f "$tmp" "$DIR/Resources/Client/$(basename "$f")"
             echo "Added: $(basename "$f")"
             fa=$(readlink -f -- "$f")
             maps=$(cd / || exit 0; python3 -I - "$fa" <<'PYEOF' 2>/dev/null || true
import re,sys,zipfile
print(" ".join(sorted({m.group(1) for n in zipfile.ZipFile(sys.argv[1]).namelist() for m in [re.match(r"^levels/([^/]+)/info\.json$",n,re.I)] if m})))
PYEOF
)
             [[ -n "$maps" ]] && echo "  This mod contains a map: $maps   -> use it with: beammp map ${maps%% *}"
           done
           echo "The server restarts by itself in ~15 seconds.";;
  import)  shift || true
           # Packs an old BeamMP server folder into a zip that waits in the dashboard's inbox
           # (Servers -> Import a BeamMP server). The old folder is only read, never changed.
           [[ $# -eq 1 ]] || { echo "Usage: sudo beammp import /path/to/your/old/server"; exit 1; }
           [[ $EUID -eq 0 ]] || exec sudo "$0" import "$@"
           src=$(readlink -f -- "$1") || { echo "No such folder: $1"; exit 1; }
           [[ -d "$src" && -f "$src/ServerConfig.toml" ]] || { echo "No ServerConfig.toml in $1 - give the folder your BeamMP server runs from."; exit 1; }
           case "$src/" in "$DIR"/*) echo "That's the server EasyServer already runs."; exit 1;; esac
           # read with the rights of the user who typed sudo; as root only when that user can't read it
           reader=(); u="${SUDO_USER:-}"
           if [[ -n "$u" && "$u" != root ]]; then
             ug=(setpriv --reuid="$u" --regid="$(id -g "$u")" --init-groups --)
             if "${ug[@]}" test -r "$src/ServerConfig.toml" -a -x "$src"; then reader=("${ug[@]}")
             else echo "Your account ($u) can't read that folder, so it is read as root (links are not followed)."; fi
           fi
           "${AS_DASH[@]}" sh -c 'umask 077; mkdir -p "$1/migrate/inbox"' sh "$DIR/.easyserver"
           stamp=$(date +%Y%m%d-%H%M%S); part="$DIR/.easyserver/migrate/inbox/.import-$stamp.part"
           echo "Reading $src ..."
           if ! ( cd / && ${reader[@]+"${reader[@]}"} python3 -I - "$src" <<'PACK_PY'
# The packer of "beammp import": writes a zip of ServerConfig.toml, <ResourceFolder>/Client/*.zip and
# <ResourceFolder>/Server/** (not EasyServerStats) to stdout. Every folder and file is opened relative to its
# parent's open folder with O_NOFOLLOW, so a link (or a folder swapped for one while this runs) is never
# followed - this can run as root. Only regular files are read; links, devices and FIFOs are skipped.
# A hard link is a regular file to all of that, so as root one more rule: a file with a second name that the
# owner of its folder could not read himself (not his, not readable by everyone) is skipped. Somebody who can
# write in the old folder could otherwise have root pack a file of another account (a kernel with
# fs.protected_hardlinks=0 lets him make such a link).
# Python 3.8 compatible. It never prints what is in a file.
import os, re, stat, sys, time, zipfile
FILE_CAP, FILES_CAP, TOTAL_CAP, CFG_CAP, DEPTH = 4 * 1024 ** 3, 20000, 20 * 1024 ** 3, 256 * 1024, 12
NOF = getattr(os, "O_NOFOLLOW", 0)
DIRF = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOF
FILEF = os.O_RDONLY | NOF | getattr(os, "O_NONBLOCK", 0)
ROOT = getattr(os, "geteuid", lambda: 1)() == 0
def say(t): print(t, file=sys.stderr, flush=True)
def fail(t): say(t); sys.exit(1)
class Out:   # stdout as a stream only: zipfile must never seek in it (a pipe on Windows says it can)
    def __init__(self, f): self.f = f
    def write(self, b): return self.f.write(b)
    def flush(self): self.f.flush()
def opendir(name, parent): return os.open(name, DIRF, dir_fd=parent)
def openroot(src):   # from "/" one folder at a time, none of them a link (src is readlink -f's answer)
    fd = os.open("/", DIRF)
    for p in src.split("/"):
        if not p: continue
        try: n = opendir(p, fd)
        finally: os.close(fd)
        fd = n
    return fd
def openfile(name, parent):   # (fd, stat); (None, None) = not a normal file; (None, stat) = a hard link not for us
    fd = os.open(name, FILEF, dir_fd=parent)
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode): os.close(fd); return None, None
    if ROOT and st.st_nlink > 1 and not st.st_mode & stat.S_IROTH and st.st_uid != os.fstat(parent).st_uid:
        os.close(fd); return None, st
    return fd, st
def reopen(parts, root):
    fd = root
    try:
        for p in parts[:-1]:
            n = opendir(p, fd)
            if fd != root: os.close(fd)
            fd = n
        return openfile(parts[-1], fd)
    finally:
        if fd != root: os.close(fd)
def walk(fd, parts, out, depth):
    with os.scandir(fd) as it:
        ents = sorted(it, key=lambda e: e.name)
    for e in ents:
        if len(out) > FILES_CAP: fail("The server folder has more than %d files." % FILES_CAP)
        rel = parts + (e.name,)
        try:
            ("/".join(rel)).encode("utf-8")
            st = e.stat(follow_symlinks=False)
        except (UnicodeError, OSError):
            say("Skipped (unreadable name): " + "/".join(rel).encode("utf-8", "replace").decode()); continue
        if stat.S_ISDIR(st.st_mode) and depth < DEPTH:
            if depth == 0 and e.name.lower() == "easyserverstats": continue
            try: sub = opendir(e.name, fd)
            except OSError as x: say("Skipped %s: %s" % ("/".join(rel), x.strerror)); continue
            try: walk(sub, rel, out, depth + 1)
            finally: os.close(sub)
        elif stat.S_ISREG(st.st_mode): out.append((rel, st.st_size))
        elif stat.S_ISLNK(st.st_mode): say("Skipped (a link): " + "/".join(rel))
def main(src):
    root = openroot(src)
    fd, st = openfile("ServerConfig.toml", root)
    if fd is None: fail("ServerConfig.toml is a hard link to another account's file." if st else "ServerConfig.toml isn't a normal file.")
    if st.st_size > CFG_CAP: fail("ServerConfig.toml is too large")
    with os.fdopen(fd, "rb") as f: cfg = f.read(CFG_CAP).decode("utf-8", "replace")
    m = re.search(r"""(?m)^\s*ResourceFolder\s*=\s*(["'])([A-Za-z0-9_\-]{1,64})\1""", cfg)   # "x" or 'x', as the dashboard reads it
    res = m.group(2) if m else "Resources"
    files, mods, plugins = [(("ServerConfig.toml",), st.st_size)], [], []
    for kind, out in (("Client", mods), ("Server", plugins)):
        try:
            a = opendir(res, root)
            try: b = opendir(kind, a)
            finally: os.close(a)
        except OSError: continue
        try:
            if kind == "Client":
                with os.scandir(b) as it:
                    for e in sorted(it, key=lambda e: e.name):
                        if len(out) > FILES_CAP: fail("The server folder has more than %d files." % FILES_CAP)
                        try:
                            if not (e.name.lower().endswith(".zip") and e.is_file(follow_symlinks=False)): continue
                            e.name.encode("utf-8")
                            out.append(((res, kind, e.name), e.stat(follow_symlinks=False).st_size))
                        except (UnicodeError, OSError):
                            say("Skipped (unreadable name): " + (res + "/Client/" + e.name).encode("utf-8", "replace").decode())
            else: walk(b, (res, kind), out, 0)
        finally: os.close(b)
    files += mods + plugins
    if len(files) > FILES_CAP: fail("The server folder has more than %d files." % FILES_CAP)
    if sum(s for _, s in files if s <= FILE_CAP) > TOTAL_CAP: fail("The server folder is larger than 20 GB.")
    say("Packing %d mods, %d plugins..." % (len(mods), len({p[2] for p, _ in plugins if len(p) > 3})))
    zf = zipfile.ZipFile(Out(sys.stdout.buffer), "w", allowZip64=True)
    total = 0
    for parts, _ in files:
        name = "/".join(parts)
        try: fd, st = reopen(parts, root)
        except OSError as x: say("Skipped %s: %s" % (name, x.strerror)); continue
        if fd is None: say("Skipped (%s): %s" % ("a hard link to another account's file" if st else "not a normal file", name)); continue
        with os.fdopen(fd, "rb") as f:
            if st.st_size > FILE_CAP: say("Skipped (larger than 4 GB): " + name); continue
            total += st.st_size
            if total > TOTAL_CAP: fail("The server folder is larger than 20 GB.")
            zi = zipfile.ZipInfo(name, time.localtime(min(max(st.st_mtime, 315619200), 4102444800))[:6])   # zip dates: 1980-2107
            zi.compress_type = zipfile.ZIP_STORED if name.lower().endswith(".zip") else zipfile.ZIP_DEFLATED
            zi.file_size, zi.external_attr = st.st_size, 0o644 << 16
            with zf.open(zi, "w", force_zip64=st.st_size > 2 * 1024 ** 3) as w:
                left = st.st_size
                while left > 0:
                    b = f.read(min(1 << 20, left))
                    if not b: break
                    w.write(b); left -= len(b)
    zf.comment = ("from: " + re.sub(r"[\x00-\x1f\x7f]", "", src)[:200]).encode("utf-8", "replace")
    zf.close(); sys.stdout.flush()
try: main(sys.argv[1])
except SystemExit: raise
except BrokenPipeError: fail("The zip couldn't be written (more than 20 GB?).")
except Exception as x: fail("Packing stopped: %s" % (getattr(x, "strerror", None) or type(x).__name__))
PACK_PY
              ) | "${AS_DASH[@]}" sh -c 'umask 077; head -c 21474836480 > "$1"' sh "$part"; then
             "${AS_DASH[@]}" rm -f "$part"; echo "Nothing was imported."; exit 1
           fi
           "${AS_DASH[@]}" mv -f "$part" "${part%/*}/import-$stamp.zip"
           echo "Ready. Open the dashboard -> Servers -> Import a BeamMP server to see what will be imported."
           echo "Nothing has changed yet, and your old folder was not changed.";;
  map)     shift || true
           [[ -n "${1:-}" ]] || { echo "Current: $(sudo grep -E '^\s*Map' "$DIR/ServerConfig.toml")"; echo "Usage: beammp map west_coast_usa"; exit 0; }
           need_root map "$@"
           [[ "$1" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "Invalid map name"; exit 1; }
           "${AS_SERVER[@]}" sed -i -E "s|^\s*Map\s*=.*|Map = \"/levels/$1/info.json\"|" "$DIR/ServerConfig.toml"
           "${AS_SERVER[@]}" touch "$DIR/Resources/Client"
           echo "Map set to $1 - the server restarts by itself in ~15 seconds.";;
  update)  need_root "$@"
           # shellcheck disable=SC1091
           . /etc/beammp-easyserver/install.env
           tmp=$(mktemp)
           echo "Downloading newest $ASSET ..."
           curl -fL --retry 3 --progress-bar -o "$tmp" "$RELEASE_BASE/$ASSET"
           head -c 4 "$tmp" | grep -q ELF || { rm -f "$tmp"; echo "Download was not a Linux program."; exit 1; }
           systemctl stop "$SVC"
           chmod 644 "$tmp"
           "${AS_SERVER[@]}" sh -c 'umask 022; t=$(mktemp "$1/.update-XXXXXX") && cat > "$t" && chmod 755 "$t" && mv -f "$t" "$1/BeamMP-Server"' sh "$DIR" < "$tmp"
           rm -f "$tmp"
           systemctl start "$SVC"; echo "Updated and restarted.";;
  key)     need_root "$@"
           echo "Get a key at https://keymaster.beammp.com (Keys -> +)."
           read -r -s -p "Paste your BeamMP AuthKey (hidden, Enter = keep current): " k </dev/tty; echo
           k="${k//[[:space:]]/}"
           [[ -n "$k" ]] || { echo "Unchanged."; exit 0; }
           [[ "$k" =~ ^[A-Za-z0-9-]+$ ]] || { echo "That doesn't look like an AuthKey."; exit 1; }
           printf '%s\n' "$k" | /usr/local/lib/beammp-easyserver/secrets.sh set BEAMMP_AUTH_KEY
           systemctl restart "$SVC"; echo "AuthKey saved encrypted (****${k: -4}) and server restarted.";;
  virustotal) need_root "$@"
           echo "Free key: make an account at https://www.virustotal.com/gui/join-us,"
           echo "then click your name (top right) -> API key."
           read -r -s -p "Paste your VirusTotal API key (hidden, 'off' = remove): " k </dev/tty; echo
           k="${k//[[:space:]]/}"
           if [[ "$k" == "off" ]]; then /usr/local/lib/beammp-easyserver/secrets.sh unset VT_API_KEY; echo "VirusTotal check turned off."
           elif [[ "$k" =~ ^[a-f0-9]{64}$ ]]; then printf '%s\n' "$k" | /usr/local/lib/beammp-easyserver/secrets.sh set VT_API_KEY; echo "Saved encrypted (****${k: -4})."
           else echo "That doesn't look like a VirusTotal key (64 letters/numbers)."; exit 1; fi
           systemctl try-restart beammp-dashboard 2>/dev/null || true;;
  dashboard) conf=/etc/beammp-easyserver/modmanager.conf
           p=$(sed -n 's/^port *= *//p' "$conf" 2>/dev/null); proto=http
           if sudo grep -q '"https": true' "$DIR/.easyserver/dashboard.json" 2>/dev/null; then proto=https; fi
           echo "Dashboard: $proto://$(hostname -I | awk '{print $1}'):${p:-30815}"
           # 1.24.0 owner password hashing: only a salted hash is stored. Never start this line with "Password:"
           # (the dashboard's Machines card reads "Password: <word>" from installer output).
           echo "Forgot the password? Run: sudo beammp reset-login"
           systemctl is-active --quiet beammp-dashboard || echo "(the dashboard is not running - start it: sudo systemctl start beammp-dashboard)";;
  reset-login) need_root "$@"
           echo "This sets a new dashboard password, turns off two-step login and internet access."
           read -r -s -p "New dashboard password (min. 8 characters): " k </dev/tty; echo
           [[ ${#k} -ge 8 ]] || { echo "Too short."; exit 1; }
           printf '%s\n' "$k" | /usr/local/lib/beammp-easyserver/secrets.sh set MODS_PASSWORD
           /usr/local/lib/beammp-easyserver/secrets.sh unset TOTP_SECRET
           f="$DIR/.easyserver/dashboard.json"
           if [[ -f "$f" ]]; then
             ( cd / && "${AS_DASH[@]}" python3 -I - "$f" ) <<'PYEOF'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
d["remote_enabled"] = False
json.dump(d, open(p, "w"), indent=1)
PYEOF
           fi
           systemctl restart beammp-dashboard
           echo "Done. Log in with the new password.";;
  scan)    need_root "$@"
           vt=$(/usr/local/lib/beammp-easyserver/secrets.sh get VT_API_KEY 2>/dev/null || true)
           shift || true
           targets=("$@"); [[ ${#targets[@]} -gt 0 ]] || targets=("$DIR"/Resources/Client/*.zip)
           [[ -e "${targets[0]}" ]] || { echo "No mods to check."; exit 0; }
           VT_API_KEY="$vt" MODSCAN_CACHE="$DIR/.easyserver/scancache.json" HOME="$DIR" PYTHONNOUSERSITE=1 setpriv --reuid=beammp-dash --regid=beammp-dash --init-groups -- \
             python3 -I /usr/local/lib/beammp-easyserver/dashboard/modscan.py "${targets[@]}" || true
           echo; echo "Blocked mods are kept in $DIR/Resources/Quarantine";;
  ip)      echo "LAN address:    $(hostname -I | awk '{print $1}')"
           echo "Public address: $(curl -fsS --max-time 5 https://api.ipify.org || echo unknown)";;
  uninstall) need_root "$@"
           systemctl disable --now "$SVC" 2>/dev/null || true
           systemctl disable --now beammp-mods beammp-dashboard beammp-mods-apply.path beammp-control.path beammp-tunnel 2>/dev/null || true
           for d in "$DIR"/servers/*/; do      # extra servers made in the dashboard
             [[ -d "$d" ]] || continue; id=$(basename "$d")
             systemctl disable --now "beammp-server@$id" "beammp-mods-apply@$id.path" 2>/dev/null || true
           done
           rm -rf /etc/beammp-easyserver/limits /etc/systemd/system.control/beammp-server*.service.d
           ( cd / && python3 -I /usr/local/lib/beammp-easyserver/control.py --shape >/dev/null 2>&1 ) || true   # removes the upload limits
           nft delete table inet beammp_easyserver 2>/dev/null || true                           # flood protection rules
           nft delete table inet beammp_easyserver_guard 2>/dev/null || true                     # BeamMP-only guard rules
           nft delete table inet beammp_easyserver_tunnel 2>/dev/null || true                    # what the tunnel program may reach
           # "Join without port forwarding": the playit.gg program, its key, its own state and its system user
           rm -rf /etc/systemd/system/beammp-tunnel.service /usr/local/lib/beammp-easyserver-tunnel \
                  /etc/beammp-easyserver/tunnel /var/lib/beammp-tunnel
           userdel beammp-tunnel 2>/dev/null || true
           rm -f "/etc/systemd/system/$SVC.service" /etc/systemd/system/beammp-mods.service \
                 /etc/systemd/system/beammp-dashboard.service /etc/systemd/system/beammp-control.service \
                 /etc/systemd/system/beammp-control.path \
                 /etc/systemd/system/beammp-mods-apply.service /etc/systemd/system/beammp-mods-apply.path \
                 /etc/systemd/system/beammp-server@.service /etc/systemd/system/beammp-mods-apply@.service \
                 /etc/systemd/system/beammp-mods-apply@.path
           systemctl daemon-reload
           for h in /home/*/BeamMP-Mods /home/*/*/BeamMP-Mods; do [[ -L "$h" ]] && rm -f "$h"; done
           if [[ -f /etc/systemd/logind.conf.d/99-beammp-easyserver.conf ]]; then
             rm -f /etc/systemd/logind.conf.d/99-beammp-easyserver.conf
             systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target 2>/dev/null || true
             systemctl kill -s HUP systemd-logind 2>/dev/null || true
           fi
           read -r -p "Also delete the server folder with your config and mods ($DIR)? (y/N): " a </dev/tty || a=n
           if [[ "$a" =~ ^[Yy] ]]; then rm -rf "$DIR"; userdel beammp-dash 2>/dev/null || true; userdel beammp 2>/dev/null || true; fi
           rm -rf /usr/local/lib/beammp-easyserver
           if [[ ! -d "$DIR" ]]; then rm -rf /etc/beammp-easyserver /var/lib/beammp-easyserver
           else echo "Your encrypted keys are kept in /var/lib/beammp-easyserver (delete it to remove them)."; fi
           rm -f /usr/local/bin/beammp
           echo "BeamMP EasyServer removed.";;
  *) cat <<EOF
BeamMP EasyServer - commands:
  beammp status     is it running?
  beammp logs       live server console (Ctrl+C to leave)
  beammp start | stop | restart
  beammp config     edit settings (name, map, key...) and restart
  beammp mods       list mods + how to add them
  beammp addmod F   add mod .zip file(s)
  beammp import DIR  bring in a BeamMP server you already run
  beammp map NAME   change the map (e.g. beammp map italy)
  beammp scan       virus-check all mods again
  beammp key        change your BeamMP AuthKey (stored encrypted)
  beammp virustotal set/remove the VirusTotal key (stored encrypted)
  beammp dashboard  dashboard address
  beammp reset-login  new dashboard password, turns off two-step login (lost phone)
  beammp ip         addresses your friends connect to
  beammp update     download the newest BeamMP server
  beammp uninstall  remove everything
EOF
  ;;
esac
HELPER_EOF
  chmod 0755 "$HELPER"
  ok "Installed the 'beammp' command"
}

# ---- dashboard, easy mods, auto-apply ----------------------------------------
desktop_user() { # the normal user who ran sudo
  local u="${SUDO_USER:-}"
  [[ -z "$u" && -n "${PKEXEC_UID:-}" ]] && u=$(id -nu "$PKEXEC_UID" 2>/dev/null || true)
  [[ "$u" == "root" ]] && u=""
  echo "$u"
}

install_mods() {
  step "Setting up the dashboard and easy mod uploading"
  local es="$ES_DIR"
  mkdir -p "$INSTALL_DIR/Resources/Client-disabled" "$INSTALL_DIR/Resources/Quarantine" "$es/dashboard"

  # chmod follows links, so check once more right before root touches these
  # folders (the questions before this may have taken minutes); chgrp -h never follows one
  drop_links
  # Mods folder: group-writable so your own user can drop files in it
  chgrp -h "$SERVICE_USER" "$INSTALL_DIR/Resources/Client" "$INSTALL_DIR/Resources/Client-disabled"
  chmod 2775 "$INSTALL_DIR/Resources/Client" "$INSTALL_DIR/Resources/Client-disabled"
  # Server plugins: the dashboard (owner only) installs, turns off and removes them here
  chgrp -h "$SERVICE_USER" "$INSTALL_DIR/Resources/Server"
  chmod 2775 "$INSTALL_DIR/Resources/Server"
  local du; du=$(desktop_user)
  if [[ -n "$du" ]]; then
    usermod -aG "$SERVICE_USER" "$du" || true
    local home; home=$(getent passwd "$du" | cut -d: -f6)
    if [[ -n "$home" && -d "$home" ]]; then
      ln -sfn "$INSTALL_DIR/Resources/Client" "$home/BeamMP-Mods"
      chown -h "$du:" "$home/BeamMP-Mods" 2>/dev/null || true
      local desk=""
      command -v xdg-user-dir >/dev/null && desk=$(sudo -u "$du" xdg-user-dir DESKTOP 2>/dev/null || true)
      if [[ -n "$desk" && -d "$desk" && "$desk" != "$home" ]]; then
        ln -sfn "$INSTALL_DIR/Resources/Client" "$desk/BeamMP-Mods"
        chown -h "$du:" "$desk/BeamMP-Mods" 2>/dev/null || true
      fi
      ok "Mods folder linked at ~/BeamMP-Mods (works after you log out and back in)"
    fi
  fi

  write_apply_units
  # extra servers (created from the dashboard) live in servers/<id>
  mkdir -p "$INSTALL_DIR/servers" /etc/beammp-easyserver/limits
  chown root:root "$INSTALL_DIR/servers"; chmod 755 "$INSTALL_DIR/servers"

  # Web dashboard
  local page="$OPT_MODPAGE"
  if [[ -z "$page" ]]; then
    echo "  The dashboard lets you manage the server and drag & drop mods from any PC or phone."
    if ask_yn "Turn on the web dashboard?" Y; then page="yes"; else page="no"; fi
  fi

  # The dashboard's settings files live in a folder the dashboard user owns (and
  # the game server user owns the folder above it). Root must never write
  # there: a planted link (dashboard.json.tmp -> a root script) would turn the
  # write into "run this as root". So these edits are done AS the dashboard
  # user, who can't reach anything it couldn't already change. The folder
  # itself was made by setup_secrets.
  # (If that fails - a planted link it may not write through - the install goes on.)
  local AS_DASH_USER=(setpriv --reuid="$DASH_USER" --regid="$DASH_USER" --init-groups --) SNIP_RC

  # Inside the small Linux VM that the Mac installer makes: the Mac asks about ports and opens them itself
  if [[ "${EASY_HOST:-}" == mac ]]; then
    PORTS_CHOICE="${EASY_MAC_PORTS:-manual}"
    SNIP_RC=0
    ( cd / && "${AS_DASH_USER[@]}" python3 -I - "$DATA_DIR" "$PORTS_CHOICE" "${EASY_HOST_LAN_IP:-}" ) <<'PY' || SNIP_RC=$?
import json, os, sys, time
d, ports, ip = sys.argv[1], sys.argv[2], sys.argv[3]
def merge(name, upd):
    path = os.path.join(d, name)
    try:
        with open(path, encoding="utf-8") as f:
            cur = json.load(f)
    except (OSError, ValueError):
        cur = {}
    cur.update(upd)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(cur, f, indent=2)
    os.replace(path + ".tmp", path)
merge("dashboard.json", {"upnp_on": False, "guard_on": False})   # the Mac does the port; the guard can't see real IPs
merge("host.json", {"platform": "mac", "lan_ip": ip, "ports": ports, "t": int(time.time())})
PY
    [[ $SNIP_RC -eq 0 ]] || warn "Couldn't save the Mac's network settings for the dashboard."
  fi

  # How friends outside the home get in, in plain words
  if [[ "$page" != "no" && $OPT_UNATTENDED -eq 0 && "${EASY_HOST:-}" != mac ]]; then
    local cur="1" dj="$DATA_DIR/dashboard.json"
    if [[ -f "$dj" ]] && ! grep -q '"upnp_on": true' "$dj"; then cur="2"; fi
    echo
    echo "  ${C_BOLD}Letting friends join from anywhere${C_RESET}"
    echo "  Friends on your Wi-Fi can join straight away. Friends somewhere else need your router"
    echo "  to let them through to this computer on port ${PORT} (this is called port forwarding)."
    echo
    echo "    1) Do it for me (recommended)"
    echo "       The dashboard asks your router to open port ${PORT} for this computer (UPnP) - no router"
    echo "       settings page needed. It only opens when you invite friends (Copy invite, or /join in"
    echo "       Discord) and closes by itself 30 minutes after the last player leaves. Only this one"
    echo "       game port is touched. If your router says no, the Health page shows how to do it by hand."
    echo "    2) I'll do it myself - at the end you get exactly what to type into your router."
    echo "    3) Not now - only people on your Wi-Fi can join. Nothing changes on your router."
    local pick; pick=$(ask "Choose 1, 2 or 3" "$cur")
    case "$pick" in 2) PORTS_CHOICE=manual;; 3) PORTS_CHOICE=later;; *) PORTS_CHOICE=auto;; esac
    SNIP_RC=0
    ( cd / && "${AS_DASH_USER[@]}" python3 -I - "$dj" "$PORTS_CHOICE" ) <<'PY' || SNIP_RC=$?
import json, os, sys
path, choice = sys.argv[1], sys.argv[2]
try:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
except (OSError, ValueError):
    d = {}
d["upnp_on"] = choice == "auto"
if choice == "auto":
    d["upnp_mode"] = "needed"
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
os.replace(tmp, path)
PY
    [[ $SNIP_RC -eq 0 ]] || warn "Couldn't save your choice - set it later on the dashboard's Health page."
  fi

  install_es_files

  local conf="$SECRETS_KEY_DIR/modmanager.conf"
  [[ -f "$conf" ]] || printf 'port = %s\nuser = admin\n' "$MODS_PORT" >"$conf"
  # old versions kept the password in plain text: move it to encrypted storage
  local oldpw; oldpw=$(sed -n 's/^password *= *//p' "$conf")
  if [[ -n "$oldpw" ]]; then secret_set MODS_PASSWORD "$oldpw"; sed -i '/^password *=/d' "$conf"; fi
  # 1.24.0 owner password hashing: the summary shows the password only when it was made in this run (the
  # dashboard stores it as a salted hash within 10 minutes, so it can't be shown again later)
  NEW_PW=0; MODS_PASS=""
  if ! "$ES_DIR/secrets.sh" has MODS_PASSWORD; then
    secret_set MODS_PASSWORD "$(cd / && python3 -I -c 'import secrets,string;print("".join(secrets.choice(string.ascii_lowercase+string.digits) for _ in range(10)))')"
    NEW_PW=1
  fi
  MODS_PORT=$(sed -n 's/^port *= *//p' "$conf"); MODS_PORT=${MODS_PORT:-30815}
  if [[ $NEW_PW == 1 ]]; then MODS_PASS=$("$ES_DIR/secrets.sh" get MODS_PASSWORD); fi
  drop_links      # again right before use: chmod would follow a link
  chown -h "$DASH_USER:$SERVICE_USER" "$INSTALL_DIR/Resources/Quarantine"
  chmod 2775 "$INSTALL_DIR/Resources/Quarantine"
  chown -R "$DASH_USER:$DASH_USER" "$DATA_DIR"; chmod 750 "$DATA_DIR"
  [[ -f "$INSTALL_DIR/ServerConfig.toml" && ! -L "$INSTALL_DIR/ServerConfig.toml" ]] && chmod 660 "$INSTALL_DIR/ServerConfig.toml"
  lock_es_files
  chmod 644 "$conf"

  # Virus check: VirusTotal (optional, free account)
  local vt="$OPT_VTKEY"
  if [[ -z "$vt" ]] && ! "$es/secrets.sh" has VT_API_KEY && [[ $OPT_UNATTENDED -eq 0 ]]; then
    echo
    echo "  ${C_BOLD}Mod virus check${C_RESET}: every mod is checked before players get it (built in, always on)."
    echo "  For extra safety it can also ask VirusTotal (70+ antivirus programs). Free:"
    echo "    1) Make an account at https://www.virustotal.com/gui/join-us"
    echo "    2) Click your name (top right) -> API key -> copy it"
    vt=$(ask_secret "Paste your VirusTotal API key (or press Enter to skip)")
  fi
  vt="${vt//[[:space:]]/}"
  if [[ -n "$vt" ]]; then
    if [[ "$vt" =~ ^[a-f0-9]{64}$ ]]; then
      secret_set VT_API_KEY "$vt"; ok "VirusTotal key saved encrypted ($(mask "$vt"))"
    else
      warn "That doesn't look like a VirusTotal key (64 letters/numbers) - skipped. Add it later: sudo beammp virustotal"
    fi
  fi

  # older versions had a separate mod page service
  if [[ -f /etc/systemd/system/beammp-mods.service ]]; then
    systemctl disable --now beammp-mods >/dev/null 2>&1 || true
    rm -f /etc/systemd/system/beammp-mods.service
  fi
  write_dash_units
  systemctl daemon-reload
  # a helper that an older version's start limit stopped runs again
  systemctl reset-failed beammp-control.service beammp-control.path >/dev/null 2>&1 || true
  systemctl enable --now beammp-control.path >/dev/null 2>&1
  "$es/apply.sh" --record || true
  systemctl enable --now beammp-mods-apply.path >/dev/null 2>&1
  ok "Server restarts automatically ~15 seconds after mods change"

  if [[ "$page" == "yes" ]]; then
    systemctl enable beammp-dashboard >/dev/null 2>&1
    systemctl restart beammp-dashboard
    # Never forward this port on the router! ufw: only home-network addresses are
    # let in. firewalld: the port is opened for the whole zone (it has no simple
    # per-address rule) - there the dashboard's own login and its home-network
    # check are what keep everybody else out.
    local ufw_state=""
    command -v ufw >/dev/null && ufw_state=$(ufw status 2>/dev/null || true)
    if [[ "$ufw_state" == *"Status: active"* ]]; then
      for net in 192.168.0.0/16 10.0.0.0/8 172.16.0.0/12; do
        ufw allow from "$net" to any port "$MODS_PORT" proto tcp >/dev/null
      done
    elif command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
      firewall-cmd --permanent --add-port="$MODS_PORT"/tcp >/dev/null; firewall-cmd --reload >/dev/null
    fi
    MODPAGE_ON=1
    ok "Dashboard is on (port $MODS_PORT, home network only unless you allow more)"
  else
    systemctl disable --now beammp-dashboard >/dev/null 2>&1 || true
    MODPAGE_ON=0
  fi
}

# The next four are also what a self-update runs (see self_update), so they only write
# EasyServer's own files: no questions, no users, no firewall, nothing switched on or off.
write_apply_units() {
  # Auto-apply: restart the server ~15 s after the mods (or map) change
  put_script "$ES_DIR/apply.sh" 755 <<'APPLY_EOF'
#!/usr/bin/env bash
# Restarts the BeamMP server when mods or settings really changed.
# "apply.sh --record" only saves the current state (used by the installer).
# "apply.sh [--record] [<id>]": <id> = extra server in /opt/beammp-server/servers/<id>
REC=""; [[ "${1:-}" == "--record" ]] && { REC=1; shift; }
ID="${1:-main}"
[[ -n "$REC" ]] || sleep 15
DIR=/opt/beammp-server; UNIT=beammp-server; STATE=/var/lib/beammp-easyserver/applied
if [[ "$ID" != "main" ]]; then
  [[ "$ID" =~ ^[a-z0-9]{1,12}$ && -d "$DIR/servers/$ID" && ! -L "$DIR/servers/$ID" ]] || exit 0
  DIR="$DIR/servers/$ID"; UNIT="beammp-server@$ID"; STATE="$STATE-$ID"
fi
if [[ -z "$REC" ]]; then
  # virus-check new mods first; bad ones go to Resources/Quarantine
  VT=$(/usr/local/lib/beammp-easyserver/secrets.sh get VT_API_KEY 2>/dev/null || true)
  [[ -n "$VT" ]] && export VT_API_KEY="$VT"
  # PYTHONNOUSERSITE: HOME belongs to the game server user - no Python code from there
  export MODSCAN_CACHE=/opt/beammp-server/.easyserver/scancache.json HOME=$DIR PYTHONNOUSERSITE=1
  setpriv --reuid=beammp-dash --regid=beammp-dash --init-groups -- timeout -k 10 3600 \
    python3 -I /usr/local/lib/beammp-easyserver/dashboard/modscan.py --sweep "$DIR/Resources/Client" "$DIR/Resources/Quarantine" || true
  unset VT_API_KEY VT
fi
# only the mod zips and the config count (the server writes its own mods.json)
# (read as the dashboard user, never as root: these folders belong to the server)
NOW=$(setpriv --reuid=beammp-dash --regid=beammp-dash --init-groups -- timeout 20 sh -c \
  'ls -l --time-style=+%s "$1"/Resources/Client/*.zip 2>/dev/null; head -c 262144 "$1/ServerConfig.toml" 2>/dev/null' sh "$DIR" \
  | md5sum | cut -d' ' -f1)
[[ -n "$REC" ]] && { echo "$NOW" > "$STATE"; exit 0; }
[[ -f "$STATE" && "$(cat "$STATE")" == "$NOW" ]] && exit 0
echo "$NOW" > "$STATE"
systemctl try-restart "$UNIT"
echo "Mods/map changed - server restarted"
APPLY_EOF
  cat >/etc/systemd/system/beammp-mods-apply.service <<EOF
[Unit]
Description=Apply BeamMP mod changes (BeamMP EasyServer)
[Service]
Type=oneshot
ExecStart=$ES_DIR/apply.sh
EOF
  cat >/etc/systemd/system/beammp-mods-apply.path <<EOF
[Unit]
Description=Watch BeamMP mods folder (BeamMP EasyServer)
[Path]
PathChanged=$INSTALL_DIR/Resources/Client
PathChanged=$INSTALL_DIR/ServerConfig.toml
[Install]
WantedBy=multi-user.target
EOF
  cat >/etc/systemd/system/beammp-server@.service <<EOF
[Unit]
Description=BeamMP Server %i (BeamMP EasyServer)
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
WorkingDirectory=$INSTALL_DIR/servers/%i
ExecStart=$ES_DIR/launch.sh server %i
Restart=on-failure
RestartSec=5
StandardInput=null
NoNewPrivileges=true
TimeoutStartSec=infinity
[Install]
WantedBy=multi-user.target
EOF
  cat >/etc/systemd/system/beammp-mods-apply@.service <<EOF
[Unit]
Description=Apply BeamMP mod changes for server %i (BeamMP EasyServer)
[Service]
Type=oneshot
ExecStart=$ES_DIR/apply.sh %i
EOF
  cat >/etc/systemd/system/beammp-mods-apply@.path <<EOF
[Unit]
Description=Watch BeamMP mods folder of server %i (BeamMP EasyServer)
[Path]
PathChanged=$INSTALL_DIR/servers/%i/Resources/Client
PathChanged=$INSTALL_DIR/servers/%i/ServerConfig.toml
[Install]
WantedBy=multi-user.target
EOF
}

# the dashboard's own program files (selfupdate.py is the updater)
# (modpacks.json: the ready-made mod packs of the Mods page - lists of beamng.com mod ids, no mod files;
#  styles.json: the server styles of the Config page - settings, chat lines and pack ids, no mod files)
ES_FILES=(dashboard.py webui.html modscan.py tlsgen.py upnp.py guard.py selfupdate.py modpacks.json styles.json)
install_es_files() { # the dashboard, the root helper, the updater and the statistics plugin
  local es="$ES_DIR" f
  mkdir -p "$es/dashboard/lang"
  for f in "${ES_FILES[@]}"; do
    fetch_file "dashboard/$f" "$es/dashboard/$f"
  done
  # dashboard translations (a missing one just means that language shows English):
  # every language in the downloaded ZIP, or - straight from GitHub - the ones this version knows
  if [[ -n "$LOCAL_ROOT" ]]; then
    for f in "$LOCAL_ROOT"/dashboard/lang/*.json; do
      f=$(basename "$f" .json)
      if [[ "$f" =~ ^[a-z]{2}(-[a-z]{2})?$ ]]; then fetch_optional "dashboard/lang/$f.json" "$es/dashboard/lang/$f.json"; fi
    done
  else
    for f in cs de es fr hu it pl pt-br ru tr; do
      fetch_optional "dashboard/lang/$f.json" "$es/dashboard/lang/$f.json"
    done
  fi
  # the "New in" cards on the Overview after an update
  fetch_optional "dashboard/whatsnew.json" "$es/dashboard/whatsnew.json"
  fetch_file "linux/control.py" "$es/control.py"
  # The updater twice: the dashboard uses the copy in dashboard/ to look for a new release. The
  # one here is what root runs to install it, so it lies where only root can change anything
  # (lock_es_files makes it root-only).
  install -m 0644 "$es/dashboard/selfupdate.py" "$es/selfupdate.py"
  rm -f "$es/modmanager.py" "$es/modscan.py"
  # player statistics plugin (runs inside the BeamMP server). Written as the game
  # server user from a private copy - for the main server and for the extra
  # servers made in the dashboard - so a planted link can't make root write,
  # chown or chmod anything outside the server folder.
  local luatmp sd; luatmp=$(mktemp)
  fetch_file "dashboard/EasyServerStats/main.lua" "$luatmp"
  put_plugin() { # put_plugin FOLDER
    # (with a time limit, and a leftover main.lua.tmp is removed first: the folder belongs to the
    # game server user, and a pipe left there under that name would make this wait for ever)
    setpriv --reuid="$SERVICE_USER" --regid="$SERVICE_USER" --init-groups -- timeout -k 5 60 \
      sh -c 'umask 022; [ ! -L "$1" ] && mkdir -p "$1" && chmod 2775 "$1" && rm -f "$1/main.lua.tmp" && cat > "$1/main.lua.tmp" && mv -f "$1/main.lua.tmp" "$1/main.lua"' _ \
      "$1" < "$luatmp"
  }
  if ! put_plugin "$INSTALL_DIR/Resources/Server/EasyServerStats"; then
    # In a self-update this is no reason to stop: the game server user owns that folder, and it
    # must not be able to keep EasyServer from updating by blocking it.
    [[ "$MODE" == selfupdate ]] || { rm -f "$luatmp"; die "Could not install the player statistics plugin."; }
    warn "Couldn't update the player statistics plugin in $INSTALL_DIR"
  fi
  for sd in "$INSTALL_DIR"/servers/*/; do
    [[ -d "$sd" && ! -L "${sd%/}" ]] || continue
    # another game's server (a plain file server.properties, and nothing at all called ServerConfig.toml) gets no
    # plugin. Root only looks if the names are there: it never reads the files, and -L comes first, so no link is
    # followed. Every other folder gets the plugin, also a broken one. (selfupdate.py asks the same question.)
    if [[ ! -L "${sd}server.properties" && -f "${sd}server.properties" \
          && ! -L "${sd}ServerConfig.toml" && ! -e "${sd}ServerConfig.toml" ]]; then continue; fi
    put_plugin "${sd}Resources/Server/EasyServerStats" || warn "Couldn't update the plugin in $sd"
  done
  rm -f "$luatmp"
}

lock_es_files() { # only root can change the scripts; the dashboard user can read its own
  local es="$ES_DIR"
  chown -R root:root "$es"
  chmod 755 "$es/dashboard" "$es/dashboard/lang"
  find "$es/dashboard" -type f -exec chmod 644 {} +
  chmod 755 "$es/apply.sh"; chmod 700 "$es/secrets.sh" "$es/launch.sh" "$es/control.py" "$es/selfupdate.py"
}

write_dash_units() {
  cat >/etc/systemd/system/beammp-dashboard.service <<EOF
[Unit]
Description=BeamMP dashboard (BeamMP EasyServer)
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=$ES_DIR/launch.sh dashboard
Restart=on-failure
RestartSec=5
# like the game server: no setuid programs (crontab, at ...), so a hacked
# dashboard can't leave a job behind that runs while the installer works as root
NoNewPrivileges=true
[Install]
WantedBy=multi-user.target
EOF
  # root helper: does only a fixed list of jobs the dashboard asks for
  cat >/etc/systemd/system/beammp-control.service <<EOF
[Unit]
Description=BeamMP dashboard helper (BeamMP EasyServer)
# every job is a start of this unit. systemd's own limit (5 starts in 10 seconds) would stop the helper for
# good after a few quick jobs - no start, stop, firewall or update any more until a reboot. A wide limit
# still ends a loop if a request can never be taken away.
StartLimitIntervalSec=10
StartLimitBurst=60
[Service]
Type=oneshot
WorkingDirectory=/
ExecStart=/usr/bin/env python3 -I $ES_DIR/control.py
EOF
  cat >/etc/systemd/system/beammp-control.path <<EOF
[Unit]
Description=Watch for BeamMP dashboard requests (BeamMP EasyServer)
[Path]
PathExistsGlob=/run/beammp-easyserver-ctl/*.req
[Install]
WantedBy=multi-user.target
EOF
}

# ---- uninstall / update shortcuts -------------------------------------------
if [[ "$MODE" == "uninstall" ]]; then
  [[ -x "$HELPER" ]] || die "BeamMP EasyServer is not installed."
  exec "$HELPER" uninstall
fi
if [[ "$MODE" == "update" ]]; then
  [[ -x "$HELPER" ]] || die "BeamMP EasyServer is not installed yet - run without --update first."
  exec "$HELPER" update
fi

# ---- self-update -------------------------------------------------------------
# "--self-update" is started by the dashboard's updater (selfupdate.py, as root in a systemd
# unit of its own) from a release ZIP that it downloaded, checked and unpacked. It renews
# EasyServer's own files and nothing else: the scripts in $ES_DIR, the systemd unit files, the
# statistics plugin and install.env. It asks nothing and downloads nothing. It makes no users,
# does not touch the firewall, your settings, your keys, the "beammp" command or the game
# server program, turns no service on or off, and restarts only the dashboard (if it runs).
# The updater made a backup of exactly these files first and puts it back if this script
# fails or the new dashboard does not start. Exit code 3 = refused, nothing was changed.
self_update() {
  local env="$SECRETS_KEY_DIR/install.env" asset f
  refuse() { echo "self-update: $*" >&2; exit 3; }
  [[ -n "$SCRIPT_DIR" && -n "$LOCAL_ROOT" ]] || refuse "not started from an unpacked release that only root can change"
  [[ -f "$env" && -x "$ES_DIR/launch.sh" && -f "$ES_DIR/dashboard/dashboard.py" ]] || refuse "EasyServer is not installed here"
  id "$SERVICE_USER" >/dev/null 2>&1 && id "$DASH_USER" >/dev/null 2>&1 || refuse "the server users are missing"
  asset=$(sed -n 's/^ASSET=//p' "$env" | head -n1)
  [[ "$asset" =~ ^BeamMP-Server\.[a-z]+\.[0-9]+(\.[0-9]+)?\.(x86_64|arm64)$ ]] || refuse "unknown server build in $env"
  for f in "${ES_FILES[@]/#/dashboard/}" linux/control.py dashboard/EasyServerStats/main.lua; do
    local_file "$f" >/dev/null || refuse "$f is not in this release"
  done
  echo "BeamMP EasyServer: updating itself to $EASY_VERSION"
  write_launchers
  write_server_unit
  write_apply_units
  install_es_files
  lock_es_files
  write_dash_units
  systemctl daemon-reload
  write_install_env "$asset"
  systemctl try-restart beammp-dashboard
  echo "BeamMP EasyServer: files of $EASY_VERSION are in place"
}
if [[ "$MODE" == "selfupdate" ]]; then
  self_update
  exit 0
fi

# ---- main install ------------------------------------------------------------
clear 2>/dev/null || true
echo "${C_BOLD}"
echo "  ========================================="
echo "     BeamMP EasyServer v$EASY_VERSION - Linux"
echo "     One-click BeamMP server installer"
echo "  ========================================="
echo "${C_RESET}"

detect_system
echo "  System:  $OS_PRETTY ($ARCH)"
echo "  Server build:  $ASSET"
[[ "$SUPPORT" == "best-effort" ]] && warn "Your distro has no official BeamMP build - trying the Ubuntu 24.04 build (usually works)."

install_deps

step "Creating the server user and folder"
id "$SERVICE_USER" >/dev/null 2>&1 || \
  useradd --system --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
# separate user for the dashboard, so the game server can't control it
id "$DASH_USER" >/dev/null 2>&1 || \
  useradd --system --user-group --no-create-home --home-dir "$INSTALL_DIR/.easyserver" \
          --shell /usr/sbin/nologin "$DASH_USER"
usermod -aG "$SERVICE_USER" "$DASH_USER"
# Stop everything that runs as the server users while root works in their
# folder, and remove links they could have planted (so a hacked game server
# can't trick the installer into writing or chown-ing system files).
EXTRA_ACTIVE=$(systemctl list-units --plain --no-legend --state=active 'beammp-server@*.service' 2>/dev/null | awk '{print $1}' || true)
systemctl stop "$SERVICE_NAME" beammp-dashboard 'beammp-server@*.service' \
               beammp-mods-apply.service 'beammp-mods-apply@*.service' 2>/dev/null || true
quiesce_users
drop_links
mkdir -p "$INSTALL_DIR/Resources/Client" "$INSTALL_DIR/Resources/Server"
chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR"
ok "$INSTALL_DIR"

download_server
fix_lua_link
setup_secrets
configure
prep_machine
install_service
MODPAGE_ON=0
install_mods

step "Starting the server"
systemctl restart "$SERVICE_NAME"
for u in $EXTRA_ACTIVE; do systemctl start "$u" 2>/dev/null || true; done
sleep 4
if ! "$ES_DIR/secrets.sh" has BEAMMP_AUTH_KEY; then
  # without a key the BeamMP server stops by itself after 10 seconds, so "active" here would be wrong
  warn "The server can't start yet: it has no AuthKey. Add it on the dashboard (the 'Add AuthKey' button), or with:  sudo beammp key"
elif systemctl is-active --quiet "$SERVICE_NAME"; then
  ok "Server is running!"
else
  warn "The server didn't stay running. Last log lines:"
  journalctl -u "$SERVICE_NAME" -n 15 --no-pager | sed 's/^/      /' || true
fi
if [[ -n "$OPT_IMPORT" ]]; then
  step "Reading your old BeamMP server"
  "$HELPER" import "$OPT_IMPORT" || warn "The import didn't work - try again later with: sudo beammp import DIR"
fi

LAN_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
[[ "${EASY_HOST:-}" == mac && -n "${EASY_HOST_LAN_IP:-}" ]] && LAN_IP="$EASY_HOST_LAN_IP"   # players reach the Mac
# 1.26.0 (F-4): on a Mac this runs inside the VM, and the Mac installer prints the real summary
# right after. Here it only says the VM part is ready (plus the first password, which only this part knows).
if [[ "${EASY_HOST:-}" == mac ]]; then
cat <<EOF

${C_GREEN}${C_BOLD}  The server is set up inside the VM.${C_RESET} The Mac part finishes next - keep this window open.

EOF
else
# 1.26.0 (F-8): no "friends over the internet" address here: it doesn't work until the port is open,
# and people share screenshots of this window. Copy invite on the dashboard gives the right one.
cat <<EOF

${C_GREEN}${C_BOLD}  All done!${C_RESET}

  Friends on the same Wi-Fi/network connect to:  ${C_BOLD}${LAN_IP:-?}:${PORT}${C_RESET}
EOF
[[ "$MODPAGE_ON" == 1 ]] && echo "  Friends from outside your home: open the dashboard and press ${C_BOLD}Copy invite${C_RESET}."
echo
fi
GW_IP=$(ip route show default 2>/dev/null | awk '/default/ {print $3; exit}')
if [[ "${EASY_HOST:-}" == mac ]]; then
  :   # the Mac installer explains port forwarding in its own summary
elif [[ "${PORTS_CHOICE:-}" == auto && "$MODPAGE_ON" == 1 ]]; then
  echo "    -> The dashboard opens port ${PORT} on your router when you invite friends"
  echo "       (Copy invite, or /join in Discord) and closes it 30 minutes after the last player leaves."
  echo "       Check that your router said yes: dashboard -> Health -> Automatic port forwarding."
elif [[ "${PORTS_CHOICE:-manual}" != later ]]; then
  echo "    -> Set up port forwarding on your router:"
  echo "       1. Open your router's settings page: http://${GW_IP:-192.168.0.1}  (the login is often on a sticker on the router)"
  echo "       2. Find \"Port forwarding\" (sometimes called \"Virtual server\" or \"NAT\")."
  echo "       3. Add a rule: port ${PORT} - protocol TCP and UDP (or Both) - to ${LAN_IP:-this computer}"
  echo "       4. Save. Test it on the dashboard's Health page."
  echo "       Stuck? https://csabika-dev.github.io/beammp-easyserver/help.html#friends-cant-join"
else
  echo "    -> Not set up yet. When you want it: dashboard -> Health -> Automatic port forwarding."
fi
cat <<EOF

${C_BOLD}  Dashboard (manage everything from any PC or phone):${C_RESET}
EOF
if [[ "$MODPAGE_ON" == 1 ]]; then
cat <<EOF
    Open:      ${C_BOLD}http://${LAN_IP:-this-computer}:${MODS_PORT}${C_RESET}
EOF
# 1.24.0 owner password hashing: the password only when this run made it; never another line starting "Password:"
if [[ "${NEW_PW:-0}" == 1 ]]; then
cat <<EOF
    Password:  ${C_BOLD}${MODS_PASS}${C_RESET}   (write it down - it can't be shown again)
EOF
else
RESET_HOW="sudo beammp reset-login"
# a Mac has no beammp command of its own: the reset runs inside its Linux VM (mac/install.sh: VM="easyserver")
if [[ "${EASY_HOST:-}" == mac ]]; then RESET_HOW="limactl shell easyserver -- sudo beammp reset-login (in Terminal on the Mac)"; fi
cat <<EOF
    Log in with the dashboard password you already have. Forgot it? Run: ${RESET_HOW}
EOF
fi
cat <<EOF
    Config editor, mods, player stats, network check, updates, notifications...
EOF
fi
if [[ "${EASY_HOST:-}" == mac ]]; then
  # the commands and folders below are inside the VM, not on the Mac; and no "Press Enter to close" here
  exit 0
fi
cat <<EOF

${C_BOLD}  Adding mods:${C_RESET}
    Drag & drop them onto the dashboard's Mods page
    On this computer: drop .zip files into the ${C_BOLD}BeamMP-Mods${C_RESET} folder in your home folder
    Or: beammp addmod ~/Downloads/some_mod.zip
    The server restarts by itself ~15 seconds after mods change.
    Every mod is virus-checked first; bad ones go to Resources/Quarantine.
    Your keys are stored encrypted (change: sudo beammp key / sudo beammp virustotal).

  Useful commands:
    beammp status    beammp logs    beammp config    beammp mods
    beammp update    beammp ip      beammp uninstall
    Already run a BeamMP server here? sudo beammp import /path/to/it

EOF
pause_if_terminal
