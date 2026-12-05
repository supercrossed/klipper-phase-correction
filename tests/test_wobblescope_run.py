"""PHASE_CORRECTION_WOBBLESCOPE against a fake Wobblescope daemon (its
HTTP API on a local port, sessions written as in test_wobblescope.py)
and a fake printer: run order, the correction state of every test, the
downloads, pins and the comparison, stop, refusals and retries.

    python -m unittest discover tests
"""
import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402
import test_wobblescope as tw  # noqa: E402

HAVE = tw.np is not None and tw.have_zstd()

ws = load("wobblescope") if HAVE else None


class FakeDaemon:
    """POST /api/vibrations records a session whose motor harmonics depend
    on the printer's correction state at that moment."""

    def __init__(self, pc, folder, refuse_first=None, outcome="Complete",
                 chips=("adxl345",)):
        self.pc, self.folder = pc, folder
        self.refuse_first = refuse_first
        self.outcome = outcome
        self.chips = list(chips)
        self.sessions = {}            # id -> dict(zip, sealed_at, pinned)
        self.posts = []
        daemon = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, obj=None, raw=None):
                body = raw if raw is not None else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                daemon.get(self)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                daemon.post(self, json.loads(self.rfile.read(n) or b"{}"))

            def do_PATCH(self):
                n = int(self.headers.get("Content-Length") or 0)
                daemon.patch(self, json.loads(self.rfile.read(n) or b"{}"))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d/api" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()

    def close(self):
        self.server.shutdown()

    def get(self, h):
        p = h.path[len("/api"):]
        if p == "/status":
            return h.send(200, {"version": "0.4.4-fake"})
        if p == "/chips":
            return h.send(200, {"known": True, "current": True,
                                "chips": [{"section": c} for c in self.chips],
                                "skipped": [], "defaults": {}})
        parts = p.strip("/").split("/")
        if parts[0] == "sessions" and len(parts) >= 2:
            s = self.sessions.get(parts[1])
            if s is None or time.time() < s["sealed_at"]:
                return h.send(404, {"error": "not_found",
                                    "message": "session not found"})
            if len(parts) == 3 and parts[2] == "download":
                return h.send(200, raw=s["zip"])
            return h.send(200, {"summary": {"id": parts[1],
                                            "outcome": self.outcome},
                                "meta": {}})
        h.send(404, {"error": "not_found", "message": p})

    def post(self, h, body):
        if h.path != "/api/vibrations":
            return h.send(404, {"error": "not_found", "message": h.path})
        if self.refuse_first:
            check, self.refuse_first = self.refuse_first, None
            return h.send(409, {"error": "preflight_failed",
                                "message": "pre-flight failed",
                                "failures": [{"check": check,
                                              "message": "the toolhead is "
                                              "Printing"}]})
        sid = "s%02d" % (len(self.posts) + 1)
        self.posts.append((body, self.pc.enabled))
        path = tw.write_session(os.path.join(self.folder, sid),
                                0.2 if self.pc.enabled else 1.0,
                                as_zip=True)
        with open(path, "rb") as fh:
            self.sessions[sid] = {"zip": fh.read(),
                                  "sealed_at": time.time() + 0.3,
                                  "pinned": False}
        h.send(202, {"id": sid})

    def patch(self, h, body):
        sid = h.path.rstrip("/").split("/")[-1]
        if sid not in self.sessions:
            return h.send(404, {"error": "not_found"})
        self.sessions[sid]["pinned"] = bool(body.get("pinned"))
        h.send(200, {"id": sid, "pinned": True})


class Err(Exception):
    pass


class GCmd:
    def __init__(self, params):
        self.params = params
        self.lines = []

    def get(self, k, d=None):
        return self.params.get(k, d)

    def get_int(self, k, d, minval=None, maxval=None):
        return int(self.params.get(k, d))

    def get_float(self, k, d, above=None, minval=None):
        return float(self.params.get(k, d))

    def respond_info(self, m):
        self.lines.append(m)

    def error(self, m):
        return Err(m)


