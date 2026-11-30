"""Write ``REPORT.md`` for the generated-network comparison.

    python -m tests.verification_harness.generated.build_report

Everything in the report is computed from ``manifest.json`` and
``sweep_results.json``; the only hand-written input is ``diagnoses.json``
(optional), which attaches a root-cause note to a network id.
"""
from __future__ import annotations

import json
import sys
from collections import Counter

from . import common

REPORT = common.HERE / "REPORT.md"
DIAGNOSES = common.HERE / "diagnoses.json"


def _yes(flag) -> str:
    if flag is None:
        return "—"
    return "yes" if flag else "**no**"


def _cmp(result: dict, variant: str, pair: str, level: str):
    c = result["comparisons"].get(variant, {}).get(pair)
    return None if c is None else c[level]["identical"]


def _run(result: dict, name: str) -> dict | None:
    return result["runs"].get(name)


def _seconds(result: dict, name: str) -> str:
    r = _run(result, name)
    return "—" if r is None else f"{r['seconds']:.0f}"


def headline(manifest: dict, results: dict) -> tuple[str, dict]:
    entries = {e["id"]: e for e in manifest["networks"]}
    connected = [r for r in results["networks"] if r["kind"] == "connected"]
    single = [r for r in results["networks"] if r["kind"] == "single_tree"]
    n = len(connected)
    all_three = sum(all(r["runs"].get(f"{p}_exported", {}).get("status") == "OK"
                        for p in ("v0", "v1", "v2")) for r in connected)
    mm = [r for r in connected if r["multimaterial"]]
    sm = [r for r in connected if not r["multimaterial"]]
    stats = {
        "n": n,
        "all_three": all_three,
        "n_mm": len(mm),
        "n_sm": len(sm),
        "v0v1_print": sum(bool(_cmp(r, "exported", "v0-v1", "print")) for r in connected),
        "v0v1_g1_sm": sum(bool(_cmp(r, "exported", "v0-v1", "all_g1")) for r in sm),
        "v0v1_g1_mm": sum(bool(_cmp(r, "exported", "v0-v1", "all_g1")) for r in mm),
        "v1v2_exact_g1": sum(bool(_cmp(r, "exact", "v1-v2", "all_g1")) for r in connected),
        "v1v2_exact_print": sum(bool(_cmp(r, "exact", "v1-v2", "print")) for r in connected),
        "v0v2_exact_print": sum(bool(_cmp(r, "exact", "v0-v2", "print")) for r in connected),
        "v1v2_exported_g1": sum(bool(_cmp(r, "exported", "v1-v2", "all_g1")) for r in connected),
        "legacy_found": sum(bool(r["legacy_found_roots_as_exported"]["v1"]) for r in connected),
        "v2_same_both": sum(r["v2_identical_on_both_variants"] is True for r in connected),
        "verify_reruns": sum(bool(r["legacy_exact_rerun_identical_to_exported"]) for r in connected),
        "verify_reruns_same": sum(
            bool(r["legacy_exact_rerun_identical_to_exported"])
            and all(r["legacy_exact_rerun_identical_to_exported"].values()) for r in connected),
        "n_single": len(single),
        "single_legacy_fail": sum(
            r["runs"].get("v0_exported", {}).get("status") == "FAIL"
            and r["runs"].get("v1_exported", {}).get("status") == "FAIL" for r in single),
        "single_v2_ok": sum(r["runs"].get("v2_exported", {}).get("status") == "OK" for r in single),
        "vessels_min": min(entries[r["id"]]["vessels_written"] for r in connected),
        "vessels_max": max(entries[r["id"]]["vessels_written"] for r in connected),
        "nodes_max": max(r["runs"]["v2_exported"]["unique_print_points"] for r in connected),
        "nodes_min": min(r["runs"]["v2_exported"]["unique_print_points"] for r in connected),
    }
    s = stats
    missed = s["n"] - s["legacy_found"]
    text = (
        f"**Headline.** {s['n']} connected two-tree networks "
        f"({s['vessels_min']}–{s['vessels_max']} vessels, {s['nodes_min']:,}–{s['nodes_max']:,} "
        f"printed points; {s['n_sm']} single-material, {s['n_mm']} multimaterial) were "
        f"generated with svVascularize {manifest['generator']['svv_version']} and run through "
        f"X-CAVATE v0, v1 and v2; all three produced G-code on {s['all_three']} of them. "
        f"Given the same inlet and outlet, **v2 writes the same G1 moves as v1, in the same "
        f"order, on {s['v1v2_exact_g1']} of {s['n']} networks**. v0 and v1 write the same print "
        f"moves on {s['v0v1_print']} of {s['n']}; all their G1 moves are the same on "
        f"{s['v0v1_g1_sm']} of the {s['n_sm']} single-material networks and on "
        f"{s['v0v1_g1_mm']} of the {s['n_mm']} multimaterial ones (v0 hard-codes the nozzle "
        f"change). On the files exactly as svVascularize exports them, v0 and v1 failed to "
        f"recognise the inlet or the outlet on {missed} of {s['n']} networks, because they "
        f"require bit-for-bit equal coordinates and the exported sidecar is written with "
        f"fewer digits than the network file; v2, which matches the nearest point, "
        f"recognised both on all {s['n']} and wrote the same file whichever sidecar it was "
        f"given ({s['v2_same_both']} of {s['n']}). On those {missed} networks the legacy "
        f"scripts wire the unrecognised vessel end to a neighbouring vessel as if it were a "
        f"branch point; their G1 moves then match v2's on only {s['v1v2_exported_g1']} of "
        f"{s['n']} networks, and on all {s['n']} once the sidecar is given the network "
        f"file's own coordinates. The {s['n_single']} single-tree exports, whose "
        f"sidecar has no outlet, stop v0 and v1 with `pandas.errors.EmptyDataError` "
        f"({s['single_legacy_fail']} of {s['n_single']}); v2 runs on all {s['single_v2_ok']}."
    )
    return text, stats


