"""Motor groups (AWD): detection, frames, profile and refit.

    python -m unittest discover tests
"""
import cmath
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _pc import load  # noqa: E402

profiles, _, groups, tables = load("profiles", "models", "groups", "tables")

COREXY_AWD = {"stepper_x": (1.0, 1.0, 0.0), "stepper_x1": (1.0, 1.0, 0.0),
              "stepper_y": (1.0, -1.0, 0.0), "stepper_y1": (1.0, -1.0, 0.0),
              "stepper_z": (0.0, 0.0, 1.0)}


class FakeStepper:
    def __init__(self, name, row, trapq=True):
        self.name, self.row, self.trapq = name, row, trapq

    def get_name(self):
        return self.name

    def get_trapq(self):
        return object() if self.trapq else None

    def calc_position_from_coord(self, c):
        return sum(a * b for a, b in zip(self.row, c))


class Detect(unittest.TestCase):
    def test_kin_rows(self):
        st = [FakeStepper(n, r) for n, r in COREXY_AWD.items()]
        st.append(FakeStepper("dual_carriage", (1.0, 0.0, 0.0), trapq=False))
        rows = groups.kin_rows(st, [150.0, 150.0, 10.0])
        self.assertEqual(sorted(rows), sorted(COREXY_AWD))
        self.assertEqual(rows["stepper_x1"], (1.0, 1.0, 0.0))

    def test_corexy_awd(self):
        self.assertEqual(groups.detect(COREXY_AWD),
                         [["stepper_x", "stepper_x1"],
                          ["stepper_y", "stepper_y1"]])

    def test_idex_copy_mode_not_grouped(self):
        rows = {"stepper_x": (1.0, 0.0, 0.0),
                "dual_carriage": (1.0, 0.0, 0.0),
                "stepper_y": (0.0, 1.0, 0.0)}
        self.assertEqual(groups.detect(rows), [])

    def test_dual_y_cartesian(self):
        rows = {"stepper_x": (1.0, 0.0, 0.0), "stepper_y": (0.0, 1.0, 0.0),
                "stepper_y1": (0.0, 1.0, 0.0)}
        self.assertEqual(groups.detect(rows), [["stepper_y", "stepper_y1"]])

    def test_same_rail_other_row(self):
        # hybrid CoreXY: stepper_x1 of another rail row is not a partner
        rows = {"stepper_x": (1.0, 1.0, 0.0), "stepper_x1": (1.0, 0.0, 0.0)}
        self.assertEqual(groups.detect(rows), [])

    def test_resolve_all_configured(self):
        names = ["stepper_x", "stepper_y", "stepper_x1", "stepper_y1"]
        g, partners = groups.resolve(names, "auto", COREXY_AWD)
        self.assertEqual(g, [["stepper_x", "stepper_x1"],
                             ["stepper_y", "stepper_y1"]])
        self.assertEqual(partners, {})

    def test_resolve_leader_is_first_configured(self):
        names = ["stepper_x1", "stepper_x"]
        g, _ = groups.resolve(names, "auto", COREXY_AWD)
        self.assertEqual(g, [["stepper_x1", "stepper_x"]])

    def test_resolve_partner_not_configured(self):
        g, partners = groups.resolve(["stepper_x", "stepper_y"], "auto",
                                     COREXY_AWD)
        self.assertEqual(g, [["stepper_x"], ["stepper_y"]])
        self.assertEqual(partners, {"stepper_x": ["stepper_x1"],
                                    "stepper_y": ["stepper_y1"]})

    def test_resolve_none(self):
        names = ["stepper_x", "stepper_x1"]
        g, partners = groups.resolve(names, "none", COREXY_AWD)
        self.assertEqual(g, [["stepper_x"], ["stepper_x1"]])
        self.assertEqual(partners, {})

    def test_explicit(self):
        setting = groups.parse("stepper_y+stepper_y1")
        g, _ = groups.resolve(["stepper_x", "stepper_y", "stepper_y1"],
                              setting, COREXY_AWD)
        self.assertEqual(g, [["stepper_x"], ["stepper_y", "stepper_y1"]])

    def test_explicit_errors(self):
        for bad in ("stepper_x", "stepper_x+stepper_x1, stepper_x+stepper_y",
                    ","):
            with self.assertRaises(groups.GroupError):
                groups.parse(bad)
        with self.assertRaises(groups.GroupError):
            groups.resolve(["stepper_x", "stepper_y"],
                           groups.parse("stepper_x+stepper_y"), COREXY_AWD)
        with self.assertRaises(groups.GroupError):
            groups.resolve(["stepper_x"], groups.parse("stepper_x+stepper_q"),
                           COREXY_AWD)

    def test_parse_keywords(self):
        self.assertEqual(groups.parse(None), "auto")
        self.assertEqual(groups.parse(" None "), "none")


