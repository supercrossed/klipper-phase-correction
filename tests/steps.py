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


M32 = 0xffffffff


def _signed(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def _hp_steps(c, kv, out, dr):
    """Kalico bleeding-edge queue_step_hp (high_precision_step_compress),
    decoded like the MCU (src/stepper.c, 32-bit path): the interval, add
    and add2 carry `shift` fractional bits; a negative shift scales them
    up instead."""
    count = int(kv["count"])
    interval = int(kv["interval"]) & M32
    add = _signed(int(kv["add"]), 16)
    add2 = _signed(int(kv["add2"]), 16)
    shift = _signed(int(kv["shift"]), 8)
    if shift <= 0:
        first = interval << -shift
        iv, ad, a2 = (first + (add << -shift)) & M32, \
            (add + add2) << -shift, add2 << -shift
        acc, sh = 0, 0
    else:
        i2 = interval + (1 << (shift - 1))
        first = i2 >> shift
        acc = i2 - (first << shift)
        iv, ad, a2, sh = (interval + add) & M32, add + add2, add2, shift
    c += first
    out.append((c, dr))
    for _ in range(count - 1):
        tot = (iv + acc) & M32
        step = tot >> sh
        acc = tot - (step << sh)
        c += step
        out.append((c, dr))
        iv = (iv + ad) & M32
        ad += a2
    return c


def steps(dump):
    """Step times per stepper, keyed by step pin (oids differ between
    Kalico and Klipper).  Clocks are unwrapped from the MCU's 32 bits."""
    st, clk, d, pin = {}, {}, {}, {}
    for line in dump.splitlines():
        m = re.match(r"\s*(?:\S+\s+)?(queue_step_hp|queue_step|"
                     r"set_next_step_dir|reset_step_clock|config_stepper) "
                     r"(.*)", line)
        if not m:
            continue
        kv = dict(x.split("=") for x in m.group(2).split())
        if m.group(1) == "config_stepper":
            pin[int(kv["oid"])] = kv["step_pin"]
            continue
        oid = pin.get(int(kv["oid"]), kv["oid"])
        if m.group(1) == "reset_step_clock":
            last = clk.get(oid, 0)
            clk[oid] = last + ((int(kv["clock"]) - last) & M32)
            continue
        if m.group(1) == "set_next_step_dir":
            d[oid] = int(kv["dir"])
            continue
        c = clk.get(oid, 0)
        lst = st.setdefault(oid, [])
        if m.group(1) == "queue_step_hp":
            clk[oid] = _hp_steps(c, kv, lst, d.get(oid, 0))
            continue
        interval, count, add = (int(kv["interval"]), int(kv["count"]),
                                int(kv["add"]))
        for i in range(count):
            c += interval
            interval += add
            lst.append((c, d.get(oid, 0)))
        clk[oid] = c
    return st


def min_intervals(lst):
    """(smallest interval between steps, smallest between steps of the same
    direction) in clock ticks; None without two steps."""
    if len(lst) < 2:
        return None, None
    a = b = None
    for (c0, d0), (c1, d1) in zip(lst, lst[1:]):
        iv = c1 - c0
        a = iv if a is None or iv < a else a
        if d0 == d1:
            b = iv if b is None or iv < b else b
    return a, b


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
