#!/bin/bash
# Install the phase_correction plugin into Kalico or Klipper (one symlink;
# no tracked Klipper file is changed) and register it with Moonraker's
# update manager, so updates show up in Mainsail/Fluidd.
#   ./install.sh                  install / update
#   ./install.sh --panel          also install the web panel (web/install-panel.sh)
#   ./install.sh --no-moonraker   do not touch moonraker.conf
#   ./install.sh -u               remove the link and the update entry
#   ./install.sh --check          why Moonraker does not offer updates
# Klipper is not restarted: add (or remove) the [phase_correction] section in
# printer.cfg first, then restart Klipper once. Moonraker is restarted (over
# its API) only when moonraker.conf was changed.
#   KLIPPER_PATH=/path/to/klipper   non-default Klipper/Kalico checkout
#   MOONRAKER_CONF=/path/moonraker.conf  if it is not in the config directory
set -eu
KLIPPER_PATH=${KLIPPER_PATH:-"${HOME}/klipper"}
MOONRAKER=${MOONRAKER:-"http://localhost:7125"}
SRC_PATH=$(cd "$(dirname "$0")" && pwd)
PKG=phase_correction
LINK_TARGET="${SRC_PATH}/${PKG}"
SECTION="[update_manager phase_correction]"
BEGIN="# >>> phase_correction update entry (added by install.sh) >>>"
END="# <<< phase_correction update entry <<<"

UNINSTALL=0; MOONRAKER_REG=1; PANEL=0; CHECK=0
for a in "$@"; do
    case "$a" in
        -u) UNINSTALL=1 ;;
        --check) CHECK=1 ;;
        --no-moonraker) MOONRAKER_REG=0 ;;
        --panel) PANEL=1 ;;
        *) echo "[ERROR] unknown option $a (see the header of $0)"; exit 1 ;;
    esac
done

if [ "$(id -u)" -eq 0 ]; then
    echo "[ERROR] do not run as root"; exit 1
fi
if [ ! -f "${KLIPPER_PATH}/klippy/klippy.py" ]; then
    echo "[ERROR] no Klipper/Kalico checkout at ${KLIPPER_PATH}" \
         "(set KLIPPER_PATH)"; exit 1
fi
if [ -d "${KLIPPER_PATH}/klippy/plugins" ]; then
    DEST="${KLIPPER_PATH}/klippy/plugins"      # Kalico
else
    DEST="${KLIPPER_PATH}/klippy/extras"       # Klipper
fi
LINK="${DEST}/${PKG}"

# Is $1 our own link (a symlink resolving to this checkout)?
ours() {
    [ -L "$1" ] && [ "$(readlink -f "$1")" = "$(readlink -f "${LINK_TARGET}")" ]
}
# Refuse to touch anything at $1 that we did not create.
check_foreign() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        if ! ours "$1"; then
            echo "[ERROR] $1 exists and is not a link to ${LINK_TARGET};" \
                 "remove it by hand if it is an old copy"; exit 1
        fi
    fi
}