def shift(mag, phase, h, angle):
    return mag * math.sin(h * angle + phase)


class Frames(unittest.TestCase):
    """A leader-frame member must shift its commanded position exactly as
    the leader does, at every position: the angles are related by
    angle_m = angle_l + delta (same dir) or kappa - angle_l (opposite)."""

    def check_leader_frame(self, rel, off):
        for h in (1, 2, 4, 8):
            for phase in (-2.0, 0.3, 2.9):
                pm = groups.member_phase(phase, h, "leader", rel, off)
                for k in range(24):
                    al = 0.37 * k
                    am = al + off if rel > 0 else off - al
                    self.assertAlmostEqual(shift(0.02, phase, h, al),
                                           shift(0.02, pm, h, am), 12)

    def test_leader_frame_same_dir(self):
        self.check_leader_frame(1, 0.8)

    def test_leader_frame_opposite_dir(self):
        self.check_leader_frame(-1, 2.3)

    def test_own_frame_unchanged(self):
        t = {1: {4: [(10.0, 0.01, 0.5)]}, 0: {4: []}}
        self.assertEqual(groups.member_tables(t, "own", 1, 1.0), t)

    def test_const_matches_phase(self):
        c = cmath.rect(0.013, 0.7)
        for rel in (1, -1):
            m = groups.member_const(c, 4, "leader", rel, 1.9)
            self.assertAlmostEqual(abs(m), abs(c), 12)
            self.assertAlmostEqual(
                cmath.phase(m), (groups.member_phase(0.7, 4, "leader", rel,
                                                     1.9) + math.pi)
                % (2 * math.pi) - math.pi, 12)

    def test_tables_wrapped(self):
        t = {1: {1: [(10.0, 0.01, 3.0)]}}
        out = groups.member_tables(t, "leader", -1, 0.0)
        v, m, p = out[1][1][0]
        self.assertTrue(-math.pi <= p < math.pi)
        self.assertAlmostEqual(math.sin(p), math.sin(math.pi - 3.0), 12)

    def interp(self, pts, v):
        # what phase_sk.c does: linear in magnitude and phase
        for (v0, m0, p0), (v1, m1, p1) in zip(pts, pts[1:]):
            if v0 <= v <= v1:
                u = (v - v0) / (v1 - v0)
                return cmath.rect(m0 + u * (m1 - m0), p0 + u * (p1 - p0))
        raise ValueError(v)

    def test_interpolation_between_speeds(self):
        # leader phases -0.1 .. +0.1 (continuous); an opposite-sense member
        # (rel -1) maps them to pi+0.1 .. pi-0.1, i.e. across +-pi.  Between
        # the knots the member must apply the leader's correction mapped,
        # never the opposite (audit finding: per-point wrapping gave ~0
        # phase at the midpoint instead of ~pi).
        for rel, offset in ((-1, 0.0), (-1, 0.37), (1, 3.1), (1, -2.9)):
            for h in (1, 2, 4, 8):
                lead = [(10.0, 0.01, -0.1), (20.0, 0.012, 0.1),
                        (40.0, 0.008, 0.45), (80.0, 0.004, -0.3)]
                out = groups.member_tables({1: {h: lead}}, "leader", rel,
                                           offset)[1][h]
                for v in (10.0, 12.5, 15.0, 17.5, 20.0, 30.0, 60.0, 80.0):
                    lc = self.interp(lead, v)
                    # leader phases are continuous, so interpolating the
                    # mapped phases equals mapping the interpolated one
                    want = cmath.rect(abs(lc), groups.member_phase(
                        self.lead_phase(lead, v), h, "leader", rel, offset))
                    got = self.interp(out, v)
                    self.assertLess(abs(got - want), 1e-12, (rel, offset, h, v))

    def test_old_profile_unwrapped_on_load(self):
        # a member table written by 0.12 (each point wrapped) reads back
        # as the continuous one 0.13 writes
        lead = [(10.0, 0.01, -0.1), (20.0, 0.012, 0.1), (40.0, 0.008, 0.45)]
        new = groups.member_tables({1: {1: lead}}, "leader", -1, 0.0)[1][1]
        old = [(v, m, (p + math.pi) % (2 * math.pi) - math.pi)
               for v, m, p in new]
        self.assertNotEqual([p for _, _, p in old], [p for _, _, p in new])
        got = profiles.validate_points([list(p) for p in old])
        for (v, m, p), (v2, m2, p2) in zip(got, new):
            self.assertAlmostEqual(math.cos(p - p2), 1.0, 12)
            self.assertAlmostEqual(p - got[0][2], p2 - new[0][2], 12)
        # continuous tables are unchanged
        self.assertEqual(profiles.validate_points([list(p) for p in lead]),
                         lead)

    def lead_phase(self, pts, v):
        for (v0, _, p0), (v1, _, p1) in zip(pts, pts[1:]):
            if v0 <= v <= v1:
                return p0 + (v - v0) / (v1 - v0) * (p1 - p0)

    def test_offsets(self):
        self.assertAlmostEqual(groups.offset_of(1.0, 1.5, 1), 0.5)
        self.assertAlmostEqual(groups.offset_of(1.0, 1.5, -1), 2.5)
        self.assertAlmostEqual(groups.offset_change(0.01, 2 * math.pi - 0.01),
                               0.02)
        self.assertEqual(groups.frame_of(1, 1), "own")
        self.assertEqual(groups.frame_of(1, -1), "leader")


