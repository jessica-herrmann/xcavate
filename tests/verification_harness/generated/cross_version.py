"""Checks made on the final G-code of each pipeline for the cross-version table.

Four things are measured, each from the G-code file a pipeline wrote (not
from its internal data structures), so the same check applies to v0, v1 and
v2:

*Deposition strokes*
    The nozzle path while it is at printing height: the print moves
    (``compare.is_print_move``) plus the position the nozzle was lowered to
    immediately before each run of print moves (the first node of a pass,
    which is reached by a travel move).

*Collision-rule check*
    X-CAVATE's rule is that a node may not be printed while an unprinted
    node lies below it within one nozzle radius in XY.  Read from the final
    order, the same rule says: the nozzle must never arrive at a point that
    has already-printed material above it within one nozzle radius in XY.
    ``collision_check`` counts arrivals that break this, separately for the
    first time a point is printed and for every arrival (passes revisit
    points where gap closure extends them).  No tolerance exception is
    applied (the comparisons are run with the tolerance off).

*Edge coverage*
    The fraction of the edges of the network graph (as built by v2 from the
    same input files) that are drawn by a deposition move between their two
    nodes.

*Nozzle assignment*
    Which nozzle axis (``A`` = printhead 1, ``B`` = printhead 2) deposits
    each point, compared with the arterial/venous label of the vessel in the
    input file.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from ..compare import _AXES, _VERTICAL, _advance, is_print_move
from ..parse_gcode import Move, parse_text

MATCH_TOL_MM = 2e-6      # G-code is written with 6 decimals
ROUND = 6


# ---------------------------------------------------------------------------
# Deposition strokes
# ---------------------------------------------------------------------------

@dataclass
class Strokes:
    """Deposition path of one G-code file."""
    xyz: np.ndarray                 # (T, 3) points in the order the nozzle reaches them
    axis: list[str]                 # nozzle axis of each point ("a", "b" or "z")
    stroke: np.ndarray              # (T,) index of the stroke each point belongs to
    undefined_starts: int = 0       # strokes whose start position could not be read

    @property
    def n_strokes(self) -> int:
        return int(self.stroke[-1]) + 1 if len(self.stroke) else 0


def _vertical_axis(m: Move) -> str:
    for ax in _VERTICAL:
        if getattr(m, ax) is not None:
            return ax
    raise ValueError(f"no vertical axis: {m.raw!r}")


def deposition_strokes(moves: list[Move]) -> Strokes:
    pos: dict = {ax: None for ax in _AXES}
    pts: list[tuple[float, float, float]] = []
    axes: list[str] = []
    stroke_ids: list[int] = []
    stroke = -1
    in_run = False
    undefined = 0

    def add(p, ax):
        pts.append(p)
        axes.append(ax)
        stroke_ids.append(stroke)

    for m in moves:
        if m.cmd == "G92":
            for ax in _AXES:
                val = getattr(m, ax)
                if val is not None:
                    pos[ax] = val
            continue
        if m.cmd not in ("G0", "G1"):
            continue
        if m.cmd == "G1" and is_print_move(m):
            ax = _vertical_axis(m)
            target = (m.x, m.y, getattr(m, ax))
            if not in_run:
                stroke += 1
                start = (pos["x"], pos["y"], pos[ax])
                if any(v is None for v in start):
                    undefined += 1
                elif max(abs(a - b) for a, b in zip(start, target)) > MATCH_TOL_MM:
                    add(start, ax)
                in_run = True
            add(target, ax)
        else:
            in_run = False
        _advance(pos, m)

    return Strokes(
        xyz=np.asarray(pts, dtype=float).reshape(-1, 3),
        axis=axes,
        stroke=np.asarray(stroke_ids, dtype=int),
        undefined_starts=undefined,
    )


def strokes_from_text(text: str) -> Strokes:
    return deposition_strokes(parse_text(text))


# ---------------------------------------------------------------------------
# Collision-rule check
# ---------------------------------------------------------------------------

@dataclass
class CollisionCount:
    points: int                 # distinct points deposited
    arrivals: int               # deposition arrivals (points incl. revisits)
    first_print: int            # points first printed beneath printed material
    all_arrivals: int           # arrivals beneath printed material (incl. revisits)
    heights: list[float] = field(default_factory=list)
    # for every flagged arrival, the height (mm) of the highest already-printed
    # point above the nozzle tip within the nozzle radius in XY
    is_first_print: list[bool] = field(default_factory=list)
    # for every flagged arrival, whether it is the first time that point is printed


def _unique_points(xyz: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(unique points, index of the unique point for every row)."""
    rounded = np.round(xyz, ROUND)
    uniq, inverse = np.unique(rounded, axis=0, return_inverse=True)
    return uniq, np.asarray(inverse).reshape(-1)


