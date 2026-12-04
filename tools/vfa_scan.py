#!/usr/bin/env python3
# Measure VFA on a scan / macro photo of one wall of the tools/vfa_test.py
# print: brightness profile along the wall, amplitude at the spatial periods
# of the motor harmonics (lock-in, like the calibration).
#
#   tools/vfa_scan.py wall.png --dpi 2400 --cols 120:1900 \
#       --rows 100:260,300:460,... [--periods 0.8,0.4,0.2,0.566,2.0]
#       [--key out.gcode.key.json --band 1]
#
# The wall must run horizontally in the image (rotate/crop first; light
# from the side makes the ridges visible).  --cols is the flat part of the
# wall (skip the corners), --rows one pixel range per stripe, bottom stripe
# last or first - say which with --bottom-first.  Without --key the stripes
# are reported as S1, S2, ... so they can be judged blind; with --key and
# --band the ON/OFF labels are added afterwards.
# Periods: 0.8/0.4/0.2 mm = H1/H2/H4 on X/Y walls, 0.566 mm = H1 on the
# 45 deg walls (one motor), 2.0 mm = GT2 tooth, a control that must not
# change between ON and OFF.
#
# Needs numpy and Pillow.
# This file may be distributed under the terms of the GNU GPLv3 license.
import argparse
import json

import numpy as np
from PIL import Image


def profile(img, rows, cols):
    r0, r1 = rows
    c0, c1 = cols
    p = img[r0:r1, c0:c1].mean(axis=0)
    x = np.arange(len(p))
    p = p - np.polyval(np.polyfit(x, p, 2), x)     # remove shading
    return p


def amplitude(p, mm_per_px, period_mm):
    """Lock-in amplitude (brightness units) at a spatial period, over a
    whole number of periods, Hann-weighted."""
    n_per = period_mm / mm_per_px
    n = int(len(p) // n_per * n_per)
    if n < 4 * n_per:
        return float("nan")
    x = np.arange(n)
    w = np.hanning(n)
    z = np.sum(p[:n] * w * np.exp(-2j * np.pi * x / n_per)) / np.sum(w)
    return 2 * abs(z)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--dpi", type=float)
    ap.add_argument("--mm-per-px", type=float)
    ap.add_argument("--cols", required=True)
    ap.add_argument("--rows", required=True)
    ap.add_argument("--periods", default="0.8,0.4,0.2,0.566,2.0")
    ap.add_argument("--bottom-first", action="store_true")
    ap.add_argument("--key")
    ap.add_argument("--band", type=int)
    a = ap.parse_args()
    if not (a.dpi or a.mm_per_px):
        ap.error("--dpi or --mm-per-px")
    mpp = a.mm_per_px or 25.4 / a.dpi
    img = np.asarray(Image.open(a.image).convert("L"), dtype=float)
    cols = [int(x) for x in a.cols.split(":")]
    rows = [[int(x) for x in r.split(":")] for r in a.rows.split(",")]
    if not a.bottom_first:
        rows = rows[::-1]
    periods = [float(x) for x in a.periods.split(",")]
    labels = ["S%d" % (i + 1) for i in range(len(rows))]
    if a.key:
        key = json.load(open(a.key))
        band = key["bands"][a.band]
        labels = ["%s %s" % (l, s) for l, s in
                  zip(labels, band["stripes_bottom_up"])]
    print("stripe (bottom up)  " + "  ".join("%7.3fmm" % q for q in periods))
    for lab, r in zip(labels, rows):
        p = profile(img, r, cols)
        print("%-18s  " % lab + "  ".join(
            "%9.2f" % amplitude(p, mpp, q) for q in periods))
    print("(brightness amplitude, 0-255 scale; compare stripes column by "
          "column, the 2.0 mm control should stay the same)")


if __name__ == "__main__":
    main()