HS = [1, 2, 4, 8]
GROUP = {"members": ["stepper_x", "stepper_x1"], "leader": "stepper_x",
         "frame": "own", "rel": 1, "offset": 0.25}


class Profile(unittest.TestCase):
    def tables(self):
        t = profiles.empty_tables(HS)
        t[1][4] = [(10.0, 0.01, 0.5), (100.0, 0.005, 0.4)]
        return t

    def test_round_trip(self):
        prov = {"fingerprint": {"phases": 1024}, "calibrated": "x",
                "group": GROUP}
        data = profiles.build(["stepper_x"], HS, {"stepper_x": self.tables()},
                              {"stepper_x": prov})
        self.assertEqual(data["steppers"]["stepper_x"]["group"], GROUP)
        parsed, _ = profiles.parse(data, ["stepper_x"], HS)
        self.assertEqual(parsed["stepper_x"]["group"], GROUP)

    def test_old_profile_has_no_group(self):
        data = profiles.build(["stepper_x"], HS, {"stepper_x": self.tables()},
                              {"stepper_x": {"fingerprint": {"a": 1}}})
        parsed, _ = profiles.parse(data, ["stepper_x"], HS)
        self.assertIsNone(parsed["stepper_x"]["group"])

    def test_bad_group(self):
        for bad in ({"members": ["a"], "leader": "a", "frame": "own",
                     "rel": 1},
                    dict(GROUP, frame="sideways"), dict(GROUP, rel=0),
                    dict(GROUP, leader="stepper_q"),
                    dict(GROUP, offset=float("nan")), "x"):
            data = profiles.build(["stepper_x"], HS,
                                  {"stepper_x": self.tables()},
                                  {"stepper_x": {"group": bad}})
            with self.assertRaises(profiles.ProfileError):
                profiles.parse(data, ["stepper_x"], HS)


def report_row(stepper, v, d, h, c, ok=True):
    return {"stepper": stepper, "speed": v, "dir": d, "h": h,
            "c": [c.real, c.imag], "G": [50.0, 0.0], "noise": 1e-3,
            "ok": ok}


class Refit(unittest.TestCase):
    def report(self):
        rows = [report_row("stepper_x", v, s, 4, cmath.rect(0.01, 0.6))
                for v in (20.0, 60.0) for s in (1, -1)]
        return {"type": "calibration", "schema": 3, "session": "s",
                "harmonics": [4], "meta": {"time": "t"},
                "steppers": {"stepper_x": {
                    "members": ["stepper_x", "stepper_x1"],
                    "member_frames": {"stepper_x1": {
                        "members": ["stepper_x", "stepper_x1"],
                        "leader": "stepper_x", "frame": "leader",
                        "rel": -1, "offset": 1.2}},
                    "speeds": [20.0, 60.0],
                    "fingerprints": {"stepper_x": {"phases": 1024},
                                     "stepper_x1": {"phases": 1024}},
                    "report": rows}}}

    def test_group_refit(self):
        store = tables.TableStore(["stepper_x", "stepper_x1"], HS)
        out, _ = tables.refit(store, self.report(), "table",
                              ["stepper_x", "stepper_x1"])
        self.assertEqual(sorted(out), ["stepper_x", "stepper_x1"])
        (tl, pl), (tm, pm) = out["stepper_x"], out["stepper_x1"]
        self.assertEqual(pl["group"]["frame"], "own")
        self.assertEqual(pm["group"]["frame"], "leader")
        self.assertEqual(pm["fingerprint"], {"phases": 1024})
        for d in (0, 1):
            for (v1, m1, p1), (v2, m2, p2) in zip(tl[d][4], tm[d][4]):
                self.assertEqual(v1, v2)
                self.assertAlmostEqual(m1, m2)
                self.assertAlmostEqual(math.sin(p2), math.sin(
                    groups.member_phase(p1, 4, "leader", -1, 1.2)), 9)

    def test_member_alone(self):
        store = tables.TableStore(["stepper_x1"], HS)
        out, _ = tables.refit(store, self.report(), "table", ["stepper_x1"])
        self.assertEqual(list(out), ["stepper_x1"])


if __name__ == "__main__":
    unittest.main()


