# Web panel (Mainsail / Fluidd)

A single HTML page that shows phase correction live and draws the reports
interactively. It runs in any browser and gets its own **Phase correction**
item in the Mainsail sidebar. Mainsail has no API for custom dashboard
panels, so the panel is a separate page with a "← Mainsail" button. A
native dashboard panel is available as a provisional Mainsail build (see
below).

![sidebar item in Mainsail](img/panel-mainsail.png)
![overview](img/panel-overview.png)

## What it shows

* **Status and buttons**: correction on/off, profile state (mismatch,
  not calibrated), and the **Enable/Disable**, **Live**, **Verify** and
  **Calibrate** buttons. The measurement buttons are only active when all axes are homed
  and nothing is printing; they ask for confirmation first. Enable/Disable
  acts at once.
* **Live progress**: while `PHASE_CORRECTION_CALIBRATE` or
  `PHASE_CORRECTION_VERIFY` runs, from the panel or from the console, you see
  the point, speed, direction, ON/OFF state, remaining time and the console
  output. The graph fills in as points are measured. Mainsail's status line
  shows the same progress (`M117`-style message, needs `[display_status]`).
* **Live view**: the **Live** button runs `PHASE_CORRECTION_LIVE` for one
  motor at one speed (chosen in the dialog) and shows the motor harmonics
  with the correction off and on as bars, updated after every stroke, with
  a *Stop* button ([live view](calibration.md#phase_correction_live)).
* **Settings**: the measurement defaults, edited and saved on the printer
  without a restart: calibration and verification speed points (add,
  remove, generate log-spaced, or automatic; points above the toolhead
  limit shown crossed out, estimated time), toolhead speed limit,
  acceleration, travel speed, margin, centre, Z height, calibration model,
  accelerometer, raw data and the live view defaults. Each value shows
  where it comes from (*default*, *printer.cfg*, *panel*) and can be reset;
  changes stay a draft until *Save*. See
  [configuration](configuration.md#settings-from-the-web-panel).
* **Overview**: per motor, the newest verified result (or the calibration's
  estimate if there is no verification yet), plus an off/on graph.
* **Speed choice**: the Calibrate and Verify dialogs have a *Speeds*
  section (presets, motor speed range, toolhead limit, points to leave
  out, estimated time); see [choosing the speeds](calibration.md#choosing-the-speeds).

  ![speed choice](img/panel-speeds.png)

* **Numbers**: the headline is the vibration removed over the whole speed
  range (the shaded area between off and on), always next to the per-speed
  range and the weakest speed; see
  [calibration.md](calibration.md#phase_correction_verify).
* **Calibration reports**: vibration before and after as heat maps
  (harmonic × direction × speed), lines per harmonic, the applied correction
  profile, and a table.
* **Verification reports**: off vs on, change per speed with 95 % confidence
  whiskers, the vibration **spectrum** at any measured speed with the motor
  harmonics marked, and an on/off map in dB over speed and frequency. With
  `ARMS=` of more than two arms the panel shows the first two as "off/on";
  use the JSON or `tools/diag_eval.py` for the others.

Hover any mark for exact values. Reports of another format (pre-release
plugin versions) are not shown; run the command again.

![verification report](img/panel-verify.png)
![calibration report](img/panel-calibration.png)

## Install

```bash
~/klipper-phase-correction/web/install-panel.sh
```

The script (uses `sudo` for the nginx part):

1. adds `location /phase-correction/` to the Mainsail (or Fluidd) nginx site,
   serving `~/klipper-phase-correction/web/`, after backing the site file up
   next to itself (`*.bak-phase-correction-<date>`), then tests and reloads
   nginx (it restores the backup if the test fails);
2. adds a **Phase correction** item to the Mainsail sidebar through
   `~/printer_data/config/.theme/navi.json` (other entries in that file are
   kept). Reload Mainsail to see it.

Open it from the sidebar, or directly at `http://<printer>/phase-correction/`.
URL parameters: `?theme=light` for the light theme, `?tab=overview|calibration|verify`,
and `?verify=<file>.json` / `?calibration=<file>.json` to open a given report (the overview shows it first).

Options: `NGINX_SITE=/etc/nginx/sites-available/fluidd`,
`CONFIG_DIR=~/printer_data/config`, `MOONRAKER=http://localhost:7125`
(another Moonraker instance), `NO_NAVI=1` (no sidebar item), `WEBCAM=1`
(additionally register it as a Mainsail webcam of type HTML iframe, to show
it inside the dashboard's webcam panel).

Remove with `web/install-panel.sh -u` (removes the nginx block, the sidebar
item and the webcam entry).

The page is served straight from the repository, so a Moonraker update of
the plugin updates the panel too. It needs no internet access (no CDN).

## Dashboard panel inside Mainsail (experimental)

There is also a native Mainsail dashboard panel (like the Spoolman or MMU
panels). Mainsail cannot load panels from outside, so it ships as a
complete Mainsail build: Mainsail (base version in
`web/mainsail/build.json`) plus the panel. Its source (Mainsail is GPLv3)
is in [`web/mainsail/source/`](../web/mainsail/source/README.md): a patch
against Mainsail `v2.19.0` with rebuild instructions. Nothing has been
proposed to Mainsail upstream yet.

```bash
~/klipper-phase-correction/web/install-mainsail-panel.sh      # install / update
~/klipper-phase-correction/web/install-mainsail-panel.sh -u   # back to stock
```

* It **replaces the files** in `~/mainsail` (`MAINSAIL_PATH=` for another
  location) with `rsync --delete`; anything else you put in that directory
  is removed. `config.json` is kept, and Mainsail's settings live in
  Moonraker and are kept too. Needs `curl`, `unzip` and `rsync`.
* The build is downloaded from the plugin's GitHub release (URL and
  checksum in `web/mainsail/build.json`); without internet on the printer
  download it elsewhere and run the script with `ZIP=/path/to/the.zip`.
* Each time it replaces a stock (non-panel) Mainsail, that Mainsail is
  saved to `~/mainsail.stock-before-phase-correction` (the previous copy
  is replaced). `-u` restores the latest copy.
* Reload the browser with Ctrl+F5 afterwards. The panel shows up on the
  dashboard when Klipper has a `[phase_correction]` section.
* Mainsail's own **Update** button installs stock Mainsail again and the
  panel disappears. Run the script again after a Mainsail update. It refuses
  to install over a newer Mainsail (that would be a downgrade) unless
  `FORCE=1`; update the plugin to get a panel build for the newer version.
* Fluidd is not supported; use the separate page above.

## Manual setup

If you prefer to edit nginx yourself, add this inside the `server { }` block
of your Mainsail or Fluidd site, before `location / {` (replace `/home/pi`
by your home directory), then `sudo nginx -t && sudo systemctl reload nginx`:

```nginx
# phase_correction panel begin
location /phase-correction/ {
    alias /home/pi/klipper-phase-correction/web/;
    index index.html;
    add_header Cache-Control "no-cache";
}
# phase_correction panel end
```

With these marker lines `install-panel.sh -u` can remove the block later.
Then add the sidebar item to `~/printer_data/config/.theme/navi.json`; for a
new file:

```json
[{"title": "Phase correction", "href": "/phase-correction/", "target": "_self", "position": 25}]
```

If the file exists, append the object to its array.

## How it talks to the printer

* Moonraker websocket on the same host: subscribes to the `phase_correction`
  status object and sends G-code through `printer.gcode.script`. The live
  view's *Stop* calls `printer.phase_correction.live_stop` (a Klipper API
  endpoint that Moonraker forwards); *Save* in Settings calls
  `printer.phase_correction.settings` the same way.
* Reports (`calibration-*.json`, `verify-*.json`) are read from
  `results_dir` through Moonraker's file API. That works only when
  `results_dir` is inside the config directory (the default).

The page does nothing on its own. It only moves the printer when you press
Live, Verify or Calibrate and confirm. It connects to Moonraker without
credentials: if Moonraker requires a login, add your network to
`trusted_clients`, otherwise the page cannot connect.

## Status fields

The page reads the `phase_correction` status object; all fields are in
[status.md](status.md).
