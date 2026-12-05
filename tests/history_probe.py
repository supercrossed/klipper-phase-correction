"""Which step does a firmware tree's step history report between two
emitted steps (stepcompress_find_past_position)?

    python3 tests/history_probe.py <firmware tree>   # prints the convention

"last-edge": the last step already emitted (mainline Klipper, Kalico main);
"nearest-edge": the nearest step, up to the next one (Kalico
bleeding-edge-v2).  The plugin reads the electrical angle of every
accelerometer sample from this history (measure.Runner.cruise) and
corrects for nearest-edge (stepper.history_convention); this keeps that
assumption checked against the real sources (tests/nightly.sh).
Builds the tree's chelper sources with a small harness (host only)."""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = {"6 6 6 6": "last-edge", "6 7 6 7": "nearest-edge"}


def sources(chelper):
    with open(os.path.join(chelper, "__init__.py")) as f:
        text = f.read()
    m = re.search(r"SOURCE_FILES\s*=\s*\[(.*?)\]", text, re.S)
    if not m:
        raise SystemExit("SOURCE_FILES not found in %s" % chelper)
    return [os.path.join(chelper, s)
            for s in re.findall(r"""["']([^"']+\.c)["']""", m.group(1))]


def probe(tree):
    chelper = os.path.join(tree, "klippy", "chelper")
    out = os.path.join(tempfile.mkdtemp(prefix="pc-history-"), "probe")
    cmd = (["gcc", "-O2", "-w", "-I", chelper, "-o", out,
            os.path.join(HERE, "csk", "history_probe.c")]
           + sources(chelper) + ["-lm", "-lpthread"])
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode:
        raise SystemExit("build failed:\n" + res.stderr[-2000:])
    got = subprocess.run([out], capture_output=True, text=True,
                         timeout=30).stdout.strip()
    return RESULTS.get(got, "unknown (%s)" % got)


def assumed(tree):
    """What core.history_convention() assumes for this tree: nearest-edge
    where the chelper declares stepcompress_hp_enable."""
    with open(os.path.join(tree, "klippy", "chelper", "__init__.py")) as f:
        hp = "stepcompress_hp_enable" in f.read()
    return "nearest-edge" if hp else "last-edge"


if __name__ == "__main__":
    args = sys.argv[1:]
    check = args[:1] == ["--check"]
    tree = args[-1]
    got = probe(tree)
    if not check:
        print(got)
        sys.exit(0)
    want = assumed(tree)
    print("%s: %s (plugin assumes %s)%s" % (
        tree, got, want, "" if got == want else " - MISMATCH"))
    sys.exit(0 if got == want else 1)
