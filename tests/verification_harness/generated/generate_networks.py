"""Generate the svVascularize test networks listed in ``specs.py``.

Run this with a Python that can import ``svv`` (svVascularize)::

    PYVISTA_OFF_SCREEN=true MPLBACKEND=Agg \
        conda run -n svv-gui python tests/verification_harness/generated/generate_networks.py --jobs 4

It needs nothing from X-CAVATE. Each network is generated in its own
subprocess (so one network cannot affect another and a hung connection step
can be timed out), following the same calls the svVascularize GUI makes:

    Domain(mesh).create() / .solve() / .build()
    Forest(domain, n_networks, n_trees_per_network, physical_clearance,
           compete, preallocation_step)
    forest.set_domain(domain, convexity_tolerance); forest.set_roots()
    forest.add(1, network_id=[...], decay_probability=...)   # once per vessel
    forest.connect(curve_type=...)
    svv.visualize.spline_export.export_spline_files(
        forest, path, spline_sample_points=100, separate=<multimaterial>,
        export_inlet_outlet_roots=True, inlet_tree_indices_by_network={0: {0}})

The last call is the function behind the GUI's "Export Splines" dialog, with
the dialog's defaults (100 sample points, tree 0 of each network labelled as
the inlet), so the files are what the GUI workflow writes.

Seeding. The GUI's "Random Seed" field only sets ``tree.random_seed``, which
svVascularize 0.0.48 stores as metadata and does not use to seed any random
number generator. This script sets it too, for fidelity, but reproducibility
comes from seeding everything svVascularize draws from: Python's ``random``,
NumPy's global generator, and the domain's own generator
(``Domain.set_random_seed``). Thread counts are pinned to 1.

Outputs go to ``--out`` (default: ``work/inputs`` next to this file, which is
gitignored); ``archive.py`` compresses them into ``inputs/``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "work" / "inputs"

# GUI defaults (svv/visualize/gui/parameter_panel.py, svv 0.0.48)
GUI_DEFAULTS = {
    "physical_clearance": 0.0,
    "convexity_tolerance": 0.01,
    "preallocation_step": 100000,
    "decay_probability": 0.9,
    "spline_sample_points": 100,
    "inlet_tree_indices_by_network": {"0": [0]},
}
THREAD_ENV = {
    "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
    "VECLIB_MAXIMUM_THREADS": "1", "NUMEXPR_NUM_THREADS": "1", "NUMBA_NUM_THREADS": "1",
    "PYVISTA_OFF_SCREEN": "true", "MPLBACKEND": "Agg",
}


# ---------------------------------------------------------------------------
# Worker: generate ONE network (runs in a subprocess; imports svv)
# ---------------------------------------------------------------------------

def build_mesh(domain: dict):
    """Closed triangulated surface for a domain spec. Lengths in cm."""
    import numpy as np
    import pyvista as pv

    shape, size = domain["shape"], float(domain["size_cm"])
    if shape == "cube":            # size = edge length
        mesh = pv.Cube().triangulate().subdivide(3)
    elif shape == "cylinder":      # size = diameter = height
        mesh = pv.Cylinder(radius=0.5, height=1.0, resolution=24, capping=True)
        mesh = mesh.triangulate().subdivide(2).clean()
    elif shape == "ellipsoid":     # size = longest axis; axes 1 : 0.75 : 0.6
        mesh = pv.ParametricEllipsoid(0.5, 0.375, 0.3, u_res=26, v_res=26, w_res=26)
        mesh = mesh.triangulate().clean()
    elif shape == "torus":         # non-convex; size = outer diameter
        mesh = pv.ParametricTorus(ringradius=0.35, crosssectionradius=0.15,
                                  u_res=40, v_res=20, w_res=20)
        mesh = mesh.triangulate().clean()
    else:
        raise ValueError(f"unknown domain shape {shape!r}")
    mesh.points = np.asarray(mesh.points, dtype=float) * size
    return mesh


def generate_one(spec: dict, seed: int, out_dir: Path) -> dict:
    """Generate one network; return its manifest record. Raises on failure."""
    import random

    import numpy as np

    random.seed(seed)
    np.random.seed(seed)

    import svv
    from svv.domain.domain import Domain
    from svv.forest.forest import Forest
    from svv.visualize.spline_export import export_spline_files

    t0 = time.time()
    mesh = build_mesh(spec["domain"])
    domain = Domain(mesh)
    domain.set_random_seed(seed)
    domain.create()
    domain.solve()
    domain.build()
    t_domain = time.time() - t0

    n_trees = list(spec["n_trees_per_network"])
    forest = Forest(
        domain=domain,
        n_networks=spec["n_networks"],
        n_trees_per_network=n_trees,
        physical_clearance=GUI_DEFAULTS["physical_clearance"],
        compete=bool(spec["compete"]),
        preallocation_step=GUI_DEFAULTS["preallocation_step"],
    )
    for network in forest.networks:
        for tree in network:
            tree.random_seed = seed          # what the GUI's "Random Seed" does
    forest.set_domain(domain, GUI_DEFAULTS["convexity_tolerance"])
    forest.set_roots()
    t1 = time.time()
    for _ in range(int(spec["vessels_requested"])):
        forest.add(1, network_id=list(range(spec["n_networks"])),
                   decay_probability=GUI_DEFAULTS["decay_probability"])
    t_grow = time.time() - t1

    t2 = time.time()
    connected = all(n >= 2 for n in n_trees)
    if connected:
        forest.connect(curve_type=spec["curve_type"])
    t_connect = time.time() - t2

    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{spec['id']}.txt"
    written = export_spline_files(
        forest, dst,
        spline_sample_points=GUI_DEFAULTS["spline_sample_points"],
        separate=bool(spec["multimaterial"]),
        export_inlet_outlet_roots=True,
        inlet_tree_indices_by_network={
            int(k): set(v) for k, v in GUI_DEFAULTS["inlet_tree_indices_by_network"].items()
        },
    )
    if [Path(p) for p in written] != [dst]:
        raise RuntimeError(f"expected one output file {dst.name}, got {written}")
    sidecar = dst.with_name(f"{dst.stem}_inlet_outlet.txt")

    text = dst.read_text()
    return {
        "id": spec["id"],
        "seed": seed,
        "svv_version": svv.__version__,
        "domain_convex": bool(forest.convex) if forest.convex is not None else None,
        "terminals_per_tree": [[int(t.n_terminals) for t in net] for net in forest.networks],
        "vessels_written": sum(1 for line in text.splitlines() if line.startswith("Vessel")),
        "network_file": dst.name,
        "inletoutlet_file": sidecar.name,
        "network_sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
        "inletoutlet_sha256": hashlib.sha256(sidecar.read_bytes()).hexdigest(),
        "network_bytes": dst.stat().st_size,
        "seconds": {"domain": round(t_domain, 1), "grow": round(t_grow, 1),
                    "connect": round(t_connect, 1)},
    }


def _worker_main(argv: list[str]) -> int:
    spec = json.loads(argv[0])
    seed = int(argv[1])
    out_dir = Path(argv[2])
    try:
        record = generate_one(spec, seed, out_dir)
    except BaseException as exc:  # noqa: BLE001 - report every failure class
        print("RESULT " + json.dumps({"ok": False, "error_class": type(exc).__name__,
                                      "error": str(exc)[:300]}))
        return 1
    print("RESULT " + json.dumps({"ok": True, "record": record}))
    return 0


# ---------------------------------------------------------------------------
# Driver: no svv import here
# ---------------------------------------------------------------------------

def _run_attempt(spec: dict, seed: int, out_dir: Path, timeout: int) -> dict:
    env = os.environ.copy()
    env.update(THREAD_ENV)
    t0 = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker",
             json.dumps(spec), str(seed), str(out_dir)],
            capture_output=True, text=True, timeout=timeout, env=env,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error_class": "Timeout", "error": f"exceeded {timeout} s"}
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith("RESULT "):
            result = json.loads(line[len("RESULT "):])
            result["wall_seconds"] = round(time.time() - t0, 1)
            return result
    tail = (proc.stderr or proc.stdout)[-300:]
    return {"ok": False, "error_class": f"Exit{proc.returncode}", "error": tail}


def generate_spec(spec: dict, out_dir: Path, timeout: int, max_attempts: int) -> dict:
    """Try the spec's seed, then seed + 1000, + 2000, ... until one succeeds."""
    failures = []
    for attempt in range(max_attempts):
        seed = int(spec["seed"]) + 1000 * attempt
        result = _run_attempt(spec, seed, out_dir, timeout)
        if result["ok"]:
            record = result["record"]
            record["failed_seeds"] = failures
            record["wall_seconds"] = result["wall_seconds"]
            return {"ok": True, "record": record}
        failures.append({"seed": seed, "error_class": result["error_class"],
                         "error": result["error"]})
        for leftover in out_dir.glob(f"{spec['id']}*.txt"):
            leftover.unlink()
    return {"ok": False, "id": spec["id"], "failed_seeds": failures}


