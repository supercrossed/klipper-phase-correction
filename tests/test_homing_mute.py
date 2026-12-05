"""Homing mute (Kalico review): the correction stays muted for the whole
rail homing, also the retract between the homing moves (an ordinary move,
on Kalico at the homing current), and every error ends it.

    python -m unittest discover tests
"""
import importlib.util
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _pc import _package  # noqa: E402


def plugin_module():
    _package()
    if "chelper" not in sys.modules:          # core imports it (klippy)
        sys.modules["chelper"] = types.ModuleType("chelper")
    name = "phase_correction._plugin_for_tests"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(HERE, "..", "phase_correction", "__init__.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except ImportError as e:
        del sys.modules[name]
        raise unittest.SkipTest("plugin module needs %s" % e)
    return mod


class Mute(unittest.TestCase):
    def setUp(self):
        mod = plugin_module()
        cls = next(v for v in vars(mod).values()
                   if isinstance(v, type) and hasattr(v, "homing_muted"))
        pc = cls.__new__(cls)
        pc.homing_moves, pc.homing_rails = 0, False
        self.flushes = []

        class St:
            attached = True

        class Th:
            def flush_step_generation(th):
                self.flushes.append(1)
        pc.steppers = {"stepper_x": St()}
        pc.toolhead = Th()
        self.pc = pc

    def test_rail_homing_with_retract(self):
        pc = self.pc
        pc._home_rails_begin(None, [])
        self.assertTrue(pc.homing_muted())
        self.assertEqual(len(self.flushes), 1)     # flushed while still on
        pc._homing_move_begin(None)
        pc._homing_move_end(None)
        self.assertTrue(pc.homing_muted())         # the retract: still muted
        pc._homing_move_begin(None)                # second, slower move
        pc._homing_move_end(None)
        self.assertEqual(len(self.flushes), 1)     # no flush while muted
        pc._homing_reset(None, [])                 # home_rails_end
        self.assertFalse(pc.homing_muted())

    def test_probe_move_alone(self):
        pc = self.pc
        pc._homing_move_begin(None)
        self.assertTrue(pc.homing_muted())
        pc._homing_move_end(None)
        self.assertFalse(pc.homing_muted())

    def test_error_ends_it(self):
        # older Kalico / Klipper: no home_rails_end after a failed homing,
        # the command error resets
        pc = self.pc
        pc._home_rails_begin(None, [])
        pc._homing_move_begin(None)
        pc._homing_reset("Homing failed")
        self.assertFalse(pc.homing_muted())


if __name__ == "__main__":
    unittest.main()