def _tabs(pts_by_h):
    """{h: [(speed, mag_mm, phase)]} for both directions."""
    return {d: {h: list(p) for h, p in pts_by_h.items()} for d in (0, 1)}


class OffsetChange(unittest.TestCase):
    """A joint / leader-frame member whose angle offset to its leader
    changed (#7: a driver restarted after a power cycle): weighed against
    the tables instead of switching the group off at any change."""

    # a Y pair like #7's: H2 dominant and in phase in the pair (rel -1),
    # the member carries about half of it
    LEAD = _tabs({1: [(30, 0.010, 0.3)], 2: [(30, 0.027, 1.0)],
                  4: [(30, 0.006, -0.4)], 8: [(30, 0.004, 2.0)]})
    MEMB = _tabs({1: [(30, 0.002, 0.1)], 2: [(30, 0.035, 1.85)],
                  4: [(30, 0.003, 0.9)], 8: [(30, 0.001, 0.5)]})

    def brute(self, rel, offset, change):
        # the pair's shift over one leader cycle, before and after
        num = den = 0.0
        for d in (0, 1):
            for h in self.LEAD[d]:
                (_, ml, pl), = self.LEAD[d][h]
                (_, mm, pm), = self.MEMB[d][h]
                for i in range(720):
                    th = 2 * math.pi * i / 720
                    for k, acc in ((offset, "den"), (offset + change, "num")):
                        am = th + k if rel > 0 else k - th
                        s = ml * math.sin(h * th + pl) + mm * math.sin(
                            h * am + pm)
                        if acc == "den":
                            s0 = s
                            den += s * s
                        else:
                            num += (s - s0) ** 2
        return math.sqrt(num / den)

    def test_effect_matches_the_shift_it_moves(self):
        for rel in (1, -1):
            for change in (0.05, 0.098, -0.3):
                got = groups.offset_effect(self.LEAD, self.MEMB, rel, 0.147,
                                           abs(change))
                self.assertAlmostEqual(got, self.brute(rel, 0.147, change),
                                       places=6)

    def test_no_change_no_effect(self):
        self.assertEqual(groups.offset_effect(self.LEAD, self.MEMB, -1, 0.1,
                                              0.0), 0.0)
        self.assertIsNone(groups.offset_effect(
            _tabs({2: [(30, 0.0, 0.0)]}), _tabs({2: [(30, 0.0, 0.0)]}), 1,
            0.0, 0.1))
        # a point only the member has moves whole (audit: a harmonic or
        # speed only the member corrects was skipped)
        self.assertAlmostEqual(groups.offset_effect(
            _tabs({2: [(30, 0.01, 0.0)]}), _tabs({2: [(40, 0.01, 0.0)]}), 1,
            0.0, 0.1), 2.0 * math.sin(0.1), places=9)
        self.assertAlmostEqual(groups.offset_effect(
            _tabs({}), _tabs({4: [(40, 0.02, 0.3)]}), -1, 0.0, 0.35),
            2.0 * math.sin(4 * 0.35 / 2.0), places=9)

    def test_verdict(self):
        v = groups.offset_verdict
        # within OFFSET_TOL: nothing to say
        self.assertEqual(v("stepper_y", self.LEAD, self.MEMB, -1, 0.147,
                           0.147 + groups.OFFSET_TOL / 2)[0], None)
        # #7: 2 microsteps at 32 (0.098 rad): stays on, with a note
        kind, text = v("stepper_y", self.LEAD, self.MEMB, -1, 0.147, 0.049)
        self.assertEqual(kind, "note")
        self.assertIn("stays on", text)
        self.assertIn("ADOPT=1", text)
        # a quarter of a cycle: off
        kind, text = v("stepper_y", self.LEAD, self.MEMB, -1, 0.147,
                       0.147 + math.pi / 2)
        self.assertEqual(kind, "problem")
        self.assertIn("recalibrate", text)
        # wraps around 2 pi like offset_change
        self.assertEqual(v("stepper_y", self.LEAD, self.MEMB, 1, 0.01,
                           2 * math.pi - 0.01)[0], None)

    def test_adopt_keeps_the_new_offset(self):
        store = tables.TableStore(["stepper_x1"], HS)
        store.provenance["stepper_x1"] = {
            "group": dict(GROUP, frame="joint", rel=-1, offset=0.147)}
        store.adopt("stepper_x1", {"fp": 1}, "now", 0.0491234)
        prov = store.provenance["stepper_x1"]
        self.assertEqual(prov["group"]["offset"], 0.049123)
        self.assertEqual(prov["fingerprint"], {"fp": 1})
        store.adopt("stepper_x1", {"fp": 2}, "later")      # no offset: kept
        self.assertEqual(store.provenance["stepper_x1"]["group"]["offset"],
                         0.049123)