class Reactor:
    """Async callbacks run one by one in a thread of their own, like
    Klipper's reactor greenlets run them beside the worker thread."""

    def __init__(self):
        self.q = queue.Queue()
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            self.q.get()(0.0)

    def register_async_callback(self, cb):
        self.q.put(cb)

    def monotonic(self):
        return 0.0

    def pause(self, waketime):
        time.sleep(0.002)       # the G-code greenlet waiting for a thread


class Toolhead:
    def __init__(self):
        self.homed = "xyz"

    def get_status(self, t):
        return {"homed_axes": self.homed}


class Gcode:
    def __init__(self):
        self.lines = []

    def respond_info(self, m):
        self.lines.append(m)


class Printer:
    def __init__(self):
        self.reactor = Reactor()
        self.objs = {"toolhead": Toolhead(), "gcode": Gcode()}

    def get_reactor(self):
        return self.reactor

    def lookup_object(self, name, default=None):
        return self.objs.get(name, default)


class St:
    def period(self):
        return tw.PERIOD


class Pc:
    def __init__(self, results):
        self.printer = Printer()
        self.calibrating = self.progress = self.background = None
        self.enabled = True
        self.forced = False
        self.stop_request = False
        self.names = ["stepper_x", "stepper_y"]
        self.steppers = {n: St() for n in self.names}
        self.harmonics = [1, 2, 4, 8]
        self.results_dir = results
        self.progress_log = []
        self.switches = []
        self.last_run = None

    def check_not_printing(self, g):
        pass

    printing = False

    def is_printing(self):
        return self.printing

    def check_profile(self):
        pass

    def admitted(self, n):
        return True

    def is_active(self, n):
        return self.enabled

    def set_enabled(self, on):
        self.enabled = bool(on)
        self.switches.append(self.enabled)

    def set_progress(self, **kw):
        self.progress = dict(kw) if kw else None
        self.progress_log.append(kw)

    def accel_status(self):
        return {"stepper_x": {"chip": "adxl345"}}

    def meta(self):
        return {"kinematics": "corexy"}


