"""VERIFY SWEEP=: speed list, per-harmonic curves, calibration knots and
the largest residuals between them.

    python -m unittest discover tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

try:
    import importlib.util
    verify = load("verify") if importlib.util.find_spec("numpy") else None
except ImportError:
    verify = None


class GCmd:
    def __init__(self, **p):
        self.p = p

    def get(self, k, d=None):
        return self.p.get(k, d)

    def error(self, m):
        return ValueError(m)


class M:
    period = 0.8


@unittest.skipIf(verify is None, "numpy needed")
class Sweep(unittest.TestCase):
    V = verify.Verification if verify else None

    def test_parse(self):
        self.assertIsNone(self.V.parse_sweep(GCmd()))
        self.assertEqual(self.V.parse_sweep(GCmd(SWEEP="1"))[0], "fe")
        self.assertEqual(self.V.parse_sweep(GCmd(SWEEP="10:20:5")),
                         ("mm", 10.0, 20.0, 5.0))
        for bad in ("20:10:1", "1:2", "a:b:c", "1:500:1"):
            with self.assertRaises(ValueError):
                self.V.parse_sweep(GCmd(SWEEP=bad))

    def test_default_speeds(self):
        v = self.V.__new__(self.V)
        v.sweep = self.V.parse_sweep(GCmd(SWEEP="1"))
        s = v.sweep_speeds(M())
        self.assertEqual((s[0], s[-1], s[1] - s[0], len(s)),
                         (16.0, 120.0, 2.0, 53))

    def test_curves_knots_top(self):
        hs, speeds = [1, 2], [100.0, 102.0, 104.0, 106.0]
        rows = []
        for arm, scale in (("off", 1.0), ("on", 0.2)):
            for v in speeds:
                # H2 residual peaks at 104 (a resonance between knots)
                h2 = 1.0 + (2.0 if v == 104.0 else 0.0)
                for d in (1, -1):
                    rows.append({"stepper": "x", "arm": arm, "speed": v,
                                 "dir": d, "out_of_band": [],
                                 "disp_h": {1: 0.1 * scale,
                                            2: h2 * scale + 0.01 * d}})
        cur = verify.sweep_curves(rows, "x", speeds, hs, ["off", "on"])
        self.assertAlmostEqual(cur["arms"]["on"]["2"][2], 0.6)
        self.assertAlmostEqual(cur["arms"]["off"]["1"][0], 0.1)
        tables = {1: {2: [[80.0, 0.01, 0.0], [120.0, 0.02, 1.0]],
                      1: [[0.0, 0.0, 0.0]]}, 0: {2: [[150.0, 0.01, 0]]}}
        cur["knots"] = verify.table_knots(tables)
        self.assertEqual(cur["knots"], [80.0, 120.0, 150.0])
        top = verify.top_residuals(cur, "off", "on")
        self.assertEqual((top[0]["speed"], top[0]["h"]), (104.0, 2))
        self.assertEqual(top[0]["between"], (80.0, 120.0))
        self.assertAlmostEqual(top[0]["off"], 3.0)


if __name__ == "__main__":
    unittest.main()