def collision_check(xyz: np.ndarray, nozzle_radius: float) -> CollisionCount:
    """Count arrivals at a point that already has printed material above it.

    "Above" is the rule's own test: strictly higher, and within
    ``nozzle_radius`` in XY.
    """
    if len(xyz) == 0:
        return CollisionCount(0, 0, 0, 0)
    uniq, inv = _unique_points(xyz)
    n = len(uniq)
    first = np.full(n, len(xyz), dtype=int)
    # first arrival time of every unique point
    np.minimum.at(first, inv, np.arange(len(xyz)))

    tree = cKDTree(uniq[:, :2])
    shadows = tree.query_ball_point(uniq[:, :2], nozzle_radius)
    earliest_above = np.full(n, len(xyz), dtype=int)   # sentinel: never
    z = uniq[:, 2]
    above_of: dict[int, np.ndarray] = {}
    for u, hits in enumerate(shadows):
        hits = np.asarray(hits, dtype=int)
        above = hits[z[hits] > z[u]]
        if len(above):
            earliest_above[u] = first[above].min()
            above_of[u] = above

    times = np.arange(len(xyz))
    flagged = np.flatnonzero(earliest_above[inv] < times)
    heights, is_first = [], []
    for t in flagged:
        u = inv[t]
        above = above_of[u]
        printed = above[first[above] < t]
        heights.append(float((z[printed] - z[u]).max()))
        is_first.append(bool(first[u] == t))
    return CollisionCount(points=n, arrivals=len(xyz),
                          first_print=int(np.sum(earliest_above < first)),
                          all_arrivals=len(flagged), heights=heights,
                          is_first_print=is_first)


# ---------------------------------------------------------------------------
# Network graph (v2) and edge coverage
# ---------------------------------------------------------------------------

@dataclass
class NetworkGraph:
    xyz: np.ndarray                         # (N, 3) node coordinates, mm
    edges: set[tuple[int, int]]             # undirected, between distinct locations
    location: np.ndarray                    # (N,) location id of every node
    n_locations: int
    label: np.ndarray | None = None         # (N,) arterial/venous flag, or None
    vessels: int = 0
    info: dict = field(default_factory=dict)
    adjacency: dict | None = None           # v2's graph, node -> neighbours


def v2_graph(network: Path, inletoutlet: Path, multimaterial: bool) -> NetworkGraph:
    """Nodes and edges of the network as v2 builds them (pipeline steps 1-3)."""
    from xcavate.cli import args_to_config, build_parser
    from xcavate.core.graph import build_graph
    from xcavate.core.preprocessing import get_vessel_boundaries, interpolate_network
    from xcavate.io.reader import (
        match_inlet_outlet_nodes, preprocess_coordinates,
        read_inlet_outlet_file, read_network_file,
    )

    from ..pipelines import CANONICAL_PARAMS, Case, build_args_v2

    case = Case(network=Path(network), inletoutlet=Path(inletoutlet),
                multimaterial=multimaterial, slug="x")
    config = args_to_config(build_parser().parse_args(build_args_v2(case, CANONICAL_PARAMS)))

    points_raw, coord_num_dict = read_network_file(config.network_file)
    inlets_raw, outlets_raw = read_inlet_outlet_file(config.inletoutlet_file)
    num_columns = points_raw.shape[1]
    points, inlets, outlets, _ = preprocess_coordinates(points_raw, inlets_raw, outlets_raw, config)
    points_interp = interpolate_network(points, coord_num_dict, config.nozzle_radius, num_columns)
    boundaries = get_vessel_boundaries(points_interp, coord_num_dict)
    counts = {v: info["count"] for v, info in boundaries.items()}
    starts = [info["start"] for v, info in sorted(boundaries.items())]
    xyz = points_interp[:, :3].copy()
    inlet_nodes, outlet_nodes = match_inlet_outlet_nodes(xyz, inlets, outlets)
    graph = build_graph(
        xyz, counts, starts, inlet_nodes, outlet_nodes,
        branchpoint_distance_threshold=config.branchpoint_distance_threshold,
    )[0]

    _, location = _unique_points(xyz)
    edges: set[tuple[int, int]] = set()
    for node, nbrs in graph.items():
        for other in nbrs:
            a, b = int(location[int(node)]), int(location[int(other)])
            if a != b:
                edges.add((a, b) if a < b else (b, a))
    return NetworkGraph(
        adjacency=graph,
        xyz=xyz, edges=edges, location=location,
        n_locations=int(location.max()) + 1,
        label=points_interp[:, 4].copy() if multimaterial and num_columns >= 5 else None,
        vessels=len(coord_num_dict),
        info={"nozzle_radius": float(config.nozzle_radius), "nodes": int(len(xyz))},
    )


