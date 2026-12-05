"""measure.harmonic_lockin(): harmonics below WINDOW_BELOW_HZ read with a
detrend + Hann window (same amplitude scale, slow drift rejected), the rest
rectangular as before.

    python -m unittest discover tests
"""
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
    (_, _, _, _, _, _, _, measure) = load(
        "accel", "groups", "mslut", "actuators", "raw", "speeds", "plots",
        "measure")


@unittest.skipIf(np is None, "numpy needed")
class Window(unittest.TestCase):
    def signal(self, drift):
        n = 2000
        th = np.linspace(0.0, 2 * np.pi * 23.3, n)   # 23.3 cycles
        x = np.linspace(-1.0, 1.0, n)
        a = 2.0 * np.cos(th + 0.6) + 0.5 * np.cos(2 * th - 1.0) \
            + drift * (x + 0.8 * np.cos(np.pi * x))
        return a, th

    def test_amplitude_and_drift(self):
        a, th = self.signal(30.0)
        z = measure.harmonic_lockin(a, th, [1, 2], 25.0)   # H1 25, H2 50 Hz
        self.assertAlmostEqual(abs(z[1]), 2.0, delta=0.15)
        self.assertAlmostEqual(np.angle(z[1]), 0.6, delta=0.05)
        rect = 2.0 * np.mean(a * np.exp(-1j * th))
        # the slow drift leaks into the rectangular H1, not the windowed one
        self.assertGreater(abs(rect - 2.0 * np.exp(0.6j)),
                           5 * abs(z[1] - 2.0 * np.exp(0.6j)))
        # H2 at 50 Hz: rectangular, unchanged
        self.assertEqual(z[2], 2.0 * np.mean(a * np.exp(-2j * th)))

    def test_three_axes(self):
        a, th = self.signal(5.0)
        z = measure.harmonic_lockin(np.c_[a, -a, 2 * a], th, [1], 25.0)
        z1 = measure.harmonic_lockin(a, th, [1], 25.0)[1]
        np.testing.assert_allclose(z[1], [z1, -z1, 2 * z1], rtol=1e-12)

    def test_fast_unchanged(self):
        a, th = self.signal(5.0)
        z = measure.harmonic_lockin(a, th, [1], 100.0)
        self.assertEqual(z[1], 2.0 * np.mean(a * np.exp(-1j * th)))


if __name__ == "__main__":
    unittest.main()