api() {   # api GET|POST /path -> body on stdout, nothing if Moonraker is down
    curl -s --max-time 5 -X "$1" "${MOONRAKER}$2" 2>/dev/null || true
}
# moonraker.conf: explicit, else in Moonraker's "config" root, else the default
moonraker_conf() {
    if [ -n "${MOONRAKER_CONF:-}" ]; then echo "${MOONRAKER_CONF}"; return; fi
    local root
    root=$(api GET /server/files/roots | python3 -c '
import sys, json
for r in json.load(sys.stdin)["result"]:
    if r["name"] == "config": print(r["path"])' 2>/dev/null || true)
    echo "${root:-${HOME}/printer_data/config}/moonraker.conf"
}
restart_moonraker() {
    if [ -n "${NO_RESTART:-}" ]; then
        echo "[MOONRAKER] NO_RESTART set: restart Moonraker yourself"; return
    fi
    if [ -n "$(api POST /server/restart)" ]; then
        echo "[MOONRAKER] restarted; the plugin appears in the update list"
    else
        echo "[WARN] could not restart Moonraker over ${MOONRAKER}; restart it" \
             "yourself (sudo systemctl restart moonraker)"
    fi
}
backup() { cp -p "$1" "$1.bak-phase-correction-$(date +%Y%m%d-%H%M%S)"; }

# Add the [update_manager phase_correction] entry (once). Uses this
# checkout's path and its git remote, so a deploy-key alias keeps working.
register_moonraker() {
    local conf origin branch path
    conf=$(moonraker_conf)
    if [ ! -f "${conf}" ]; then
        echo "[WARN] ${conf} not found; add moonraker-update.conf by hand" \
             "(or set MOONRAKER_CONF=)"; return
    fi
    if grep -qF "${SECTION}" "${conf}"; then
        echo "[MOONRAKER] ${SECTION} already in ${conf}"; return
    fi
    grep -qE '^\[update_manager\]' "${conf}" || \
        echo "[WARN] ${conf} has no [update_manager] section; Moonraker's" \
             "update manager may be disabled"
    origin=$(git -C "${SRC_PATH}" remote get-url origin 2>/dev/null || true)
    branch=$(git -C "${SRC_PATH}" rev-parse --abbrev-ref HEAD 2>/dev/null || true)
    if [ -z "${origin}" ] || [ -z "${branch}" ] || [ "${branch}" = HEAD ]; then
        echo "[WARN] ${SRC_PATH} is not a git checkout on a branch; no" \
             "update entry added"; return
    fi
    path=${SRC_PATH/#${HOME}/\~}
    backup "${conf}"
    {
        echo ""
        echo "${BEGIN}"
        echo "${SECTION}"
        echo "type: git_repo"
        echo "path: ${path}"
        echo "origin: ${origin}"
        echo "primary_branch: ${branch}"
        # every commit on main is a release; stable/beta would wait for tags
        echo "channel: dev"
        echo "managed_services: klipper"
        echo "info_tags:"
        echo "  desc=Phase correction (Klipper plugin)"
        echo "${END}"
    } >> "${conf}"
    echo "[MOONRAKER] added ${SECTION} to ${conf} (backup next to it)"
    restart_moonraker
}
unregister_moonraker() {
    local conf
    conf=$(moonraker_conf)
    [ -f "${conf}" ] || return 0
    if grep -qF "${BEGIN}" "${conf}"; then
        # only a complete marker pair is removed: a lone begin marker (end
        # deleted by hand) would otherwise take the rest of the file along
        python3 - "${conf}" "${BEGIN}" "${END}" <<'PY' || {
import sys
path, begin, end = sys.argv[1:]
lines = open(path).read().split("\n")
if begin not in lines or end not in lines[lines.index(begin):]:
    sys.exit(1)
PY
            echo "[NOTE] ${conf}: the end marker of the phase_correction" \
                 "entry is missing; remove the entry by hand"
            return 0; }
        backup "${conf}"
        python3 - "${conf}" "${BEGIN}" "${END}" <<'PY'
import sys
path, begin, end = sys.argv[1:]
lines = open(path).read().split("\n")
i = lines.index(begin)
j = lines.index(end, i)
if i and lines[i - 1] == "":
    i -= 1
open(path, "w").write("\n".join(lines[:i] + lines[j + 1:]))
PY
        echo "[MOONRAKER] removed ${SECTION} from ${conf} (backup next to it)"
        restart_moonraker
    elif grep -qF "${SECTION}" "${conf}"; then
        echo "[NOTE] ${SECTION} in ${conf} was added by hand; remove it" \
             "yourself and restart Moonraker"
    fi
}

# Read-only diagnosis of Moonraker updates (plus one update check = git
# fetch, which is what Mainsail's refresh button does).
check_updates() {
    local conf origin cfg_origin st ok=1
    conf=$(moonraker_conf)
    origin=$(git -C "${SRC_PATH}" remote get-url origin 2>/dev/null || true)
    echo "checkout:   ${SRC_PATH}"
    echo "git remote: ${origin:-none}"
    echo "branch:     $(git -C "${SRC_PATH}" rev-parse --abbrev-ref HEAD 2>/dev/null)"
    if [ ! -f "${conf}" ]; then
        echo "[PROBLEM] ${conf} not found (set MOONRAKER_CONF=)"; return 1
    fi
    if ! grep -qF "${SECTION}" "${conf}"; then
        echo "[PROBLEM] ${SECTION} is not in ${conf}: run ./install.sh" \
             "(it adds it) or add moonraker-update.conf by hand"; ok=0
    else
        cfg_origin=$(awk -v s="${SECTION}" '
            $0 == s { f = 1; next } /^\[/ { f = 0 }
            f && /^origin *:/ { sub(/^origin *: */, ""); print; exit }' "${conf}")
        echo "configured origin: ${cfg_origin:-none}"
        if awk -v s="${SECTION}" '
            $0 == s { f = 1; next } /^\[/ { f = 0 }
            f && /^channel *: *(stable|beta)/ { found = 1 }
            END { exit !found }' "${conf}"; then
            echo "[PROBLEM] channel stable/beta in ${SECTION}: Moonraker then" \
                 "only offers tagged releases. Use channel: dev"; ok=0
        fi
        if [ -n "${origin}" ] && [ "${cfg_origin}" != "${origin}" ]; then
            echo "[PROBLEM] origin in ${conf} differs from the checkout's git" \
                 "remote; Moonraker marks the repo invalid. Set origin:" \
                 "${origin} and restart Moonraker"; ok=0
        fi
    fi
    if ! GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="ssh -o BatchMode=yes" \
            git -C "${SRC_PATH}" fetch --dry-run origin >/dev/null 2>&1; then
        echo "[PROBLEM] git fetch fails or needs a password/key prompt" \
             "(network? origin moved?); Moonraker cannot update." \
             "Try: git -C ${SRC_PATH} fetch origin"; ok=0
    fi
    [ -n "$(git -C "${SRC_PATH}" status --porcelain -uno)" ] && {
        echo "[PROBLEM] the checkout has local changes; Moonraker refuses" \
             "to update a dirty repo (git status)"; ok=0; }
    # the refresh fetches; wait for it, the status is not final before
    curl -s --max-time 90 -X POST \
        "${MOONRAKER}/machine/update/refresh?name=phase_correction" \
        >/dev/null 2>&1 || true
    st=$(api GET /machine/update/status | python3 -c '
import sys, json
try:
    v = json.load(sys.stdin)["result"]["version_info"].get("phase_correction")
except Exception:
    print("Moonraker not reachable"); sys.exit()
if not v:
    print("Moonraker has no phase_correction entry (restart Moonraker?)")
else:
    print("moonraker: valid=%s dirty=%s detached=%s version=%s remote=%s" % (
        v.get("is_valid"), v.get("is_dirty"), v.get("detached"),
        v.get("version"), v.get("remote_version")))
    for k in ("warnings", "anomalies", "git_messages"):
        for m in v.get(k) or []:
            print("  %s: %s" % (k, m))' 2>/dev/null || true)
    echo "${st:-Moonraker not reachable}"
    echo "Note: Moonraker looks for updates by itself only every" \
         "refresh_interval (default 672 h = 4 weeks); press the refresh" \
         "button in Mainsail/Fluidd's update manager to look now."
    [ "${ok}" = 1 ] || return 1
    echo "[OK] no problem found in the setup"
}

# --check: exit status 1 when a problem was found
if [ "${CHECK}" = 1 ]; then
    if check_updates; then exit 0; else exit 1; fi
fi

if [ "${UNINSTALL}" = 1 ]; then
    check_foreign "${LINK}"
    rm -f "${LINK}"
    echo "[UNINSTALL] removed ${LINK}"
    [ "${MOONRAKER_REG}" = 1 ] && unregister_moonraker
    echo "Next: remove [phase_correction] from printer.cfg, then restart" \
         "Klipper. The web panel is removed with web/install-panel.sh -u." \
         "Reports in <config dir>/phase_correction/ are kept."
    exit 0
fi

check_foreign "${LINK}"
# a second copy in klippy/extras would shadow or clash with the plugin link
if [ "${DEST}" != "${KLIPPER_PATH}/klippy/extras" ]; then
    check_foreign "${KLIPPER_PATH}/klippy/extras/${PKG}"
fi
command -v gcc >/dev/null || { echo "[ERROR] gcc needed"; exit 1; }
PY=$( (curl -s --max-time 3 "${MOONRAKER}/printer/info" 2>/dev/null ||
       wget -qO- "${MOONRAKER}/printer/info" 2>/dev/null) | \
     python3 -c 'import sys,json;print(json.load(sys.stdin)["result"]["python_path"])' \
     2>/dev/null || true)
PY=${PY:-"${HOME}/klippy-env/bin/python"}
"${PY}" -c 'import numpy' 2>/dev/null || \
    echo "[WARN] numpy missing in ${PY}: PHASE_CORRECTION_CALIBRATE/VERIFY" \
         "need it -> $(dirname "${PY}")/pip install numpy"
ln -sfnT "${LINK_TARGET}" "${LINK}"
rm -f "${LINK_TARGET}"/phase_sk*.so* "${LINK_TARGET}"/phase_sk*.tmp
echo "[INSTALL] ${LINK} -> ${LINK_TARGET}"
[ "${MOONRAKER_REG}" = 1 ] && register_moonraker
[ "${PANEL}" = 1 ] && "${SRC_PATH}/web/install-panel.sh"
echo "Next: add [phase_correction] to printer.cfg (see docs/configuration.md)," \
     "then restart Klipper while the printer is idle."