def generated_order_check(net: NetworkGraph) -> CollisionCount:
    """The collision-rule check on the order v2's pass generator produces.

    This is the node order straight out of the depth-first search, before
    passes are split at branch points and extended to close gaps.
    """
    from xcavate.core.pathfinding import DFSStrategy

    passes = DFSStrategy().generate_print_passes(
        {k: list(v) for k, v in net.adjacency.items()}, net.xyz.copy(),
        nozzle_radius=net.info["nozzle_radius"],
    )
    order = [n for k in sorted(passes) for n in passes[k]]
    return collision_check(net.xyz[order], net.info["nozzle_radius"])


@dataclass
class Coverage:
    edges: int
    edges_drawn: int
    locations: int
    locations_visited: int
    unmatched_points: int           # deposition points that are not network nodes
    off_graph_moves: int            # deposition moves between nodes that share no edge
    undrawn_lengths: list[float] = field(default_factory=list)   # mm, one per undrawn edge


def _match(strokes: Strokes, net: NetworkGraph) -> np.ndarray:
    """Location id of every deposition point (-1 where it is not a node)."""
    tree = cKDTree(net.xyz)
    dist, idx = tree.query(strokes.xyz, distance_upper_bound=MATCH_TOL_MM)
    loc = np.full(len(strokes.xyz), -1, dtype=int)
    ok = np.isfinite(dist)
    loc[ok] = net.location[idx[ok]]
    return loc


def coverage(strokes: Strokes, net: NetworkGraph) -> Coverage:
    loc = _match(strokes, net)
    drawn: set[tuple[int, int]] = set()
    off_graph = 0
    for t in range(1, len(loc)):
        if strokes.stroke[t] != strokes.stroke[t - 1]:
            continue
        a, b = int(loc[t - 1]), int(loc[t])
        if a < 0 or b < 0 or a == b:
            continue
        e = (a, b) if a < b else (b, a)
        if e in net.edges:
            drawn.add(e)
        else:
            off_graph += 1
    where = np.zeros((net.n_locations, 3))
    where[net.location] = net.xyz
    undrawn = sorted(
        float(np.linalg.norm(where[a] - where[b])) for a, b in net.edges - drawn
    )
    return Coverage(
        undrawn_lengths=undrawn,
        edges=len(net.edges), edges_drawn=len(drawn),
        locations=net.n_locations,
        locations_visited=len(set(loc[loc >= 0].tolist())),
        unmatched_points=int(np.sum(loc < 0)),
        off_graph_moves=off_graph,
    )


# ---------------------------------------------------------------------------
# Nozzle assignment
# ---------------------------------------------------------------------------

@dataclass
class NozzleUse:
    points_by_axis: dict[str, int]          # deposition arrivals per nozzle axis
    changes: int                            # nozzle changes between consecutive strokes
    label_by_axis: dict[str, dict[str, int]] | None = None   # axis -> {input label: arrivals}


def nozzle_use(strokes: Strokes, net: NetworkGraph | None = None) -> NozzleUse:
    by_axis: dict[str, int] = {}
    for ax in strokes.axis:
        by_axis[ax.upper()] = by_axis.get(ax.upper(), 0) + 1
    changes = 0
    last = None
    for t, ax in enumerate(strokes.axis):
        if t and strokes.stroke[t] == strokes.stroke[t - 1]:
            continue
        if last is not None and ax != last:
            changes += 1
        last = ax
    label_by_axis = None
    if net is not None and net.label is not None:
        tree = cKDTree(net.xyz)
        dist, idx = tree.query(strokes.xyz, distance_upper_bound=MATCH_TOL_MM)
        label_by_axis = {}
        for t, ax in enumerate(strokes.axis):
            if not np.isfinite(dist[t]):
                continue
            # a location shared by vessels of both materials may be deposited by either nozzle
            same = np.flatnonzero(net.location == net.location[idx[t]])
            labels = sorted({f"{net.label[i]:g}" for i in same})
            key = "/".join(labels)
            d = label_by_axis.setdefault(ax.upper(), {})
            d[key] = d.get(key, 0) + 1
    return NozzleUse(points_by_axis=by_axis, changes=changes, label_by_axis=label_by_axis)


def same_nozzle_sequence(a: Strokes, b: Strokes) -> bool:
    """True if two files deposit the same points with the same nozzle, in the same order."""
    return (
        a.axis == b.axis
        and a.xyz.shape == b.xyz.shape
        and bool(np.all(np.abs(a.xyz - b.xyz) <= MATCH_TOL_MM))
    )
