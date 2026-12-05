# IDEX (Klipper [dual_carriage]): the carriage mode each motor group is
# measured in, where the carriages wait meanwhile, and the way there.
#
# A motor can only be calibrated while it turns alone.  On a hybrid IDEX
# (generic_cartesian: a = x-y, b = u+y, y) that needs a different carriage
# mode per motor: a with x PRIMARY, b with u PRIMARY, the Y motors with x
# and u in MIRROR (a diagonal move keeps both a and b still).  The calibration
# looks for the first mode in which the motor moves alone (Runner), parks the
# other carriage at its outer end (or, for MIRROR, places both so that the
# strokes keep the safe distance) and restores the saved carriage state
# at the end.  Klipper's own range check (SET_DUAL_CARRIAGE) stays the
# backstop against collisions.
#
# A joint calibration / move verification (JOINT=1, VERIFY MOVES=1) can
# instead run with CARRIAGES=COPY: both carriages move together, so on a
# hybrid IDEX a = x-y, b = x+y (u follows x) and y turn like the four motors
# of a hybrid CoreXY with mirrored X motors (issue #7).
#
# The pure parts (candidates, layout, move order) need no klippy; Idex
# talks to Klipper's dual_carriage module.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import itertools

PRIMARY, MIRROR, COPY = "PRIMARY", "MIRROR", "COPY"
STATE = "phase_correction"
SAFE_EXTRA = 2.0       # mm more than safe_distance between the carriages
EPS = 1e-6


class IdexError(ValueError):
    pass


class Carriage:
    def __init__(self, name, axis, lo, hi, safe, pos, mode):
        self.name, self.axis = name, axis
        self.lo, self.hi = float(lo), float(hi)
        self.safe = float(safe or 0.0)
        self.pos = float(pos)
        self.mode = mode

    def __repr__(self):
        return "Carriage(%s)" % self.name


def pairs(carriages):
    """[(active, other)] per axis with two carriages; the active one is the
    current PRIMARY (else the first).  More than two on one axis is not
    supported."""
    out = []
    for axis in sorted(set(c.axis for c in carriages)):
        cs = [c for c in carriages if c.axis == axis]
        if len(cs) == 1:
            continue
        if len(cs) > 2:
            raise IdexError("more than two carriages on one axis")
        a, b = cs
        if b.mode == PRIMARY and a.mode != PRIMARY:
            a, b = b, a
        out.append((a, b))
    return out


def options(active, other):
    """Modes of one carriage pair, cheapest first: (mode, primary, dual)."""
    return [(PRIMARY, active, None), (PRIMARY, other, None),
            (MIRROR, active, other), (MIRROR, other, active)]


def cost(choice):
    mode, primary, _ = choice
    return 2 if mode == MIRROR else (0 if primary.mode == PRIMARY else 1)


def candidates(prs):
    """Every combination of the pairs' modes, the fewest changes first."""
    combos = list(itertools.product(*[options(a, b) for a, b in prs]))
    combos.sort(key=lambda s: sum(cost(c) for c in s))
    return combos


def copy_setup(prs, order=None):
    """Every pair in COPY: the first carriage of the config (order: names
    in config order) PRIMARY, the other one following it at a fixed
    distance - whichever was active.  Older Klipper refuses COPY for the
    first carriage."""
    out = []
    for a, b in prs:
        if order and b.name in order and a.name in order and \
                order.index(b.name) < order.index(a.name):
            a, b = b, a
        out.append((COPY, a, b))
    return out


def label(setup):
    """'x PRIMARY' / 'x PRIMARY + u MIRROR' / 'x PRIMARY + u COPY' (pairs
    joined with ', ')."""
    return ", ".join(
        "%s PRIMARY" % p.name if mode == PRIMARY
        else "%s PRIMARY + %s %s" % (p.name, d.name, mode)
        for mode, p, d in setup)


def high_low(a, b):
    """(high, low): the carriages cannot pass each other, so the one at the
    larger position is the high one for good."""
    return (a, b) if a.pos >= b.pos else (b, a)


def layout(choice, other, center, margin):
    """Where the carriages of one pair stand while a motor is measured in
    mode 'choice', the toolhead centre on that axis and its (lo, hi) range.
    The range already includes 'margin' on both sides (the stroke planner
    subtracts it again).  -> ({name: position}, centre, (lo, hi))"""
    mode, c, d = choice
    if mode == PRIMARY:
        d = other
        hi_c, lo_c = high_low(c, d)
        if hi_c is d:        # the other carriage waits at the high end
            park = d.hi
            lo, hi = c.lo, min(c.hi, park - d.safe - SAFE_EXTRA)
        else:
            park = d.lo
            lo, hi = max(c.lo, park + d.safe + SAFE_EXTRA), c.hi
        if hi - lo < 2.0 * margin + EPS:
            raise IdexError("carriage %s: no room next to the parked %s"
                            % (c.name, d.name))
        x = center if lo + margin <= center <= hi - margin \
            else (lo + hi) / 2.0
        return {c.name: x, d.name: park}, x, (lo, hi)
    if mode == COPY:
        # d follows c at the smallest safe distance, on its own side
        g = max(c.safe, d.safe) + SAFE_EXTRA
        if high_low(c, d)[0] is c:
            g = -g
        lo, hi = max(c.lo, d.lo - g), min(c.hi, d.hi - g)
        if hi - lo < 2.0 * margin + EPS:
            raise IdexError("carriages %s and %s: no room for COPY moves"
                            % (c.name, d.name))
        x = center if lo + margin <= center <= hi - margin \
            else (lo + hi) / 2.0
        return {c.name: x, d.name: x + g}, x, (lo, hi)
    # MIRROR: c moves +L while d moves -L; the gap shrinks by 2L
    s = max(c.safe, d.safe) + SAFE_EXTRA
    c_high = high_low(c, d)[0] is c
    if c_high:
        span = (c.hi - margin) - (d.lo + margin)
    else:
        span = (d.hi - margin) - (c.lo + margin)
    half = min((span - s) / 4.0, (c.hi - c.lo) / 2.0 - margin,
               (d.hi - d.lo) / 2.0 - margin)
    if half <= EPS:
        raise IdexError("carriages %s and %s: no room for MIRROR moves"
                        % (c.name, d.name))
    if c_high:
        xc, xd = c.hi - margin - half, d.lo + margin + half
    else:
        xc, xd = c.lo + margin + half, d.hi - margin - half
    return {c.name: xc, d.name: xd}, xc, (xc - half - margin,
                                           xc + half + margin)


