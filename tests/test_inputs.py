# Inputs from the network or a G-code parameter: a webhook error must never
# shut Klipper down, REFIT OUT= must not write outside results_dir, ARMS
# keeps the case of a file name (audit of 0.12.2).
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

webhook, profiles = load("webhook", "profiles")


class CommandError(Exception):
    pass


class WebRequestError(CommandError):
    pass


class Printer:
    command_error = CommandError


class Request:
    error = WebRequestError


class SafeWebhook(unittest.TestCase):
    def test_unexpected_error_becomes_request_error(self):
        def handler(wr):
            return {}["missing"]
        h = webhook.safe_webhook(Printer(), handler)
        with self.assertLogs(level="ERROR"):
            with self.assertRaises(WebRequestError) as e:
                h(Request())
        self.assertIn("KeyError", str(e.exception))

    def test_request_errors_pass(self):
        def handler(wr):
            raise wr.error("bad value")
        with self.assertRaises(WebRequestError) as e:
            webhook.safe_webhook(Printer(), handler)(Request())
        self.assertEqual(str(e.exception), "bad value")

    def test_result(self):
        self.assertEqual(webhook.safe_webhook(Printer(), lambda wr: 5)(
            Request()), 5)


class OutputPath(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.profile = os.path.join(self.dir, "profile.json")
        self.prot = (self.profile, os.path.join(self.dir, "profile.prev.json"),
                     os.path.join(self.dir, "settings.json"))

    def test_plain_name(self):
        self.assertEqual(profiles.output_path(self.dir, "refit-x.json",
                                              self.prot),
                         os.path.join(self.dir, "refit-x.json"))
        self.assertEqual(profiles.output_path(self.dir, "Static.JSON",
                                              self.prot),
                         os.path.join(self.dir, "Static.JSON"))

    def test_refused(self):
        for bad in ("", "../printer.cfg", "/home/pi/printer_data/config/x.json",
                    "~/x.json", "sub/x.json", ".hidden.json", "x.cfg",
                    "profile.json", "profile.prev.json", "settings.json",
                    "labels.json", "verify-20261205-101010.json",
                    "calibration-1.json", "x" * 200 + ".json"):
            with self.assertRaises(ValueError, msg=bad):
                profiles.output_path(self.dir, bad, self.prot)

    def test_link_to_profile(self):
        open(self.profile, "w").close()
        os.symlink(self.profile, os.path.join(self.dir, "alias.json"))
        with self.assertRaises(ValueError):
            profiles.output_path(self.dir, "alias.json", self.prot)

    def test_read_limit(self):
        p = os.path.join(self.dir, "big.json")
        with open(p, "w") as f:
            f.truncate(profiles.MAX_READ + 1)
        with self.assertRaises(profiles.ProfileError) as e:
            profiles.read(p)
        self.assertIn("larger than", str(e.exception))


class Arms(unittest.TestCase):
    def test_case(self):
        verify = load("verify")
        self.assertEqual(verify.arm_name(" OFF "), "off")
        self.assertEqual(verify.arm_name("LUT:H4=0.01"), "lut:h4=0.01")
        self.assertEqual(verify.arm_name("FILE: Static-X.json"),
                         "file:Static-X.json")


if __name__ == "__main__":
    unittest.main()
