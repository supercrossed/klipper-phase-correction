#!/usr/bin/env python3
# Evaluate diagnostic verification reports (no klippy, no numpy needed).
#
#   tools/diag_eval.py verify-*.json
#
# For every report and stepper: mean displacement per arm and speed (total
# motor harmonics and per harmonic), and every arm paired against the
# reference arm and against "on" (same repeat, speed and direction), with a
# 95 % t interval over repeat blocks.  Then these checks, where the report
# contains the arms for them:
#   E1  low speeds (all speeds <= 16 mm/s): size of H4/H8 OFF, ON worse?
#   E2  ablation (arms h1, h2, ...): cross-coupling between harmonics
#   E3  compression only (arm zero): change of all vibration vs off
#   E4  model (arm file:*): other tables vs on
#   LUT driver microstep table (arms lut:h4=...): per harmonic vs ref
#   E5  repeatability: repeat-to-repeat scatter of single runs
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import json
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "phase_correction"))
from metrics import log_ratio_ci, t95  # noqa: E402  (no dependencies)


def val(row, metric):
    if metric.startswith("H"):
        return (row.get("disp_h") or {}).get(metric[1:])
    return row.get(metric)


def arm_of(row):
    return row["arm"]


def paired(rows, a, b, metric, speeds=None):
    """Change of arm b vs arm a: (geo mean change, lo, hi, blocks)."""
    blocks = {}
    for r in rows:
        if speeds and r["speed"] not in speeds:
            continue
        blocks.setdefault((r["speed"], r["rep"]), {}).setdefault(
            r["dir"], {})[arm_of(r)] = val(r, metric)
    lr = []
    for key, dirs in sorted(blocks.items()):
        x = [math.log(v[b] / v[a]) for v in dirs.values()
             if (v.get(a) or 0) > 0 and (v.get(b) or 0) > 0]
        if x:
            lr.append(sum(x) / len(x))
    if not lr:
        return None
    change, (lo, hi) = log_ratio_ci(lr)
    return change, lo, hi, len(lr)


def mean_um(rows, arm, speed, metric):
    xs = [val(r, metric) for r in rows
          if arm_of(r) == arm and r["speed"] == speed]
    xs = [x for x in xs if x is not None]
    return statistics.mean(xs) if xs else None


def pct(c):
    if c is None:
        return "   n/a"
    return "%+4.0f%%" % (100 * c)


def ci(p):
    if p is None:
        return "n/a"
    if p[1] is None:
        return "%s" % pct(p[0]).strip()
    return "%s [%s, %s]" % (pct(p[0]).strip(), pct(p[1]).strip(),
                            pct(p[2]).strip())


