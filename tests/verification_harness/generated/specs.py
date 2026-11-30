"""The planned svVascularize networks: what to generate, with which seed.

Pure Python, no dependencies, so it can be imported both by the generator
(which runs in the svVascularize environment) and by the X-CAVATE side.

Every network is a one-network forest grown in a domain and exported with
the GUI's spline exporter.  The plan varies, deliberately and
deterministically:

* **vessels requested per tree** from 3 to 50 (``VESSEL_PLAN``);
* **domain shape**: cube and cylinder (convex) and torus (non-convex), in
  several sizes (lengths in cm, the unit the protocol uses);
* **material mode**: single-material files (4 columns) and multimaterial
  files (5 columns: the exporter's "separate" proximal/distal label);
* **competition** between the trees on or off, and the connection curve
  (Bezier, the GUI default, or Catmull-Rom).  NURBS is not used: in
  svVascularize 0.0.48 ``forest.connect(curve_type="NURBS")`` raises
  ``NotImplementedError``.

``connected`` networks have two trees joined by ``forest.connect()``; their
export carries one inlet and one outlet.  ``single_tree`` networks have one
tree; their export carries an inlet and no outlet, which X-CAVATE v0 and v1
cannot read (they crash with ``pandas.errors.EmptyDataError``).  A few are
kept to record that, and are not part of the 100-network comparison.

The size cap (50 vessels per tree) is set by cost, not by the software.
svVascularize's connection step takes roughly 0.3-0.5 n^2 seconds for n
vessels per tree (about half a minute at n = 10; two 60-vessel networks had
not finished after 26 minutes when a first plan reaching n = 100 was
abandoned), and the legacy X-CAVATE scripts take time quadratic in the node
count (about 5-8 minutes at 14,000 nodes).  The plan is weighted towards
small networks so that generating all of them takes about an hour on four
workers.  X-CAVATE's workload is varied further through the domain size,
which changes the number of interpolated nodes per vessel at no cost to
svVascularize.  Larger networks are covered by the seven networks under
``data/verification/`` (up to 501 vessels).
"""
from __future__ import annotations

# vessels requested per tree -> how many networks of that size (sums to 100)
VESSEL_PLAN = {
    3: 10, 4: 10, 5: 12, 6: 12, 8: 12, 10: 12, 12: 8, 15: 8, 20: 6,
    25: 4, 30: 3, 40: 2, 50: 1,
}
FIRST_SEED = 101
TORUS_MAX_VESSELS = 15      # non-convex connections are several times slower
LARGE_VESSELS = 50          # from here up, use the smaller domain sizes

_CUBE_SIZES = (1.0, 2.0, 3.0, 4.0)       # edge length, cm
_CYLINDER_SIZES = (1.5, 3.0)             # diameter = height, cm
_TORUS_SIZES = (2.0, 4.0)                # outer diameter, cm


def _shape_for(i: int, n: int) -> str:
    slot = i % 10
    if slot <= 3:
        return "cube"
    if slot <= 6:
        return "cylinder"
    return "torus" if n <= TORUS_MAX_VESSELS else "cube"


def _size_for(shape: str, i: int, n: int) -> float:
    if shape == "cube":
        sizes = _CUBE_SIZES[:2] if n >= LARGE_VESSELS else _CUBE_SIZES
        return sizes[(i // 3) % len(sizes)]
    if shape == "cylinder":
        sizes = _CYLINDER_SIZES[:1] if n >= LARGE_VESSELS else _CYLINDER_SIZES
        return sizes[(i // 2) % len(sizes)]
    return _TORUS_SIZES[(i // 2) % len(_TORUS_SIZES)]


def connected_specs() -> list[dict]:
    """The 100 two-tree, connected networks (ids g001..g100, smallest first)."""
    assert sum(VESSEL_PLAN.values()) == 100
    specs = []
    i = 0
    for n, count in VESSEL_PLAN.items():
        for _ in range(count):
            shape = _shape_for(i, n)
            specs.append({
                "id": f"g{i + 1:03d}",
                "kind": "connected",
                "seed": FIRST_SEED + i,
                "domain": {"shape": shape, "size_cm": _size_for(shape, i, n)},
                "n_networks": 1,
                "n_trees_per_network": [2],
                "vessels_requested": n,
                "compete": i % 5 == 3,                       # 20 of 100
                "curve_type": "CatmullRom" if i % 8 == 5 else "Bezier",   # 12 of 100
                "multimaterial": i % 20 in (1, 4, 7, 10, 13, 16, 19),     # 35 of 100
            })
            i += 1
    return specs


def single_tree_specs() -> list[dict]:
    """Six one-tree networks (ids t01..t06): legacy-failure cases by construction."""
    plan = [(5, "cube", 1.0), (10, "cylinder", 1.5), (20, "torus", 2.0),
            (40, "cube", 2.0), (80, "cylinder", 3.0), (150, "cube", 3.0)]
    return [{
        "id": f"t{k + 1:02d}",
        "kind": "single_tree",
        "seed": 901 + k,
        "domain": {"shape": shape, "size_cm": size},
        "n_networks": 1,
        "n_trees_per_network": [1],
        "vessels_requested": n,
        "compete": False,
        "curve_type": "Bezier",
        "multimaterial": False,
    } for k, (n, shape, size) in enumerate(plan)]


def spare_specs() -> list[dict]:
    """Replacements (ids g101..), used only if a planned network cannot be generated."""
    plan = [(6, "cube", 2.0), (10, "cylinder", 1.5), (15, "cube", 3.0), (20, "cylinder", 3.0),
            (8, "torus", 2.0), (12, "cube", 1.0), (25, "cube", 2.0), (5, "cylinder", 3.0)]
    return [{
        "id": f"g{101 + k}",
        "kind": "connected",
        "seed": 701 + k,
        "domain": {"shape": shape, "size_cm": size},
        "n_networks": 1,
        "n_trees_per_network": [2],
        "vessels_requested": n,
        "compete": False,
        "curve_type": "Bezier",
        "multimaterial": k % 3 == 1,
    } for k, (n, shape, size) in enumerate(plan)]


def all_specs(include_spares: bool = False) -> list[dict]:
    specs = connected_specs() + single_tree_specs()
    if include_spares:
        specs += spare_specs()
    return specs


def attempt_timeout(spec: dict) -> int:
    """Wall-time limit, in seconds, for one generation attempt of this spec.

    Three times the expected time, between 10 minutes and 1 hour.  An attempt
    that exceeds it is recorded as a failed seed (``Timeout``) and the next
    seed is tried, so one slow or non-terminating connection step cannot hold
    a worker.
    """
    n = int(spec["vessels_requested"])
    model = 0.4 * n * n + 60.0
    if spec["domain"]["shape"] == "torus":
        model *= 2.5
    return int(min(3600, max(600, 3 * model)))
