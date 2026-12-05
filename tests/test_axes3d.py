"""AXES=3d calibration read-out on a simulated plant.

The real Calibration.point() runs; the cruise and the lock-in are replaced
by a linear 3-axis model of one motor:

  z_h = R @ (g_h * (e_h + c_h))      (complex 3-vector, accelerometer axes)

g_h: the toolhead response (along the motor direction u), R: the
accelerometer mounting / axes_map (world -> sensor axes), e_h: the motor's
error, c_h: the correction applied.  For ONE motor any read-out direction
with a non-zero share of the response gives the same correction (one
input, linear plant): a wrong axes_map only costs signal-to-noise, and
fails when the motor direction lands entirely on another axis.  AXES=3d
reads along the direction the probes actually moved the sensor: all of
the response, whatever the axes_map.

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
U = (0.7071, 0.7071, 0.0)      # CoreXY motor A: toolhead per motor mm


class FakeSt:
    def period(self):
        return 0.8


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


def plant(R, noise=0.0, seed=1):
    rng = np.random.default_rng(seed)
    err = {h: cmath.rect(0.012 / h ** 0.5, 0.4 * h) for h in HS}
    gain = {h: cmath.rect(60.0, 0.2 * h) for h in HS}
    u = np.array(U, dtype=float)
    u /= np.linalg.norm(u)

    def z(cs):
        out = {}
        for h in HS:
            world = u * gain[h] * (err[h] + cs.get(h, 0j))
            n = np.asarray(noise) * (rng.standard_normal(3)
                                     + 1j * rng.standard_normal(3))
            out[h] = R @ world + n
        return out
    return z, err


def make_cal(pc, z, axes3d, noise_level, auto=False):
    cal = calibrate.Calibration.__new__(calibrate.Calibration)
    cal.pc, cal.hs, cal.axes3d = pc, list(HS), axes3d or auto
    cal.axes_auto = auto
    cal.cruise = lambda m, v, sgn, delta, tag=None: None
    cal.log_run = lambda *a, **k: None
    u = np.array(U) / np.linalg.norm(U)

    def lockin3(m, cap, v, hs, axes=False, per_axis=False):
        zz = z(pc.store.const.get("stepper_x", {}))
        lv = np.broadcast_to(np.asarray(noise_level, dtype=float), (3,))
        if per_axis:
            return {h: zz[h] for h in hs}, lv.copy(), None
        return {h: zz[h] for h in hs}, float(np.sqrt(np.mean(lv ** 2))), None

    def lockin(m, cap, v, hs, axes=False):
        zz = z(pc.store.const.get("stepper_x", {}))
        lv = np.broadcast_to(np.asarray(noise_level, dtype=float), (3,))
        return {h: complex(np.dot(u, zz[h])) for h in hs}, float(
            np.sqrt(np.sum(u ** 2 * lv ** 2))), None
    cal.lockin3, cal.lockin = lockin3, lockin
    return cal


def motor():
    m = measure.Motor("stepper_x", FakeSt(), np.array(U), "adxl345", None)
    m.fs = 3200.0
    return m


def residual(z, cs):
    z0, z1 = z({}), z(cs)
    return {h: float(np.linalg.norm(z1[h]) / np.linalg.norm(z0[h]))
            for h in HS}


# axes_map with Z and Y swapped: the motor direction lands mostly on Z
SWAP_YZ = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]])
# a map that puts the motor direction (x+y) on the sensor's Z and the
# across direction (x-y) on X: the 1-axis read-out sees nothing
_A, _C = np.array([1.0, 1.0, 0.0]) / 2 ** 0.5, np.array([1.0, -1.0, 0.0]) / 2 ** 0.5
U_TO_Z = np.array([_C, [0.0, 0.0, 1.0], _A])


@unittest.skipIf(np is None, "numpy needed")
class Axes3d(unittest.TestCase):
    def run_point(self, R, axes3d, noise=0.0):
        z, err = plant(R, noise)
        pc = Pc()
        cal = make_cal(pc, z, axes3d, max(noise, 1e-4) * 1.4)
        res = cal.point(motor(), V, 1, 10.0)
        cs = {h: (r["c"] if r["ok"] else 0j) for h, r in res.items()}
        return res, cs, z, err

    def test_correct_map_same_as_along(self):
        _, ca, _, _ = self.run_point(np.eye(3), False)
        res, c3, z, err = self.run_point(np.eye(3), True)
        for h in HS:
            self.assertAlmostEqual(abs(ca[h] - c3[h]), 0.0, delta=1e-9)
            self.assertAlmostEqual(abs(c3[h] + err[h]), 0.0, delta=1e-9)
            # the whole response lies in XY along the motor direction
            self.assertAlmostEqual(res[h]["axes3d"][2], 0.0, places=6)

    def test_wrong_map_along_fails(self):
        # nothing of the response along the read-out direction: no point
        res, ca, z, _ = self.run_point(U_TO_Z, False, noise=2e-3)
        for h in HS:
            self.assertFalse(res[h]["ok"])
            self.assertEqual(res[h]["why"], "weak probe response")

    def test_partial_map_costs_snr(self):
        # half of the response on Z: the 1-axis read-out still works, with
        # less margin over the noise (projected |G| / noise)
        ra, _, _, _ = self.run_point(SWAP_YZ, False, noise=2e-3)
        r3, _, _, _ = self.run_point(SWAP_YZ, True, noise=2e-3)
        for h in HS:
            self.assertGreater(abs(r3[h]["G"]), 1.3 * abs(ra[h]["G"]))

    def test_wrong_map_3d_works(self):
        for R in (SWAP_YZ, U_TO_Z):
            res, c3, z, err = self.run_point(R, True, noise=2e-3)
            r = residual(z, c3)
            for h in HS:
                self.assertTrue(res[h]["ok"], res[h]["why"])
                self.assertLess(r[h], 0.15, "H%d %s" % (h, r))

    def auto_point(self, R, noise):
        z, err = plant(R, noise)
        pc = Pc()
        cal = make_cal(pc, z, False, np.asarray(noise) * 1.4, auto=True)
        res = cal.point(motor(), V, 1, 10.0)
        return res, z

    def test_auto_picks_3d_when_off_axis(self):
        # response mostly on Z, equal noise: 3d wins and corrects
        res, z = self.auto_point(U_TO_Z, [2e-3] * 3)
        r = residual(z, {h: x["c"] if x["ok"] else 0j
                         for h, x in res.items()})
        for h in HS:
            self.assertEqual(res[h]["axes"], "3d")
            self.assertTrue(res[h]["ok"], res[h]["why"])
            self.assertLess(r[h], 0.15)

    def test_auto_keeps_along_when_z_is_noisy(self):
        # half the response on Z but Z 30x noisier: reading along wins
        res, _ = self.auto_point(SWAP_YZ, [1e-3, 1e-3, 3e-2])
        for h in HS:
            self.assertEqual(res[h]["axes"], "along")
            self.assertTrue(res[h]["ok"], res[h]["why"])

    def test_report_shows_axes(self):
        res, _, _, _ = self.run_point(SWAP_YZ, True)
        for h in HS:
            share = res[h]["axes3d"]
            self.assertAlmostEqual(sum(share), 1.0, places=3)
            self.assertGreater(share[2], 0.45)     # half of it on Z


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(np is None, "numpy needed")
class RunLog(unittest.TestCase):
    def test_log_run_entry(self):
        import json

        class Cap:
            pass
        fs, n = 3200.0, 3200
        cap = Cap()
        cap.t = np.arange(n) / fs
        cap.fs = fs
        cap.theta = 2 * np.pi * 50.0 * cap.t
        u = np.array(U) / np.linalg.norm(U)
        sig = 0.3 * np.cos(4 * cap.theta + 0.5)
        cap.xyz = np.outer(sig, u)
        r = calibrate.Calibration.__new__(calibrate.Calibration)
        r.run_log = []

        class P:
            harmonics = HS
        r.pc = P()
        m = motor()
        idx = np.arange(100, n - 100)
        r.log_run(m, V, 1, cap, idx, {"stepper_x": {4: 0.01j}}, 1e-3,
                  "probe")
        e = r.run_log[0]
        json.dumps(e, allow_nan=False)
        z = complex(*e["z3"]["4"][0]) * u[0] + complex(*e["z3"]["4"][1]) * u[1]
        self.assertAlmostEqual(abs(z), 0.3, places=2)
        self.assertEqual(e["kind"], "probe")
        self.assertEqual(e["cs"]["stepper_x"]["4"], [0.0, 0.01])
