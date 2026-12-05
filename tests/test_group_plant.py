"""Calibration of a motor group on a simulated two-motor plant (AWD pair).

The real Calibration.point() runs; only the cruise and the lock-in are
replaced by a linear model of two motors on one belt:

  z_h = H1 * (e1 + c1) + H2 * L(e2 + c2)

e_i: each motor's own error, c_i: the constant correction the plugin put
on that motor (both in the motor's own electrical frame), L: the member's
frame seen from the leader's angle (groups.py), H_i: how strongly each
motor moves the carriage.

Regression: the 0.11 calibration probed one motor at a time, so each motor
learnt to cancel the whole pair and the pair with both corrections was as
bad as without.  The group calibration cancels it.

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
    (_, groups, _, _, _, _, _, measure, _, _, calibrate) = load(
        "accel", "groups", "mslut", "actuators", "raw", "speeds", "plots",
        "measure", "metrics", "models", "calibrate")

HS = [1, 2, 4, 8]
V = 40.0
PERIOD = 0.8
NOISE = 1e-4


class FakeSt:
    def period(self):
        return PERIOD


class Store:
    def __init__(self):
        self.const = {}

    def set_constant(self, name, cs):
        self.const[name] = dict(cs)


class Pc:
    def __init__(self):
        self.store = Store()

    def idle(self):
        pass


def to_leader(c, h, rel, off):
    """A correction / error in a member's own frame, as the leader's lock-in
    sees it (the inverse of groups.member_const for the leader frame, which
    is its own inverse)."""
    return groups.member_const(c, h, "leader", rel, off)


class Plant:
    """Two motors on one belt; e and H per harmonic."""

    def __init__(self, e1, e2, H1, H2, rel, off):
        self.e1, self.e2, self.H1, self.H2 = e1, e2, H1, H2
        self.rel, self.off = rel, off

    def z(self, const, leader, member):
        out = {}
        for h in HS:
            c1 = const.get(leader, {}).get(h, 0j)
            c2 = const.get(member, {}).get(h, 0j)
            out[h] = (self.H1[h] * (self.e1[h] + c1)
                      + self.H2[h] * to_leader(self.e2[h] + c2, h, self.rel,
                                               self.off))
        return out


def make_cal(pc, plant, leader, member):
    cal = calibrate.Calibration.__new__(calibrate.Calibration)
    cal.pc, cal.hs, cal.axes3d = pc, list(HS), False
    cal.cruise = lambda m, v, sgn, delta, tag=None: None
    cal.log_run = lambda *a, **k: None

    def lockin(m, cap, v, hs, axes=False):
        z = plant.z(pc.store.const, leader, member)
        return {h: z[h] for h in hs}, NOISE, None
    cal.lockin = lockin
    return cal


def motor(members, frames):
    m = measure.Motor(members[0], FakeSt(), np.array([0.7, 0.7, 0.0]),
                      "adxl345", None, members, frames)
    m.fs = 3200.0
    return m


def corrections(res):
    return {h: (r["c"] if r["ok"] else 0j) for h, r in res.items()}


@unittest.skipIf(np is None, "numpy needed")
class GroupPlant(unittest.TestCase):
    def plant(self, rel, off, alike=True):
        e1 = {h: cmath.rect(0.012 / h ** 0.5, 0.4 * h) for h in HS}
        e2 = dict(e1) if alike else {
            h: e1[h] * cmath.rect(0.8, 0.3) for h in HS}
        H1 = {h: cmath.rect(60.0, 0.2 * h) for h in HS}
        H2 = {h: cmath.rect(55.0, 0.2 * h + 0.05) for h in HS}
        return Plant(e1, e2, H1, H2, rel, off)

    def residual(self, plant, const):
        z0 = plant.z({}, "stepper_x", "stepper_x1")
        z1 = plant.z(const, "stepper_x", "stepper_x1")
        return {h: abs(z1[h]) / abs(z0[h]) for h in HS}

    def group_run(self, plant, frame):
        pc = Pc()
        rel, off = plant.rel, plant.off
        m = motor(["stepper_x", "stepper_x1"],
                  {"stepper_x1": (frame, rel, off)})
        cal = make_cal(pc, plant, "stepper_x", "stepper_x1")
        c = corrections(cal.point(m, V, 1, 10.0))
        return {"stepper_x": c,
                "stepper_x1": m.member_cs("stepper_x1", c)}

    def test_one_by_one_cancels_twice(self):
        # the 0.11 sequence: x alone with x1 uncorrected, then x1 alone
        plant = self.plant(1, 0.0)
        const = {}
        for name in ("stepper_x", "stepper_x1"):
            pc = Pc()
            m = motor([name], {})
            other = "stepper_x1" if name == "stepper_x" else "stepper_x"
            cal = make_cal(pc, plant, "stepper_x", "stepper_x1")
            const[name] = corrections(cal.point(m, V, 1, 10.0))
            self.assertNotIn(other, pc.store.const)
        # each motor learnt to cancel the pair (about twice its own error),
        # so both together overshoot: no better than uncorrected
        for h in HS:
            self.assertGreater(abs(const["stepper_x"][h]),
                               1.5 * abs(plant.e1[h]), "H%d" % h)
        res = self.residual(plant, const)
        for h in HS:
            self.assertGreater(res[h], 0.8, "H%d" % h)

    def test_group_own_frame(self):
        for off in (0.0, 0.9):
            plant = self.plant(1, off)
            const = self.group_run(plant, "own")
            res = self.residual(plant, const)
            for h in HS:
                self.assertLess(res[h], 0.05, "H%d offset %g" % (h, off))
            # each motor carries about its own error, not twice it
            for h in HS:
                self.assertAlmostEqual(abs(const["stepper_x"][h]),
                                       abs(plant.e1[h]), delta=0.2 * abs(
                                           plant.e1[h]))

    def test_own_frame_survives_offset_change(self):
        plant = self.plant(1, 0.4)
        const = self.group_run(plant, "own")
        plant.off = 1.3     # a motor sync moved one motor after calibrating
        res = self.residual(plant, const)
        for h in HS:
            self.assertLess(res[h], 0.05, "H%d" % h)

    def test_group_opposite_dir(self):
        plant = self.plant(-1, 2.1)
        const = self.group_run(plant, "leader")
        res = self.residual(plant, const)
        for h in HS:
            self.assertLess(res[h], 0.05, "H%d" % h)

    def test_group_unlike_motors(self):
        # different errors: the sum is still cancelled at calibration
        plant = self.plant(1, 0.5, alike=False)
        const = self.group_run(plant, "own")
        res = self.residual(plant, const)
        for h in HS:
            self.assertLess(res[h], 0.05, "H%d" % h)


if __name__ == "__main__":
    unittest.main()
