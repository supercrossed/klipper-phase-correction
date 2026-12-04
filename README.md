# klipper-phase-correction

**Step-timing phase correction for Kalico / Klipper, inspired by Prusa's
phase stepping, as a plugin.** Nothing is flashed and no Klipper file is
changed: the plugin is a symlink plus a small C helper built on the host.

Stepper motors do not follow the commanded microstep angle perfectly. The
rotor runs a little ahead or behind, periodically, with every electrical
cycle (4 full steps: 0.8 mm of belt for a 1.8° motor with a 40 mm rotation
distance). That periodic error shakes the toolhead at motor-speed-dependent
frequencies and is one cause of fine vertical banding (VFA) on walls. Prusa
(XL, CORE One) measures and cancels it with phase stepping. This plugin
applies the same kind of correction on Klipper printers with Trinamic drivers
(register access over SPI or UART) and an accelerometer, through step timing
instead of coil currents (see below).

**Status: public test release, tested on one printer** (Voron Trident,
CoreXY, TMC5160). Other drivers, kinematics and accelerometers are expected
to work but untested; see [supported hardware](docs/hardware.md).
[Test reports](#testing-and-reporting-results) are very welcome.

## Measured result

Voron Trident (CoreXY, TMC5160 at 64 microsteps with interpolation,
ADXL345), v0.8.0, 4 Dec 2026, right after a calibration
(`verify-20261204-102439`): randomised ON/OFF pairs, 3 repeats, 20–280 mm/s
motor speed, both directions:

| | motor vibration removed | per speed (weakest) | all vibration ≥20 Hz |
|---|---|---|---|
| motor A (`stepper_x`) | **−84 %** (95 % CI −88 … −80) | −63 … −95 % (30 mm/s) | −42 % |
| motor B (`stepper_y`) | **−91 %** (95 % CI −91 … −90) | −70 … −96 % (100 mm/s) | −52 % |

* **How to read it:** "motor vibration removed" compares the vibration
  averaged over the whole speed range, with and without the correction: the
  shaded area between the off and on curves in the graph below (speed on a
  log axis). It is not the best speed; the per-speed column shows the
  weakest one. "All vibration" is the same for everything the accelerometer
  sees from 20 Hz up, frame resonances included.
* On 3 Dec (v0.7.0), six verifications after six separate calibrations
  gave −83 to −88 % (A) and −87 to −90 % (B). The profile of that evening,
  verified again the next morning without a new calibration, gave −77 % (A)
  and −88 % (B); the 4 Dec profile verified 1.5 h later gave the same
  −84 / −91 % as right after calibrating, and one more calibration (with
  CoolStep off) −80 / −90 %: a few percentage points are
  calibration-to-calibration scatter. The motor error drifts somewhat
  over longer times (not from CoolStep: it never lowered the current), so
  recalibrate after changes to the motors, belts or driver settings.
* The biggest gains are at 20–70 mm/s (outer walls): motor A at 40 mm/s
  drops from 9.6 to 1.0 µm, motor B at 20 mm/s from 11.5 to 1.0 µm. The
  weakest points are motor A at 30 mm/s (2.8 → 1.3 µm, −63 %) and motor B
  at 100 mm/s (2.8 → 0.9 µm, −70 %).
* **Below 20 mm/s** (first layers, small perimeters) the default calibration
  does not measure; the correction is extrapolated and fades out towards
  2 mm/s. In five low-speed runs (5–16 mm/s) motor B still improved by
  35–47 %, motor A did not change (−6 to +12 %). The driver's microstep
  table (`CALIBRATE_LUT`, below) helps both motors at low speed.
* All numbers are accelerometer measurements of idle moves; **no print
  comparison yet**. Print tests are welcome ([tools](docs/tools.md)).

![verification](docs/img/verify-example.png)

## Phase stepping vs this plugin

The idea comes from Prusa's phase stepping, but this plugin is **not phase
stepping**, hence the name *phase correction*:

| | Phase stepping (Prusa, RRF `M970`) | This plugin |
|---|---|---|
| How | firmware sets the coil currents directly (TMC XDIRECT over SPI) | the driver keeps its own sine table (MSLUT); the plugin moves *when* each STEP pulse lands |
| What is corrected | electrical angle | electrical angle |
| Angle resolution | continuous | microsteps (1.4° electrical at 64 µsteps), smoothed by the motor's inductance and inertia |
| Current waveform | can be shaped | driver's table; a static H4 offset can be written into it (`CALIBRATE_LUT`) |
| Driver bus traffic | continuous SPI stream per motor | one MSCNT read per motor after homing and on enable |
| Host→MCU step data | unchanged | about 10× more for the corrected motors (finer step compression) |
| Drivers | TMC2130/2160/5160 with direct mode | TMC5160 tested; other Trinamic drivers with SPI/UART read access expected to work |
| Firmware | dedicated firmware | stock Kalico or Klipper |

The correction itself is the same idea: the commanded electrical angle gets
the inverse of the measured harmonic error (see
[how it works](docs/how_it_works.md)). Direct mode does it more cleanly and
at a finer resolution; step timing does it without a firmware fork and
without a fast driver bus.

## Features

* **No firmware fork.** A small C helper is compiled on the host and
  attached to the step generator at runtime. With the correction disabled
  the step output is bit-identical to stock (offline tests).
* **Prusa-like workflow.** `PHASE_CORRECTION_CALIBRATE` measures everything,
  saves the profile and enables the correction. `PHASE_CORRECTION_VERIFY`
  checks it with an independent, randomised ON/OFF measurement. The
  correction then switches on automatically at every start.
* **Universal motion**, like Shake&Tune:
  * the bed centre and Z height come from `[resonance_tester]` or the axis
    limits;
  * the move length is fitted to the bed;
  * each motor's direction is solved from the kinematics (cartesian,
    CoreXY, hybrid/Markforged);
  * the accelerometer is chosen per axis.
