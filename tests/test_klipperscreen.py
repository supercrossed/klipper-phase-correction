"""klipperscreen/phase_correction.conf: the KlipperScreen menu.

KlipperScreen rejects a whole included file when any line, comments
included, has text after a closing bracket (ks_includes/config.py,
validate_config: re.match(r".+\\].", line)); the menu then does not appear
and KlipperScreen shows "Invalid config file".
"""
import configparser
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(HERE, "..", "klipperscreen", "phase_correction.conf")
INIT = os.path.join(HERE, "..", "phase_correction", "__init__.py")


class Menu(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(CONF) as f:
            cls.text = f.read()
        cls.cfg = configparser.ConfigParser(interpolation=None)
        cls.cfg.read_string(cls.text)

    def test_klipperscreen_accepts_every_line(self):
        for n, line in enumerate(self.text.split("\n"), 1):
            self.assertIsNone(re.match(r".+\].", line), "line %d: %s"
                              % (n, line))

    def test_items_under_one_menu(self):
        top = "menu __main more phase_correction"
        self.assertIn(top, self.cfg.sections())
        for s in self.cfg.sections():
            self.assertTrue(s == top or s.startswith(top + " "), s)
            self.assertTrue(self.cfg.get(s, "name"), s)

    def test_commands_exist(self):
        with open(INIT) as f:
            src = f.read()
        for s in self.cfg.sections():
            if self.cfg.get(s, "method", fallback="") != "printer.gcode.script":
                continue
            script = json.loads(self.cfg.get(s, "params"))["script"]
            cmd = script.split()[0]
            if cmd.startswith("PHASE_CORRECTION_"):
                # registered as "PHASE_CORRECTION_" + name in __init__.py
                self.assertIn('"%s"' % cmd[len("PHASE_CORRECTION_"):], src,
                              cmd)


if __name__ == "__main__":
    unittest.main()