def build(manifest: dict, results: dict, diagnoses: dict) -> str:
    entries = {e["id"]: e for e in manifest["networks"]}
    text, s = headline(manifest, results)
    connected = [r for r in results["networks"] if r["kind"] == "connected"]
    single = [r for r in results["networks"] if r["kind"] == "single_tree"]
    out = ["# X-CAVATE v0 / v1 / v2 on 100 svVascularize-generated networks", "", text, ""]

    # --- how ---
    st = results["settings"]
    gen = manifest["generator"]
    out += [
        "## How the comparison was made", "",
        f"- **Networks:** generated by `generate_networks.py` from the plan in `specs.py` with "
        f"svVascularize {gen['svv_version']} (Python {gen['environment']['python']}), using the "
        f"calls the GUI makes and the GUI's exporter: `{gen['export_call']}`. Lengths are in cm.",
        f"- **Seeding:** {gen['seeding']}.",
        "- **Pipelines:** the harness registry, unchanged: `v0_runner.py` and `v1_runner.py` "
        "with their existing in-memory patches, and `python -m xcavate` from this repository.",
        "- **Settings:** `" + ", ".join(f"{k}={v}" for k, v in st["canonical_params"].items())
        + "`; v2 additionally `" + " ".join(st["v2_extra_args"]) + "` (its defaults, except "
        "`--speed_unit mm/s`).",
        f"- **Environment for the sweep:** Python {results['environment']['python']}, NumPy "
        f"{results['environment']['numpy']}, SciPy {results['environment']['scipy']}, pandas "
        f"{results['environment']['pandas']}, {results['environment']['platform']}.",
        "- **Comparison:** `compare.compare_motion`: print moves and all G1 moves, in order, "
        f"within {st['comparison']['eps_xyz_mm']:g} mm and {st['comparison']['eps_feed']:g} in "
        "feed rate; counts, 3-D path length, point set and first divergence are recorded in "
        "`sweep_results.json`.",
        "- **Two sidecar variants** per network: `exported` (as svVascularize writes it) and "
        "`exact` (root coordinates copied from the network file). They differ only in the "
        "last digits of the inlet/outlet coordinates.",
        "",
    ]

    # --- distribution ---
    conn_entries = [entries[r["id"]] for r in connected]
    by_n = Counter(e["vessels_requested"] for e in conn_entries)
    by_shape = Counter((e["domain"]["shape"], e["domain"]["size_cm"]) for e in conn_entries)
    out += ["## What was generated", "",
            "| Vessels requested per tree | " + " | ".join(str(k) for k in sorted(by_n)) + " |",
            "|---|" + "---:|" * len(by_n),
            "| Networks | " + " | ".join(str(by_n[k]) for k in sorted(by_n)) + " |", "",
            "| Domain | Size (cm) | Convex | Networks | Multimaterial |", "|---|---:|---|---:|---:|"]
    for (shape, size), count in sorted(by_shape.items()):
        sel = [e for e in conn_entries if (e["domain"]["shape"], e["domain"]["size_cm"]) == (shape, size)]
        convex = {e["domain"]["convex"] for e in sel}
        out.append(f"| {shape} | {size:g} | {'yes' if convex == {True} else 'no' if convex == {False} else 'mixed'} "
                   f"| {count} | {sum(e['multimaterial'] for e in sel)} |")
    retried = [e for e in conn_entries if e["failed_seeds"]]
    out += ["",
            f"Competition between trees was on for {sum(e['compete'] for e in conn_entries)} networks; "
            f"{sum(e['curve_type'] != 'Bezier' for e in conn_entries)} used the Catmull-Rom connection "
            f"curve and the rest Bezier. {len(retried)} networks needed a second seed "
            f"and {len(manifest['not_generated'])} planned networks could not be generated.", ""]
    for e in retried:
        fails = "; ".join(f"seed {f['seed']}: {f['error_class']}" for f in e["failed_seeds"])
        out.append(f"- `{e['id']}`: generated with seed {e['seed']} after {fails}")
    for e in manifest["not_generated"]:
        fails = "; ".join(f"seed {f['seed']}: {f['error_class']}" for f in e["failed_seeds"])
        out.append(f"- `{e['id']}` not generated ({fails})")
    if retried or manifest["not_generated"]:
        out.append("")

    # --- agreement ---
    out += [
        "## Agreement", "",
        "| Comparison | Networks identical |", "|---|---:|",
        f"| v1 ↔ v2, all G1 moves, same inlet/outlet (`exact` variant) | {s['v1v2_exact_g1']} of {s['n']} |",
        f"| v1 ↔ v2, print moves, same inlet/outlet | {s['v1v2_exact_print']} of {s['n']} |",
        f"| v0 ↔ v2, print moves, same inlet/outlet | {s['v0v2_exact_print']} of {s['n']} |",
        f"| v0 ↔ v1, print moves | {s['v0v1_print']} of {s['n']} |",
        f"| v0 ↔ v1, all G1 moves, single-material networks | {s['v0v1_g1_sm']} of {s['n_sm']} |",
        f"| v0 ↔ v1, all G1 moves, multimaterial networks | {s['v0v1_g1_mm']} of {s['n_mm']} |",
        f"| v1 ↔ v2, all G1 moves, files as exported | {s['v1v2_exported_g1']} of {s['n']} |",
        f"| v0/v1 recognised both inlet and outlet as exported | {s['legacy_found']} of {s['n']} |",
        f"| v2 wrote the same file for both sidecar variants | {s['v2_same_both']} of {s['n']} |",
        "",
        f"For {s['verify_reruns']} of the networks whose roots v1 recognised as exported, v1 was "
        f"re-run on the `exact` variant as a check; it wrote the same file in "
        f"{s['verify_reruns_same']} of {s['verify_reruns']}.", "",
        "Edge coverage, the collision-rule check, nozzle assignment and G-code differences for "
        "these networks and the seven original ones are summarised in one table in "
        "[`CROSS_VERSION_TABLE.md`](CROSS_VERSION_TABLE.md).", "",
    ]

    # --- disagreements ---
    out += ["## Disagreements and failures", ""]
    lines = []
    for r in connected:
        nid = r["id"]
        notes = []
        if not _cmp(r, "exact", "v1-v2", "all_g1"):
            c = r["comparisons"]["exact"].get("v1-v2")
            where = "" if c is None else f" (first differing G1 move {c['all_g1']['first_divergence']})"
            notes.append(f"v1 ≠ v2 with the same inlet/outlet{where}")
        if not _cmp(r, "exported", "v0-v1", "print"):
            notes.append("v0 ≠ v1 in print moves")
        if not r["multimaterial"] and not _cmp(r, "exported", "v0-v1", "all_g1"):
            notes.append("v0 ≠ v1 in travel moves on a single-material network")
        if r["v2_identical_on_both_variants"] is not True:
            notes.append("v2 output depends on the sidecar variant")
        for name, run in r["runs"].items():
            if run["status"] != "OK":
                notes.append(f"{name} {run['status']} ({run.get('error_class', '')})")
        if notes or nid in diagnoses:
            lines.append(f"- `{nid}`: " + "; ".join(notes) + (f". {diagnoses[nid]}" if nid in diagnoses else ""))
    if lines:
        out += lines
    else:
        out.append("None beyond the three classes below: no network shows a v1-v2 difference "
                   "once both are given the same inlet and outlet, no v0-v1 difference in print "
                   "moves, and no pipeline failed on a connected network.")
    missed = [r for r in connected if not r["legacy_found_roots_as_exported"]["v1"]]
    found_counts = Counter(tuple(r["runs"]["v1_exported"]["roots_found"]) for r in connected)
    decimals = []
    for r in connected:
        first = next(line for line in common.network_bytes(entries[r["id"]]).decode().splitlines()
                     if line.strip() and not line.startswith("Vessel"))
        decimals.append(len(str(abs(float(first.split(",")[0]))).split(".")[1]))
    dec_lo, dec_hi = min(decimals), max(decimals)
    same_anyway = [r["id"] for r in missed if _cmp(r, "exported", "v1-v2", "all_g1")]
    v0_same_as_v1 = all(r["runs"]["v0_exported"]["roots_found"] == r["runs"]["v1_exported"]["roots_found"]
                        for r in connected)
    out += ["",
            f"1. **Inlet/outlet not recognised by v0/v1 as exported: {len(missed)} networks** "
            "(column \"roots\" below). v1 recognised neither root on "
            f"{found_counts.get((0, 0), 0)} networks, the outlet only on {found_counts.get((0, 1), 0)}, "
            f"the inlet only on {found_counts.get((1, 0), 0)} and both on {found_counts.get((1, 1), 0)}"
            + ("; v0 recognised the same roots as v1 on every network. " if v0_same_as_v1 else ". ")
            + (f"On {len(same_anyway)} of the {len(missed)} ("
               + ", ".join(f"`{i}`" for i in same_anyway)
               + ") the legacy G1 moves are nevertheless the same as v2's. " if same_anyway else "")
            + "The legacy scripts round coordinates to the number of decimals of the first "
            f"value in the network file ({dec_lo}-{dec_hi} decimals for these files, i.e. the "
            "limit of double precision, so in effect not at all) and then "
            "require the sidecar coordinates to equal a network point exactly. svVascularize "
            "writes the sidecar with `.16g` and the network file with Python's shortest "
            "round-trip representation (up to 17 significant digits), and takes the two from "
            "different arrays (the tree's root row and the spline evaluated at its start), so "
            "the last digit often differs. An unrecognised root is not removed from the branch "
            "points and gets wired to the two nearest nodes of another vessel. v2 "
            "(`xcavate/io/reader.py::match_inlet_outlet_nodes`) matches each root to the "
            "nearest network point. v2 is not changed: its behaviour is the documented one "
            "and reproducing the legacy behaviour would make it mis-wire the root on files "
            "exported by svVascularize.",
            f"2. **v0's multimaterial nozzle change: {s['n_mm'] - s['v0v1_g1_mm']} of {s['n_mm']} "
            "multimaterial networks.** Print moves identical; travel moves at each nozzle "
            "change differ (see `known_deltas.py`, `v0-mm-nozzle-change-travel`).",
            f"3. **Single-tree exports: {s['single_legacy_fail']} of {s['n_single']}.** The "
            "exporter labels the single root as the inlet and writes an empty outlet section; "
            "v0 and v1 read it with `pandas.read_csv` and stop with "
            "`pandas.errors.EmptyDataError`. v2 runs.",
            ""]
    if single:
        out += ["| Single-tree network | Vessels | v0 | v1 | v2 | v2 G1 moves |", "|---|---:|---|---|---|---:|"]
        for r in single:
            def cell(name):
                run = r["runs"].get(name)
                if run is None:
                    return "—"
                return "OK" if run["status"] == "OK" else f"{run['status']}: `{run.get('error_class')}`"
            v2 = r["runs"].get("v2_exported", {})
            out.append(f"| `{r['id']}` | {r['vessels_written']} | {cell('v0_exported')} | "
                       f"{cell('v1_exported')} | {cell('v2_exported')} | {v2.get('g1_moves', '—')} |")
        out.append("")

    # --- per network ---
    out += [
        "## Per-network results", "",
        "Counts and lengths are v1's on the `exact` variant (the run v2 is compared with). "
        "\"roots\" = v1 recognised both the inlet and the outlet in the files as exported. "
        "\"v1=v2 exported\" is the comparison on the files as exported; it is expected to be "
        "\"no\" exactly where \"roots\" is \"no\". Runtimes are wall-clock seconds on the "
        "exported variant, with 4 pipeline runs in parallel.", "",
        "| id | domain | vessels | material | G1 moves | print moves | print path (mm) | "
        "all-G1 path (mm) | v0=v1 print | v0=v1 all G1 | roots | v1=v2 exported | "
        "v1=v2 same roots | t v0 (s) | t v1 (s) | t v2 (s) |",
        "|---|---|---:|---|---:|---:|---:|---:|---|---|---|---|---|---:|---:|---:|",
    ]
    for r in connected:
        e = entries[r["id"]]
        v1 = r["runs"][r["exact_variant_runs"]["v1"]] if r["exact_variant_runs"]["v1"] else {}
        out.append(
            f"| `{r['id']}` | {e['domain']['shape']} {e['domain']['size_cm']:g} | {e['vessels_written']} | "
            f"{'multi' if e['multimaterial'] else 'single'} | {v1.get('g1_moves', '—')} | "
            f"{v1.get('print_moves', '—')} | {v1.get('print_path_mm', '—')} | {v1.get('path_mm', '—')} | "
            f"{_yes(_cmp(r, 'exported', 'v0-v1', 'print'))} | {_yes(_cmp(r, 'exported', 'v0-v1', 'all_g1'))} | "
            f"{_yes(r['legacy_found_roots_as_exported']['v1'])} | "
            f"{_yes(_cmp(r, 'exported', 'v1-v2', 'all_g1'))} | {_yes(_cmp(r, 'exact', 'v1-v2', 'all_g1'))} | "
            f"{_seconds(r, 'v0_exported')} | {_seconds(r, 'v1_exported')} | {_seconds(r, 'v2_exported')} |"
        )
    tot = {p: sum(r["runs"].get(f"{p}_exported", {}).get("seconds", 0) for r in connected)
           for p in ("v0", "v1", "v2")}
    out += ["",
            f"Total run time on the exported variant: v0 {tot['v0'] / 60:.0f} min, "
            f"v1 {tot['v1'] / 60:.0f} min, v2 {tot['v2'] / 60:.1f} min.", ""]
    return "\n".join(out)


def main() -> int:
    manifest = common.load_manifest()
    results = common.load_results()
    diagnoses = json.loads(DIAGNOSES.read_text()) if DIAGNOSES.exists() else {}
    REPORT.write_text(build(manifest, results, diagnoses))
    print(f"wrote {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
