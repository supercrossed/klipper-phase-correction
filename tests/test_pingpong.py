"""Calibration.drive(): the + and - points of a speed measured in turn.

The real point_steps() / point_retry() run against a linear plant per
direction (run_at replaced); drive() must alternate the directions while
both want runs, and give each direction the same result as measuring it
alone.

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
    (_, _, _, _, _, _, _, measure, _, _, calibrate) = load(
        "accel", "groups", "mslut", "actuators", "raw", "speeds", "plots",
        "measure", "metrics", "models", "calibrate")

HS = [1, 2, 4, 8]
V = 40.0


class M:
    name, period, members = "stepper_x", 0.8, ["stepper_x"]

    def measurable(self, h, v):
        return True

    def member_cs(self, name, cs):
        return cs


class Pc:
    class store:
        @staticmethod
        def set_constant(name, cs):
            pass

    def idle(self):
        pass


def plant(sgn):
    # per direction its own error and response (all harmonics linear)
    rng = np.random.default_rng(7 if sgn > 0 else 11)
    err = {h: cmath.rect(0.004 + 0.006 * rng.random(), 6.28 * rng.random())
           for h in HS}
    G = {h: cmath.rect(3000 + 2000 * rng.random(), 6.28 * rng.random())
         for h in HS}
    return lambda cs: {h: G[h] * (err[h] + cs.get(h, 0j)) for h in HS}, err


def make():
    cal = calibrate.Calibration.__new__(calibrate.Calibration)
    cal.pc, cal.hs, cal.axes3d = Pc(), list(HS), False
    cal.lines = []
    cal.info = cal.lines.append
    cal.order = []
    plants = {s: plant(s) for s in (1, -1)}

    def run_at(m, v, sgn, delta, cs, active, kind=None):
        cal.order.append(sgn)
        return plants[sgn][0](cs), 1e-3
    cal.run_at = run_at
    return cal, plants


@unittest.skipIf(np is None, "numpy needed")
class PingPong(unittest.TestCase):
    def test_alternates_and_matches_alone(self):
        cal, plants = make()
        m = M()
        both = cal.drive(m, V, 10.0, {s: cal.point_retry(m, V, s, 10.0)
                                      for s in (1, -1)})
        order = cal.order
        # while both directions still measure, every stroke reverses
        n = 2 * min(order.count(1), order.count(-1))
        self.assertEqual(order[:n], [1, -1] * (n // 2))
        for s in (1, -1):
            alone, _ = make()
            res = alone.point(m, V, s, 10.0)
            for h in HS:
                self.assertTrue(both[s][h]["ok"], both[s][h]["why"])
                self.assertAlmostEqual(both[s][h]["c"], res[h]["c"])
                # the correction cancels this direction's own error
                self.assertLess(abs(both[s][h]["c"] + plants[s][1][h]),
                                0.05 * abs(plants[s][1][h]))

    def test_one_direction_finishes_first(self):
        # a direction that needs fewer runs stops; the other goes on alone
        cal, _ = make()
        m = M()

        def short():
            yield {}, HS, "probe"
            return "done"
        out = cal.drive(m, V, 10.0, {1: short(),
                                     -1: cal.point_retry(m, V, -1, 10.0)})
        self.assertEqual(out[1], "done")
        self.assertEqual(cal.order[:2], [1, -1])
        self.assertEqual(set(cal.order[2:]), {-1})


if __name__ == "__main__":
    unittest.main()
