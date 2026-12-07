#!/usr/bin/env python3
"""linkmon - live view of Klipper's MCU links (CAN / USB / UART) in a terminal.

Shows, once a second:
  * every MCU: data sent/received, host send queue, round trip time,
    retransmits, invalid bytes, MCU load
  * every CAN interface: state, bitrate, frames/s, estimated bus load,
    error counters, drops, bus-off/restarts (from Linux, `ip -s -d link`)
  * Klipper's own CAN stats per MCU (canbus_stats: rx/tx errors, retries)
  * the phase_correction link guard, if installed
  * host: CPU, temperature, throttling, klippy CPU
  * a log of notable events (retransmits, errors, queue build-up, state
    changes)

Read-only: it only queries Moonraker and reads Linux counters.  Run it on
the Pi (or anywhere that reaches Moonraker; CAN interface and klippy CPU
data need the Pi):

    python3 linkmon.py                 # live view, q to quit
    python3 linkmon.py --once          # print one snapshot and exit
    python3 linkmon.py --csv link.csv  # also log one row per MCU per second
    python3 linkmon.py --host 192.168.1.193

Python 3.7+, standard library only.
"""
import argparse
import collections
import csv
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

POLL_S = 1.0
RATE_WINDOW_S = 3.0      # rates are averaged over this window
QUEUE_WARN = 1000        # bytes waiting in the host send queue
QUEUE_BAD = 4000
EVENTS_MAX = 200

# correction kept vs step compression tolerance (phase_correction link
# guard), measured offline on a CoreXY H1/H2/H4 profile at 150 mm/s
KEPT = [(2.0, 95), (3.0, 93), (4.0, 90), (6.0, 85), (10.0, 75), (15.0, 63),
        (25.0, 40)]


def kept_pct(err_us):
    if err_us <= KEPT[0][0]:
        return KEPT[0][1]
    for (a, pa), (b, pb) in zip(KEPT, KEPT[1:]):
        if err_us <= b:
            return pa + (pb - pa) * (err_us - a) / (b - a)
    return KEPT[-1][1]


# --------------------------------------------------------------------------
# data sources

class Moonraker:
    def __init__(self, host, port, api_key=None, timeout=2.0):
        self.base = "http://%s:%d" % (host, port)
        self.api_key = api_key
        self.timeout = timeout

    def get(self, path):
        req = urllib.request.Request(self.base + path)
        if self.api_key:
            req.add_header("X-Api-Key", self.api_key)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode())["result"]

    def query(self, objects):
        q = "&".join(urllib.request.quote(o) for o in objects)
        return self.get("/printer/objects/query?" + q)["status"]


