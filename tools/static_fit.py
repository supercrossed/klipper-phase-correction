#!/usr/bin/env python3
# Static model of real calibration reports, per motor and harmonic: which
# tables the "static" model (one constant correction) would make, and why.
#
#   tools/static_fit.py calibration-*.json
#
# PHASE_CORRECTION_REFIT MODEL=static applies the same on the printer.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import importlib.util
import json
import os
import sys

_spec = importlib.util.spec_from_file_location(
    "models", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                           "phase_correction", "models.py"))
models = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(models)


def summarize(path):
    with open(path) as f:
        data = json.load(f)
    for n, st in data["steppers"].items():
        meas = models.points_from_report(st["report"], data["harmonics"])
        t, notes = models.build("static", meas, st["speeds"],
                                max(st["speeds"]))
        print("%s %s" % (os.path.basename(path), n))
        for (h, d), tab in sorted(t.items()):
            if notes[(h, d)].startswith("static"):
                print("  H%d%s %-34s mag %.4f pha %+.2f" % (
                    h, "+" if d else "-", notes[(h, d)], tab[0][1],
                    tab[0][2]))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: tools/static_fit.py calibration-*.json")
    for p in sys.argv[1:]:
        summarize(p)
