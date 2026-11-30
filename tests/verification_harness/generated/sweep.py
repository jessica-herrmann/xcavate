"""Run X-CAVATE v0, v1 and v2 on the generated networks and archive the G-code.

    python -m tests.verification_harness.generated.sweep --jobs 4

Uses the harness's pipeline registry unchanged: the same in-memory legacy
patches (``v0_runner.py`` / ``v1_runner.py``), the same canonical parameters
(``pipelines.CANONICAL_PARAMS``) and the same v2 arguments (v2's defaults
plus ``--speed_unit mm/s``).

What is run, per network (see ``common.py`` for the two input variants):

* ``exported`` variant: v0, v1 and v2.  These are the inputs exactly as the
  svVascularize GUI workflow writes them.
* ``exact`` variant: v2 always (it must write the same file as on the
  exported variant).  v0 and v1 are run on it when, on the exported variant,
  they failed to recognise the inlet or the outlet; otherwise the two
  sidecars are the same numbers to the legacy scripts and the exported run
  already is the exact run.  ``--verify-exact N`` re-runs v1 on the exact
  variant for the N smallest of those networks anyway, to check that.

Runs are cached in ``work/sweep_state.json``; re-running resumes.  When all
runs are done the G-code is compressed into ``expected/`` and
``sweep_results.json`` is written (``--finalize-only`` redoes just that).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from ..compare import compare_motion
from ..parse_gcode import parse_text
from ..pipelines import CANONICAL_PARAMS, PIPELINES, Case, build_args_v1, build_args_v2
from ..run_verification import run_one
from . import common

STATE = common.WORK / "sweep_state.json"
RUNS = common.WORK / "runs"
RAW_GCODE = common.WORK / "gcode"

_PIPELINES = {p.name: p for p in PIPELINES}
_ERROR_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning))\b")


# ---------------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------------

def _error_class(stderr_excerpt: str) -> str:
    """Exception class named on the last traceback line, e.g. ``pandas.errors.EmptyDataError``."""
    for line in reversed(stderr_excerpt.strip().splitlines()):
        m = _ERROR_LINE.match(line.strip())
        if m:
            return m.group(1)
    return "unknown"


def _roots_found(wd: Path, pipeline: str) -> list[int] | None:
    """[n_inlet_nodes, n_outlet_nodes] the pipeline identified, from special_nodes.txt."""
    path = wd / "special_nodes.txt" if pipeline == "v0" else wd / "outputs" / "graph" / "special_nodes.txt"
    if not path.exists():
        return None
    text = path.read_text()
    counts = []
    for label in ("Inlet nodes:", "Outlet nodes:"):
        m = re.search(re.escape(label) + r"\s*\[(.*?)\]", text, re.S)
        if m is None:
            return None
        counts.append(len(re.findall(r"\d+", m.group(1).replace("np.int64", ""))))
    return counts


def run_task(entry: dict, variant: str, pipeline: str, timeout: int) -> dict:
    case_dir = RUNS / entry["id"] / variant
    net, io = common.materialize(entry, variant, case_dir / "input")
    case = Case(network=net, inletoutlet=io, multimaterial=bool(entry["multimaterial"]),
                slug=entry["id"])
    t0 = time.time()
    res = run_one(case, _PIPELINES[pipeline], case_dir, timeout=timeout)
    seconds = round(time.time() - t0, 1)
    record: dict = {"status": res.status, "seconds": seconds, "exit_code": res.exit_code}
    wd = case_dir / pipeline
    if res.status != "OK":
        record["error_class"] = "Timeout" if res.status == "TIMEOUT" else _error_class(res.stderr_excerpt)
        record["error_tail"] = res.stderr_excerpt.strip().splitlines()[-1][:200] if res.stderr_excerpt.strip() else ""
        return record
    src = res.gcode_paths[0]
    data = src.read_bytes()
    dst = RAW_GCODE / entry["id"] / f"{pipeline}_{variant}.txt"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    m = res.metrics
    record.update({
        "gcode_file": src.name,
        "sha256": common.sha256(data),
        "bytes": len(data),
        "roots_found": _roots_found(wd, pipeline),
        "g1_moves": m.g1_count,
        "print_moves": m.print_move_count,
        "path_mm": round(m.total_path_length_mm, 3),
        "print_path_mm": round(m.print_path_length_mm, 3),
        "unique_print_points": m.unique_print_points,
        "nozzle_transitions": m.multimat_transitions,
    })
    # the legacy working directories are large; keep only what was recorded
    shutil.rmtree(wd, ignore_errors=True)
    return record


# ---------------------------------------------------------------------------
# Task planning
# ---------------------------------------------------------------------------

def _key(net_id: str, variant: str, pipeline: str) -> str:
    return f"{net_id}/{variant}/{pipeline}"


def _legacy_found_all_roots(state: dict, entry: dict, pipeline: str) -> bool | None:
    rec = state.get(_key(entry["id"], "exported", pipeline))
    if rec is None or rec["status"] != "OK" or rec.get("roots_found") is None:
        return None
    return rec["roots_found"] == [entry["n_inlets"], entry["n_outlets"]]


def phase1_tasks(entries: list[dict], pipelines: set[str]) -> list[tuple[dict, str, str]]:
    tasks = []
    for e in entries:
        for p in ("v0", "v1", "v2"):
            if p in pipelines:
                tasks.append((e, "exported", p))
        if "v2" in pipelines and e["kind"] == "connected":
            tasks.append((e, "exact", "v2"))
    return tasks


def phase2_tasks(entries: list[dict], state: dict, pipelines: set[str],
                 verify_exact: int) -> list[tuple[dict, str, str]]:
    tasks = []
    matched = []
    for e in entries:
        if e["kind"] != "connected":
            continue
        found = {p: _legacy_found_all_roots(state, e, p) for p in ("v0", "v1")}
        if found["v0"] is False or found["v1"] is False:
            tasks += [(e, "exact", p) for p in ("v0", "v1") if p in pipelines]
        elif found["v1"]:
            matched.append(e)
    matched.sort(key=lambda e: e["vessels_written"])
    if "v1" in pipelines:
        tasks += [(e, "exact", "v1") for e in matched[:verify_exact]]
    return tasks


def run_tasks(tasks, state: dict, jobs: int, timeout: int, force: bool) -> None:
    todo = [t for t in tasks if force or _key(t[0]["id"], t[1], t[2]) not in state]
    # legacy cost grows with the square of the network size: longest first
    todo.sort(key=lambda t: (t[2] == "v2", -t[0]["vessels_written"]))
    print(f"  {len(tasks)} runs planned, {len(todo)} to do", flush=True)
    if not todo:
        return
    t_start = time.time()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(run_task, e, v, p, timeout): (e, v, p) for e, v, p in todo}
        for n_done, fut in enumerate(as_completed(futures), start=1):
            e, v, p = futures[fut]
            try:
                rec = fut.result()
            except Exception as exc:  # noqa: BLE001 - a harness error, not a pipeline failure
                rec = {"status": "HARNESS_ERROR", "seconds": 0.0,
                       "error_class": type(exc).__name__, "error_tail": str(exc)[:200]}
            state[_key(e["id"], v, p)] = rec
            STATE.write_text(json.dumps(state, indent=1))
            extra = rec.get("error_class", "")
            print(f"  [{n_done}/{len(todo)} {time.time() - t_start:6.0f}s] {e['id']} {v} {p}: "
                  f"{rec['status']} {rec['seconds']}s {extra}", flush=True)


# ---------------------------------------------------------------------------
# Finalize: compare, compress, write sweep_results.json
# ---------------------------------------------------------------------------

def _diff_summary(d) -> dict:
    out = {
        "identical": d.identical,
        "moves": [d.move_count_a, d.move_count_b],
        "first_divergence": d.first_divergence_index,
    }
    if d.identical:
        out["max_xyz_dev"] = d.max_xyz_dev
        out["max_f_dev"] = d.max_f_dev
    if d.scope == "print":
        out["same_point_set"] = d.same_point_set
        out["same_point_multiset"] = d.same_point_multiset
        out["unique_points"] = [d.unique_points_a, d.unique_points_b]
        out["extra_visits"] = [d.extra_visits_a, d.extra_visits_b]
    return out


def _compare(a_moves, b_moves, pair) -> dict:
    print_diff, g1_diff = compare_motion(a_moves, b_moves, pair=pair)
    return {"print": _diff_summary(print_diff), "all_g1": _diff_summary(g1_diff)}


def finalize(entries: list[dict], state: dict) -> dict:
    if common.EXPECTED.exists():
        shutil.rmtree(common.EXPECTED)
    results = []
    for e in entries:
        nid = e["id"]
        runs = {f"{p}_{v}": state[_key(nid, v, p)]
                for v in common.VARIANTS for p in common.PIPELINE_NAMES
                if _key(nid, v, p) in state}
        raw: dict[str, bytes] = {}
        for name, rec in runs.items():
            if rec["status"] == "OK":
                raw[name] = (RAW_GCODE / nid / f"{name}.txt").read_bytes()

        # Archive each distinct file once; later names that are byte-identical
        # to an earlier one point at it.
        archive: dict[str, str] = {}
        stored: dict[str, str] = {}          # sha256 -> stored name
        for name in ("v0_exported", "v1_exported", "v2_exported",
                     "v0_exact", "v1_exact", "v2_exact"):
            if name not in raw:
                continue
            digest = common.sha256(raw[name])
            if digest not in stored:
                stored[digest] = name
                common.write_xz(common.expected_path(nid, name), raw[name])
            archive[name] = stored[digest]

        def legacy_exact(p: str) -> str | None:
            """Name of the run that stands for pipeline ``p`` on the exact variant."""
            if f"{p}_exact" in raw:
                return f"{p}_exact"
            if _legacy_found_all_roots(state, e, p):
                return f"{p}_exported"      # same numbers to the legacy script
            return None

        parsed = {name: parse_text(data.decode()) for name, data in raw.items()}
        comparisons: dict = {"exported": {}, "exact": {}}
        for a, b in (("v0", "v1"), ("v1", "v2"), ("v0", "v2")):
            na, nb = f"{a}_exported", f"{b}_exported"
            if na in parsed and nb in parsed:
                comparisons["exported"][f"{a}-{b}"] = _compare(parsed[na], parsed[nb], (a, b))
        exact_names = {"v0": legacy_exact("v0"), "v1": legacy_exact("v1"),
                       "v2": "v2_exact" if "v2_exact" in raw else None}
        for a, b in (("v0", "v1"), ("v1", "v2"), ("v0", "v2")):
            na, nb = exact_names[a], exact_names[b]
            if na and nb:
                comparisons["exact"][f"{a}-{b}"] = _compare(parsed[na], parsed[nb], (a, b))

        results.append({
            "id": nid,
            "kind": e["kind"],
            "vessels_written": e["vessels_written"],
            "multimaterial": e["multimaterial"],
            "runs": runs,
            "archive": archive,
            "exact_variant_runs": exact_names,
            "legacy_found_roots_as_exported": {
                p: _legacy_found_all_roots(state, e, p) for p in ("v0", "v1")},
            "v2_identical_on_both_variants": (
                raw["v2_exported"] == raw["v2_exact"]
                if "v2_exported" in raw and "v2_exact" in raw else None),
            "legacy_exact_rerun_identical_to_exported": {
                p: (raw[f"{p}_exact"] == raw[f"{p}_exported"])
                for p in ("v0", "v1")
                if f"{p}_exact" in raw and f"{p}_exported" in raw
                and _legacy_found_all_roots(state, e, p)},
            "comparisons": comparisons,
        })
        print(f"  finalized {nid}", flush=True)

    import platform

    import numpy
    import pandas
    import scipy

    dummy = Case(network=Path("N"), inletoutlet=Path("IO"), multimaterial=False, slug="x")
    v1_args = build_args_v1(dummy, CANONICAL_PARAMS)
    out = {
        "settings": {
            "canonical_params": CANONICAL_PARAMS,
            "v2_extra_args": build_args_v2(dummy, CANONICAL_PARAMS)[len(v1_args):],
            "comparison": {"eps_xyz_mm": 1e-6, "eps_feed": 1e-6},
        },
        "environment": {
            "python": platform.python_version(), "platform": platform.platform(),
            "numpy": numpy.__version__, "scipy": scipy.__version__,
            "pandas": pandas.__version__,
        },
        "networks": results,
    }
    common.RESULTS.write_text(json.dumps(out, indent=1))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=3600, help="seconds per pipeline run")
    ap.add_argument("--only", default=None, help="comma-separated network ids")
    ap.add_argument("--pipelines", default="v0,v1,v2")
    ap.add_argument("--verify-exact", type=int, default=10,
                    help="re-run v1 on the exact variant for this many networks whose roots "
                         "v1 already recognised as exported (default 10)")
    ap.add_argument("--force", action="store_true", help="ignore cached runs")
    ap.add_argument("--finalize-only", action="store_true")
    args = ap.parse_args(argv)

    manifest = common.load_manifest()
    entries = common.networks(manifest, kind=None)
    if args.only:
        wanted = set(args.only.split(","))
        entries = [e for e in entries if e["id"] in wanted]
    pipelines = set(args.pipelines.split(","))
    common.WORK.mkdir(exist_ok=True)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}

    if not args.finalize_only:
        print("phase 1: exported variant (v0, v1, v2) and exact variant (v2)", flush=True)
        run_tasks(phase1_tasks(entries, pipelines), state, args.jobs, args.timeout, args.force)
        print("phase 2: exact variant for the legacy scripts where needed", flush=True)
        run_tasks(phase2_tasks(entries, state, pipelines, args.verify_exact),
                  state, args.jobs, args.timeout, args.force)
    if args.only:
        print("partial sweep (--only): not finalizing")
        return 0
    print("finalizing", flush=True)
    finalize(entries, state)
    print(f"wrote {common.RESULTS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
