# Unit tests for phase_correction/models.py (no klippy, no numpy):
#   python3 -m unittest tests/test_models.py
import cmath
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

models = load("models")


def c(mag, pha):
    return cmath.rect(mag, pha)


class TableModel(unittest.TestCase):
    def test_rounded_point_is_not_below_itself(self):
        # the accepted speed 20.006 rounds to 20.01; the plan speed 20.006
        # must not become a zero ramp point at the same rounded speed
        t = models.table_model([(20.006, c(.01, .5))], [20.006, 40], 40)
        speeds = [p[0] for p in t]
        self.assertEqual(speeds, sorted(set(speeds)))
        self.assertGreater(t[0][1], 0.0)

    def test_ramp_and_taper(self):
        t = models.table_model([(40, c(.01, .5)), (80, c(.02, .6))],
                               [20, 30, 40, 80, 140], 140)
        self.assertEqual(t[0], (30, 0.0, 0.5))          # ramp from zero
        self.assertEqual([p[0] for p in t], [30, 40, 80, 92.0])
        self.assertEqual(t[-1][1], 0.0)                  # taper

    def test_low_hold_h1_h2(self):
        # H1/H2 skipped at the lowest speeds hold the lowest accepted value
        # (the runtime holds end values); H4 still ramps in from zero
        pts = [(40, c(.01, .5)), (80, c(.02, .6))]
        for h in (1, 2):
            t = models.table_model(pts, [20, 30, 40, 80, 140], 140, h)
            self.assertEqual(t[0], (40, 0.01, 0.5))
        t = models.table_model(pts, [20, 30, 40, 80, 140], 140, 4)
        self.assertEqual(t[0], (30, 0.0, 0.5))

    def test_build_low_hold(self):
        m = {(1, 1): [(40, c(.01, .5), 1.0), (80, c(.01, .5), 1.0)],
             (4, 1): [(40, c(.01, .5), 1.0), (80, c(.01, .5), 1.0)]}
        tabs, _ = models.build("table", m, [20, 30, 40, 80], 80)
        self.assertEqual(tabs[(1, 1)][0][0], 40)
        self.assertEqual(tabs[(4, 1)][0], (30, 0.0, 0.5))

    def test_unwrap(self):
        t = models.table_model([(20, c(.01, 3.0)), (40, c(.01, -3.0))],
                               [20, 40], 40)
        self.assertAlmostEqual(t[1][2], -3.0 + 2 * cmath.pi, places=3)

    def test_empty(self):
        self.assertEqual(models.table_model([], [20, 40], 40), [])


class StaticModel(unittest.TestCase):
    def test_weighted_mean(self):
        pts = [(20, c(.010, .5), 1.0), (40, c(.012, .5), 3.0)]
        m, used, dropped = models.static_value(pts)
        self.assertAlmostEqual(abs(m), .0115, places=6)
        self.assertEqual(models.point_weight(2 + 0j, 0.5), 16.0)
        self.assertEqual(dropped, [])

    def test_outlier_removed(self):
        pts = [(v, c(.010, .5), 2.0) for v in (20, 40, 80, 140)]
        pts.append((200, c(.010, .5 + cmath.pi), 2.0))   # opposite phase
        m, used, dropped = models.static_value(pts)
        self.assertEqual(dropped, [200])
        self.assertAlmostEqual(abs(m), .010, places=6)

    def test_build_mixed(self):
        meas = {(1, 1): [(v, c(.01, .5), 1.0) for v in (20, 40, 80)],
                (4, 1): [(v, c(.002, v / 100.0), 1.0) for v in (20, 40)],
                (2, 0): [(40, c(.01, .1), 1.0)]}     # one point -> table
        t, notes = models.build("static", meas, [20, 40, 80], 80)
        self.assertEqual([p[0] for p in t[(1, 1)]], [20, 80])
        self.assertEqual(t[(1, 1)][0][1:], t[(1, 1)][1][1:])
        self.assertTrue(notes[(1, 1)].startswith("static"))
        self.assertGreater(len(t[(4, 1)]), 1)
        self.assertTrue(notes[(2, 0)].startswith("table"))
        # accepted only up to 40 of 80: constant, then taper
        t3, _ = models.build("static", {(1, 0): [(v, c(.01, .5), 1.0)
                                                 for v in (20, 40)]},
                             [20, 40, 80], 80)
        self.assertEqual([p[0] for p in t3[(1, 0)]], [20, 40, 46.0])
        self.assertEqual(t3[(1, 0)][-1][1], 0.0)
        t2, _ = models.build("table", meas, [20, 40, 80], 80)
        self.assertGreater(len(t2[(1, 1)]), 1)

    def test_unknown_model(self):
        with self.assertRaises(ValueError):
            models.build("spline", {}, [], 0)


