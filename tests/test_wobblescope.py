"""shaketune_compare.py on Wobblescope vibrations sessions: synthetic
sessions (meta.json + zstd sample files, the layout of Wobblescope's
session crate) with known motor harmonics, correction off and on.

    python -m unittest discover tests
"""
import importlib.util
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "phase_correction", "shaketune_compare.py")

try:
    import numpy as np
except ImportError:
    np = None


def zstd_compress(raw):
    if importlib.util.find_spec("zstandard"):
        import zstandard
        return zstandard.ZstdCompressor().compress(raw)
    return subprocess.run(["zstd", "-q", "-c"], input=raw, check=True,
                          stdout=subprocess.PIPE).stdout


def have_zstd():
    return importlib.util.find_spec("zstandard") is not None or \
        shutil.which("zstd") is not None


RATE = 3200.0
PERIOD = 0.8
RUN = {"size": 100.0, "z_height": 20.0, "max_speed": 60.0,
       "speed_increment": 20.0, "accel": 3000.0, "travel_speed": 120.0,
       "min_speed": 20.0, "kinematics": "corexy", "max_velocity": 300.0}


def ratios(angle):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    out = []
    for x in (abs(c + s), abs(c - s)):
        if x > 1e-6 and not any(abs(x - y) < 1e-9 for y in out):
            out.append(x)
    return out


def step_samples(angle, speed, scale, t0):
    """One step: 0.2 s positioning, the strokes, the 0.3 s pause.  Motor
    harmonics H1/H2/H4 (scaled by `scale`) and H3 during the cruises, the
    same noise in every run."""
    mult = 1.0 if speed >= 100 else 0.2 + 0.8 * speed / 100.0
    length = RUN["size"] * mult
    ramp = speed / RUN["accel"]
    cruise = (length - speed * speed / RUN["accel"]) / speed
    moves = 2
    dur = 0.2 + moves * (2 * ramp + cruise) + 0.3
    n = int(dur * RATE)
    t = np.arange(n) / RATE
    rng = np.random.default_rng(int(angle * 1000 + speed))
    acc = rng.normal(0.0, 40.0, (n, 3))
    for k in range(moves):
        c0 = 0.2 + k * (2 * ramp + cruise) + ramp
        sel = (t >= c0) & (t < c0 + cruise)
        for r in ratios(angle):
            fe = speed * r / PERIOD
            for h, a in ((1, 3000.0), (2, 1500.0), (4, 500.0)):
                acc[sel, 0] += scale * a * np.sin(2 * np.pi * h * fe * t[sel])
            acc[sel, 1] += 300.0 * np.sin(2 * np.pi * 3 * fe * t[sel])
    return np.column_stack([t0 + t, acc]), (t0, t0 + t[-1] + 0.5 / RATE)


def write_session(folder, scale, angular=False, version=3, as_zip=False,
                  run=None):
    run = dict(run or RUN)
    angles = [45.0, 135.0]
    if angular:
        run["angular_step"] = 45.0
        angles += [0.0, 90.0]
    speeds = [20.0, 40.0, 60.0]
    os.makedirs(folder, exist_ok=True)
    segments, files = [], {}
    for k, angle in enumerate(angles):
        t0, parts, steps = 0.0, [], []
        for v in speeds:
            data, (a, b) = step_samples(angle, v, scale, t0)
            parts.append(data)
            steps.append({"speed": v, "window": {"start": a, "end": b}})
            t0 = b + 1.0
        data = np.vstack(parts)
        payload = (b"WSSAMPLE" + struct.pack("<IQ", 1, len(data))
                   + np.ascontiguousarray(data.T, dtype="<f8").tobytes())
        name = "c0-s%d.zst" % k
        files[name] = zstd_compress(payload)
        segments.append({
            "axis": {"Angle": int(angle * 1000)} if angular else "X",
            "point": 0, "window": None, "steps": steps,
            "files": [{"chip": 0, "sample_file": name,
                       "sample_count": len(data), "coverage": "full"}]})
    meta = {"format_version": version, "id": os.path.basename(folder),
            "created_at": "2026-12-05T16:00:00Z", "vibrations_run": run,
            "chips": [{"name": "adxl345", "health": "ok"}],
            "segments": segments}
    if as_zip:
        path = folder + ".zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("meta.json", json.dumps(meta))
            for name, raw in files.items():
                zf.writestr(name, raw)
        return path
    with open(os.path.join(folder, "meta.json"), "w") as fh:
        json.dump(meta, fh)
    for name, raw in files.items():
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(raw)
    return folder


