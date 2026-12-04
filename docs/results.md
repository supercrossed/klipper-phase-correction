# Results

Everything measured so far, with the details behind the summary in the
[README](../README.md#results). All numbers are accelerometer measurements
of idle moves; **there is no print comparison yet**. Print tests are welcome
([tools](tools.md)).

## Voron Trident, 4 Dec 2026

Voron Trident (CoreXY, TMC5160 at 64 microsteps with interpolation,
ADXL345), plugin v0.8.0, right after a calibration
(`verify-20261204-102439`): randomised ON/OFF pairs, 3 repeats, 20–280 mm/s
motor speed, both directions.

| | motor vibration removed | per speed (weakest) | all vibration ≥20 Hz |
|---|---|---|---|
| motor A (`stepper_x`) | **−84 %** (95 % CI −88 … −80) | −63 … −95 % (30 mm/s) | −42 % |
| motor B (`stepper_y`) | **−91 %** (95 % CI −91 … −90) | −70 … −96 % (100 mm/s) | −52 % |

![verification report](img/verify-example.png)

### How to read it

* **Motor vibration removed** compares the vibration at the motor
  harmonics averaged over the whole speed range, with and without the
  correction: the shaded area between the off and on curves (speed on a
  log axis). It is not the best speed; the per-speed column shows the
  weakest one.
* **All vibration** is the same for everything the accelerometer sees from
  20 Hz up, frame resonances included.
* The full report format is described in
  [calibration and verification](calibration.md#phase_correction_verify).

### Per speed

* The biggest gains are at 20–70 mm/s (outer walls): motor A at 40 mm/s
  drops from 9.6 to 1.0 µm, motor B at 20 mm/s from 11.5 to 1.0 µm.
* The weakest points are motor A at 30 mm/s (2.8 → 1.3 µm, −63 %) and
  motor B at 100 mm/s (2.8 → 0.9 µm, −70 %).
* **Below 20 mm/s** (first layers, small perimeters) the default
  calibration does not measure; the correction is extrapolated and fades
  out towards 2 mm/s. In five low-speed runs (5–16 mm/s) motor B still
  improved by 35–47 %, motor A did not change (−6 to +12 %). The driver's
  microstep table (`PHASE_CORRECTION_CALIBRATE_LUT`) helps both motors at
  low speed.

## Repeatability

* On 3 Dec (v0.7.0), six verifications after six separate calibrations gave
  −83 to −88 % (A) and −87 to −90 % (B).
* The profile of that evening, verified again the next morning without a
  new calibration, gave −77 % (A) and −88 % (B).
* The 4 Dec profile verified 1.5 h later gave the same −84 / −91 % as right
  after calibrating; one more calibration (with CoolStep off) gave
  −80 / −90 %.

A few percentage points are calibration-to-calibration scatter. The motor
error drifts somewhat over longer times (not from CoolStep: it never
lowered the current), so recalibrate after changes to the motors, belts or
driver settings ([when to recalibrate](calibration.md#when-to-recalibrate)).

## Test coverage

* **Kalico v2026.11.00:** tested on a real printer (the Voron Trident
  above) and offline.
* **Klipper:** tested offline in batch mode on v0.14.0-7 and nightly against
  `master` ([tests](../tests/README.md)). A single-motor smoke test on a
  second printer (Phoenix MINI, hybrid CoreXY IDEX, TMC5160, Klipper
  v0.14.0-8, T0 X motor only) also reduced the motor harmonics; its report
  is not in this repository, so treat it as a smoke test, not as a result.
* Other drivers, kinematics and accelerometers are expected to work but are
  untested; see [supported hardware](hardware.md).

The README figure is generated from the verification report with
`tools/readme_figures.py` ([tools](tools.md)).
