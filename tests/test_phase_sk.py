# phase_sk.c (the step generation wrapper) built stand-alone against stub
# headers (tests/csk) and driven through ctypes: the shift added to the
# position, and no jump at the end of a very short move (audit of 0.12.2:
# a move under 20 us returned the uncorrected position at its end).
# Skipped without a C compiler.
import ctypes
import math
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CC = shutil.which("cc") or shutil.which("gcc")
K = 2 * math.pi / 0.8          # rad per motor mm (0.8 mm electrical period)
MAG = 0.01                     # mm


def build():
    out = os.path.join(tempfile.mkdtemp(), "harness.so")
    subprocess.run([CC, "-shared", "-fPIC", "-O2", "-Wall", "-o", out,
                    "-I", os.path.join(HERE, "csk"),
                    os.path.join(HERE, "csk", "harness.c"), "-lm"],
                   check=True, capture_output=True, text=True)
    lib = ctypes.CDLL(out)
    d = ctypes.c_double
    lib.phase_sk_alloc.restype = ctypes.c_void_p
    lib.harness_inner.restype = ctypes.c_void_p
    lib.phase_sk_attach.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.phase_sk_set_params.argtypes = [ctypes.c_void_p] + [d] * 8
    lib.phase_sk_set_harmonics.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                           ctypes.POINTER(ctypes.c_int)]
    lib.phase_sk_set_table.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int,
                                       ctypes.POINTER(d), ctypes.POINTER(d),
                                       ctypes.POINTER(d)]
    lib.harness_pos.argtypes = [ctypes.c_void_p] + [d] * 5
    lib.harness_pos.restype = d
    return lib


@unittest.skipIf(CC is None, "no C compiler")
class PhaseSk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = lib = build()
        sk = lib.phase_sk_alloc()
        lib.phase_sk_attach(sk, lib.harness_inner())
        # vmin 1, full gain from 5 mm/s, no fade, no direction band
        lib.phase_sk_set_params(sk, 0.0, 0.0, K, 1.0, 5.0, 0.0, 0.0, 0.0)
        hs = (ctypes.c_int * 1)(1)
        lib.phase_sk_set_harmonics(sk, 1, hs)
        arr = ctypes.c_double * 1
        for d in (0, 1):
            lib.phase_sk_set_table(sk, d, 0, 1, arr(10.0), arr(MAG),
                                   arr(0.3))
        cls.sk = sk

    def pos(self, start, move_t, v, a, t):
        return self.lib.harness_pos(self.sk, start, move_t, v, a, t)

    def shift(self, p):
        return MAG * math.sin(K * p + 0.3)

    def test_peek_reads_inner_without_writing(self):
        # audit #27: the ABI check reads the firmware's struct through this
        # build's layout before attach writes anything
        lib, d = self.lib, ctypes.c_double
        tq = ctypes.c_void_p()
        pos, pre, post = d(), d(), d()
        lib.phase_sk_peek.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
        lib.phase_sk_peek(lib.harness_inner(), ctypes.byref(tq),
                          ctypes.byref(pos), ctypes.byref(pre),
                          ctypes.byref(post))
        self.assertEqual((tq.value, pos.value, pre.value, post.value),
                         (0x1234, 12.5, 0.25, 0.5))

    def test_shift_in_a_long_move(self):
        for t in (0.0, 0.00001, 0.001, 0.05, 0.1):
            p = 1.0 + 100.0 * t
            self.assertAlmostEqual(self.pos(1.0, 0.1, 100.0, 0.0, t),
                                   p + self.shift(p), delta=1e-7)

    def test_short_move_is_corrected(self):
        # 10 us at 100 mm/s: before the fix its end was uncorrected
        for move_t in (0.000002, 0.00001, 0.000019, 0.00003):
            for t in (0.0, move_t / 2, move_t):
                p = 2.0 + 100.0 * t
                self.assertAlmostEqual(
                    self.pos(2.0, move_t, 100.0, 0.0, t),
                    p + self.shift(p), delta=1e-7, msg=(move_t, t))

    def test_no_jump_between_moves(self):
        # long - short - long at 150 mm/s, accelerating slightly: the
        # corrected position is continuous at both junctions
        a, v0, p0 = 2000.0, 150.0, 3.0
        moves = [(0.01, ), (0.000008, ), (0.01, )]
        start, v = p0, v0
        prev_end = None
        for (mt,) in moves:
            first = self.pos(start, mt, v, a, 0.0)
            if prev_end is not None:
                self.assertAlmostEqual(first, prev_end, delta=2e-6)
            prev_end = self.pos(start, mt, v, a, mt)
            start += (v + 0.5 * a * mt) * mt
            v += a * mt

    def test_standstill_and_slow(self):
        self.assertEqual(self.pos(1.0, 0.1, 0.0, 0.0, 0.05), 1.0)
        self.assertEqual(self.pos(1.0, 0.1, 0.5, 0.0, 0.05), 1.0 + 0.025)


if __name__ == "__main__":
    unittest.main()