def report(path, out):
    with open(path) as f:
        d = json.load(f)
    if d.get("type") != "verify" or d.get("schema") != 3:
        out.append("## %s: not a verify report of format 3 (type %r, "
                   "schema %r) - skipped" % (os.path.basename(path),
                                             d.get("type"), d.get("schema")))
        return
    arms = d["arms"]
    ref = arms[0]
    rows_all = d["rows"]
    hs = [str(h) for h in next(iter(d["spectra"].values()))["harmonics"]]
    out.append("## %s  (arms %s, ref %s, repeats %s)" % (
        os.path.basename(path), ",".join(arms), ref, d.get("repeats")))
    for st in sorted({r["stepper"] for r in rows_all}):
        rows = [r for r in rows_all if r["stepper"] == st]
        speeds = sorted({r["speed"] for r in rows})
        out.append("### %s" % st)
        hdr = "%7s " % "mm/s" + " ".join(
            "%-32s" % ("%s: harm um (H%s)" % (a, "/".join(hs)))
            for a in arms)
        out.append(hdr)
        for v in speeds:
            cells = []
            for a in arms:
                tot = mean_um(rows, a, v, "disp_harm")
                per = [mean_um(rows, a, v, "H" + h) for h in hs]
                cells.append("%-32s" % ("%5.2f (%s)" % (
                    tot if tot is not None else float("nan"),
                    " ".join("%.2f" % x if x is not None else "-"
                             for x in per))))
            out.append("%7g " % v + " ".join(cells))
        out.append("paired vs %s, all speeds (motor harmonics / all "
                   "vibration):" % ref)
        for a in arms[1:]:
            out.append("  %-18s %-28s %s" % (
                a, ci(paired(rows, ref, a, "disp_harm")),
                ci(paired(rows, ref, a, "disp_band"))))
        if "on" in arms and len(arms) > 2:
            out.append("paired vs on:")
            for a in arms:
                if a not in ("on", ref):
                    out.append("  %-18s %-28s %s" % (
                        a, ci(paired(rows, "on", a, "disp_harm")),
                        ci(paired(rows, "on", a, "disp_band"))))
        if any(r.get("tx_bytes") for r in rows):
            out.append("host->MCU bytes per run vs %s (cost of the "
                       "correction in queue_step traffic):" % ref)
            for a in arms[1:]:
                out.append("  %-18s %s" % (a, ci(paired(rows, ref, a,
                                                        "tx_bytes"))))
        # E5: repeat-to-repeat scatter of single runs (log sd)
        sds = []
        for a in arms:
            for v in speeds:
                for sgn in (1, -1):
                    xs = [r["disp_harm"] for r in rows if arm_of(r) == a
                          and r["speed"] == v and r["dir"] == sgn
                          and r["disp_harm"] > 0]
                    if len(xs) > 1:
                        sds.append(statistics.stdev(
                            [math.log(x) for x in xs]))
        if sds:
            sd = statistics.median(sds)
            n = d["repeats"]
            floor = (t95(n - 1) or 2.0) * sd / math.sqrt(n)
            out.append("E5 scatter of one run: %.0f %% (median log sd); "
                       "a paired change per speed smaller than ~%.0f %% "
                       "is noise" % (100 * sd, 100 * floor))
        # E1
        if max(speeds) <= 16.5:
            big = [(v, h, mean_um(rows, ref, v, "H" + h)) for v in speeds
                   for h in ("4", "8")]
            big = [x for x in big if x[2] is not None and x[2] > 2.0]
            worse = []
            for v in speeds:
                p = paired(rows, ref, "on", "disp_harm", [v])
                if p and not math.isnan(p[1]) and p[1] > 0:
                    worse.append((v, p))
            allsmall = all((mean_um(rows, ref, v, "disp_harm") or 0) < 1.0
                           for v in speeds)
            out.append("E1: H4/H8 OFF > 2 um at %s; ON significantly worse "
                       "at %s; everything < 1 um: %s" % (
                           ", ".join("%g H%s %.1f" % x for x in big)
                           or "none",
                           ", ".join("%g (%s)" % (v, ci(p))
                                     for v, p in worse) or "none",
                           allsmall))
        # E2
        for a in arms:
            lut = a.startswith("lut:")
            if lut or (a.startswith("h") and a.replace("h", "").replace(
                    "+", "").isdigit()):
                kept = [x.split("=")[0].lstrip("h") for x in
                        (a[4:] if lut else a).split("+")]
                parts = []
                for h in hs:
                    p = paired(rows, ref, a, "H" + h)
                    parts.append("H%s%s %s" % (
                        h, "*" if h in kept else " ", ci(p)))
                out.append("%s %-6s vs %s per harmonic (* = applied): %s"
                           % ("LUT" if lut else "E2", a, ref,
                              "; ".join(parts)))
        # E3
        if "zero" in arms:
            p = paired(rows, ref, "zero", "disp_band")
            verdict = ("n/a (no pairs)" if not p else "MATTERS"
                       if abs(p[0]) > 0.05 else "negligible")
            out.append("E3 compression only (zero vs %s), all vibration: "
                       "%s -> %s" % (ref, ci(p), verdict))
        # E4
        for a in arms:
            if a.startswith("file:") and "on" in arms:
                p = paired(rows, "on", a, "disp_harm")
                per = [(v, paired(rows, "on", a, "disp_harm", [v]))
                       for v in speeds]
                out.append("E4 %s vs on: %s; per speed %s" % (
                    a, ci(p), ", ".join("%g %s" % (v, pct(q[0]).strip())
                                        for v, q in per if q)))
        out.append("")


def main():
    out = []
    for p in sys.argv[1:]:
        report(p, out)
    print("\n".join(out))


if __name__ == "__main__":
    main()
