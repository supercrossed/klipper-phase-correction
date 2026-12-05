"""Decode parsedump output into per-oid step times and compare runs.

usage: steps.py <klipper_dir> <dict> <dir> base run [run...]
"""
import json
import math
import re
import subprocess
import sys


def clock_freq(dct):
    """MCU clock (Hz) from a data dictionary file."""
    with open(dct) as f:
        return float(json.load(f)["config"]["CLOCK_FREQ"])


def steps(dump):
    """Step times per stepper, keyed by step pin (oids differ between
    Kalico and Klipper)."""
    st, clk, d, pin = {}, {}, {}, {}
    for line in dump.splitlines():
        if re.match(r"\s*(?:\S+\s+)?queue_step_hp ", line):
            # Kalico bleeding-edge high-precision packets (add2, shift):
            # not decoded - a comparison without them would be wrong
            raise SystemExit("queue_step_hp packets in the dump: the decoder "
                             "does not handle high_precision_step_compress")
        m = re.match(r"\s*(?:\S+\s+)?(queue_step|set_next_step_dir|"
                     r"reset_step_clock|config_stepper) (.*)", line)
        if not m:
            continue
        kv = dict(x.split("=") for x in m.group(2).split())
        if m.group(1) == "config_stepper":
            pin[int(kv["oid"])] = kv["step_pin"]
            continue
        oid = pin.get(int(kv["oid"]), kv["oid"])
        if m.group(1) == "reset_step_clock":
            clk[oid] = int(kv["clock"])
            continue
        if m.group(1) == "set_next_step_dir":
            d[oid] = int(kv["dir"])
            continue
        interval, count, add = (int(kv["interval"]), int(kv["count"]),
                                int(kv["add"]))
        c = clk.get(oid, 0)
        lst = st.setdefault(oid, [])
        for i in range(count):
            c += interval
            interval += add
            lst.append((c, d.get(oid, 0)))
        clk[oid] = c
    return st


def main():
    kdir, dct, wdir = sys.argv[1:4]
    names = sys.argv[4:]
    runs = {}
    for name in names:
        out = subprocess.run(
            [sys.executable, "-m", "klippy.parsedump", dct,
             "%s/%s.serial" % (wdir, name)],
            capture_output=True, text=True, cwd=kdir).stdout
        runs[name] = steps(out)
    us = 1e6 / clock_freq(dct)
    base = runs[names[0]]
    worst = 0.0
    for name in names:
        r = runs[name]
        print(name, {o: (len(v), sum(1 if x[1] else -1 for x in v))
                     for o, v in sorted(r.items())})
    for name in names[1:]:
        r = runs[name]
        for o in sorted(base):
            a, b = base[o], r.get(o, [])
            n = min(len(a), len(b))
            dt = [(b[i][0] - a[i][0]) * us for i in range(n)]
            dd = sum(1 for i in range(n) if a[i][1] != b[i][1])
            if dt:
                mx = max(abs(x) for x in dt)
                worst = max(worst, mx)
                print("CMP %s vs %s %s: n=%d/%d dirdiff=%d |dt|max=%.3fus "
                      "rms=%.3fus" % (name, names[0], o, len(b), len(a), dd,
                                      mx, math.sqrt(sum(x * x for x in dt)
                                                    / n)))
            if len(a) != len(b):
                worst = max(worst, 1e9)
    print("WORST_US %.4f" % worst)


if __name__ == "__main__":
    main()
