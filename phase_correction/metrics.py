# Summary numbers of calibration and verification reports.
#
# Shared by the plugin and report.py (which runs in a separate process, so
# this module has no dependencies). web/index.html mirrors these functions.
#
# The headline is the vibration averaged over the speed range on a log
# speed axis (the shaded area between the off and on curves in the
# graphs): how much motor vibration is gone over the whole range. Next to
# it always the per-speed range with the weakest speed, so a single good
# speed cannot carry the result.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import math

BIG_SKIP_UM = 0.5     # a skipped calibration point this large is worth naming
# two-sided 95 % Student t quantiles by degrees of freedom
_T95 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262,
        2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093,
        2.086)


def t95(df):
    """95 % t quantile; above 20 degrees of freedom 1.96 + 2.4/df (within
    0.1 %)."""
    if df < 1:
        return None
    return _T95[df - 1] if df <= len(_T95) else 1.96 + 2.4 / df


def log_ratio_ci(lr):
    """Paired log ratios ln(on/off), one per block -> (change, [lo, hi]) as
    fractions: geometric mean change with a 95 % t interval over the
    blocks.  (None, [None, None]) without data; no interval for one
    block."""
    n = len(lr)
    if not n:
        return None, [None, None]
    mean = sum(lr) / n
    if n < 2:
        return math.exp(mean) - 1, [None, None]
    sd = math.sqrt(sum((x - mean) ** 2 for x in lr) / (n - 1))
    half = t95(n - 1) * sd / math.sqrt(n)
    return math.exp(mean) - 1, [math.exp(mean - half) - 1,
                                math.exp(mean + half) - 1]


def log_avg(speeds, ys):
    """Mean of y over ln(speed) (trapezoids); None values are dropped."""
    pts = sorted((v, y) for v, y in zip(speeds, ys)
                 if y is not None and v and v > 0)
    if not pts:
        return None
    if len(pts) == 1 or pts[-1][0] == pts[0][0]:
        return float(sum(y for _, y in pts)) / len(pts)
    a = 0.0
    for (v0, y0), (v1, y1) in zip(pts, pts[1:]):
        a += (y0 + y1) / 2.0 * math.log(v1 / v0)
    return a / math.log(pts[-1][0] / pts[0][0])


def summarize(cells):
    """cells: [{speed, off_um, on_um, change}] -> total, weakest, best.

    change of the total = ratio of the log-speed averages - 1."""
    valid = [c for c in cells if c.get("change") is not None
             and c.get("off_um") is not None and c.get("on_um") is not None]
    if not valid:
        return None
    sp = [c["speed"] for c in valid]
    off = log_avg(sp, [c["off_um"] for c in valid])
    on = log_avg(sp, [c["on_um"] for c in valid])
    pick = ("speed", "change", "off_um", "on_um")
    worst = max(valid, key=lambda c: c["change"])
    best = min(valid, key=lambda c: c["change"])
    return {"change": on / off - 1.0 if off else None,
            "off_um": off, "on_um": on, "lo": min(sp), "hi": max(sp),
            "worst": {k: worst[k] for k in pick},
            "best": {k: best[k] for k in pick}}


def calibration_curve(report):
    """Per speed, before and after calibration: RSS over the harmonics,
    RMS over both directions. Skipped points count as unchanged (their
    correction is not measured; interpolated tables still act there)."""
    cells = []
    for v in sorted({r["speed"] for r in report}):
        sel = [r for r in report if r["speed"] == v]
        nd = len({r["dir"] for r in sel}) or 1
        off = math.sqrt(sum(r["disp_um"] ** 2 for r in sel) / nd)
        on = math.sqrt(sum((r["resid_um"] if r["ok"] else r["disp_um"]) ** 2
                           for r in sel) / nd)
        cells.append({"speed": v, "off_um": off, "on_um": on,
                      "change": on / off - 1.0 if off > 0 else None})
    return cells


def calibration_summary(report):
    """Expected reduction of one motor's calibration (an in-run estimate:
    'after' is measured in the same run, at the tuned point)."""
    ok = [r for r in report if r["ok"]]
    if not ok:
        return None
    s = summarize(calibration_curve(report))
    if s is None:
        return None
    skipped = [r for r in report if not r["ok"]]
    s.update(ok=len(ok), n=len(report),
             refined=sum(1 for r in ok if r.get("refined")),
             skipped=len(skipped),
             skipped_big=sum(1 for r in skipped
                             if r["disp_um"] >= BIG_SKIP_UM))
    return s
