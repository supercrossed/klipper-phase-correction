"""IDEX ([dual_carriage]): carriage mode per motor, layout, safe moves, and
the hybrid IDEX motor vectors (a = x-y, b = u+y, y).

Numbers of a real machine: carriage x 7..425 (homes high), u -71.65..343
(homes low), safe distance 78.65, calibration_margin 30.

    python -m unittest discover tests
"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None

idex = load("idex")
if np is not None:
    measure = load("measure")

SAFE = 78.65
MARGIN = 30.0


def phoenix(x=214.9, u=-71.65, x_mode="PRIMARY", u_mode="INACTIVE"):
    return (idex.Carriage("x", 0, 7.0, 425.0, SAFE, x, x_mode),
            idex.Carriage("u", 0, -71.65, 343.0, SAFE, u, u_mode))


class Pure(unittest.TestCase):
    def test_pairs_active_first(self):
        x, u = phoenix(x_mode="INACTIVE", u_mode="PRIMARY")
        self.assertEqual(idex.pairs([x, u]), [(u, x)])
        y = idex.Carriage("y", 1, 0, 357, None, 175, "PRIMARY")
        self.assertEqual(idex.pairs([x, u, y]), [(u, x)])

    def test_candidates_order(self):
        x, u = phoenix()
        labels = [idex.label(s) for s in idex.candidates(idex.pairs([x, u]))]
        self.assertEqual(labels, ["x PRIMARY", "u PRIMARY",
                                  "x PRIMARY + u MIRROR",
                                  "u PRIMARY + x MIRROR"])

    def test_layout_primary(self):
        x, u = phoenix()
        pos, c, (lo, hi) = idex.layout(("PRIMARY", x, None), u, 230.0,
                                       MARGIN)
        self.assertEqual(pos, {"x": 230.0, "u": -71.65})
        self.assertAlmostEqual(lo, -71.65 + SAFE + idex.SAFE_EXTRA)
        self.assertEqual((c, hi), (230.0, 425.0))
        pos, c, (lo, hi) = idex.layout(("PRIMARY", u, None), x, 230.0,
                                       MARGIN)
        self.assertEqual(pos, {"u": 230.0, "x": 425.0})
        self.assertEqual((c, lo, hi), (230.0, -71.65, 343.0))

    def test_layout_center_outside_falls_back_to_middle(self):
        x, u = phoenix()
        pos, c, (lo, hi) = idex.layout(("PRIMARY", u, None), x, 380.0,
                                       MARGIN)
        self.assertAlmostEqual(c, (lo + hi) / 2.0)

    def test_layout_mirror(self):
        x, u = phoenix()
        pos, c, (lo, hi) = idex.layout(("MIRROR", x, u), u, 230.0, MARGIN)
        half = (hi - lo) / 2.0 - MARGIN
        self.assertAlmostEqual(half, (395.0 + 41.65 - SAFE - 2.0) / 4.0)
        self.assertAlmostEqual(c, pos["x"])
        # both ends of the stroke: inside both ranges (with margin) and
        # at least the safe distance apart
        for d in (-half, half):
            px, pu = pos["x"] + d, pos["u"] - d
            self.assertGreaterEqual(px, 7.0 + MARGIN - 1e-9)
            self.assertLessEqual(px, 425.0 - MARGIN + 1e-9)
            self.assertGreaterEqual(pu, -71.65 + MARGIN - 1e-9)
            self.assertLessEqual(pu, 343.0 - MARGIN + 1e-9)
            self.assertGreaterEqual(px - pu, SAFE)

    def test_layout_mirror_low_primary(self):
        x, u = phoenix()
        pos, c, (lo, hi) = idex.layout(("MIRROR", u, x), x, 230.0, MARGIN)
        half = (hi - lo) / 2.0 - MARGIN
        for d in (-half, half):
            self.assertGreaterEqual((pos["x"] - d) - (pos["u"] + d), SAFE)

    def test_no_room(self):
        x = idex.Carriage("x", 0, 0, 100, 90, 90, "PRIMARY")
        u = idex.Carriage("u", 0, 0, 100, 90, 0, "INACTIVE")
        with self.assertRaises(idex.IdexError):
            idex.layout(("MIRROR", x, u), u, 50, 10)
        with self.assertRaises(idex.IdexError):
            idex.layout(("PRIMARY", x, None), u, 50, 10)

    def test_layout_copy(self):
        # x is the high carriage: u follows below it at the safe distance
        x, u = phoenix()
        pos, c, (lo, hi) = idex.layout(("COPY", x, u), u, 230.0, MARGIN)
        g = SAFE + idex.SAFE_EXTRA
        self.assertEqual(pos, {"x": 230.0, "u": 230.0 - g})
        self.assertAlmostEqual(lo, -71.65 + g)
        self.assertAlmostEqual(hi, 343.0 + g if 343.0 + g < 425.0 else 425.0)
        setup = idex.copy_setup(idex.pairs(phoenix()))
        self.assertEqual(idex.label(setup), "x PRIMARY + u COPY")
        # T1 (u) active: still x PRIMARY, the first carriage of the config
        x, u = phoenix(x_mode="INACTIVE", u_mode="PRIMARY")
        setup = idex.copy_setup(idex.pairs((x, u)), ["x", "u"])
        self.assertEqual(idex.label(setup), "x PRIMARY + u COPY")

    def test_kalico_indexed_rails(self):
        # audit #28: Kalico's DualCarriages has dc = (rail_0, rail_1) and a
        # module-wide safe_dist instead of Klipper's dc_rails
        class Rail:
            def __init__(self, lo, hi):
                self.r = (lo, hi)

            def get_range(self):
                return self.r

        class DcRail:
            def __init__(self, lo, hi, mode):
                self.rail, self.axis, self.mode = Rail(lo, hi), 0, mode

            def get_rail(self):
                return self.rail

            def get_axis_position(self, pos):
                return pos[0] + (100.0 if self.mode == "INACTIVE" else 0.0)

        class Kalico:
            safe_dist = 50.0
            dc = (DcRail(0.0, 300.0, "PRIMARY"),
                  DcRail(10.0, 310.0, "INACTIVE"))

        class Toolhead:
            def get_position(self):
                return [20.0, 0.0, 0.0, 0.0]

        class Printer:
            def lookup_object(self, name, default=None):
                return Kalico() if name == "dual_carriage" else object()

        ix = idex.Idex(Printer(), Toolhead())
        self.assertEqual(ix.order(), ["0", "1"])
        cs = ix.carriages()
        self.assertEqual([(c.name, c.mode, c.lo, c.hi, c.safe, c.pos)
                          for c in cs],
                         [("0", "PRIMARY", 0.0, 300.0, 50.0, 20.0),
                          ("1", "INACTIVE", 10.0, 310.0, 50.0, 120.0)])
        self.assertEqual(idex.label(idex.copy_setup(idex.pairs(cs),
                                                    ix.order())),
                         "0 PRIMARY + 1 COPY")

        class Unknown:
            pass
        Kalico.dc = None
        Printer.lookup_object = lambda self, n, d=None: Unknown()
        with self.assertRaises(idex.IdexError):
            idex.Idex(Printer(), Toolhead())

    def test_move_order_always_safe(self):
        rng = random.Random(3)
        for _ in range(2000):
            lo_s, hi_s = sorted(rng.uniform(-70, 425) for _ in range(2))
            lo_t, hi_t = sorted(rng.uniform(-70, 425) for _ in range(2))
            if hi_s - lo_s < SAFE or hi_t - lo_t < SAFE:
                continue
            x, u = phoenix(x=hi_s, u=lo_s)
            tg = {"x": hi_t, "u": lo_t}
            pos = {"x": hi_s, "u": lo_s}
            for c in idex.move_order(x, u, tg):
                # the straight move of c with the other one standing
                for f in np.linspace(0, 1, 21) if np is not None else (0, 1):
                    p = dict(pos)
                    p[c.name] = pos[c.name] + f * (tg[c.name] - pos[c.name])
                    self.assertGreaterEqual(p["x"] - p["u"], SAFE - 1e-9)
                pos[c.name] = tg[c.name]


class HybridKin:
    """generic_cartesian hybrid IDEX: carriages x, u (dual of x), y;
    a = x - y, b = u + y, y0/y1 = y.  mode: PRIMARY x, PRIMARY u or
    MIRROR (x primary, u mirrored)."""

    def __init__(self):
        self.mode = "x PRIMARY"
        self.st = [St(self, n) for n in ("a0", "a1", "b0", "b1", "y0", "y1",
                                         "z0")]

    def carriages(self, c):
        X, Y, Z = c
        if self.mode == "x PRIMARY":
            return X, -71.65, Y, Z
        if self.mode == "u PRIMARY":
            return 425.0, X, Y, Z
        if self.mode == "x PRIMARY + u COPY":
            return X, X - 80.65, Y, Z
        return X, 350.0 - X, Y, Z          # x PRIMARY + u MIRROR

    def get_steppers(self):
        return self.st


class St:
    def __init__(self, kin, name):
        self.kin, self.name = kin, name

    def get_name(self):
        return self.name

    def get_trapq(self):
        return object()

    def calc_position_from_coord(self, c):
        x, u, y, z = self.kin.carriages(c)
        return {"a": x - y, "b": u + y, "y": y, "z": z}[self.name[0]]


class FakeIdex:
    def __init__(self, kin):
        self.kin = kin
        self.restored = 0
        self.car = phoenix()

    def pairs(self):
        return idex.pairs(self.car)

    def order(self):
        return [c.name for c in self.car]

    def modes(self, setup):
        self.kin.mode = idex.label(setup)

    def restore(self, move):
        self.kin.mode = "x PRIMARY"
        self.restored += 1


@unittest.skipIf(np is None, "numpy needed")
class HybridVectors(unittest.TestCase):
    C = [230.0, 175.0, 30.0]

    def test_vectors(self):
        k = HybridKin()
        mv = measure.motor_vector
        np.testing.assert_allclose(mv(k, "a0", self.C, ["a0", "a1"]),
                                   [1, 0, 0], atol=1e-9)
        # x PRIMARY: b and y have the same row, but b must stay still
        with self.assertRaises(ValueError):
            mv(k, "y0", self.C, ["y0", "y1"])
        with self.assertRaises(ValueError):
            mv(k, "y0", self.C)              # rail rule, no members given
        k.mode = "u PRIMARY"
        np.testing.assert_allclose(mv(k, "b0", self.C, ["b0", "b1"]),
                                   [1, 0, 0], atol=1e-9)
        k.mode = "x PRIMARY + u MIRROR"
        np.testing.assert_allclose(mv(k, "y0", self.C, ["y0", "y1"]),
                                   [1, 1, 0], atol=1e-9)

    def test_runner_finds_mode(self):
        k = HybridKin()
        r = measure.Runner.__new__(measure.Runner)
        r.center = np.array(self.C)

        class Th:
            def get_kinematics(self):
                return k
        r.toolhead = Th()
        r.idex = FakeIdex(k)
        got = {}
        for g in (["a0", "a1"], ["b0", "b1"], ["y0", "y1"]):
            u, setup = r._motor_vector(g[0], g)
            got[g[0]] = (idex.label(setup), [round(x, 6) for x in u])
            self.assertEqual(k.mode, "x PRIMARY")     # restored
        self.assertEqual(got, {
            "a0": ("x PRIMARY", [1, 0, 0]),
            "b0": ("u PRIMARY", [1, 0, 0]),
            "y0": ("x PRIMARY + u MIRROR", [1, 1, 0])})
        self.assertEqual(r.idex.restored, 3)

    def runner(self, k, carriages):
        r = measure.Runner.__new__(measure.Runner)
        r.center = np.array(self.C)
        r.carriages, r.fixed_setup, r.rows = carriages, None, {}

        class Th:
            def get_kinematics(self):
                return k

        class G:
            def error(self, msg):
                return ValueError(msg)

            def respond_info(self, msg):
                pass
        r.toolhead, r.gcmd = Th(), G()
        r.idex = FakeIdex(k)
        r.isolate = False
        return r

    def test_copy_rows_like_hybrid_corexy(self):
        # IDEX in COPY: a = x-y, b = x+y, y: the four-motor hybrid CoreXY
        # of issue #7 (a/b mirrored, no motor turns alone)
        k = HybridKin()
        r = self.runner(k, "COPY")
        r._fix_carriages()
        self.assertEqual(k.mode, "x PRIMARY")               # restored
        self.assertEqual(idex.label(r.fixed_setup), "x PRIMARY + u COPY")
        self.assertEqual({n: tuple(round(x, 6) for x in r.rows[n][:2])
                          for n in ("a0", "b0", "y0")},
                         {"a0": (1, -1), "b0": (1, 1), "y0": (0, 1)})
        for n in ("a0", "b0", "y0"):
            u, setup, iso = r._vector(n, [n, n[0] + "1"])
            self.assertFalse(iso)
            self.assertIs(setup, r.fixed_setup)
        np.testing.assert_allclose(r._vector("y0", ["y0", "y1"])[0],
                                   [0, 1, 0])

    def test_copy_needs_joint(self):
        k = HybridKin()
        r = self.runner(k, None)
        with self.assertRaises(ValueError):
            r._vector("a0", ["a0", "a1"])           # IDEX without COPY
        r = self.runner(k, "COPY")
        r.isolate = True
        with self.assertRaises(ValueError):
            r._fix_carriages()                      # not for CALIBRATE


if __name__ == "__main__":
    unittest.main()
