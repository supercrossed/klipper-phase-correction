import unittest

from phase_correction import prompt


def run(**kw):
    r = dict(mode="calibration", ok=True, error=None, stopped=False,
             report="calibration-1.json", warnings=[])
    r.update(kw)
    return r


class Prompt(unittest.TestCase):
    def test_calibration_offers_verify(self):
        m = prompt.messages(run(), ["stepper_x: motor vibration -87%"], True)
        self.assertEqual(m[0], "action:prompt_begin Phase correction "
                         "calibration finished")
        self.assertIn("action:prompt_text stepper_x: motor vibration -87%", m)
        self.assertIn("action:prompt_text Report: calibration-1.json", m)
        self.assertTrue(any(x.startswith("action:prompt_button Verify")
                            and x.endswith("|PHASE_CORRECTION_PROMPT "
                                           "ACTION=verify|primary")
                            for x in m))
        self.assertEqual(m[-2], "action:prompt_footer_button Close|"
                         "PHASE_CORRECTION_PROMPT|secondary")
        self.assertEqual(m[-1], "action:prompt_show")

    def test_verification_offers_disable_only_when_enabled(self):
        m = prompt.messages(run(mode="verification"), ["x"], True)
        self.assertTrue(any("ACTION=disable" in x for x in m))
        m = prompt.messages(run(mode="verification"), ["x"], False)
        self.assertFalse(any("prompt_button " in x for x in m))

    def test_failed_and_stopped(self):
        m = prompt.messages(run(ok=False, error="Must home axis first\n"
                                "trace", report=None), [], True)
        self.assertEqual(m[0], "action:prompt_begin Phase correction "
                         "calibration failed")
        self.assertIn("action:prompt_text Must home axis first", m)
        self.assertFalse(any("prompt_button " in x for x in m))
        m = prompt.messages(run(stopped=True), [], True)
        self.assertTrue(m[0].endswith("stopped"))
        self.assertFalse(any("prompt_button " in x for x in m))

    def test_text_is_one_safe_line(self):
        m = prompt.messages(run(), ["a|b\nc  d", ""], True)
        self.assertIn("action:prompt_text a/b c d", m)
        self.assertNotIn("action:prompt_text ", m)
        self.assertTrue(all("\n" not in x for x in m))

    def test_warnings_and_empty_lines(self):
        m = prompt.messages(run(warnings=["w1", "w2"]), [], True)
        self.assertIn("action:prompt_text Done - the details are in the "
                      "console.", m)
        self.assertIn("action:prompt_text 2 warnings - see the console.", m)

    def test_other_modes_have_no_dialog(self):
        for mode in ("live", "shaketune", "wobblescope", "lut", "direct"):
            self.assertEqual(prompt.messages(run(mode=mode), [], True), [])


if __name__ == "__main__":
    unittest.main()