@unittest.skipIf(np is None or not have_zstd(), "numpy and zstd needed")
class Limits(unittest.TestCase):
    """Audit #17: a download or sample file far larger than any real one is
    refused instead of being unpacked into memory."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("stc_limits", SCRIPT)
        self.stc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.stc)

    def test_common_cells(self):
        # audit #21: a speed missing (NaN) in the ON run is left out of
        # both runs, not counted as 0 vibration in ON
        off = np.array([1.0, 2.0, 4.0])
        on = np.array([1.0, 2.0, np.nan])
        m = self.stc.common_finite([off, on], np.ones(3, bool))
        self.assertEqual(m.tolist(), [True, True, False])
        self.assertEqual(off[m].sum(), on[m].sum())
        m = self.stc.common_finite([off, on], np.array([False, True, True]))
        self.assertEqual(m.tolist(), [False, True, False])

    def test_unpacked_limit(self):
        raw = zstd_compress(b"\0" * (3 << 20))
        self.assertEqual(len(self.stc.zstd_decompress(raw)), 3 << 20)
        with self.assertRaises(ValueError):
            self.stc.zstd_decompress(raw, limit=1 << 20)

    def test_zip_entry_limit(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "s.zip")
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("meta.json", "{}")
                zf.writestr("big.bin", b"\0" * (2 << 20))
            self.stc.MAX_UNPACKED = 1 << 20
            with self.assertRaises(ValueError):
                self.stc.ws_open(path)


@unittest.skipIf(np is None or not have_zstd(), "numpy and zstd needed")
class Wobblescope(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def compare(self, items):
        out = os.path.join(self.tmp, "cmp")
        r = subprocess.run([sys.executable, SCRIPT] + items +
                           ["--out", out, "--period", str(PERIOD)],
                           capture_output=True, text=True)
        return r, out

    def report(self, out):
        with open(out + ".json") as fh:
            return json.load(fh)

    def test_off_on_pair_directions(self):
        p = lambda n, s, **kw: write_session(os.path.join(self.tmp, n), s,
                                             **kw)
        items = ["off:" + p("a", 1.0), "on:" + p("b", 0.2, as_zip=True),
                 "on:" + p("c", 0.2), "off:" + p("d", 1.0, as_zip=True)]
        r, out = self.compare(items)
        self.assertEqual(r.returncode, 0, r.stderr)
        rep = self.report(out)
        self.assertEqual(rep["source"], "Wobblescope")
        s = rep["summary"]
        # harmonics scaled by 0.2: energy -96 %
        self.assertAlmostEqual(s["cruise_harm"]["change"], -0.96, delta=0.02)
        # the same noise and H3 in every run: the control does not move
        self.assertLess(abs(s["cruise_other"]["change"]), 0.02)
        self.assertNotIn("extra_angles", s)
        self.assertIn("Wobblescope vibrations profile", r.stdout)

    def test_angular_session_both_motors(self):
        p = lambda n, s: write_session(os.path.join(self.tmp, n), s,
                                       angular=True)
        r, out = self.compare(["off:" + p("a", 1.0), "on:" + p("b", 0.2)])
        self.assertEqual(r.returncode, 0, r.stderr)
        s = self.report(out)["summary"]
        self.assertEqual(s["extra_angles"], [0.0, 90.0])
        self.assertAlmostEqual(s["extra_harm"]["change"], -0.96, delta=0.02)
        self.assertLess(abs(s["extra_other"]["change"]), 0.02)
        self.assertAlmostEqual(s["xy_harm"]["change"], -0.96, delta=0.02)
        self.assertIn("Directions with both motors moving (0, 90 deg)",
                      r.stdout)

    def test_refuses_mixed_settings_and_unknown_format(self):
        a = write_session(os.path.join(self.tmp, "a"), 1.0)
        b = write_session(os.path.join(self.tmp, "b"), 0.2,
                          run=dict(RUN, accel=5000.0))
        r, _ = self.compare(["off:" + a, "on:" + b])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("different settings", r.stderr)
        c = write_session(os.path.join(self.tmp, "c"), 0.2, version=99)
        r, _ = self.compare(["off:" + a, "on:" + c])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("format 99 is not supported", r.stderr)

    def test_refuses_mixing_tools(self):
        a = write_session(os.path.join(self.tmp, "a"), 1.0)
        st = os.path.join(self.tmp, "x.stdata")
        open(st, "w").close()
        r, _ = self.compare(["off:" + a, "on:" + st])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("do not mix", r.stderr)


if __name__ == "__main__":
    unittest.main()
