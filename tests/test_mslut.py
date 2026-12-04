# Unit tests for phase_correction/mslut.py:  python3 -m unittest tests/test_mslut.py
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

mslut = load("mslut")


class Mslut(unittest.TestCase):
    def test_default_is_sine(self):
        y = mslut.decode(mslut.DEFAULT)
        self.assertEqual((y[0], max(y)), (0, 248))
        self.assertLessEqual(max(abs(a - b) for a, b in
                                 zip(y, mslut.target())), 1)

    def test_round_trip(self):
        y = mslut.decode(mslut.DEFAULT)
        self.assertEqual(mslut.decode(mslut.encode(y)), y)
        for eps in ({4: .008}, {4: -.008, 8: .004}, {8: .01}):
            try:
                y = mslut.monotone_fix(mslut.from_default(eps))
                f = mslut.encode(y)
            except ValueError:
                f, y, err = mslut.fit(mslut.from_default_real(eps), eps=eps)
                self.assertLess(err, 1.5, eps)
            self.assertEqual(mslut.decode(f), y)

    def test_zero_change(self):
        self.assertEqual(mslut.from_default({}),
                         mslut.decode(mslut.DEFAULT))


if __name__ == "__main__":
    unittest.main()
