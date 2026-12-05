#!/usr/bin/env python3
# ON/OFF print test for phase correction (docs/tools.md): a single-wall
# octagon tube with speed bands; inside each band the correction is
# switched per stripe in a random, balanced order (2x ON, 2x OFF), so the
# result can be judged blind.  The key (which stripe was ON) is written to
# a separate JSON file - look at it only after judging the print.
#
# Octagon walls: along X and Y (both motors of a CoreXY at the same speed,
# belt period 0.8/0.4/0.2 mm for H1/H2/H4) and at 45/135 deg (one motor
# only, period 0.566 mm on the wall).  The 2 mm GT2 tooth period is an
# internal control: it must not differ between ON and OFF.
#
#   tools/vfa_test.py out.gcode --start "PRINT_START BED=100 HOTEND=250" \
#       --center 150,150 --max-accel 10000 [--speeds 20,40,80,140]
#       [--seed N] [--end PRINT_END] [--radius 60] [--cruise-ratio 0.5]
# --start is your printer's start macro with the temperatures for the
# filament; --center the middle of the bed (the octagon is 2*radius + 16 mm
# wide with the marker tab).
#
# The correction is switched with PHASE_CORRECTION_ENABLE/DISABLE
# ALLOW_PRINT=1 at a layer change (a short pause while the motion queue
# drains, the same as M400).  The input shaper stays as configured.  The
# print runs at ACCEL 5000 (or --max-accel when lower) without minimum
# cruise ratio; before --end the limits go back to --max-accel (your
# printer.cfg max_accel) and --cruise-ratio (your minimum_cruise_ratio,
# Klipper's default 0.5).
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import argparse
import json
import math
import random

LAYER = 0.2
FIRST = 0.25
LINE_W = 0.45
FIL_D = 1.75
STRIPE = 2.0           # mm of height per stripe
STRIPES = 4            # per speed band: 2 ON + 2 OFF in random order
BASE_LAYERS = 3
ACCEL = 5000
FAN = 0.25


def octagon(cx, cy, r):
    return [(cx + r * math.cos(math.radians(22.5 + 45 * k)),
             cy + r * math.sin(math.radians(22.5 + 45 * k)))
            for k in range(8)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--speeds", default="20,40,80,140")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--start", required=True,
                    help="start macro with temperatures, e.g. "
                    "\"PRINT_START BED=100 HOTEND=250\"")
    ap.add_argument("--end", default="PRINT_END")
    ap.add_argument("--center", required=True,
                    help="bed centre X,Y in mm")
    ap.add_argument("--radius", type=float, default=60.0)
    ap.add_argument("--max-accel", type=float, required=True,
                    help="your printer.cfg max_accel (restored at the end)")
    ap.add_argument("--cruise-ratio", type=float, default=0.5,
                    help="your minimum_cruise_ratio (restored at the end)")
    a = ap.parse_args()
    speeds = [float(x) for x in a.speeds.split(",")]
    cx, cy = (float(x) for x in a.center.split(","))
    R = a.radius
    seed = a.seed if a.seed is not None else random.randrange(1 << 30)
    rng = random.Random(seed)
    plan = []                      # per band: list of ON/OFF per stripe
    for _ in speeds:
        s = [True, True, False, False]
        rng.shuffle(s)
        plan.append(s)
    band_h = STRIPE * STRIPES
    total_h = band_h * len(speeds)
    area = (LINE_W - LAYER) * LAYER + math.pi * (LAYER / 2) ** 2
    e_per_mm = area / (math.pi * (FIL_D / 2) ** 2)
    side = 2 * R * math.sin(math.radians(22.5))

    out = []
    w = out.append
    w("; phase correction blind ON/OFF test - tools/vfa_test.py seed %d"
      % seed)
    w("; bands (bottom->top) %s mm/s, %g mm each, %d stripes of %g mm; "
      "octagon side %.1f mm; key in the .key.json file" % (
          ",".join("%g" % v for v in speeds), band_h, STRIPES, STRIPE,
          side))
    poly = ",".join("[%.1f,%.1f]" % p for p in octagon(cx, cy, R + 8))
    w("EXCLUDE_OBJECT_DEFINE NAME=vfa_test CENTER=%.1f,%.1f POLYGON=[%s]"
      % (cx, cy, poly))
    w(a.start)
    w("SET_VELOCITY_LIMIT ACCEL=%d MINIMUM_CRUISE_RATIO=0"
      % min(ACCEL, a.max_accel))
    w("PHASE_CORRECTION_DISABLE ALLOW_PRINT=1")
    w("G90\nM83")
    layer_no, z, state = 0, FIRST, False
    while z <= total_h + FIRST - 1e-6:
        hz = z - FIRST
        band = min(int(hz // band_h), len(speeds) - 1)
        stripe = min(int((hz - band * band_h) // STRIPE), STRIPES - 1)
        base = layer_no < BASE_LAYERS
        speed = 20.0 if base else speeds[band]
        want = (not base) and plan[band][stripe]
        if want != state:
            w("PHASE_CORRECTION_%s ALLOW_PRINT=1"
              % ("ENABLE" if want else "DISABLE"))
            state = want
        w(";LAYER:%d Z=%.3f band=%d stripe=%d" % (layer_no, z, band,
                                                   stripe))
        if layer_no == 1:
            w("M106 S%d" % int(255 * FAN))
        rings = 3 if base else 1
        ew = e_per_mm * (1.3 if layer_no == 0 else 1.0)
        for ring in range(rings):
            pts = octagon(cx, cy, R - ring * LINE_W)
            w("G1 X%.3f Y%.3f F12000" % pts[0])
            w("G1 Z%.3f F600" % z)
            for i in range(1, 9):
                x0, y0 = pts[i - 1]
                x1, y1 = pts[i % 8]
                L = math.hypot(x1 - x0, y1 - y0)
                w("G1 X%.3f Y%.3f E%.5f F%d" % (x1, y1, L * ew, speed * 60))
        if base:   # X+ marker tab
            xm = cx + R * math.cos(math.radians(22.5))
            for k in range(4):
                y = cy - 1.5 + k * LINE_W
                w("G1 X%.3f Y%.3f F12000" % (xm, y))
                w("G1 X%.3f Y%.3f E%.5f F1200" % (xm + 8, y, 8 * ew))
        layer_no += 1
        z = round(FIRST + layer_no * LAYER, 4)
    w("PHASE_CORRECTION_ENABLE ALLOW_PRINT=1")
    w("M107")
    w("SET_VELOCITY_LIMIT ACCEL=%d MINIMUM_CRUISE_RATIO=%g"
      % (a.max_accel, a.cruise_ratio))
    w(a.end)
    with open(a.out, "w") as f:
        f.write("\n".join(out) + "\n")
    key = {"seed": seed, "speeds": speeds, "stripe_mm": STRIPE,
           "first_layer": FIRST, "base_layers": BASE_LAYERS,
           # the base layers are printed OFF at 20 mm/s whatever the first
           # stripe says: judge the first stripe only above this height
           "judge_from_z": round(FIRST + BASE_LAYERS * LAYER, 3),
           "band_height_mm": band_h,
           "bands": [{"speed": v, "z_from": FIRST + i * band_h,
                      "stripes_bottom_up": ["ON" if s else "OFF"
                                            for s in plan[i]]}
                     for i, v in enumerate(speeds)]}
    with open(a.out + ".key.json", "w") as f:
        json.dump(key, f, indent=1)
    print("%s: %d layers, %.1f mm high, octagon side %.1f mm; key %s"
          % (a.out, layer_no, z, side, a.out + ".key.json"))


if __name__ == "__main__":
    main()