* **Speed-dependent tables.** Each motor, direction and harmonic gets its
  own curve over speed, because the error changes with speed (load angle).
* **Driver microstep table** (TMC5160/2160/5262/2130/2240):
  `PHASE_CORRECTION_CALIBRATE_LUT` measures a static H4 offset for the
  driver's own sine table, which works at every speed, also at low speed.
* **Safety:**
  * At standstill and below ~2 mm/s motor speed the correction is exactly
    zero. Faster moves, including fast homing moves, are corrected like any
    other move; that shifts an endstop trigger by at most the size of the
    stored correction (5–9 µm on the test printer, never more than 25 µm),
    the same every time.
  * Switching it on or off, loading or clearing a profile and the
    measurements are refused while a print is running or paused.
  * A profile fingerprint (driver type, microsteps, interpolation, current,
    chopper and CoolStep settings, microstep table, direction, step
    distance) keeps a calibration from being used after a driver setup
    change.
  * If the saved calibration does not match, or the runtime check of the
    firmware's internal structures fails, the printer runs stock and says
    why. If the section cannot work at all (unsupported Klipper version, no
    Trinamic driver, C helper cannot be built), Klipper reports a
    configuration error at start until the section is fixed or removed.
* **Reports.** JSON plus PNG graphs in `phase_correction/` next to `printer.cfg`:
  heat maps, per-harmonic curves, the correction profile, off/on with
  confidence intervals, vibration spectra and an off/on frequency map.
* **Web panel** for Mainsail/Fluidd: live progress while calibrating,
  interactive reports, enable/verify/calibrate buttons
  ([web_panel.md](docs/web_panel.md)).

![web panel](docs/img/panel-verify.png)

## Quick start

Needs: Kalico v2026.11+ or Klipper v0.14+, Trinamic X/Y drivers with SPI or
UART, an accelerometer that works with `SHAPER_CALIBRATE`, and `numpy` in the
klippy environment ([installation](docs/installation.md)).

1. Install:

   ```bash
   cd ~ && git clone https://github.com/tetsu97/klipper-phase-correction.git && ./klipper-phase-correction/install.sh
   ```

   It links the plugin into Klipper/Kalico and registers it with
   Moonraker's update manager (add `--panel` for the web panel).

2. Add to `printer.cfg`:

   ```ini
   [phase_correction]
   steppers: stepper_x, stepper_y
   ```

3. Restart Klipper while it is idle. `PHASE_CORRECTION_STATUS` should now
   answer.

4. Clear the **whole bed** and run:

   ```
   G28                             ; all axes
   PHASE_CORRECTION_CALIBRATE      ; ~15 min for two motors
   PHASE_CORRECTION_VERIFY         ; optional, ~9 min, ON/OFF check with graphs
   ```

