# Joint calibration of several motors (prototype, offline only)
#
# One test = one kind of move (a motor's diagonal, an axis move, ...) at one
# speed, read by a lock-in at harmonic h of one reference motor's angle, on
# all three accelerometer axes.  Every motor that turns in it contributes,
# and its correction c (complex, in the motor's own frame) acts on the
# reading widely-linearly:
#
#   a = a0 + sum_m (B_m * c_m + Bm_m * conj(c_m))       a, a0, B, Bm in C^3
#
# The conjugate term covers a motor whose angle runs against the reference
# (opposite dir sense, a CoreXY motor in a Y move): no frame bookkeeping.
# B, Bm come from probes: each motor is probed on its own while the others
# hold their corrections.  The corrections of all motors are then solved
# together over all tests, so motors that always turn together (AWD) share
# the work instead of each cancelling the pair.  What the tests cannot tell
# apart (the split within an AWD pair) is held near the current values by a
# small ridge and reported as weakly determined.
#
# The idea follows MRX8024's stepper_ripple_calibrate for Klipper (GPLv3);
# this is an independent implementation for per-speed tables.
#
# No klippy imports; numpy needed.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import numpy as np

RIDGE = 1e-3            # relative to the median information of an unknown
WEAK_INFORMATION = 20.0  # below this many ridges: weakly determined


def fit_response(runs):
    """Response of one test from its runs.

    runs: [({key: c}, a)] with the correction of every turning motor's
    unknown (key) and the 3-axis lock-in a.  Each key needs at least two
    probe values besides its held value.
    -> {"a0": C^3, "B": {key: C^3}, "Bm": {key: C^3}, "rms": float}"""
    keys = sorted({k for cs, _ in runs for k in cs}, key=repr)
    X = np.array([[1.0] + [v for k in keys for v in (cs.get(k, 0j),
                                                     np.conj(cs.get(k, 0j)))]
                  for cs, _ in runs], dtype=complex)
    A = np.array([np.asarray(a, dtype=complex) for _, a in runs])
    if X.shape[0] < X.shape[1]:
        raise ValueError("too few runs: %d for %d unknowns"
                         % (X.shape[0], X.shape[1]))
    coef, *_ = np.linalg.lstsq(X, A, rcond=None)
    rms = float(np.sqrt(np.mean(np.abs(A - X @ coef) ** 2)))
    return {"a0": coef[0],
            "B": {k: coef[1 + 2 * i] for i, k in enumerate(keys)},
            "Bm": {k: coef[2 + 2 * i] for i, k in enumerate(keys)},
            "rms": rms, "held": {k: runs[0][0].get(k, 0j) for k in keys}}


TIE = 0.01              # pull of a tie relative to the median information


def solve(tests, current=None, ridge=RIDGE, ties=()):
    """Corrections of all unknowns over all tests.

    tests: [{"a0", "B", "Bm", "held", optional "w"}] from fit_response()
    (a0 is the reading with the held corrections).  current: {key: c}
    the solution is pulled toward (default: held values).  ties: [(key,
    key)] pulled toward the same value (motors of one AWD belt with the
    same sense: equal tables in their own frames, the split the tests
    cannot see).
    -> ({key: c}, [predicted residual C^3 per test], [weak keys])"""
    keys = sorted({k for t in tests for k in t["B"]}, key=repr)
    idx = {k: i for i, k in enumerate(keys)}
    cur = dict(current or {})
    rows, rhs = [], []
    for t in tests:
        w = float(t.get("w", 1.0))
        M = np.zeros((3, 2 * len(keys)), dtype=complex)
        base = np.asarray(t["a0"], dtype=complex).copy()
        for k, B in t["B"].items():
            Bm = t["Bm"][k]
            h = t["held"].get(k, 0j)
            # a0 was read with c = h: a = base + B (c - h) + Bm conj(c - h)
            base -= B * h + Bm * np.conj(h)
            j = 2 * idx[k]
            M[:, j] = B + Bm                 # real part of c
            M[:, j + 1] = 1j * (B - Bm)      # imaginary part of c
        rows.append(np.vstack([M.real, M.imag]) * w)
        rhs.append(-np.concatenate([base.real, base.imag]) * w)
    A = np.vstack(rows)
    y = np.concatenate(rhs)
    norms = np.sqrt(np.sum(A ** 2, axis=0))
    s0 = float(np.median(norms)) or 1.0
    ref = np.zeros(2 * len(keys))
    for k in keys:
        c = cur.get(k, next((t["held"][k] for t in tests if k in t["held"]),
                            0j))
        ref[2 * idx[k]], ref[2 * idx[k] + 1] = c.real, c.imag
    pen = np.sqrt(ridge) * s0
    extra, yextra = [pen * np.eye(2 * len(keys))], [pen * ref]
    tie = np.sqrt(TIE) * s0
    for ka, kb in ties:
        if ka not in idx or kb not in idx:
            continue
        T = np.zeros((2, 2 * len(keys)))
        for part in (0, 1):
            T[part, 2 * idx[ka] + part] = tie
            T[part, 2 * idx[kb] + part] = -tie
        extra.append(T)
        yextra.append(np.zeros(2))
    Aa = np.vstack([A] + extra)
    ya = np.concatenate([y] + yextra)
    x = np.linalg.solve(Aa.T @ Aa, Aa.T @ ya)
    out = {k: complex(x[2 * i], x[2 * i + 1]) for k, i in idx.items()}
    # information of each unknown along its weakest direction
    info = A.T @ A
    weak = []
    for k, i in idx.items():
        sub = info[2 * i:2 * i + 2, 2 * i:2 * i + 2]
        # Schur complement: what this unknown adds beyond the others
        others = [j for j in range(2 * len(keys)) if j not in (2 * i,
                                                               2 * i + 1)]
        if others:
            Ioo = info[np.ix_(others, others)] + ridge * s0 ** 2 * np.eye(
                len(others))
            Iko = info[np.ix_([2 * i, 2 * i + 1], others)]
            sub = sub - Iko @ np.linalg.solve(Ioo, Iko.T)
        if float(np.min(np.linalg.eigvalsh(sub))) < \
                WEAK_INFORMATION * ridge * s0 ** 2:
            weak.append(k)
    pred = []
    for t in tests:
        r = np.asarray(t["a0"], dtype=complex).copy()
        for k, B in t["B"].items():
            d = out[k] - t["held"].get(k, 0j)
            r += B * d + t["Bm"][k] * np.conj(d)
        pred.append(r)
    return out, pred, weak
