"""Joint calibration of several motors (joint.py) on simulated plants.

Each test reads, on three accelerometer axes, the sum of the turning
motors' errors e_m + corrections c_m (own frames), each mapped into the
reference angle linearly (same sense) or antilinearly (opposite sense) and
through its own 3-axis response G.  The solver knows none of this: it
only sees probe runs.

    python -m unittest discover tests
"""
import cmath
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None

if np is not None:
    joint = load("joint")

PROBE = 0.010
H = 4


def vec(*xs):
    return np.array(xs, dtype=complex)


class Test:
    """One move: {key: (G C^3, sense +1/-1, phase offset)}."""

    def __init__(self, motors, name=""):
        self.motors, self.name = motors, name

    def read(self, err, cs, rng=None, noise=0.0):
        a = np.zeros(3, dtype=complex)
        for k, (G, sense, off) in self.motors.items():
            x = err[k] + cs.get(k, 0j)
            x = x if sense > 0 else -np.conj(x)
            a += G * x * cmath.exp(1j * off)
        if rng is not None and noise:
            a += noise * (rng.standard_normal(3)
                          + 1j * rng.standard_normal(3))
        return a


def probe_runs(test, err, held, rng=None, noise=0.0):
    """Held corrections, then three probes per turning motor (others
    held), as the calibration would run them."""
    runs = [(dict(held), test.read(err, held, rng, noise))]
    for k in test.motors:
        for i in range(3):
            cs = dict(held)
            cs[k] = held.get(k, 0j) + PROBE * cmath.exp(2j * np.pi * i / 3)
            runs.append((cs, test.read(err, cs, rng, noise)))
    return runs


def calibrate(tests, err, held=None, rng=None, noise=0.0):
    held = dict(held or {})
    fitted = []
    for t in tests:
        r = joint.fit_response(probe_runs(t, err, {
            k: held.get(k, 0j) for k in t.motors}, rng, noise))
        fitted.append(r)
    return joint.solve(fitted, held)


def resid(tests, err, cs):
    return max(np.linalg.norm(t.read(err, cs)) / np.linalg.norm(
        t.read(err, {})) for t in tests)


@unittest.skipIf(np is None, "numpy needed")
class Joint(unittest.TestCase):
    def test_fit_response_exact(self):
        t = Test({"a": (vec(50, 10j, 2), -1, 0.7)})
        err = {"a": cmath.rect(0.01, 0.3)}
        r = joint.fit_response(probe_runs(t, err, {"a": 0j}))
        self.assertLess(np.linalg.norm(r["B"]["a"]), 1e-9)   # antilinear
        self.assertGreater(np.linalg.norm(r["Bm"]["a"]), 10)

    def test_single_motor(self):
        t = Test({"a": (vec(60, 5, 3j), 1, 0.0)})
        err = {"a": cmath.rect(0.01, 1.1)}
        c, pred, weak = calibrate([t], err)
        self.assertAlmostEqual(abs(c["a"] + err["a"]), 0, delta=2e-3 * abs(err["a"]))
        self.assertEqual(weak, [])

    def awd(self, sense):
        # AWD: both motors of a belt turn in every test of that belt
        err = {"x": cmath.rect(0.010, 0.4), "x1": cmath.rect(0.008, 1.0)}
        G = vec(40, 40, 3)
        return [Test({"x": (G, 1, 0.0), "x1": (G * 0.9, sense, 0.6)},
                     "diag")], err

    def test_awd_same_sense(self):
        tests, err = self.awd(1)
        c, _, weak = calibrate(tests, err)
        self.assertLess(resid(tests, err, c), 1e-3)
        # the split within the pair is not observable: reported
        self.assertEqual(sorted(weak), ["x", "x1"])

    def test_awd_opposite_sense(self):
        tests, err = self.awd(-1)
        c, _, _ = calibrate(tests, err)
        self.assertLess(resid(tests, err, c), 1e-3)

    def test_awd_each_alone_overcorrects(self):
        # the 0.11 sequence: each motor solved alone, the other held at 0
        tests, err = self.awd(1)
        t = tests[0]
        cs = {}
        for k in ("x", "x1"):
            # only k's probes; the partner stays uncorrected (and unknown)
            runs = [({k: run[0][k]}, run[1]) for run in probe_runs(
                t, err, {"x": 0j, "x1": 0j}) if all(
                v == 0j for kk, v in run[0].items() if kk != k)]
            cs.update(joint.solve([joint.fit_response(runs)])[0])
        self.assertGreater(resid(tests, err, cs), 0.8)

    def corexy(self, pos_phase):
        # motor A and B, keys per direction; a diagonal per motor, X and Y
        # moves with both, at two positions (the phase between A and B in
        # an axis move depends on the position of the other axis)
        GA, GB = vec(42, 42, 2), vec(40, -40, -3j)
        tests = [Test({("A", 1): (GA, 1, 0.0)}), Test({("A", 0): (GA, 1, 0.0)}),
                 Test({("B", 1): (GB, 1, 0.0)}), Test({("B", 0): (GB, 1, 0.0)})]
        for p in pos_phase:
            tests += [Test({("A", 1): (GA, 1, 0.0), ("B", 1): (GB, 1, p)}),
                      Test({("A", 0): (GA, 1, 0.0), ("B", 0): (GB, 1, p)}),
                      Test({("A", 1): (GA, 1, 0.0), ("B", 0): (GB, -1, p)}),
                      Test({("A", 0): (GA, 1, 0.0), ("B", 1): (GB, -1, p)})]
        err = {("A", 1): cmath.rect(0.010, 0.4),
               ("A", 0): cmath.rect(0.009, 0.9),
               ("B", 1): cmath.rect(0.012, -1.2),
               ("B", 0): cmath.rect(0.011, 2.0)}
        return tests, err

    def test_corexy_all_tests(self):
        tests, err = self.corexy((0.0, 1.3))
        c, _, weak = calibrate(tests, err)
        for k in err:
            self.assertAlmostEqual(abs(c[k] + err[k]), 0, delta=2e-3 * abs(err[k]))
        self.assertEqual(weak, [])

    def test_held_nonzero(self):
        # a second iteration probes around the first solution: the
        # intercept is the uncorrected response, corrections absolute
        tests, err = self.corexy((0.0, 1.3))
        held = {k: -e * 0.7 for k, e in err.items()}
        c, _, _ = calibrate(tests, err, held=held)
        for k in err:
            self.assertAlmostEqual(abs(c[k] + err[k]), 0,
                                   delta=2e-3 * abs(err[k]))

    def test_corexy_axis_moves_only(self):
        # without the diagonals the two positions separate the motors
        tests, err = self.corexy((0.0, 1.3))
        tests = tests[4:]
        c, _, weak = calibrate(tests, err)
        for k in err:
            self.assertAlmostEqual(abs(c[k] + err[k]), 0, delta=2e-3 * abs(err[k]))
        self.assertEqual(weak, [])

    def test_more_tests_less_noise(self):
        # with noise the axis moves add information: the joint solution is
        # closer than the one from the diagonals alone (median of 30 runs)
        tests, err = self.corexy((0.0, 1.3))
        dj, dd = [], []
        for seed in range(30):
            rng = np.random.default_rng(seed)
            cj, _, _ = calibrate(tests, err, rng=rng, noise=0.04)
            cd, _, _ = calibrate(tests[:4], err, rng=rng, noise=0.04)
            dj.append(max(abs(cj[k] + err[k]) for k in err))
            dd.append(max(abs(cd[k] + err[k]) for k in err))
        self.assertLess(np.median(dj), np.median(dd))


if __name__ == "__main__":
    unittest.main()