@unittest.skipUnless(HAVE, "numpy and zstd needed")
class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pc = Pc(os.path.join(self.tmp, "results"))
        ws.POLL_S = 0.1
        ws.START_RETRY_S = 5.0

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def daemon(self, **kw):
        d = FakeDaemon(self.pc, os.path.join(self.tmp, "ws"), **kw)
        self.addCleanup(d.close)
        return d

    def start(self, d, **params):
        p = dict(URL=d.url, PAIRS=1, WARMUP=1)
        p.update(params)
        g = GCmd(p)
        c = ws.WobblescopeComparison(self.pc, g)
        c.run()
        return c, g

    def wait(self, c):
        if c.thread is not None:
            c.thread.join(120)
            self.assertFalse(c.thread.is_alive(), "worker did not end")
        # done() runs in the reactor after the worker's last call
        for _ in range(50):
            if self.pc.background is None:
                break
            time.sleep(0.05)

    def test_full_run(self):
        d = self.daemon(refuse_first="toolhead_idle")
        self.pc.enabled = False         # restored at the end
        c, g = self.start(d)
        self.assertIs(self.pc.background, c)
        self.wait(c)
        self.assertEqual([on for _, on in d.posts], [True, False, True])
        self.assertTrue(all(s["pinned"] for s in d.sessions.values()))
        self.assertEqual(d.posts[0][0]["chips"], ["adxl345"])
        self.assertEqual(d.posts[0][0]["max_speed"], 200.0)
        self.assertNotIn("angular_step", d.posts[0][0])
        self.assertFalse(self.pc.enabled)
        self.assertIsNone(self.pc.background)
        self.assertTrue(self.pc.last_run["ok"], self.pc.last_run)
        self.assertEqual(self.pc.last_run["mode"], "wobblescope")
        base = os.path.join(self.pc.results_dir, "wobblescope-" + c.session)
        with open(base + ".json") as fh:
            man = json.load(fh)
        self.assertEqual([r["arm"] for r in man["runs"]],
                         ["warm", "off", "on"])
        self.assertTrue(all(len(r["sha256"]) == 64 for r in man["runs"]))
        with open(base + "-compare.json") as fh:
            rep = json.load(fh)
        self.assertEqual(rep["source"], "Wobblescope")
        self.assertAlmostEqual(rep["summary"]["cruise_harm"]["change"],
                               -0.96, delta=0.03)
        said = " ".join(self.pc.printer.objs["gcode"].lines)
        self.assertIn("motor harmonics -96 %", said)
        self.assertEqual(self.pc.last_run["report"],
                         "wobblescope-%s-compare.json" % c.session)
        # temporary downloads removed
        self.assertFalse([f for f in os.listdir(tempfile.gettempdir())
                          if f.startswith("phase_correction-wobblescope-")
                          and c.session in f])

    def test_angular_step_and_chip(self):
        d = self.daemon(chips=("adxl345", "adxl345 bed"))
        c, g = self.start(d, PAIRS=1, WARMUP=0, ANGULAR_STEP=45,
                          CHIP="adxl345 bed")
        self.wait(c)
        self.assertEqual(d.posts[0][0]["angular_step"], 45.0)
        self.assertEqual(d.posts[0][0]["chips"], ["adxl345 bed"])

    def test_stop_after_running_test(self):
        d = self.daemon()
        c, g = self.start(d, PAIRS=2)
        self.pc.stop_request = True      # as POST .../stop does
        self.wait(c)
        self.assertEqual(len(d.posts), 1)       # the warm-up only
        self.assertTrue(self.pc.last_run["stopped"])
        self.assertFalse(self.pc.stop_request)

    def test_failed_test(self):
        d = self.daemon(outcome="Failed")
        c, g = self.start(d)
        self.wait(c)
        self.assertFalse(self.pc.last_run["ok"])
        self.assertIn("ended failed", self.pc.last_run["error"])
        self.assertTrue(self.pc.enabled)

    def test_probe(self):
        d = self.daemon()
        p = ws.probe(d.url)
        self.assertEqual((p["ok"], p["why"]), (True, None))
        p = ws.probe("http://127.0.0.1:9/api", timeout=0.5)
        self.assertFalse(p["ok"])
        self.assertIn("cannot reach Wobblescope", p["why"])

    def test_estimate_only(self):
        d = self.daemon()
        self.pc.printer.objs["toolhead"].homed = ""     # moves nothing
        c, g = self.start(d, ESTIMATE=1)
        self.assertIsNone(c.thread)
        self.assertIsNone(self.pc.background)
        self.assertIn("min in all", g.lines[0])
        self.assertEqual(d.posts, [])

    def test_refusals(self):
        d = self.daemon()
        self.pc.printer.objs["toolhead"].homed = "xy"
        with self.assertRaisesRegex(Err, "not homed: Z"):
            self.start(d)
        self.pc.printer.objs["toolhead"].homed = "xyz"
        with self.assertRaisesRegex(Err, "not one of Wobblescope's chips"):
            self.start(d, CHIP="lis2dw")
        with self.assertRaisesRegex(Err, "ANGULAR_STEP"):
            self.start(d, ANGULAR_STEP=30)
        with self.assertRaisesRegex(Err, "cannot reach Wobblescope"):
            g = GCmd(dict(URL="http://127.0.0.1:9/api"))
            ws.WobblescopeComparison(self.pc, g).run()
        self.pc.background = object()
        with self.assertRaisesRegex(Err, "already running"):
            self.start(d)
        self.assertEqual(d.posts, [])

    def test_retry_gives_up_on_other_checks(self):
        d = self.daemon(refuse_first="homed")
        c, g = self.start(d)
        self.wait(c)
        self.assertFalse(self.pc.last_run["ok"])
        self.assertIn("refused the test (409)", self.pc.last_run["error"])
        self.assertEqual(d.posts, [])


