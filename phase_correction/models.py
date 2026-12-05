# Phase correction models: measured points -> correction tables
#
# A calibration measures, per motor / direction / harmonic, a complex
# correction c(v) = mag * exp(j*pha) at a set of speeds.  A model turns
# these points into the runtime tables {(h, dir): [(speed, mag, pha), ...]}.
#
#   table   one table point per accepted speed (linear in speed), with a
#           taper above the last one.  Below the first accepted speed H1
#           and H2 hold their lowest value (LOW_HOLD_HARMONICS: nearly speed
#           independent, and the lowest H1 speeds are often skipped as
#           "weak probe response" while their error is the largest); the
#           other harmonics ramp in from zero
#   static  harmonics in STATIC_HARMONICS (H1, H2: errors fixed to the motor
#           geometry, measured to be nearly speed independent) are a single
#           constant per direction: a robust weighted mean over all accepted
#           speeds, outliers removed.  Stored as two equal points from the
#           lowest calibrated speed to the highest accepted one and tapered
#           above it like a table.  The constant is also applied below the
#           lowest accepted speed - that is the point of the model, and what
#           PHASE_CORRECTION_VERIFY ARMS= has to confirm per printer.  Other
#           harmonics use the table model.
#
# No klippy or numpy dependency: used inside klippy and by the REFIT
# command, which rebuilds a profile from a saved calibration report.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import cmath
import math

MODELS = ("table", "static")
STATIC_HARMONICS = (1, 2)
STATIC_OUTLIER = 0.5    # drop points further than 0.5*|mean| from the mean
NSPD = 16               # = profiles.NSPD (this module is loaded on its own)
TAPER = 1.15            # taper to zero at 1.15x the last accepted speed
# Below the first accepted speed these harmonics hold their lowest value
# instead of ramping in from zero.  Offline on 8 calibrations (3 printers):
# leaving the lowest accepted H1 point out, holding the next one predicts it
# to 9-17 % (ramp: 52-76 %), and at the skipped 20-30 mm/s H1 points the
# held value agrees with each point's own weak -d/G.
LOW_HOLD_HARMONICS = (1, 2)


def point_weight(G, noise):
    """Inverse variance of a fitted correction c = -d/G: the error of c
    scales with noise / |G|."""
    G = abs(G)
    if noise and noise > 0 and G > 0:
        return (G / noise) ** 2
    return 1.0


def _phase_unwrapped(points):
    out, prev = [], None
    for v, c in points:
        ph = cmath.phase(c)
        if prev is not None:
            ph += 2 * math.pi * round((prev - ph) / (2 * math.pi))
        out.append((v, abs(c), ph))
        prev = ph
    return out


def table_model(points, plan_speeds, vtop, h=None):
    """points: [(speed, complex c)] accepted; plan_speeds: all measured;
    h: the harmonic (LOW_HOLD_HARMONICS hold their lowest value below the
    first accepted speed, the runtime holds end values)."""
    pts = sorted(points, key=lambda x: x[0])
    if not pts:
        return []
    out = [(round(v, 2), round(m, 5), round(ph, 4))
           for v, m, ph in _phase_unwrapped(pts)]
    # compare unrounded speeds: a rounded point must not count as "below"
    below = [v for v in plan_speeds if v < pts[0][0] - 1e-6]
    if below and round(max(below), 2) < out[0][0] \
            and h not in LOW_HOLD_HARMONICS:
        # the lowest speeds were measured but rejected: ramp in from zero at
        # the highest rejected speed instead of holding a value measured at
        # a different load angle down to speed_min
        out.insert(0, (round(max(below), 2), 0.0, out[0][2]))
    if out[-1][0] < vtop - 1.0:
        # not measurable up to top speed -> taper to zero
        out.append((round(min(out[-1][0] * TAPER, vtop), 2), 0.0,
                    out[-1][2]))
    return out[:NSPD]


