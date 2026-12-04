# Unit tests for phase_correction/metrics.py (no klippy needed):
#   python3 -m unittest tests/test_metrics.py
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

metrics = load("metrics")


def cell(v, off, on):
    return {"speed": v, "off_um": off, "on_um": on, "change": on / off - 1}


class LogAvg(unittest.TestCase):
    def test_constant(self):
        self.assertAlmostEqual(metrics.log_avg([20, 40, 280], [2, 2, 2]), 2)

    def test_log_spacing(self):
        # equal log intervals 20-40-80: plain trapezoid mean
        self.assertAlmostEqual(metrics.log_avg([20, 40, 80], [1, 3, 5]), 3)

    def test_order_none_single(self):
        self.assertAlmostEqual(metrics.log_avg([80, 20, 40], [5, 1, 3]), 3)
        self.assertAlmostEqual(metrics.log_avg([20, 40], [4, None]), 4)
        self.assertIsNone(metrics.log_avg([20], [None]))


class Summarize(unittest.TestCase):
    def test_area_not_best_point(self):
        # one perfect speed must not carry the headline
        cells = [cell(20, 4, 3.6), cell(40, 4, 3.6), cell(80, 4, 0.04)]
        s = metrics.summarize(cells)
        self.assertGreater(s["change"], -0.5)
        self.assertEqual(s["worst"]["speed"], 20)
        self.assertEqual(s["best"]["speed"], 80)
        self.assertEqual((s["lo"], s["hi"]), (20, 80))

    def test_weights_large_vibration(self):
        # big vibration at 20 mm/s halved, tiny one at 80 untouched
        s = metrics.summarize([cell(20, 10, 5), cell(40, 5, 2.5),
                               cell(80, 0.1, 0.1)])
        self.assertLess(s["change"], -0.45)

    def test_skips_empty_cells(self):
        cells = [cell(20, 2, 1), {"speed": 40, "off_um": None,
                                  "on_um": None, "change": None}]
        s = metrics.summarize(cells)
        self.assertAlmostEqual(s["change"], -0.5)
        self.assertIsNone(metrics.summarize([cells[1]]))


class Calibration(unittest.TestCase):
    def rep(self):
        r = []
        for v in (20, 40):
            for d in (1, -1):
                r.append({"speed": v, "dir": d, "h": 1, "disp_um": 3.0,
                          "resid_um": 0.3, "ok": v == 40, "refined": False})
                r.append({"speed": v, "dir": d, "h": 2, "disp_um": 4.0,
                          "resid_um": 0.4, "ok": True, "refined": v == 40})
        return r

    def test_skipped_count_unchanged(self):
        cells = metrics.calibration_curve(self.rep())
        # 20 mm/s: H1 skipped -> 3.0 kept, H2 4.0 -> 0.4
        self.assertAlmostEqual(cells[0]["off_um"], 5.0)
        self.assertAlmostEqual(cells[0]["on_um"], math.hypot(3.0, 0.4))
        self.assertAlmostEqual(cells[1]["on_um"], 0.5)

    def test_summary(self):
        s = metrics.calibration_summary(self.rep())
        self.assertEqual((s["ok"], s["n"], s["skipped"], s["skipped_big"],
                          s["refined"]), (6, 8, 2, 2, 2))
        self.assertEqual(s["worst"]["speed"], 20)
        self.assertGreater(s["change"], -0.9)    # not the -90 % of ok points

    def test_no_point(self):
        r = self.rep()
        for x in r:
            x["ok"] = False
        self.assertIsNone(metrics.calibration_summary(r))


class PairedInterval(unittest.TestCase):
    def test_t95(self):
        self.assertIsNone(metrics.t95(0))
        self.assertAlmostEqual(metrics.t95(2), 4.303)
        self.assertAlmostEqual(metrics.t95(20), 2.086)
        # beyond the table: close to the real quantiles
        self.assertAlmostEqual(metrics.t95(30), 2.042, places=2)
        self.assertAlmostEqual(metrics.t95(120), 1.980, places=2)

    def test_log_ratio_ci(self):
        self.assertEqual(metrics.log_ratio_ci([]), (None, [None, None]))
        c, ci = metrics.log_ratio_ci([math.log(0.5)])
        self.assertAlmostEqual(c, -0.5)
        self.assertEqual(ci, [None, None])
        lr = [math.log(0.2), math.log(0.25), math.log(0.3)]
        c, (lo, hi) = metrics.log_ratio_ci(lr)
        m = sum(lr) / 3
        sd = math.sqrt(sum((x - m) ** 2 for x in lr) / 2)
        self.assertAlmostEqual(c, math.exp(m) - 1)
        self.assertAlmostEqual(lo, math.exp(m - 4.303 * sd / math.sqrt(3)) - 1)
        self.assertAlmostEqual(hi, math.exp(m + 4.303 * sd / math.sqrt(3)) - 1)
        self.assertLess(lo, c)
        self.assertLess(c, hi)


if __name__ == "__main__":
    unittest.main()