class Pure(unittest.TestCase):
    @unittest.skipUnless(HAVE, "numpy and zstd needed")
    def test_request_and_args(self):
        p = {k: d for k, _, d in ws.PARAMS}
        b = ws.request_body(p, ["adxl345"], 0.0)
        self.assertEqual(set(b), {"min_speed", "max_speed", "speed_increment",
                                  "size", "z_height", "accel", "travel_speed",
                                  "chips"})
        runs = [{"arm": "warm", "zip": "/t/0.zip"},
                {"arm": "off", "zip": "/t/1.zip"},
                {"arm": "on", "zip": "/t/2.zip"}]
        a = ws.compare_args(runs, "/o/x", 0.8, "adxl345 bed", "black2")
        self.assertIn("off:/t/1.zip", a)
        self.assertNotIn("warm:/t/0.zip", a)
        self.assertEqual(a[a.index("--chip") + 1], "adxl345 bed")
        self.assertAlmostEqual(ws.run_seconds(
            {"MAX_SPEED": 200, "SPEED_INCREMENT": 2, "SIZE": 100,
             "ACCEL": 3000}, 45.0) / ws.run_seconds(
            {"MAX_SPEED": 200, "SPEED_INCREMENT": 2, "SIZE": 100,
             "ACCEL": 3000}, 0.0), 2.0)



@unittest.skipIf(not HAVE, "numpy needed")
class ApiUrl(unittest.TestCase):
    def test_only_http(self):
        # audit #17: urllib also opens file:, ftp: and data: URLs
        for bad in ("file:///etc/passwd", "ftp://host/x", "data:,x",
                    "127.0.0.1:7140/api", "http://"):
            with self.assertRaises(ws.WobblescopeError):
                ws.Api(bad)
        ws.Api("http://127.0.0.1:7140/api")
        ws.Api("https://scope.local/api")


@unittest.skipIf(not HAVE, "numpy needed")
class Background(unittest.TestCase):
    """Audit #6: the background comparison switches the correction only at
    a standstill without a print, and a reactor call it gave up on does
    nothing when Klipper gets to it later."""

    def comparison(self):
        c = ws.WobblescopeComparison.__new__(ws.WobblescopeComparison)
        c.abort_reason = None
        c.reactor = None
        return c

    def test_cancelled_call_does_nothing(self):
        c = self.comparison()
        queued = []

        class Slow:
            def register_async_callback(self, cb):
                queued.append(cb)       # Klipper busy: runs it later
        c.reactor = Slow()
        ran = []
        with self.assertRaises(ws.WobblescopeError):
            c.in_reactor(lambda: ran.append(1), timeout=0.6)
        queued[0](0.0)
        self.assertEqual(ran, [])

    def test_no_switch_while_printing(self):
        c = self.comparison()
        c.pc = Pc(tempfile.mkdtemp())
        c.pc.printing = True
        c.gcode = Gcode()
        with self.assertRaises(ws.WobblescopeError):
            c.prepare(0, "on")


@unittest.skipIf(not HAVE, "numpy needed")
class OffReactor(unittest.TestCase):
    def test_request_runs_while_reactor_pauses(self):
        # audit #16: the HTTP request runs in a thread; the caller's
        # greenlet pauses in the reactor until it ends
        pauses = []

        class Reactor:
            def monotonic(self):
                return time.time()

            def pause(self, t):
                pauses.append(t)
                time.sleep(0.005)

        def slow(x):
            time.sleep(0.1)
            return x * 2
        self.assertEqual(ws.off_reactor(Reactor(), slow, 21), 42)
        self.assertGreater(len(pauses), 3)

        def bad():
            raise ws.WobblescopeError("down")
        with self.assertRaises(ws.WobblescopeError):
            ws.off_reactor(Reactor(), bad)

    def test_speed_steps_bounded(self):
        st = load("shaketune")
        p = dict(st.PARAMS)
        self.assertEqual(st.check_steps(p),
                         int((p["MAX_SPEED"] - st.MIN_SPEED)
                             / p["SPEED_INCREMENT"] + 1e-9) + 1)
        p.update(MAX_SPEED=1e9, SPEED_INCREMENT=1e-3)
        with self.assertRaises(ValueError):
            st.run_seconds(p)

if __name__ == "__main__":
    unittest.main()