def _wmean(pts):
    wsum = sum(w for _, _, w in pts)
    return sum(c * w for _, c, w in pts) / wsum


def static_value(points):
    """Robust weighted complex mean of [(speed, c, weight)].  Returns
    (c, used speeds, dropped speeds) or None.  Leave-one-out: the point
    furthest from the mean of the others is dropped while it lies more than
    STATIC_OUTLIER * |that mean| away (at most half of the points)."""
    pts = [p for p in points if p[2] > 0]
    if not pts:
        return None
    used = list(pts)
    while len(used) > max(2, (len(pts) + 1) // 2):
        worst, worst_r = None, 0.0
        for i, p in enumerate(used):
            m = _wmean(used[:i] + used[i + 1:])
            r = abs(p[1] - m) / max(abs(m), 1e-12)
            if r > worst_r:
                worst, worst_r = i, r
        if worst is None or worst_r <= STATIC_OUTLIER:
            break
        used.pop(worst)
    return _wmean(used), [p[0] for p in used], sorted(
        set(p[0] for p in pts) - set(p[0] for p in used))


def build(model, measured, plan_speeds, vtop):
    """measured: {(h, d): [(speed, complex c, weight)]} of accepted points.
    Returns (tables {(h, d): [...]}, notes {(h, d): str})."""
    if model not in MODELS:
        raise ValueError("unknown model %r (use %s)" % (model,
                                                        ", ".join(MODELS)))
    tables, notes = {}, {}
    for (h, d), pts in measured.items():
        if model == "static" and h in STATIC_HARMONICS and len(pts) >= 2:
            sv = static_value(pts)
            if sv is not None:
                c, used, dropped = sv
                # the same value at both ends of the calibrated range: the
                # runtime holds end values, and the default fade-out still
                # follows the calibrated top speed
                mag, pha = round(abs(c), 5), round(cmath.phase(c), 4)
                top = max(v for v, _, _ in pts)
                t = [(round(min(plan_speeds), 2), mag, pha),
                     (round(top, 2), mag, pha)]
                if top < vtop - 1.0:
                    # not accepted up to the top speed: taper like a table
                    t.append((round(min(top * TAPER, vtop), 2), 0.0, pha))
                tables[(h, d)] = t
                notes[(h, d)] = "static from %d speeds%s" % (
                    len(used), " (outliers %s)" % ",".join(
                        "%g" % v for v in dropped) if dropped else "")
                continue
        tables[(h, d)] = table_model([(v, c) for v, c, _ in pts],
                                     plan_speeds, vtop, h)
        notes[(h, d)] = "table, %d speeds" % len(pts)
    return tables, notes


def points_from_report(report, harmonics):
    """Accepted points of one stepper's calibration report rows."""
    measured = {}
    for x in report:
        if not x.get("ok") or x.get("h") not in harmonics:
            continue
        c = complex(*x["c"])
        G = complex(*x["G"]) if x.get("G") else 0j
        weight = point_weight(G, x.get("noise") or 0.0)
        key = (x["h"], 1 if x["dir"] > 0 else 0)
        measured.setdefault(key, []).append((float(x["speed"]), c, weight))
    return measured


# interval checks -----------------------------------------------------------
# Between two calibration speeds the step generation interpolates the
# correction (magnitude and phase).  Where the measured correction turns or
# changes size fast between neighbouring speeds, the value in between is a
# guess; past about 60 deg of phase error a correction stops helping, past
# 120 deg it can make things worse.  Thresholds from 38 single-motor
# calibrations of three machines (0.8 % of intervals flagged) and the
# Phoenix MINI Y pair (64-80 mm/s, H1 +: 96 deg, found).
STEP_DEG = {1: 45.0, 2: 45.0, 4: 75.0}     # other harmonics: ambiguous only
STEP_RATIO = {1: 2.0, 2: 2.5, 4: 2.5}
AMBIGUOUS_DEG = 120.0
STAKE_UM = 0.2          # vibration at stake (larger of the two points)
SIGNIF = 3.0            # change against the points' uncertainty
DIP = 0.4               # probe response below 0.4 x its neighbours' mean


def interval_checks(report, period=None):
    """Calibration report rows of one motor (calibrate.py: speed, dir, h,
    c, G, noise, disp_um, ok) -> {"intervals": [...], "dips": [...]}.
    intervals: neighbouring accepted speeds whose correction changes more
    than interpolation can be trusted with; dips: speeds where the probe
    response drops (a transmission dip, the measured value there is weak)."""
    by = {}
    for x in report:
        if x.get("ok") and x.get("c") is not None and x.get("G") is not None:
            by.setdefault((x["h"], x["dir"]), []).append(x)
    intervals, dips = [], []
    for (h, d), pts in sorted(by.items()):
        pts = sorted(pts, key=lambda x: x["speed"])
        cs = [complex(*x["c"]) for x in pts]
        gs = [abs(complex(*x["G"])) for x in pts]
        for i in range(len(pts) - 1):
            a, b, ca, cb = pts[i], pts[i + 1], cs[i], cs[i + 1]
            if abs(ca) < 1e-12 or abs(cb) < 1e-12:
                continue
            stake = max(a.get("disp_um") or 0.0, b.get("disp_um") or 0.0)
            sig = math.hypot((a.get("noise") or 0.0) / max(gs[i], 1e-30),
                             (b.get("noise") or 0.0) / max(gs[i + 1], 1e-30))
            if stake < STAKE_UM or (sig > 0 and abs(cb - ca) / sig < SIGNIF):
                continue
            dphi = abs(math.degrees(cmath.phase(cb / ca)))
            ratio = max(abs(ca), abs(cb)) / min(abs(ca), abs(cb))
            kind = "ambiguous" if dphi > AMBIGUOUS_DEG else (
                "step" if dphi > STEP_DEG.get(h, 361.0)
                or ratio > STEP_RATIO.get(h, float("inf")) else None)
            if kind:
                intervals.append({
                    "h": h, "dir": d, "from": a["speed"], "to": b["speed"],
                    "dphi_deg": round(dphi, 1), "ratio": round(ratio, 2),
                    "stake_um": round(stake, 3), "kind": kind})
        for i in range(1, len(pts) - 1):
            ref = math.sqrt(gs[i - 1] * gs[i + 1])
            if ref > 0 and gs[i] < DIP * ref:
                dips.append({"h": h, "dir": d, "speed": pts[i]["speed"],
                             "ratio": round(gs[i] / ref, 2),
                             "hz": round(h * pts[i]["speed"] / period, 1)
                             if period else None})
    return {"intervals": intervals, "dips": dips}


def interval_note(label, checks):
    """One console line for a motor's interval checks, or None."""
    iv = checks["intervals"]
    if not iv:
        return None
    worst = max(iv, key=lambda x: x["stake_um"])
    mids = sorted(set(round((x["from"] + x["to"]) / 2.0) for x in iv))
    txt = ", ".join("%g-%g mm/s (H%d%s: %.0f deg%s)" % (
        x["from"], x["to"], x["h"], "+" if x["dir"] > 0 else "-",
        x["dphi_deg"], ", x%.1f" % x["ratio"] if x["ratio"] > 1.5 else "")
        for x in sorted(iv, key=lambda x: (x["from"], x["h"]))[:4])
    more = len(iv) - 4
    hz = sorted(set(d["hz"] for d in checks["dips"] if d["hz"]))
    return ("%s: the correction changes fast between %s%s; between these "
            "speeds it is interpolated, not measured%s (largest at stake "
            "%.2f um). For measured values add %s to SPEEDS=" % (
                label, txt, " and %d more" % more if more > 0 else "",
                "; probe response dips near %s Hz" % "/".join(
                    "%.0f" % f for f in hz[:3]) if hz else "",
                worst["stake_um"], ",".join("%g" % v for v in mids[:3])))