def read_can_interfaces():
    """{name: {...}} from `ip -j -s -d link`; {} if not available."""
    try:
        out = subprocess.run(["ip", "-j", "-s", "-d", "link", "show"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=2).stdout
        links = json.loads(out.decode() or "[]")
    except Exception:
        return {}
    res = {}
    for ln in links:
        if ln.get("link_type") != "can":
            continue
        info = (ln.get("linkinfo") or {}).get("info_data") or {}
        xstats = (ln.get("linkinfo") or {}).get("info_xstats") or {}
        st = ln.get("stats64") or ln.get("stats") or {}
        rx, tx = st.get("rx", {}), st.get("tx", {})
        berr = info.get("berr_counter") or {}
        res[ln["ifname"]] = {
            "operstate": ln.get("operstate", "?"),
            "state": info.get("state", "?"),
            "bitrate": (info.get("bittiming") or {}).get("bitrate"),
            "txqlen": ln.get("txqlen"),
            "rx_packets": rx.get("packets", 0), "tx_packets": tx.get("packets", 0),
            "rx_bytes": rx.get("bytes", 0), "tx_bytes": tx.get("bytes", 0),
            "rx_errors": rx.get("errors", 0), "tx_errors": tx.get("errors", 0),
            "rx_dropped": rx.get("dropped", 0), "tx_dropped": tx.get("dropped", 0),
            "rx_over": rx.get("over_errors", 0),
            "berr_tx": berr.get("tx", 0), "berr_rx": berr.get("rx", 0),
            "bus_off": xstats.get("bus_off", 0),
            "restarts": xstats.get("restarts", 0),
            "bus_error": xstats.get("bus_error", 0),
            "arb_lost": xstats.get("arbitration_lost", 0),
        }
    return res


def read_qdisc_drops(ifnames):
    """Packets dropped by the transmit queue (txqueuelen full)."""
    res = {}
    for ifn in ifnames:
        try:
            out = subprocess.run(["tc", "-j", "-s", "qdisc", "show", "dev", ifn],
                                 stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=2).stdout
            q = json.loads(out.decode() or "[]")
            res[ifn] = sum(x.get("drops", 0) for x in q)
        except Exception:
            pass
    return res


class ProcCpu:
    """CPU% of the klippy process (Pi only)."""

    def __init__(self):
        self.pid = None
        self.last = None
        self.hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100

    def _find(self):
        for p in os.listdir("/proc"):
            if not p.isdigit():
                continue
            try:
                with open("/proc/%s/cmdline" % p, "rb") as f:
                    if b"klippy.py" in f.read():
                        return int(p)
            except OSError:
                pass
        return None

    def sample(self):
        if not os.path.isdir("/proc"):
            return None
        if self.pid is None or not os.path.exists("/proc/%d" % self.pid):
            self.pid, self.last = self._find(), None
            if self.pid is None:
                return None
        try:
            with open("/proc/%d/stat" % self.pid) as f:
                fields = f.read().rsplit(")", 1)[1].split()
            ticks = int(fields[11]) + int(fields[12])
        except (OSError, IndexError, ValueError):
            self.pid = None
            return None
        now = time.monotonic()
        prev, self.last = self.last, (now, ticks)
        if prev is None or now <= prev[0]:
            return None
        return 100.0 * (ticks - prev[1]) / self.hz / (now - prev[0])


# --------------------------------------------------------------------------
# model

class Rate:
    """Rate of a growing counter over the last RATE_WINDOW_S."""

    def __init__(self):
        self.hist = collections.deque()

    def add(self, t, v):
        if v is None:
            return
        self.hist.append((t, v))
        while len(self.hist) > 2 and t - self.hist[0][0] > RATE_WINDOW_S:
            self.hist.popleft()

    def get(self):
        if len(self.hist) < 2:
            return None
        (t0, v0), (t1, v1) = self.hist[0], self.hist[-1]
        if t1 <= t0 or v1 < v0:
            return None
        return (v1 - v0) / (t1 - t0)


class Monitor:
    def __init__(self, mr):
        self.mr = mr
        self.objects = []
        self.mcus = []
        self.mcu_link = {}          # mcu object -> "can0" / "USB" / "UART"
        self.rates = collections.defaultdict(Rate)
        self.prev = {}
        self.max_queue = collections.defaultdict(int)
        self.inval_hist = collections.defaultdict(collections.deque)
        self.events = collections.deque(maxlen=EVENTS_MAX)
        self.klippy_cpu = ProcCpu()
        self.last_objects = 0
        self.snapshot = {}
        self.error = None
        self.started = time.time()

    # ---- helpers
    def event(self, msg):
        self.events.append((time.strftime("%H:%M:%S"), msg))

    def delta(self, key, value):
        """Increase of a counter since the previous poll (0 the first time)."""
        if value is None:
            return 0
        prev = self.prev.get(key)
        self.prev[key] = value
        if prev is None or value < prev:
            return 0
        return value - prev

    def _refresh_objects(self):
        self.objects = self.mr.get("/printer/objects/list")["objects"]
        self.mcus = [o for o in self.objects if o == "mcu" or o.startswith("mcu ")]
        try:
            settings = self.mr.query(["configfile"])["configfile"]["settings"]
        except Exception:
            settings = {}
        for m in self.mcus:
            # configfile settings use lower-case section names ("mcu h36");
            # probes with their own MCU ([beacon], [cartographer]) keep the
            # serial in their own section
            name = m[4:] if m.startswith("mcu ") else m
            sec = settings.get(m.lower()) or settings.get(name.lower()) or {}
            if "canbus_uuid" in sec:
                self.mcu_link[m] = sec.get("canbus_interface", "can0")
            else:
                ser = str(sec.get("serial", ""))
                self.mcu_link[m] = "USB" if ("usb" in ser.lower() or
                                             "ttyACM" in ser) else (
                    "UART" if ser else "USB?")
        self.last_objects = time.time()

    # ---- one poll
    def poll(self):
        now = time.monotonic()
        snap = {"time": time.strftime("%H:%M:%S")}
        try:
            if not self.objects or time.time() - self.last_objects > 30:
                self._refresh_objects()
            want = list(self.mcus) + [o for o in self.objects
                                      if o.startswith("canbus_stats")]
            for o in ("webhooks", "print_stats", "virtual_sdcard",
                      "phase_correction"):
                if o in self.objects:
                    want.append(o)
            st = self.mr.query(want)
            self.error = None
        except Exception as e:
            self.error = "Moonraker: %s" % (e,)
            snap["error"] = self.error
            self.snapshot = snap
            return snap
        try:
            snap["proc"] = self.mr.get("/machine/proc_stats")
        except Exception:
            snap["proc"] = {}
        snap["klippy_cpu"] = self.klippy_cpu.sample()

        # klippy / print state
        wh = st.get("webhooks", {})
        state = wh.get("state")
        if self.prev.get("klippy_state") not in (None, state):
            self.event("klippy %s -> %s %s" % (self.prev["klippy_state"], state,
                                              wh.get("state_message", "")[:60]))
        self.prev["klippy_state"] = state
        snap["klippy"] = state
        ps = st.get("print_stats", {})
        snap["print"] = (ps.get("state"), ps.get("filename"),
                         st.get("virtual_sdcard", {}).get("progress"),
                         ps.get("print_duration"))

        # MCUs
        rows = []
        for m in self.mcus:
            ls = (st.get(m) or {}).get("last_stats") or {}
            name = m[4:] if m.startswith("mcu ") else m
            self.rates[m + ".tx"].add(now, ls.get("bytes_write"))
            self.rates[m + ".rx"].add(now, ls.get("bytes_read"))
            self.rates[m + ".retx"].add(now, ls.get("bytes_retransmit"))
            self.inval_hist[m].append((now, ls.get("bytes_invalid") or 0))
            while now - self.inval_hist[m][0][0] > 60:
                self.inval_hist[m].popleft()
            q = ls.get("ready_bytes", 0) or 0
            self.max_queue[m] = max(self.max_queue[m], q)
            retx = self.delta(m + ".retx", ls.get("bytes_retransmit"))
            inval = self.delta(m + ".inval", ls.get("bytes_invalid"))
            if retx:
                self.event("%s: retransmit +%d B" % (name, retx))
            if inval:
                self.event("%s: invalid bytes +%d" % (name, inval))
            was_q = self.prev.get(m + ".qwarn", False)
            if q > QUEUE_WARN and not was_q:
                self.event("%s: send queue %d B" % (name, q))
            self.prev[m + ".qwarn"] = q > QUEUE_WARN
            rows.append({
                "mcu": name, "link": self.mcu_link.get(m, "?"),
                "tx": self.rates[m + ".tx"].get(),
                "rx": self.rates[m + ".rx"].get(),
                "queue": q, "queue_max": self.max_queue[m],
                "upcoming": ls.get("upcoming_bytes"),
                "srtt": ls.get("srtt"), "rttvar": ls.get("rttvar"),
                "rto": ls.get("rto"),
                "retx_rate": self.rates[m + ".retx"].get(),
                "retx_total": ls.get("bytes_retransmit"),
                "invalid_total": ls.get("bytes_invalid"),
                "invalid_min": self.inval_hist[m][-1][1] - self.inval_hist[m][0][1],
                "awake": ls.get("mcu_awake"),
                "task_avg": ls.get("mcu_task_avg"),
                "adj": ls.get("adj"), "freq": ls.get("freq"),
            })
        snap["mcus"] = rows

        # Klipper canbus_stats per MCU
        cstats = []
        for o in self.objects:
            if not o.startswith("canbus_stats"):
                continue
            c = st.get(o) or {}
            name = o.split(" ", 1)[1] if " " in o else o
            for k in ("rx_error", "tx_error", "tx_retries"):
                d = self.delta(o + "." + k, c.get(k))
                if d:
                    self.event("%s: CAN %s +%d" % (name, k, d))
            bs = c.get("bus_state")
            if self.prev.get(o + ".bus") not in (None, bs):
                self.event("%s: CAN bus %s -> %s" % (name, self.prev[o + ".bus"],
                                                     bs))
            self.prev[o + ".bus"] = bs
            cstats.append(dict(c, name=name))
        snap["canbus_stats"] = cstats

        # Linux CAN interfaces
        ifs = read_can_interfaces()
        drops = read_qdisc_drops(ifs.keys())
        irows = []
        for ifn, d in sorted(ifs.items()):
            for k in ("tx_packets", "rx_packets", "tx_bytes", "rx_bytes"):
                self.rates[ifn + "." + k].add(now, d[k])
            for k in ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped",
                      "rx_over", "bus_off", "restarts", "bus_error",
                      "arb_lost"):
                dd = self.delta(ifn + "." + k, d[k])
                if dd:
                    self.event("%s: %s +%d" % (ifn, k, dd))
            qd = self.delta(ifn + ".qdrop", drops.get(ifn))
            if qd:
                self.event("%s: tx queue dropped +%d" % (ifn, qd))
            if self.prev.get(ifn + ".state") not in (None, d["state"]):
                self.event("%s: %s -> %s" % (ifn, self.prev[ifn + ".state"],
                                             d["state"]))
            self.prev[ifn + ".state"] = d["state"]
            txf = self.rates[ifn + ".tx_packets"].get()
            rxf = self.rates[ifn + ".rx_packets"].get()
            txb = self.rates[ifn + ".tx_bytes"].get()
            rxb = self.rates[ifn + ".rx_bytes"].get()
            load = None
            if d["bitrate"] and txf is not None and rxf is not None:
                frames = txf + rxf
                payload = (txb or 0) + (rxb or 0)
                avg = payload / frames if frames else 8.0
                # standard frame: 47 bits overhead + data, ~10 % stuffing
                bits = frames * (47 + 8 * avg) * 1.1
                load = 100.0 * bits / d["bitrate"]
            irows.append(dict(d, name=ifn, txf=txf, rxf=rxf, txb=txb, rxb=rxb,
                              load=load, qdrops=drops.get(ifn)))
        snap["ifaces"] = irows

        # phase_correction link guard
        pc = st.get("phase_correction")
        guards = []
        if pc:
            for name, g in sorted((pc.get("link") or {}).items()):
                ch = g.get("changes")
                d = self.delta("guard." + name, ch) if ch is not None else 0
                if d:
                    self.event("guard %s: step compression -> %.1f us" % (
                        name, g.get("error_us", 0)))
                guards.append(dict(g, name=name))
            snap["pc_enabled"] = pc.get("enabled")
        snap["guards"] = guards
        self.snapshot = snap
        return snap