def environment_info() -> dict:
    import platform
    info = {"python": platform.python_version(), "platform": platform.platform(),
            "thread_env": {k: v for k, v in THREAD_ENV.items() if k.endswith("THREADS")}}
    for name in ("svv", "numpy", "scipy", "pyvista"):
        try:
            info[name] = __import__(name).__version__
        except Exception:  # noqa: BLE001
            info[name] = None
    return info


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--worker":
        return _worker_main(argv[1:])

    sys.path.insert(0, str(HERE))
    import specs as specs_mod  # noqa: PLC0415 - plain module, no package needed in the svv env

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="directory for the raw .txt files")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=None,
                    help="seconds per attempt (default: specs.attempt_timeout, which scales "
                         "with the vessel count)")
    ap.add_argument("--max-attempts", type=int, default=3,
                    help="seeds to try per network: seed, seed + 1000, seed + 2000, ...")
    ap.add_argument("--only", default=None, help="comma-separated network ids")
    ap.add_argument("--spares", action="store_true",
                    help="include the spare networks (g101...) in the plan")
    ap.add_argument("--results", default=None,
                    help="JSON file to write generation records to "
                         "(default: <out>/generation_results.json)")
    args = ap.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = Path(args.results) if args.results else out_dir / "generation_results.json"
    all_specs = specs_mod.all_specs(include_spares=args.spares)
    if args.only:
        wanted = set(args.only.split(","))
        all_specs = [s for s in all_specs if s["id"] in wanted]

    done: dict = {}
    if results_path.exists():
        done = {r["id"]: r for r in json.loads(results_path.read_text())["networks"]}
    todo = [s for s in all_specs
            if not (s["id"] in done and done[s["id"]].get("ok")
                    and (out_dir / f"{s['id']}.txt").exists())]
    # Largest first, so the long jobs do not all end up at the tail.  The log
    # therefore shows nothing but "started" lines until the first of them is done.
    todo.sort(key=lambda s: -int(s["vessels_requested"]))
    print(f"{len(all_specs)} specs, {len(todo)} to generate, {args.jobs} jobs", flush=True)

    def _job(spec):
        timeout = args.timeout or specs_mod.attempt_timeout(spec)
        print(f"  {spec['id']}: started ({spec['vessels_requested']} vessels/tree, "
              f"{spec['domain']['shape']}, limit {timeout} s per attempt)", flush=True)
        res = generate_spec(spec, out_dir, timeout, args.max_attempts)
        entry = dict(spec)
        entry["ok"] = res["ok"]
        if res["ok"]:
            entry.update(res["record"])
        else:
            entry["failed_seeds"] = res["failed_seeds"]
        return entry

    env_info = environment_info()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for future in as_completed([pool.submit(_job, s) for s in todo]):
            entry = future.result()
            done[entry["id"]] = entry
            status = "ok" if entry["ok"] else "FAILED"
            extra = (f"{entry.get('vessels_written')} vessels, {entry.get('wall_seconds')} s"
                     if entry["ok"] else str(entry["failed_seeds"][-1]["error_class"]))
            print(f"  {entry['id']}: {status} ({extra})", flush=True)
            results_path.write_text(json.dumps(
                {"environment": env_info, "gui_defaults": GUI_DEFAULTS,
                 "networks": [done[k] for k in sorted(done)]}, indent=1))
    n_ok = sum(1 for e in done.values() if e.get("ok"))
    print(f"done: {n_ok} generated, {len(done) - n_ok} failed -> {results_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