class FromReport(unittest.TestCase):
    def test_points(self):
        rep = [{"h": 1, "dir": 1, "speed": 20, "ok": True, "c": [.01, 0],
                "d": [3, 4], "G": [3, 4], "noise": 1.0},
               {"h": 1, "dir": -1, "speed": 20, "ok": False, "c": [0, 0],
                "d": [3, 4], "noise": 1.0},
               {"h": 2, "dir": -1, "speed": 40, "ok": True, "c": [0, .01],
                "d": [1, 0], "noise": 0.0}]
        p = models.points_from_report(rep, [1, 2])
        self.assertEqual(p[(1, 1)], [(20.0, .01 + 0j, 25.0)])
        self.assertEqual(p[(2, 0)], [(40.0, .01j, 1.0)])
        self.assertNotIn((1, 0), p)



class IntervalChecks(unittest.TestCase):
    @staticmethod
    def rows(phases, mags=None, h=1, d=1, G=2e4, disp=1.0, noise=10.0):
        import cmath
        mags = mags or [0.01] * len(phases)
        return [{"speed": v, "dir": d, "h": h, "ok": True,
                 "c": [cmath.rect(m, p).real, cmath.rect(m, p).imag],
                 "G": [G, 0.0], "noise": noise, "disp_um": disp}
                for v, p, m in zip((20, 30, 40, 52, 64, 80), phases, mags)]

    def test_smooth_motor_quiet(self):
        # phase slowly linear in speed (a delay): nothing to flag
        chk = models.interval_checks(self.rows([0.0, 0.1, 0.2, 0.3, 0.4,
                                                0.5]), 0.8)
        self.assertEqual(chk["intervals"], [])
        self.assertIsNone(models.interval_note("x", chk))

    def test_phase_step_flagged(self):
        # Phoenix Y pair: H1 turns ~96 deg between 64 and 80 mm/s
        import math
        chk = models.interval_checks(self.rows(
            [0.0, 0.05, 0.1, 0.15, 0.2, 0.2 + math.radians(96)]), 0.8)
        iv = chk["intervals"]
        self.assertEqual([(x["from"], x["to"], x["kind"]) for x in iv],
                         [(64, 80, "step")])
        note = models.interval_note("stepper y0", chk)
        self.assertIn("64-80 mm/s", note)
        self.assertIn("add 72 to SPEEDS=", note)

    def test_small_stake_or_noise_ignored(self):
        import math
        ph = [0.0, 0.0, 0.0, 0.0, 0.0, math.radians(100)]
        self.assertEqual(models.interval_checks(
            self.rows(ph, disp=0.05), 0.8)["intervals"], [])
        # change within the noise: |dc| / (noise / |G|) < 3
        self.assertEqual(models.interval_checks(
            self.rows(ph, G=10.0, noise=10.0), 0.8)["intervals"], [])

    def test_ambiguous_and_dip(self):
        import math
        rows = self.rows([0.0, 0.0, 0.0, 0.0, 0.0, math.radians(150)], h=8)
        rows[2]["G"] = [2e3, 0.0]        # probe response dip at 40 mm/s
        chk = models.interval_checks(rows, 0.8)
        self.assertEqual(chk["intervals"][0]["kind"], "ambiguous")
        self.assertEqual([(x["speed"], x["hz"]) for x in chk["dips"]],
                         [(40, 400.0)])

if __name__ == "__main__":
    unittest.main()