What the calibration does to the printer:

* Z moves to the calibration height (20 mm or the `[resonance_tester]`
  probe point), then the toolhead to the bed centre. It runs strokes of one
  motor at a time through the centre at 20–280 mm/s motor speed, as long
  as the bed allows: about ±75 mm in X and Y on the 300 mm CoreXY test
  printer, longer on a cartesian printer, never closer than 10 mm
  (`calibration_margin`) to the axis limits.
* It cannot be paused or cancelled except with an emergency stop. The saved
  profile is only written at the end.
* At the end it **overwrites `phase_correction/profile.json`** and enables
  the correction, also if it was disabled before. Copy the file first if you
  want to keep the old calibration.

After that, nothing else is needed: the profile loads and the correction
switches on at every start. `PHASE_CORRECTION_DISABLE` switches it off until
the next restart; `auto_enable: False` keeps it off.

Optional web panel, as its own item in the Mainsail sidebar:

```bash
~/klipper-phase-correction/web/install-panel.sh
```

## Testing and reporting results

This is a test release: the more printers it is measured on, the better.
What helps most:

1. Install, calibrate and run `PHASE_CORRECTION_VERIFY` (Quick start
   above). A result without improvement, or an error, is as useful as a
   good one.
2. If you can, run `PHASE_CORRECTION_VERIFY` again a day later without
   recalibrating (how stable the calibration is over time).
3. Open a [test report](https://github.com/tetsu97/klipper-phase-correction/issues/new?template=test-report.yml)
   with the printer, firmware, drivers, the driver sections of
   `printer.cfg` and the newest `calibration-*.json` / `verify-*.json`
   (+ `.png`) from `printer_data/config/phase_correction/`.

Most wanted: mainline Klipper on a real printer, TMC2209 / TMC2240 (UART),
cartesian and bed-slinger printers, other accelerometers (LIS2DW, MPU-xxxx,
Beacon), and print comparisons (`tools/vfa_test.py`,
[tools](docs/tools.md)). The Mainsail dashboard panel build is
experimental; the separate web panel is the supported one.

If something goes wrong, `PHASE_CORRECTION_DISABLE` switches the correction
off until the next restart, `auto_enable: False` keeps it off, and removing
the `[phase_correction]` section returns the printer to stock.

## Documentation

* [Installation, updates, uninstall](docs/installation.md)
* [Supported hardware](docs/hardware.md): drivers, kinematics,
  accelerometers, printer size
* [Configuration reference](docs/configuration.md)
* [Calibration and verification](docs/calibration.md): what the commands
  do, how to read results
* [Status reference](docs/status.md): the `phase_correction` status object
* [Web panel](docs/web_panel.md): live progress and interactive reports in
  Mainsail/Fluidd
* [How it works](docs/how_it_works.md): theory, comparison with Prusa,
  architecture
* [Troubleshooting](docs/troubleshooting.md)
* [Offline tools](docs/tools.md): diagnostics evaluation, MSLUT
  encoder, blind ON/OFF print test
* [Upstream hooks](docs/upstream_hooks.md): draft proposal to remove the
  dependency on firmware internals
* [Tests](tests/README.md): offline batch-mode tests and the nightly check
* [Changelog](CHANGELOG.md)

## Status

Version 0.9.0, the first public release. Works on **Kalico** (v2026.11.00+) and **mainline Klipper**
(v0.14.0+); both use the same `motion_queuing` step generator.

* Kalico v2026.11.00: tested on a real printer (Voron Trident, CoreXY,
  TMC5160 on SPI, 64 microsteps, ADXL345) and offline.
* Klipper: tested offline in batch mode on v0.14.0-7 (see
  [tests](tests/README.md)) and nightly against `master`. A single-motor
  smoke test on a second printer (Phoenix MINI, hybrid CoreXY IDEX,
  TMC5160, Klipper v0.14.0-8, T0 X motor only) also reduced the motor
  harmonics; its report is not in this repository, so treat it as a smoke
  test, not as a result.

No other plugins are needed. Shake&Tune is **not** required, only `numpy`
(the same requirement as Klipper's own `SHAPER_CALIBRATE`).

## License

GNU GPLv3, like Klipper/Kalico; see [LICENSE](LICENSE). Parts of the
correction model and calibration follow Prusa's Buddy firmware (GPLv3).
