#!/usr/bin/env python3
# Direction-change test for phase correction (docs/tools.md): G-code that
# moves the toolhead through direction changes with the correction OFF and
# ON in a mirrored order (OFF ON ON OFF) and records the accelerometer for
# every block (ACCELEROMETER_MEASURE, files /tmp/<chip>-<name>.csv on the
# printer).  tools/direction_eval.py compares the blocks.
#
#   reversal: back-and-forth strokes along one motor's direction, each
#             stroke stops and reverses (the motor passes zero speed at
#             the acceleration given), one block per --accels value
#   circle:   circles of short straight segments (like gyroid infill): the
#             motors reverse through segment junctions without stopping,
#             one block per --speeds value, at --circle-accel
#
#   tools/direction_test.py out.gcode --center 150,150 --max-accel 10000
#       [--mode reversal] [--accels 3000,8000,15000] [--speed 150]
#       [--stroke 30] [--direction a|b|x|y] [--chip adxl345] [--z 20]
#   tools/direction_test.py out.gcode --center 150,150 --max-accel 10000
#       --mode circle [--speeds 100,250] [--radius 20] [--segments 36]
#       [--turns 6] [--circle-accel 15000]
#
# Run the file like a print (upload, start) on a homed printer with an
# empty bed; it needs nothing heated.  The correction is switched with
# PHASE_CORRECTION_ENABLE/DISABLE ALLOW_PRINT=1 at a standstill.  It sets
# ACCEL per block, never above --max-accel (your printer.cfg max_accel:
# higher test accelerations are refused, a G-code file cannot read the
# limit), and ends with the correction enabled and ACCEL=--max-accel.  A
# run stopped halfway leaves the last block's ACCEL until RESTART or
# SET_VELOCITY_LIMIT ACCEL=<yours>.  Strokes and circles must fit the bed:
# --stroke is the travel in X and in Y for the diagonal directions.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import argparse
import math

ARMS = ("off", "on", "on", "off")
DIRS = {"a": (1.0, 1.0), "b": (1.0, -1.0), "x": (1.0, 0.0), "y": (0.0, 1.0)}


def floats(s):
    return [float(x) for x in s.split(",") if x.strip()]


def block(lines, name, arm, chip, accel, start_xy, moves):
    lines += ["; --- %s (correction %s)" % (name, arm.upper()),
              "SET_VELOCITY_LIMIT ACCEL=%d" % accel,
              "PHASE_CORRECTION_%s ALLOW_PRINT=1"
              % ("ENABLE" if arm == "on" else "DISABLE"),
              "G1 X%.3f Y%.3f F6000" % start_xy, "M400", "G4 P300",
              "ACCELEROMETER_MEASURE CHIP=%s" % chip]
    lines += moves
    lines += ["M400", "G4 P200",
              "ACCELEROMETER_MEASURE CHIP=%s NAME=%s" % (chip, name)]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out")
    ap.add_argument("--center", required=True, help="X,Y of the test")
    ap.add_argument("--mode", choices=("reversal", "circle"),
                    default="reversal")
    ap.add_argument("--accels", default="3000,8000,15000")
    ap.add_argument("--speed", type=float, default=150.0,
                    help="reversal: toolhead mm/s")
    ap.add_argument("--stroke", type=float, default=30.0)
    ap.add_argument("--strokes", type=int, default=10)
    ap.add_argument("--direction", choices=sorted(DIRS), default="a",
                    help="a/b: CoreXY motor A/B alone (x=y / x=-y), x/y: "
                         "an axis (cartesian motor)")
    ap.add_argument("--speeds", default="100,250", help="circle: mm/s")
    ap.add_argument("--radius", type=float, default=20.0)
    ap.add_argument("--segments", type=int, default=36)
    ap.add_argument("--turns", type=int, default=6)
    ap.add_argument("--circle-accel", type=float, default=15000.0)
    ap.add_argument("--chip", default="adxl345")
    ap.add_argument("--z", type=float, default=20.0)
    ap.add_argument("--max-accel", type=float, required=True,
                    help="your printer.cfg max_accel: no block goes "
                         "above it, the file ends with it")
    ap.add_argument("--tag", default="dir")
    a = ap.parse_args()
    cx, cy = floats(a.center)
    wanted = floats(a.accels) if a.mode == "reversal" else [a.circle_accel]
    high = [x for x in wanted if x > a.max_accel]
    if high:
        ap.error("acceleration %s above --max-accel %g (lower --accels / "
                 "--circle-accel)" % (",".join("%g" % x for x in high),
                                      a.max_accel))
    lines = ["; phase correction direction-change test (tools/"
             "direction_test.py), mode %s" % a.mode,
             "; records /tmp/%s-%s_%s_*.csv; evaluate with "
             "tools/direction_eval.py" % (a.chip, a.tag, a.mode),
             "G90", "G1 Z%.2f F600" % a.z]
    if a.mode == "reversal":
        dx, dy = DIRS[a.direction]
        h = a.stroke / 2.0
        p0 = (cx - dx * h, cy - dy * h)
        p1 = (cx + dx * h, cy + dy * h)
        f = a.speed * 60.0
        moves = []
        for _ in range(a.strokes):
            moves += ["G1 X%.3f Y%.3f F%d" % (p1 + (f,)),
                      "G1 X%.3f Y%.3f F%d" % (p0 + (f,))]
        for acc in floats(a.accels):
            for i, arm in enumerate(ARMS):
                block(lines, "%s_reversal_%d_%s_%d" % (a.tag, acc, arm, i),
                      arm, a.chip, acc, p0, moves)
    else:
        pts = [(cx + a.radius * math.cos(2 * math.pi * k / a.segments),
                cy + a.radius * math.sin(2 * math.pi * k / a.segments))
               for k in range(a.segments)]
        for v in floats(a.speeds):
            moves = []
            for _ in range(a.turns):
                moves += ["G1 X%.3f Y%.3f F%d" % (x, y, v * 60)
                          for x, y in pts[1:] + pts[:1]]
            for i, arm in enumerate(ARMS):
                block(lines, "%s_circle_%d_%s_%d" % (a.tag, v, arm, i),
                      arm, a.chip, a.circle_accel, pts[0], moves)
    lines += ["SET_VELOCITY_LIMIT ACCEL=%d" % a.max_accel,
              "PHASE_CORRECTION_ENABLE ALLOW_PRINT=1",
              "G1 X%.3f Y%.3f F6000" % (cx, cy), "M400"]
    with open(a.out, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("%s: %d lines, %d blocks; afterwards copy /tmp/%s-%s_%s_*.csv "
          "from the printer" % (a.out, len(lines),
                                sum(1 for x in lines if "NAME=" in x),
                                a.chip, a.tag, a.mode))


if __name__ == "__main__":
    main()
