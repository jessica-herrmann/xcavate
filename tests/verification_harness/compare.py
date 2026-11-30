"""Aggregate metrics and pairwise numerical diff for parsed G-code.

Pipelines are compared on **motion (G1) lines only**.  The three pipelines
write different non-motion lines (v0 adds Aerotech ``Enable`` / ``BRAKE`` /
``DWELL`` commands, v1 a leading ``G90``, v2 a pass-0 comment), so a
line-by-line comparison of whole files is offset from the first such line
and reports large, meaningless deviations.  ``numerical_diff`` therefore
takes a ``scope``:

``"print"``
    Print (deposition) moves: absolute G1 lines that carry X, Y, exactly one
    nozzle-height word and a feed rate.  This is the deposited toolpath.
``"g1"``
    Every G1 line: the print moves plus the travel moves between passes
    (lift, jog, lower, nozzle change).
``"lines"``
    Every parsed line, by position.  Kept for unit tests and ad-hoc use; not
    used for cross-version results.

In the pressure-printer G-code written by all three pipelines the nozzle
height is on the Aerotech ``A`` axis (nozzle 1) or ``B`` axis (nozzle 2);
there is no ``Z`` word.  Wherever this module says "vertical axis" it means
whichever of ``A`` / ``B`` / ``Z`` the line carries.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from .parse_gcode import Move

# Tolerances for cross-version G1 comparisons.  All three pipelines were run
# with 6 output decimals; v0 writes unrounded coordinates and v1 unrounded
# feed rates, so agreement to within half a unit in the sixth decimal
# (5e-7) is rounding only.
G1_EPS_XYZ = 1e-6   # mm
G1_EPS_F = 1e-6     # feed-rate units of the file (mm/s for the harness runs)

_AXES = ("x", "y", "z", "a", "b")
_VERTICAL = ("z", "a", "b")


# ---------------------------------------------------------------------------
# Motion-line selection
# ---------------------------------------------------------------------------

def g1_moves(moves: list[Move]) -> list[Move]:
    """All motion lines (print + travel)."""
    return [m for m in moves if m.cmd == "G1"]


def is_print_move(m: Move) -> bool:
    """True for a deposition move.

    The pressure-printer writers of v0, v1 and v2 emit each printed node as
    an absolute ``G1 X.. Y.. <A|B>.. F..`` line.  Travel moves never have that
    shape: jogs carry X/Y only, the lowering move has no feed word, lifts
    carry only the vertical axis (or both A and B), and nozzle-change shifts
    are relative.
    """
    if m.cmd != "G1" or m.relative:
        return False
    n_vertical = sum(getattr(m, ax) is not None for ax in _VERTICAL)
    return (
        m.x is not None and m.y is not None
        and n_vertical == 1 and m.f is not None
    )


def print_moves(moves: list[Move]) -> list[Move]:
    return [m for m in moves if is_print_move(m)]


def _point_key(m: Move) -> tuple:
    """Printed point, rounded to the 6 decimals the pipelines were run with."""
    for ax in _VERTICAL:
        v = getattr(m, ax)
        if v is not None:
            return (ax, round(m.x, 6), round(m.y, 6), round(v, 6))
    raise ValueError(f"not a print move: {m.raw!r}")


def print_point_counts(moves: list[Move]) -> Counter:
    """Multiset of points visited by print moves."""
    return Counter(_point_key(m) for m in moves if is_print_move(m))


# ---------------------------------------------------------------------------
# Aggregate metrics
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Metrics:
    move_count: int                 # parsed lines, motion and non-motion
    g0_count: int
    g1_count: int
    g4_count: int
    total_path_length_mm: float     # 3-D length of all G1 moves (print + travel)
    multimat_transitions: int
    est_print_time_s: float
    print_move_count: int = 0
    print_path_length_mm: float = 0.0   # 3-D length of print moves only
    travel_path_length_mm: float = 0.0  # 3-D length of the other G1 moves
    unique_print_points: int = 0


def _advance(pos: dict, m: Move) -> float:
    """Apply a G0/G1 move to ``pos`` and return its 3-D length in mm.

    Honours the distance mode (G90 absolute / G91 relative).  The vertical
    component is the larger of the A/B/Z displacements, so a simultaneous
    lift of both nozzle axes is counted once.  An absolute word on an axis
    whose position has not yet been defined in the file (no G92, no earlier
    absolute word) contributes zero length to that one move.
    """
    delta = {ax: 0.0 for ax in _AXES}
    for ax in _AXES:
        val = getattr(m, ax)
        if val is None:
            continue
        if m.relative:
            delta[ax] = val
            if pos[ax] is not None:
                pos[ax] += val
        else:
            if pos[ax] is not None:
                delta[ax] = val - pos[ax]
            pos[ax] = val
    dv = max(abs(delta[ax]) for ax in _VERTICAL)
    return math.sqrt(delta["x"] ** 2 + delta["y"] ** 2 + dv ** 2)


def aggregate(moves: list[Move]) -> Metrics:
    g0 = g1 = g4 = n_print = 0
    total_len = print_len = 0.0
    print_time = 0.0
    pos: dict = {ax: None for ax in _AXES}
    last_feed: float | None = None
    transitions = 0
    last_active: str | None = None  # "A" or "B"

    for m in moves:
        if m.cmd == "G92":
            # Re-declares the current position; no motion.
            for ax in _AXES:
                val = getattr(m, ax)
                if val is not None:
                    pos[ax] = val
        elif m.cmd == "G0":
            g0 += 1
            _advance(pos, m)
        elif m.cmd == "G1":
            g1 += 1
            seg = _advance(pos, m)
            total_len += seg
            if is_print_move(m):
                n_print += 1
                print_len += seg
            if m.f is not None:
                last_feed = m.f
            if last_feed and last_feed > 0:
                print_time += seg / last_feed
            # transition tracking — based on which axis the line touches
            if m.a is not None and m.b is None:
                active = "A"
            elif m.b is not None and m.a is None:
                active = "B"
            else:
                active = last_active
            if active is not None and last_active is not None and active != last_active:
                transitions += 1
            if active is not None:
                last_active = active
        elif m.cmd == "G4":
            g4 += 1

    return Metrics(
        move_count=len(moves),
        g0_count=g0,
        g1_count=g1,
        g4_count=g4,
        total_path_length_mm=total_len,
        multimat_transitions=transitions,
        est_print_time_s=print_time,
        print_move_count=n_print,
        print_path_length_mm=print_len,
        travel_path_length_mm=total_len - print_len,
        unique_print_points=len(print_point_counts(moves)),
    )


# ---------------------------------------------------------------------------
# Pairwise diff
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DiffReport:
    pair: tuple[str, str]
    move_count_a: int               # number of records compared from A (after scope filter)
    move_count_b: int
    aligned: bool                   # both compared streams have the same length
    max_xyz_dev: float              # largest index-wise coordinate deviation
    max_f_dev: float
    max_e_dev: float
    out_of_tol_count: int
    first_divergences: tuple[tuple[int, str, str], ...]
    byte_equal: bool                # whole files identical line for line
    scope: str = "lines"            # "print" | "g1" | "lines"
    first_divergence_index: int | None = None   # None when the streams agree
    # Print-point comparison (only for the "print" and "g1" scopes)
    same_point_set: bool | None = None
    same_point_multiset: bool | None = None
    unique_points_a: int = 0
    unique_points_b: int = 0
    extra_visits_a: int = 0         # visits in A's multiset that B lacks
    extra_visits_b: int = 0

    @property
    def identical(self) -> bool:
        """Same number of compared moves and every pair within tolerance."""
        return self.aligned and self.out_of_tol_count == 0


def _xyz_dev(a: Move, b: Move) -> float:
    dev = 0.0
    for av, bv in ((a.x, b.x), (a.y, b.y), (a.z, b.z), (a.a, b.a), (a.b, b.b)):
        if av is None and bv is None:
            continue
        if av is None or bv is None:
            return math.inf
        dev = max(dev, abs(av - bv))
    return dev


def _f_dev(a: Move, b: Move) -> float:
    if a.f is None and b.f is None:
        return 0.0
    if a.f is None or b.f is None:
        return math.inf
    return abs(a.f - b.f)


def _e_dev(a: Move, b: Move) -> float:
    if a.e is None and b.e is None:
        return 0.0
    if a.e is None or b.e is None:
        return math.inf
    return abs(a.e - b.e)


def _first_g1_index(moves: list[Move]) -> int:
    for i, m in enumerate(moves):
        if m.cmd == "G1":
            return i
    return len(moves)


def numerical_diff(
    moves_a: list[Move],
    moves_b: list[Move],
    *,
    pair: tuple[str, str],
    eps_xyz: float = 1e-3,
    eps_f: float = 1e-2,
    eps_e: float = 1e-3,
    max_listed: int = 20,
    align_on_first_g1: bool = False,
    scope: str = "lines",
) -> DiffReport:
    """Pairwise numerical diff.

    ``scope`` selects what is compared (see the module docstring):
    ``"print"`` (deposition moves), ``"g1"`` (all motion lines) or
    ``"lines"`` (every parsed line by position).  Use ``"print"`` / ``"g1"``
    for cross-version results; non-motion lines differ by pipeline and make
    a ``"lines"`` comparison meaningless once the first one is met.

    ``align_on_first_g1`` applies to the ``"lines"`` scope only: both
    streams are advanced past their leading non-G1 preamble.  It does not
    help when non-motion lines also occur *between* G1 lines.

    Two records match when their commands are equal, G1 records share the
    same distance mode (G90/G91), every coordinate word present in one is
    present in the other and within ``eps_xyz``, and F / E are within
    ``eps_f`` / ``eps_e``.  Indices in ``first_divergences`` and
    ``first_divergence_index`` are positions in the compared stream of A.
    """
    if scope == "print":
        a_view, b_view = print_moves(moves_a), print_moves(moves_b)
    elif scope == "g1":
        a_view, b_view = g1_moves(moves_a), g1_moves(moves_b)
    elif scope == "lines":
        if align_on_first_g1:
            a_view = moves_a[_first_g1_index(moves_a):]
            b_view = moves_b[_first_g1_index(moves_b):]
        else:
            a_view, b_view = moves_a, moves_b
    else:
        raise ValueError(f"unknown scope {scope!r}")

    n = min(len(a_view), len(b_view))
    aligned = len(a_view) == len(b_view)
    max_xyz = 0.0
    max_f = 0.0
    max_e = 0.0
    out = 0
    first_idx: int | None = None
    first: list[tuple[int, str, str]] = []
    for i in range(n):
        a, b = a_view[i], b_view[i]
        xyz = _xyz_dev(a, b)
        f = _f_dev(a, b)
        e = _e_dev(a, b)
        max_xyz = max(max_xyz, xyz if xyz != math.inf else max_xyz)
        max_f = max(max_f, f if f != math.inf else max_f)
        max_e = max(max_e, e if e != math.inf else max_e)
        mode_differs = a.cmd == "G1" and a.relative != b.relative
        if xyz > eps_xyz or f > eps_f or e > eps_e or a.cmd != b.cmd or mode_differs:
            out += 1
            if first_idx is None:
                first_idx = i
            if len(first) < max_listed:
                first.append((i, a.raw, b.raw))
    if first_idx is None and not aligned:
        first_idx = n   # one stream is a strict prefix of the other

    byte_equal = (
        len(moves_a) == len(moves_b)
        and all(a.raw == b.raw for a, b in zip(moves_a, moves_b))
    )

    points: dict = {}
    if scope in ("print", "g1"):
        ca, cb = print_point_counts(moves_a), print_point_counts(moves_b)
        only_a, only_b = ca - cb, cb - ca
        points = dict(
            same_point_set=set(ca) == set(cb),
            same_point_multiset=not only_a and not only_b,
            unique_points_a=len(ca),
            unique_points_b=len(cb),
            extra_visits_a=sum(only_a.values()),
            extra_visits_b=sum(only_b.values()),
        )

    if scope == "lines":
        count_a, count_b = len(moves_a), len(moves_b)
    else:
        count_a, count_b = len(a_view), len(b_view)

    return DiffReport(
        pair=pair,
        move_count_a=count_a,
        move_count_b=count_b,
        aligned=aligned,
        max_xyz_dev=max_xyz,
        max_f_dev=max_f,
        max_e_dev=max_e,
        out_of_tol_count=out,
        first_divergences=tuple(first),
        byte_equal=byte_equal,
        scope=scope,
        first_divergence_index=first_idx,
        **points,
    )


def compare_motion(
    moves_a: list[Move],
    moves_b: list[Move],
    *,
    pair: tuple[str, str],
    max_listed: int = 5,
) -> tuple[DiffReport, DiffReport]:
    """Cross-version comparison on motion lines.

    Returns ``(print_diff, g1_diff)``: the deposition moves alone, and all
    G1 moves including travel, both at ``G1_EPS_XYZ`` / ``G1_EPS_F``.
    """
    common = dict(pair=pair, eps_xyz=G1_EPS_XYZ, eps_f=G1_EPS_F, max_listed=max_listed)
    return (
        numerical_diff(moves_a, moves_b, scope="print", **common),
        numerical_diff(moves_a, moves_b, scope="g1", **common),
    )
