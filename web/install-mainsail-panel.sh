#!/bin/bash
# Experimental: install a Mainsail build that has a native "Phase correction"
# dashboard panel (Mainsail cannot load panels from outside).
#
#   web/install-mainsail-panel.sh        install / update the panel build
#   web/install-mainsail-panel.sh -u     put the previous (stock) Mainsail back
#
#   MAINSAIL_PATH=~/mainsail   Mainsail directory served by nginx
#   FORCE=1                    install even over a newer Mainsail (downgrade)
#   ZIP=/path/build.zip        use a local build instead of downloading it
#
# The build is Mainsail (see mainsail/build.json for the base version) plus
# the panel; its source is in mainsail/source/ (patches against that tag).
# The zip is a GitHub release asset (build.json "url"), not part of the git
# repository; it is checked against build.json "sha256" before use.
# Your Mainsail settings live in Moonraker's database and are kept; config.json in the Mainsail directory
# is kept as well.  Everything else in MAINSAIL_PATH is replaced (rsync
# --delete).  Each time a stock (non-panel) Mainsail is replaced it is
# copied to <MAINSAIL_PATH>.stock-before-phase-correction first; -u
# restores that copy.
#
# Mainsail's own "Update" button (Moonraker [update_manager mainsail])
# installs stock Mainsail again and the panel disappears; run this script
# again afterwards - it refuses to downgrade a newer Mainsail unless
# FORCE=1.  The separate web panel (install-panel.sh) is not affected by
# Mainsail updates.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
INFO="${HERE}/mainsail/build.json"
MS=${MAINSAIL_PATH:-"${HOME}/mainsail"}
MS=${MS%/}
STOCK="${MS}.stock-before-phase-correction"
MARK=".phase-correction-panel"

if [ "$(id -u)" -eq 0 ]; then
    echo "[ERROR] do not run as root"; exit 1
fi
command -v unzip >/dev/null || { echo "[ERROR] unzip needed (sudo apt install unzip)"; exit 1; }
command -v rsync >/dev/null || { echo "[ERROR] rsync needed (sudo apt install rsync)"; exit 1; }
command -v curl >/dev/null || { echo "[ERROR] curl needed (sudo apt install curl)"; exit 1; }

json() { # file key
    python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))
except Exception: print("")' "$1" "$2"
}
vnum() { # v2.19.0 -> 002019000 (comparable)
    echo "$1" | sed 's/^v//' | awk -F. '{printf "%03d%03d%03d", $1, $2, $3}'
}
is_mainsail() {
    [ "$(json "$1/release_info.json" project_name)" = "mainsail" ]
}

if [ "${1:-}" = "-u" ]; then
    [ -f "${MS}/${MARK}" ] || { echo "[INFO] ${MS} is not the panel build - nothing to do"; exit 0; }
    [ -d "${STOCK}" ] || { echo "[ERROR] no saved Mainsail at ${STOCK}; use Mainsail's Update/Recover in the update manager"; exit 1; }
    rsync -a --delete --exclude config.json "${STOCK}/" "${MS}/"
    chmod 755 "${MS}"
    echo "[UNINSTALL] ${MS} restored from ${STOCK} ($(json "${MS}/release_info.json" version))"
    echo "Reload Mainsail in the browser (Ctrl+F5)."
    exit 0
fi

[ -d "${MS}" ] && is_mainsail "${MS}" || {
    echo "[ERROR] no Mainsail at ${MS} (set MAINSAIL_PATH=...; Fluidd is not supported)"; exit 1; }
BASE=$(json "${INFO}" mainsail_base)
TMP=$(mktemp -d)
trap 'rm -rf "${TMP}"' EXIT
if [ -z "${ZIP:-}" ]; then
    URL=$(json "${INFO}" url)
    ZIP="${TMP}/build.zip"
    echo "[DOWNLOAD] ${URL}"
    curl -fsSL --retry 2 -o "${ZIP}" "${URL}" || {
        echo "[ERROR] download failed; download the zip by hand and run with ZIP=/path/to/it"; exit 1; }
fi
[ -f "${ZIP}" ] || { echo "[ERROR] ${ZIP} missing"; exit 1; }
SHA=$(sha256sum "${ZIP}" | cut -d' ' -f1)
[ "${SHA}" = "$(json "${INFO}" sha256)" ] || {
    echo "[ERROR] ${ZIP}: checksum mismatch (not the build this plugin version expects)"; exit 1; }

CUR=$(json "${MS}/release_info.json" version)
if [ ! -f "${MS}/${MARK}" ]; then
    # a stock (or other) Mainsail: keep it for -u.  If the user updated
    # Mainsail since the last install, this replaces the older copy.
    if [ "$(vnum "${CUR}")" \> "$(vnum "${BASE}")" ] && [ -z "${FORCE:-}" ]; then
        echo "[ERROR] installed Mainsail ${CUR} is newer than the panel build (${BASE})."
        echo "        Installing would downgrade Mainsail; wait for a newer panel build"
        echo "        (update the plugin) or run with FORCE=1."
        exit 1
    fi
    rm -rf "${STOCK}"
    cp -a "${MS}" "${STOCK}"
    echo "[BACKUP] Mainsail ${CUR} copied to ${STOCK}"
fi

OUT="${TMP}/out"
mkdir "${OUT}"
unzip -q "${ZIP}" -d "${OUT}"
cp "${INFO}" "${OUT}/${MARK}"
# rsync -a copies the directory mode to the web root: keep it 755 (nginx
# 403 otherwise); files from the zip get the usual umask
chmod 755 "${OUT}"
chmod -R u+rwX,go+rX "${OUT}"
[ -f "${MS}/config.json" ] && rm -f "${OUT}/config.json"
rsync -a --delete --exclude config.json "${OUT}/" "${MS}/"
curl -s -o /dev/null -w "%{http_code}" --max-time 5 http://localhost/ 2>/dev/null | \
    grep -q "^2" || echo "[WARN] http://localhost/ does not answer 2xx - check nginx"
echo "[INSTALL] Mainsail ${BASE} + Phase correction panel ($(json "${INFO}" fork_commit)) in ${MS}"
echo "Reload Mainsail in the browser (Ctrl+F5). The panel appears on the"
echo "dashboard when Klipper has a [phase_correction] section; move it with"
echo "Settings > Dashboard. Mainsail's Update button restores stock Mainsail;"
echo "run this script again after a Mainsail update."