# --------------------------------------------------------------------------
# rendering (plain lines + a severity per line for colour)

def fmt(v, f="%.1f", none="-"):
    return none if v is None else f % v


def kb(v):
    return "-" if v is None else "%.1f" % (v / 1000.0)


def human_b(v):
    if v is None:
        return "-"
    return "%d" % v if v < 1000 else "%.1fK" % (v / 1000.0)


def bar(frac, width=20):
    frac = max(0.0, min(1.0, frac))
    n = int(round(frac * width))
    return "[" + "#" * n + "." * (width - n) + "]"


def render(mon, width=100):
    """List of (text, level) with level 0 normal, 1 good, 2 warn, 3 bad,
    4 header."""
    s = mon.snapshot
    out = []
    add = out.append
    pr = s.get("print") or (None, None, None, None)
    head = "Klipper link monitor  %s  %s" % (mon.mr.base.split("//")[1],
                                             s.get("time", ""))
    if pr[0]:
        head += "   %s" % pr[0]
        if pr[2] is not None and pr[0] in ("printing", "paused"):
            head += " %.1f%%" % (100 * pr[2])
        if pr[1]:
            head += "  " + pr[1][:30]
    add((head, 4))
    if s.get("error"):
        add((s["error"], 3))
        return out, list(mon.events)
    proc = s.get("proc") or {}
    cpu = (proc.get("system_cpu_usage") or {}).get("cpu")
    thr = (proc.get("throttled_state") or {}).get("flags") or []
    line = "Host  CPU %s%%  temp %s C  klippy CPU %s%%  klippy: %s  throttled: %s" % (
        fmt(cpu, "%.0f"), fmt(proc.get("cpu_temp"), "%.1f"),
        fmt(s.get("klippy_cpu"), "%.0f"), s.get("klippy", "?"),
        ", ".join(thr) if thr else "no")
    add((line, 3 if thr else (2 if s.get("klippy") != "ready" else 0)))
    add(("", 0))

    add(("%-14s %-6s %8s %8s %12s %11s %9s %11s %6s %7s" % (
        "MCU", "link", "TX KB/s", "RX KB/s", "queue B(max)", "RTT ms",
        "retx B/s", "inval/min", "awake", "task us"), 4))
    for r in s.get("mcus", []):
        q = r["queue"] or 0
        lvl = 3 if q > QUEUE_BAD else 2 if q > QUEUE_WARN else 0
        if (r["retx_rate"] or 0) > 0:
            lvl = max(lvl, 2)
        rtt = "-" if r["srtt"] is None else "%.1f+-%.1f" % (
            r["srtt"] * 1000, (r["rttvar"] or 0) * 1000)
        if r["invalid_min"] > 50:
            lvl = max(lvl, 2)
        add(("%-14s %-6s %8s %8s %12s %11s %9s %11s %5s%% %7s" % (
            r["mcu"][:14], r["link"][:6], kb(r["tx"]), kb(r["rx"]),
            "%s(%s)" % (human_b(q), human_b(r["queue_max"])), rtt,
            fmt(r["retx_rate"], "%.0f"),
            "%d (%s)" % (r["invalid_min"], human_b(r["invalid_total"])),
            fmt(None if r["awake"] is None else 100 * r["awake"], "%.1f"),
            fmt(None if r["task_avg"] is None else 1e6 * r["task_avg"],
                "%.1f")), lvl))
    add(("  queue = host send queue (bytes due but not sent yet); a queue"
         " that keeps growing ends in 'Timer too close'", 0))
    add(("  inval/min = corrupt bytes from the MCU in the last minute (total"
         " since Klipper started); RTT is the host's smoothed estimate", 0))
    add(("", 0))

    ifs = s.get("ifaces") or []
    if ifs:
        add(("%-6s %-13s %6s %9s %9s %9s %-22s %s" % (
            "CAN", "state", "kbit", "TX fr/s", "RX fr/s", "TX KB/s",
            "bus load (est.)", "errors / drops"), 4))
        for d in ifs:
            load = d["load"]
            errs = ("err tx/rx %d/%d  berr %d/%d  drop %d/%d  qdrop %s  "
                    "bus-off %d  restarts %d" % (
                        d["tx_errors"], d["rx_errors"], d["berr_tx"],
                        d["berr_rx"], d["tx_dropped"], d["rx_dropped"],
                        "-" if d["qdrops"] is None else d["qdrops"],
                        d["bus_off"], d["restarts"]))
            st = d["state"] if d["state"] != "?" else d["operstate"]
            lvl = 0
            if st not in ("ERROR-ACTIVE", "UP", "up"):
                lvl = 3
            elif load is not None and load > 70:
                lvl = 2
            add(("%-6s %-13s %6s %9s %9s %9s %-22s %s" % (
                d["name"], st[:13],
                "-" if not d["bitrate"] else "%d" % (d["bitrate"] / 1000),
                fmt(d["txf"], "%.0f"), fmt(d["rxf"], "%.0f"), kb(d["txb"]),
                ("%s %3.0f%%" % (bar((load or 0) / 100.0, 14), load))
                if load is not None else "-", errs), lvl))
        add(("", 0))
    cs = s.get("canbus_stats") or []
    if cs:
        txt = "Klipper canbus_stats (MCU side): " + "  ".join(
            "%s %s rx%s/tx%s/retry%s" % (c["name"], c.get("bus_state", "?"),
                                         c.get("rx_error"), c.get("tx_error"),
                                         c.get("tx_retries")) for c in cs)
        ok = all(c.get("bus_state") in (None, "active") for c in cs)
        add((txt[:width], 0 if ok else 2))
        add(("", 0))

    gs = s.get("guards") or []
    if gs:
        add(("phase_correction link guard (correction %s)" % (
            "on" if s.get("pc_enabled") else "off"), 4))
        for g in gs:
            e = g.get("error_us") or 0
            rate, budget = g.get("rate_kbs"), g.get("budget_kbs")
            usage = ("%s %.1f/%.1f KB/s" % (bar(rate / budget, 14), rate,
                                            budget)) if budget else (
                "%.1f KB/s (no budget)" % (rate or 0))
            lvl = 1 if e <= (g.get("base_us") or 2) + 0.05 else (
                2 if e < 6 else 3)
            add(("%-8s %.1f us (base %.1f, peak %.1f, %s changes) ~%d%% kept"
                 "  %s  backlog %s (max %s)" % (
                     g["name"], e, g.get("base_us") or 0,
                     g.get("peak_us") or 0, g.get("changes", "?"),
                     kept_pct(e), usage, human_b(g.get("backlog")),
                     human_b(g.get("backlog_max"))), lvl))
        add(("", 0))

    add(("Events", 4))
    ev = list(mon.events)
    return out, ev


