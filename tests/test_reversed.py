"""A driver whose microstep counter runs against the steps (issue #4: cs_pin
swapped within an AWD pair, so each [tmc] section reads its partner) gets no
angle reference, with a message that names the cause.

    python -m unittest discover tests
"""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

if "chelper" not in sys.modules:          # core imports it lazily (klippy)
    sys.modules["chelper"] = types.ModuleType("chelper")
stepper = load("stepper")

PHASES = 128          # 32 microsteps
Q = 1024 // PHASES    # MSCNT counts per microstep


class FakeTmc:
    def __init__(self, moff=0):
        self.moff = moff

    def get_phase_offset(self):
        return self.moff, PHASES


class FakeStepper:
    def __init__(self, inverted):
        self.inverted = inverted
        self.pos = 0

    def get_dir_inverted(self):
        return self.inverted, 0

    def get_mcu_position(self):
        return self.pos

    def get_step_dist(self):
        return 40.0 / 200 / 32


class FakePc:
    def __init__(self):
        self.said = []

    def _respond(self, msg):
        self.said.append(msg)


class Driver:
    """MSCNT of a driver that follows the steps (sign = the stepper's own
    direction sense) or runs against them (crossed: its partner's)."""

    def __init__(self, st, crossed, start=300):
        self.st, self.crossed, self.start = st, crossed, start

    def mscnt(self):
        s = self.st.dir_sign() * (-1 if self.crossed else 1)
        return int(self.start + s * Q * self.st.stepper.pos) % 1024


def make(inverted=False, crossed=False):
    st = stepper.CorrectedStepper.__new__(stepper.CorrectedStepper)
    st.pc, st.name = FakePc(), "stepper_x"
    st.stepper, st.tmc = FakeStepper(inverted), FakeTmc()
    st.debug_ref, st.fine, st.ref_ok = None, 0.0, True
    st.last_read, st.opposite, st.reversed = None, 0, False
    drv = Driver(st, crossed)
    st.read_mscnt = drv.mscnt
    return st, drv


def stop_at(st, pos):
    st.stepper.pos = pos
    return st.mscnt_error()


class TestVerdict(unittest.TestCase):
    def v(self, dp, dm, sign=-1):
        return stepper.counting_verdict((1000, 500), (1000 + dp, 500 + dm),
                                        sign, PHASES)

    def test_follows(self):
        self.assertEqual(self.v(5, -5 * Q), "same")
        self.assertEqual(self.v(5, 5 * Q, sign=1), "same")
        self.assertEqual(self.v(-9, 9 * Q + 3), "same")      # sub-step jitter

    def test_against(self):
        self.assertEqual(self.v(5, 5 * Q), "opposite")
        self.assertEqual(self.v(-9, -9 * Q), "opposite")
        self.assertEqual(self.v(5, -5 * Q, sign=1), "opposite")

    def test_cannot_tell(self):
        self.assertIsNone(self.v(0, 0))
        # half an electrical period: both directions land on the same count
        self.assertIsNone(self.v(PHASES // 2, 0))
        self.assertIsNone(self.v(PHASES, 0))
        # one microstep (or one off half a period): too close to tell
        self.assertIsNone(self.v(1, Q))
        self.assertIsNone(self.v(PHASES // 2 + 1, Q))
        self.assertEqual(self.v(2, 2 * Q), "opposite")

    def test_lost_steps(self):
        self.assertEqual(self.v(20, -17 * Q), "mismatch")


class TestStepper(unittest.TestCase):
    def test_healthy_driver_never_flagged(self):
        for inv in (False, True):
            st, _ = make(inverted=inv)
            for pos in (0, 37, 5, 400, -91, 12, 12, 64, 300):
                stop_at(st, pos)
            self.assertFalse(st.reversed)
            self.assertEqual(st.pc.said, [])

    def test_crossed_driver_flagged_after_two_reads(self):
        for inv in (False, True):
            st, _ = make(inverted=inv, crossed=True)
            stop_at(st, 0)
            stop_at(st, 7)
            self.assertFalse(st.reversed)      # one read could be an accident
            stop_at(st, -2)
            self.assertTrue(st.reversed)
            self.assertIsNone(st.reference())
            self.assertIn("runs against the steps", st.ref_problem())
            self.assertEqual(len(st.pc.said), 1)
            stop_at(st, 30)                     # said once, not every homing
            self.assertEqual(len(st.pc.said), 1)

    def test_moksh_homing_pattern(self):
        """issue #4 klippy.log, stepper_x through one G28: Kalico's offset
        47 -> 39 -> 51 (G28 Y) -> 29 -> 47 (G28 X) = twice the microsteps
        between the stops (the fast and the slow one a few apart)."""
        st, _ = make(crossed=True)
        pos = 5000
        stop_at(st, pos)
        for dp in (4, -6, 11, -9):
            pos += dp
            stop_at(st, pos)
        self.assertTrue(st.reversed)

    def test_period_moves_alone_cannot_tell(self):
        st, _ = make(crossed=True)
        for pos in (0, 128, 256, 64, 0):
            stop_at(st, pos)
        self.assertFalse(st.reversed)

    def test_recovers_after_fix(self):
        st, drv = make(crossed=True)
        for pos in (0, 7, -2):
            stop_at(st, pos)
        self.assertTrue(st.reversed)
        drv.crossed = False                  # pins fixed (no restart here)
        stop_at(st, 20)                      # straddles old and new: no verdict
        stop_at(st, 33)
        self.assertFalse(st.reversed)

    def test_debug_reference_ignores_it(self):
        st, _ = make(crossed=True)
        st.debug_ref = (0, 200)
        for pos in (0, 7, -2):
            stop_at(st, pos)
        self.assertFalse(st.reversed)
        self.assertIsNotNone(st.reference())


if __name__ == "__main__":
    unittest.main()
