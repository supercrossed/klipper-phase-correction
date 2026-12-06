"""The example the web panel's first calibration guide draws (web/demo/):
a real profile and the verification that measured exactly its tables.

The guide shows the measured off/on chart next to the correction drawn
from the profile, so the two files must belong together, the profile must
be one the plugin itself accepts, and the verification must hold what the
panel's chart reads.  Run as a script to rebuild the files from a profile
and a verify report:

    python3 tests/test_web_demo.py PROFILE.json VERIFY.json "printer" "calibrated" "verified"
"""

import json
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if "chelper" not in sys.modules:              # core imports it (klippy)
    sys.modules["chelper"] = types.ModuleType("chelper")
from _pc import load  # noqa: E402

profiles = load("profiles")

DEMO = os.path.join(HERE, "..", "web", "demo")
# what the panel's measured chart (hiwMeasured) reads from a row
ROW_KEYS = ("stepper", "rep", "speed", "dir", "arm", "disp_h", "disp_harm",
            "disp_band", "band_hz", "out_of_band")
DEMO_KEYS = ("printer", "calibrated", "verified", "report")


def ids(profile):
    st, _ = profiles.parse(profile, list(profile["steppers"]),
                           profile["harmonics"])
    return {n: profiles.tables_id(st[n]["tables"], profile["harmonics"])
            for n in st}


class WebDemo(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(DEMO, "profile.json")) as f:
            cls.profile = json.load(f)
        with open(os.path.join(DEMO, "verify.json")) as f:
            cls.verify = json.load(f)

    def test_profile_is_accepted(self):
        p = self.profile
        st, warnings = profiles.parse(p, list(p["steppers"]), p["harmonics"])
        self.assertEqual(p.get("version"), 2)
        self.assertEqual(warnings, [])
        for n, e in st.items():
            self.assertTrue(profiles.has_tables(e["tables"]), n)

    def test_verification_measured_these_tables(self):
        self.assertEqual(self.verify["tables_id"], ids(self.profile))

    def test_verification_has_what_the_chart_reads(self):
        v = self.verify
        self.assertEqual((v["type"], v["schema"]), ("verify", 3))
        self.assertEqual(v["arms"][:2], ["off", "on"])
        rows = v["rows"]
        self.assertTrue(rows)
        for r in rows:
            self.assertLessEqual(set(r), set(ROW_KEYS))
            self.assertIn(r["arm"], v["arms"])
            self.assertIn(r["stepper"], self.profile["steppers"])
        for n in self.profile["steppers"]:
            for arm in ("off", "on"):
                got = [r for r in rows if r["stepper"] == n and r["arm"] == arm]
                self.assertTrue(got, (n, arm))
                self.assertTrue(all(isinstance(x, (int, float))
                                    for r in got for x in r["disp_h"].values()))

    def test_labelled(self):
        for d in (self.profile, self.verify):
            self.assertLessEqual(set(DEMO_KEYS), set(d.get("demo", {})))
        self.assertEqual(self.profile["demo"], self.verify["demo"])

    def test_nothing_private(self):
        # no paths, host names or e-mail addresses in what is served
        for name in ("profile.json", "verify.json"):
            with open(os.path.join(DEMO, name)) as f:
                text = f.read()
            for bad in ("/home/", "printer_data", "@", ".local"):
                self.assertNotIn(bad, text, name)


def build(profile_path, verify_path, printer, calibrated, verified):
    with open(profile_path) as f:
        p = json.load(f)
    with open(verify_path) as f:
        v = json.load(f)
    if v.get("tables_id") != ids(p):
        sys.exit("the verification measured other tables than the profile's")
    demo = {"printer": printer, "calibrated": calibrated,
            "verified": verified, "report": os.path.basename(verify_path),
            "note": "Example for the web panel's first calibration guide "
                    "(tests/test_web_demo.py)."}
    out = {"demo": demo}
    out.update(p)
    rows = []
    for r in v["rows"]:
        row = {k: r[k] for k in ROW_KEYS if k in r}
        for k, x in row.items():
            if isinstance(x, float):
                row[k] = round(x, 4)
        row["disp_h"] = {h: round(x, 4) for h, x in r["disp_h"].items()}
        rows.append(row)
    m = v.get("meta", {})
    ver = {"demo": demo, "type": v["type"], "schema": v["schema"],
           "session": v.get("session"), "arms": v["arms"],
           "repeats": v.get("repeats"), "tables_id": v["tables_id"],
           "meta": {k: m[k] for k in ("time", "plugin", "firmware",
                                      "kinematics", "harmonics") if k in m},
           "rows": rows}
    os.makedirs(DEMO, exist_ok=True)
    with open(os.path.join(DEMO, "profile.json"), "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    with open(os.path.join(DEMO, "verify.json"), "w") as f:
        json.dump(ver, f, separators=(",", ":"))
        f.write("\n")


if __name__ == "__main__":
    if len(sys.argv) == 6:
        build(*sys.argv[1:])
    else:
        unittest.main()
