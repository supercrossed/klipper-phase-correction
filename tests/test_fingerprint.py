"""Driver fingerprint (Kalico review): the current scaling behind
run_current is recorded; profiles of older versions without it stay
valid.

    python -m unittest discover tests
"""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if "chelper" not in sys.modules:              # core imports it (klippy)
    sys.modules["chelper"] = types.ModuleType("chelper")
from _pc import load  # noqa: E402

stepper, profiles = load("stepper", "profiles")

REGS = {"mres": 4, "toff": 3, "hstrt": 5, "hend": 2, "tbl": 2, "chm": 0,
        "irun": 24, "globalscaler": 180, "en_pwm_mode": 0}


class Fields:
    def __init__(self, regs):
        self.regs = regs

    def lookup_register(self, name, default=None):
        return "R" if name in self.regs else default

    def get_field(self, name):
        return self.regs[name]


class Tmc:
    def __init__(self, regs):
        self.fields = Fields(regs)

    def get_phase_offset(self):
        return None, 0

    def get_status(self, eventtime):
        return {"run_current": 1.293}


class St:
    def get_step_dist(self):
        return 0.003125

    def get_dir_inverted(self):
        return (False, 0)


def fp(regs):
    cs = stepper.CorrectedStepper.__new__(stepper.CorrectedStepper)
    cs.stepper, cs.tmc = St(), Tmc(regs)
    cs.phases = lambda: 1024
    cs.driver_name = lambda: "tmc5160"
    return cs.fingerprint()


class Fingerprint(unittest.TestCase):
    def test_current_scaling_recorded(self):
        f = fp(REGS)
        self.assertEqual((f["irun"], f["globalscaler"]), (24, 180))
        self.assertNotIn("current_range", f)        # 5160: no such field

    def test_same_amps_other_scaling(self):
        old = fp(REGS)
        new = fp(dict(REGS, irun=31, globalscaler=139))
        self.assertEqual(new["run_current"], old["run_current"])
        diff = profiles.fingerprint_diff(old, new)
        self.assertIn("irun 24->31", diff)
        self.assertIn("globalscaler 180->139", diff)

    def test_older_profile_still_valid(self):
        saved = {k: v for k, v in fp(REGS).items()
                 if k not in ("irun", "globalscaler")}
        self.assertEqual(profiles.fingerprint_diff(saved, fp(REGS)), [])


if __name__ == "__main__":
    unittest.main()
