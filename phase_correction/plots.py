# Background rendering of report PNGs (report.py in its own process)
#
# No numpy here: plot_missing() runs at every start, also on installs
# without numpy.  report.py needs matplotlib; its errors (also a missing
# matplotlib) go to report.log in the results directory.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging
import os
import subprocess
import sys

SCRIPT = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                      "report.py")
PLOTTED = ("calibration", "verify")     # report types with a PNG
LOG = "report.log"
LOG_MAX = 256 * 1024


def _spawn(paths):
    """Start report.py for these JSON files.  A Klipper restart kills it
    (same service cgroup); plot_missing() renders those after the next
    start."""
    log_path = os.path.join(os.path.dirname(paths[0]), LOG)
    try:
        mode = "a" if os.path.getsize(log_path) < LOG_MAX else "w"
    except OSError:
        mode = "w"
    try:
        with open(log_path, mode) as log:
            subprocess.Popen([sys.executable, SCRIPT] + list(paths),
                             stdout=subprocess.DEVNULL, stderr=log,
                             close_fds=True)
    except OSError:
        logging.exception("phase_correction: report plot failed")


def _plotted(name):
    return name.endswith(".json") and name.split("-")[0] in PLOTTED


def plot(path):
    """Render the PNG of one report, if its type has one."""
    if _plotted(os.path.basename(path)):
        _spawn([path])


def plot_missing(results_dir, newest=6):
    """Render PNGs of the newest reports that have none (one process)."""
    try:
        names = sorted((f for f in os.listdir(results_dir) if _plotted(f)),
                       key=lambda f: f.split("-", 1)[-1])   # by session
    except OSError:
        return []
    todo = [os.path.join(results_dir, f) for f in names[-newest:]
            if not os.path.exists(os.path.join(results_dir, f[:-5] + ".png"))]
    if todo:
        _spawn(todo)
    return todo
