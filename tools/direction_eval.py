#!/usr/bin/env python3
# Evaluate the accelerometer records of tools/direction_test.py: correction
# OFF vs ON around direction changes (docs/tools.md).  Needs numpy.
#
#   tools/direction_eval.py <folder or files> [--band 150,1500]
#
# File names: <chip>-<tag>_<mode>_<value>_<arm>_<i>.csv (mode reversal or
# circle; value = acceleration or speed).  Older names without the mode
# (<tag>_<value>_<arm>_<i>) count as reversal unless --mode is given.
#
# reversal: the stroke direction is the main axis of the low-passed XY
#   acceleration.  A reversal is one block of strong acceleration along it
#   (the deceleration and the acceleration back have the same sign); around
#   its centre (+-15 ms) the band-passed vector magnitude gives a peak and
#   an RMS, mid-stroke (cruise) the same as a reference.
# circle: the band-passed magnitude over the whole block (settle time cut):
#   RMS, 99.9th percentile and maximum.
# OFF/ON blocks are averaged per value; the change is ON against OFF.
# Compare the scatter between the two OFF (or ON) blocks before reading a
# small change.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import argparse
import glob
import os
import re

import numpy as np

NAME = re.compile(r"(?:.*-)?(?:(?P<tag>[^_]+)_)?(?:(?P<mode>reversal|circle)_)?"
                  r"(?P<value>\d+(?:\.\d+)?)_(?P<arm>off|on)_(?P<i>\d+)\.csv$")


def band(x, fs, lo, hi):
    X = np.fft.rfft(x - np.mean(x))
    f = np.fft.rfftfreq(len(x), 1.0 / fs)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def load(path):
    d = np.loadtxt(path, delimiter=",", comments="#")
    t = d[:, 0]
    return d, (len(t) - 1) / (t[-1] - t[0])


def reversal(path, accel, lo, hi):
    d, fs = load(path)
    xy = np.vstack([band(d[:, 1], fs, 0, 40), band(d[:, 2], fs, 0, 40)])
    w_, v_ = np.linalg.eigh(np.cov(xy))
    along = v_[:, -1] @ xy                  # main axis of the motion
    strong = np.abs(along) > 0.35 * accel
    blocks, start = [], None
    for k, s in enumerate(strong):
        if s and start is None:
            start = k
        elif not s and start is not None:
            if k - start > 3:
                blocks.append((start, k))
            start = None
    mag = np.sqrt(sum(band(d[:, c], fs, lo, hi) ** 2 for c in (1, 2, 3)))
    w = int(0.015 * fs)
    cs = [(s + e) // 2 for s, e in blocks]
    cs = [c for c in cs if c - w >= 0 and c + w < len(mag)]
    pk = [np.max(mag[c - w:c + w]) for c in cs]
    rms = [np.sqrt(np.mean(mag[c - w:c + w] ** 2)) for c in cs]
    cr = [np.sqrt(np.mean(mag[m - w:m + w] ** 2))
          for m in ((a + b) // 2 for a, b in zip(cs, cs[1:]))]
    if not pk:
        return None
    return {"events": len(pk), "peak": float(np.median(pk)),
            "rms": float(np.median(rms)),
            "cruise": float(np.median(cr)) if cr else float("nan")}


def circle(path, lo, hi):
    d, fs = load(path)
    k0, k1 = int(0.35 * fs), len(d) - int(0.25 * fs)
    mag = np.sqrt(sum(band(d[:, c], fs, lo, hi) ** 2
                      for c in (1, 2, 3)))[k0:k1]
    return {"rms": float(np.sqrt(np.mean(mag ** 2))),
            "p99.9": float(np.percentile(mag, 99.9)),
            "max": float(np.max(mag))}


def pct(on, off):
    return "%+4.0f %%" % (100.0 * (on / off - 1.0)) if off else "n/a"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--band", default="150,1500", help="Hz, the transient "
                    "band (default 150,1500)")
    ap.add_argument("--mode", choices=("reversal", "circle"),
                    help="for files without the mode in the name")
    a = ap.parse_args()
    lo, hi = (float(x) for x in a.band.split(","))
    files = []
    for p in a.paths:
        files += sorted(glob.glob(os.path.join(p, "*.csv"))) \
            if os.path.isdir(p) else [p]
    groups = {}
    for f in files:
        m = NAME.match(os.path.basename(f))
        if not m:
            print("skipped (name): %s" % f)
            continue
        mode = m.group("mode") or a.mode or "reversal"
        value = float(m.group("value"))
        r = reversal(f, value, lo, hi) if mode == "reversal" \
            else circle(f, lo, hi)
        if r is None:
            print("%s: no reversal found" % os.path.basename(f))
            continue
        print("%-44s %s" % (os.path.basename(f), "  ".join(
            "%s %.0f" % kv for kv in r.items())))
        groups.setdefault((mode, value), {}).setdefault(
            m.group("arm"), []).append(r)
    print()
    print("band %g-%g Hz, acceleration magnitude in mm/s^2, ON vs OFF:"
          % (lo, hi))
    for (mode, value), arms in sorted(groups.items()):
        if "off" not in arms or "on" not in arms:
            continue
        mean = {arm: {k: float(np.mean([r[k] for r in rs]))
                      for k in rs[0]} for arm, rs in arms.items()}
        o, n = mean["off"], mean["on"]
        if mode == "reversal":
            print("  reversal at %6.0f mm/s^2: peak %6.0f -> %6.0f (%s), "
                  "rms %s, cruise rms %s" % (
                      value, o["peak"], n["peak"], pct(n["peak"], o["peak"]),
                      pct(n["rms"], o["rms"]), pct(n["cruise"], o["cruise"])))
        else:
            print("  circle at %4.0f mm/s: rms %s, p99.9 %s, max %s "
                  "(OFF max %.0f / ON max %.0f)" % (
                      value, pct(n["rms"], o["rms"]),
                      pct(n["p99.9"], o["p99.9"]), pct(n["max"], o["max"]),
                      o["max"], n["max"]))


if __name__ == "__main__":
    main()