# --------------------------------------------------------------------------
# front ends

def run_once(mon):
    mon.poll()
    time.sleep(POLL_S * 1.5)        # second sample for rates
    mon.poll()
    lines, ev = render(mon)
    for text, _ in lines:
        print(text)
    for t, m in ev[-10:] or [("", "(none)")]:
        print("  %s %s" % (t, m))


def run_curses(mon, csv_path):
    import curses

    writer = None
    if csv_path:
        f = open(csv_path, "a", newline="")
        writer = csv.writer(f)
        if f.tell() == 0:
            writer.writerow(["time", "mcu", "link", "tx_Bps", "rx_Bps",
                             "queue", "srtt_ms", "retx_total", "invalid_total",
                             "awake", "guard_us", "guard_rate_kbs"])

    def main(scr):
        curses.curs_set(0)
        scr.nodelay(True)
        colors = {}
        if curses.has_colors():
            curses.start_color()
            try:
                curses.use_default_colors()
                bg = -1
            except curses.error:
                bg = curses.COLOR_BLACK
            for i, c in ((1, curses.COLOR_GREEN), (2, curses.COLOR_YELLOW),
                         (3, curses.COLOR_RED), (4, curses.COLOR_CYAN)):
                curses.init_pair(i, c, bg)
                colors[i] = curses.color_pair(i)
        colors[4] = colors.get(4, 0) | curses.A_BOLD
        next_poll = 0
        while True:
            now = time.monotonic()
            if now >= next_poll:
                snap = mon.poll()
                next_poll = now + POLL_S
                if writer and not snap.get("error"):
                    g = {x["name"]: x for x in snap.get("guards", [])}
                    for r in snap.get("mcus", []):
                        gg = g.get(r["mcu"], {})
                        writer.writerow([
                            snap["time"], r["mcu"], r["link"],
                            fmt(r["tx"], "%.0f", ""), fmt(r["rx"], "%.0f", ""),
                            r["queue"],
                            fmt(None if r["srtt"] is None else r["srtt"] * 1e3,
                                "%.2f", ""),
                            r["retx_total"], r["invalid_total"], r["awake"],
                            gg.get("error_us", ""), gg.get("rate_kbs", "")])
                    f.flush()
                h, w = scr.getmaxyx()
                lines, ev = render(mon, w)
                scr.erase()
                y = 0
                for text, lvl in lines:
                    if y >= h - 1:
                        break
                    try:
                        scr.addnstr(y, 0, text, w - 1, colors.get(lvl, 0))
                    except curses.error:
                        pass
                    y += 1
                room = h - 1 - y
                for t, m in (ev[-room:] if room > 0 else []):
                    lvl = 3 if any(k in m for k in (
                        "error", "invalid", "bus-off", "dropped", "->")) \
                        and "guard" not in m else 2 if (
                            "retransmit" in m or "queue" in m) else 0
                    try:
                        scr.addnstr(y, 0, "  %s %s" % (t, m), w - 1,
                                    colors.get(lvl, 0))
                    except curses.error:
                        pass
                    y += 1
                if not ev and y < h - 1:
                    scr.addnstr(y, 0, "  (none yet)", w - 1)
                try:
                    scr.addnstr(h - 1, 0, " q quit   r reset max   "
                                "rates over %.0f s, refresh %.0f s " % (
                                    RATE_WINDOW_S, POLL_S), w - 1,
                                curses.A_REVERSE)
                except curses.error:
                    pass
                scr.refresh()
            ch = scr.getch()
            if ch in (ord("q"), ord("Q")):
                return
            if ch in (ord("r"), ord("R")):
                mon.max_queue.clear()
                mon.events.clear()
                next_poll = 0
            time.sleep(0.05)

    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=7125)
    ap.add_argument("--api-key", default=None)
    ap.add_argument("--once", action="store_true",
                    help="print one snapshot and exit")
    ap.add_argument("--csv", metavar="FILE", help="append one row per MCU "
                    "per second")
    a = ap.parse_args()
    mon = Monitor(Moonraker(a.host, a.port, a.api_key))
    if a.once or not sys.stdout.isatty():
        run_once(mon)
    else:
        run_curses(mon, a.csv)


if __name__ == "__main__":
    main()
