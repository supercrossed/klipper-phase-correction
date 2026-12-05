# PNG drawing in the background: matplotlib check, PHASE_CORRECTION_PLOT
# validation, the status the web panel reads, report.py's exit codes.
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

plots = load("plots")
REPORT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                      "phase_correction", "report.py")


class FakeProc:
    def __init__(self, code):
        self.code = code

    def poll(self):
        return self.code


class Plots(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        del plots._procs[:]
        plots._last["error"] = None
        plots._mpl.clear()

    def write(self, name, text="{}"):
        with open(os.path.join(self.tmp, name), "w") as f:
            f.write(text)

    def test_matplotlib_missing(self):
        real = plots.importlib.util.find_spec
        plots.importlib.util.find_spec = lambda n: None
        try:
            ok, why = plots.matplotlib_status(refresh=True)
            self.assertFalse(ok)
            self.assertIn("pip install matplotlib", why)
            self.write("verify-20261205-101010.json")
            with self.assertRaises(ValueError) as e:
                plots.plot_reports(self.tmp, ["verify-20261205-101010.json"])
            self.assertIn("matplotlib", str(e.exception))
            self.assertEqual(plots.plot_missing(self.tmp), [])
            st = plots.status()
            self.assertFalse(st["matplotlib"])
            self.assertEqual(st["drawing"], [])
        finally:
            plots.importlib.util.find_spec = real

    def test_names_checked(self):
        real = plots.importlib.util.find_spec
        plots.importlib.util.find_spec = lambda n: object()
        self.addCleanup(setattr, plots.importlib.util, "find_spec", real)
        for bad in ("../verify-1.json", "profile.json", "verify-1.png",
                    "sub/verify-1.json"):
            with self.assertRaises(ValueError):
                plots.plot_reports(self.tmp, [bad])
        with self.assertRaises(ValueError) as e:
            plots.plot_reports(self.tmp, ["verify-20261205-000000.json"])
        self.assertIn("no such report", str(e.exception))

    def test_missing_lists_reports_without_png(self):
        self.write("calibration-20261201-100000.json")
        self.write("verify-20261202-100000.json")
        self.write("verify-20261202-100000.png", "")
        self.write("profile.json")
        self.assertEqual([os.path.basename(p) for p in
                          plots.missing(self.tmp)],
                         ["calibration-20261201-100000.json"])

    def test_status_drawing_and_error(self):
        plots._mpl.update(ok=True, why=None)
        log = os.path.join(self.tmp, plots.LOG)
        with open(log, "w") as f:
            f.write("Traceback ...\nPNG not drawn for verify-1.json "
                    "(KeyError: 'x')\n")
        plots._procs.append((FakeProc(None), ["verify-1.json"], log))
        st = plots.status()
        self.assertEqual(st["drawing"], ["verify-1.json"])
        self.assertIsNone(st["error"])
        plots._procs[0][0].code = 1
        st = plots.status()
        self.assertEqual(st["drawing"], [])
        self.assertEqual(st["error"],
                         "PNG not drawn for verify-1.json (KeyError: 'x')")
        # a run without errors clears it
        plots._procs.append((FakeProc(0), ["verify-1.json"], log))
        self.assertIsNone(plots.status()["error"])

    def test_no_second_drawing_of_a_report(self):
        plots._mpl.update(ok=True, why=None)
        self.write("verify-20261205-101010.json")
        plots._procs.append((FakeProc(None), ["verify-20261205-101010.json"],
                             os.path.join(self.tmp, plots.LOG)))
        real = plots.subprocess.Popen
        plots.subprocess.Popen = lambda *a, **k: self.fail("spawned")
        self.addCleanup(setattr, plots.subprocess, "Popen", real)
        self.assertTrue(plots._spawn(
            [os.path.join(self.tmp, "verify-20261205-101010.json")]))
        self.assertEqual(len(plots._procs), 1)
        # at most MAX_PROCS at once
        plots._procs.append((FakeProc(None), ["verify-2.json"], "x"))
        self.assertFalse(plots._spawn([os.path.join(self.tmp, "other.json")]))

    def test_broken_matplotlib_from_report_py(self):
        plots._mpl.update(ok=True, why=None)
        log = os.path.join(self.tmp, plots.LOG)
        with open(log, "w") as f:
            f.write("matplotlib cannot be loaded in /x/python: "
                    "ImportError: libfoo.so\n")
        plots._procs.append((FakeProc(plots.NO_MPL), ["verify-1.json"], log))
        st = plots.status()
        self.assertFalse(st["matplotlib"])
        self.assertIn("libfoo", st["why"])


class ReportExitCodes(unittest.TestCase):
    def test_codes(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "verify-20261205-101010.json")
        with open(path, "w") as f:
            json.dump({"type": "verify", "schema": 99}, f)
        r = subprocess.run([sys.executable, REPORT, path],
                           capture_output=True, text=True)
        import importlib.util
        if importlib.util.find_spec("matplotlib") is not None:
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("PNG not drawn for verify-20261205-101010.json",
                          r.stderr.strip().splitlines()[-1])
        else:
            self.assertEqual(r.returncode, 3, r.stderr)
            self.assertIn("pip install matplotlib", r.stderr)


if __name__ == "__main__":
    unittest.main()