def move_order(a, b, targets):
    """Order of the single-carriage moves of one pair to 'targets' that
    keeps the safe distance all the way (one of the two orders always
    does, as start and end are both safe)."""
    h, lo = high_low(a, b)
    s = max(a.safe, b.safe)
    if h.pos - targets[lo.name] >= s - EPS:
        return [lo, h]
    return [h, lo]


class _IndexedRail:
    """Kalico / older Klipper: DualCarriages.dc = (rail_0, rail_1), the
    carriages addressed by index (SET_DUAL_CARRIAGE CARRIAGE=0|1), one
    safe_dist for the module - seen like Klipper's dc_rails entries."""

    def __init__(self, dcr, module):
        self._dcr, self._module = dcr, module
        self.rail = dcr.get_rail()
        self.axis = dcr.axis

    @property
    def mode(self):
        return self._dcr.mode

    @property
    def safe_dist(self):
        return getattr(self._module, "safe_dist", None)

    def get_axis_position(self, pos):
        return self._dcr.get_axis_position(pos)


def dc_rails(dc):
    """{carriage name: rail} of a dual_carriage module (None: unknown API).
    Klipper: dc_rails by name; Kalico / older Klipper: by index."""
    rails = getattr(dc, "dc_rails", None)
    if rails:
        return rails
    legacy = getattr(dc, "dc", None)
    if isinstance(legacy, (tuple, list)) and len(legacy) == 2 and all(
            hasattr(r, "get_rail") and hasattr(r, "mode") for r in legacy):
        return {str(i): _IndexedRail(r, dc) for i, r in enumerate(legacy)}
    return None


class Idex:
    """Klipper's [dual_carriage] seen by the calibration."""

    def __init__(self, printer, toolhead):
        self.printer = printer
        self.toolhead = toolhead
        self.dc = printer.lookup_object("dual_carriage", None)
        self.gcode = printer.lookup_object("gcode")
        self.saved = False
        self.now = None          # the setup the carriages are in
        self.rails = dc_rails(self.dc) if self.dc is not None else None
        if self.dc is not None and not self.rails:
            raise IdexError("this firmware's dual_carriage module is not "
                            "supported (neither dc_rails nor dc)")

    @classmethod
    def find(cls, printer, toolhead):
        if printer.lookup_object("dual_carriage", None) is None:
            return None
        return cls(printer, toolhead)

    def run(self, script):
        self.gcode.run_script_from_command(script)

    def carriages(self):
        pos = self.toolhead.get_position()
        out = []
        for name, r in self.rails.items():
            lo, hi = r.rail.get_range()
            out.append(Carriage(name, r.axis, lo, hi, r.safe_dist,
                                r.get_axis_position(pos), r.mode))
        return out

    def pairs(self):
        return pairs(self.carriages())

    def save(self):
        self.run("SAVE_DUAL_CARRIAGE_STATE NAME=%s" % STATE)
        self.saved = True

    def restore(self, move, speed=None):
        """Back to the saved modes (and with move=True the saved carriage
        positions)."""
        if not self.saved:
            return
        self.run("RESTORE_DUAL_CARRIAGE_STATE NAME=%s MOVE=%d%s" % (
            STATE, 1 if move else 0,
            " MOVE_SPEED=%.1f" % speed if move and speed else ""))
        self.now = None

    def modes(self, setup):
        """Switch the modes without moving (probing the motor vectors)."""
        for mode, p, d in setup:
            self.run("SET_DUAL_CARRIAGE CARRIAGE=%s MODE=PRIMARY" % p.name)
            if mode in (MIRROR, COPY):
                self.run("SET_DUAL_CARRIAGE CARRIAGE=%s MODE=%s"
                         % (d.name, mode))

    def plan(self, setup, center, margin):
        """-> ({carriage: position}, {axis: (centre, (lo, hi))})"""
        prs = {a.axis: (a, b) for a, b in self.pairs()}
        pos, axes = {}, {}
        for choice in setup:
            a, b = prs[choice[1].axis]
            other = b if choice[1].name == a.name else a
            p, c, rng = layout(choice, other, center[choice[1].axis], margin)
            pos.update(p)
            axes[choice[1].axis] = (c, rng)
        return pos, axes

    def order(self):
        """Carriage names in config order."""
        return list(self.rails)

    def go(self, setup, targets, speed):
        """Move the carriages to 'targets' one by one (each as PRIMARY, so
        Klipper checks its range against the other), then set the modes of
        'setup'."""
        th = self.toolhead
        for a, b in self.pairs():
            for c in move_order(a, b, targets):
                self.run("SET_DUAL_CARRIAGE CARRIAGE=%s MODE=PRIMARY"
                         % c.name)
                p = [None, None, None]
                p[c.axis] = float(targets[c.name])
                th.manual_move(p, speed)
                th.wait_moves()
        self.modes(setup)
        self.now = setup
