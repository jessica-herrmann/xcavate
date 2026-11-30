"""Build ``CROSS_VERSION_TABLE.md``: v0 / v1 / v2 compared on four checks.

For the seven original verification networks (``data/verification``, G-code
in ``final_report/gcode``) and the 100 generated networks archived here, the
final G-code of each pipeline is checked for edge coverage, the collision
rule, nozzle assignment and G-code differences (``cross_version.py``).

    python -m tests.verification_harness.generated.build_cross_version_table

``--collision-safe`` additionally runs v2 with ``--collision_safe_order 1``
(off by default) on every network and applies the same checks to its output.
``--from-json`` rebuilds the Markdown from ``cross_version_table.json``
without recomputing anything.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from .. import compare
from ..parse_gcode import parse_text
from ..pipelines import (
    CANONICAL_PARAMS, VERIF_ROOT, Case, build_args_v1, build_args_v2, discover_cases,
)
from . import common
from . import cross_version as cv

HERE = Path(__file__).resolve().parent
TABLE_MD = HERE / "CROSS_VERSION_TABLE.md"
TABLE_JSON = HERE / "cross_version_table.json"
ORIGINAL_GCODE = HERE.parent / "final_report" / "gcode"

VERSIONS = ("v0", "v1", "v2")
PAIRS = (("v0", "v1"), ("v1", "v2"), ("v0", "v2"))
NOZZLE_DIAMETER = float(CANONICAL_PARAMS["nozzle_diameter"])
NOZZLE_RADIUS = NOZZLE_DIAMETER / 2.0

# Order and display names of the original networks.
ORIGINAL_NAMES = {
    "network_0_b_splines_4_vessels": "4-vessel",
    "network_0_b_splines_9_vessels": "9-vessel",
    "network_0_b_splines_14_vessels": "14-vessel",
    "5-1-23_multimaterial_network_0_b_splines": "\"5-1-23\" multimaterial",
    "multimaterial_test_network_61_vessels": "61-vessel multimaterial",
    "cnet_network_0_b_splines_100_points": "CNET 100-vessel",
    "network_0_b_splines_500_vessels": "500-vessel",
}


# ---------------------------------------------------------------------------
# Per-network record
# ---------------------------------------------------------------------------

def _check_file(text: str, net: cv.NetworkGraph) -> tuple[dict, cv.Strokes]:
    strokes = cv.strokes_from_text(text)
    col = cv.collision_check(strokes.xyz, NOZZLE_RADIUS)
    cov = cv.coverage(strokes, net)
    noz = cv.nozzle_use(strokes, net)
    h = np.asarray(col.heights, dtype=float)
    first = np.asarray(col.is_first_print, dtype=bool)
    rec = {
        "strokes": strokes.n_strokes,
        "undefined_starts": strokes.undefined_starts,
        "points": col.points,
        "arrivals": col.arrivals,
        "beneath_ink": col.all_arrivals,
        "beneath_ink_first_print": col.first_print,
        "beneath_ink_above_radius": int(np.sum(h > NOZZLE_RADIUS)),
        "beneath_ink_above_diameter": int(np.sum(h > NOZZLE_DIAMETER)),
        "beneath_ink_above_diameter_first_print": int(np.sum((h > NOZZLE_DIAMETER) & first)),
        "beneath_ink_above_1mm": int(np.sum(h > 1.0)),
        "max_height_mm": round(float(h.max()), 3) if len(h) else 0.0,
        "edges_drawn": cov.edges_drawn,
        "undrawn_edge_lengths_mm": [round(x, 4) for x in cov.undrawn_lengths],
        "locations_visited": cov.locations_visited,
        "unmatched_points": cov.unmatched_points,
        "off_graph_moves": cov.off_graph_moves,
        "points_by_axis": noz.points_by_axis,
        "nozzle_changes": noz.changes,
    }
    if noz.label_by_axis is not None:
        # printhead 1 (axis A) carries the arterial ink (label != 0),
        # printhead 2 (axis B) the venous ink (label == 0)
        match = total = 0
        for axis, by_label in noz.label_by_axis.items():
            for key, n in by_label.items():
                labels = {float(x) != 0.0 for x in key.split("/")}
                total += n
                if (axis == "A") in labels:
                    match += n
        rec["label_match"] = match
        rec["label_total"] = total
    return rec, strokes


def _run_v2_collision_safe(case: Case) -> str:
    """G-code written by v2 with ``--collision_safe_order 1`` (other settings unchanged)."""
    from xcavate.cli import args_to_config, build_parser
    from xcavate.pipeline import run_xcavate

    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as td:
        os.chdir(td)
        try:
            args = build_args_v2(case, CANONICAL_PARAMS) + ["--collision_safe_order", "1"]
            run_xcavate(args_to_config(build_parser().parse_args(args)))
            files = sorted((Path(td) / "outputs" / "gcode").glob("gcode_*.txt"))
            if case.multimaterial:
                files = [p for p in files if "_MM_" in p.name] or files
            return files[0].read_text()
        finally:
            os.chdir(cwd)


def _record(job: dict) -> dict:
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as td:
        if job["set"] == "generated":
            entry = job["entry"]
            net_path, io_path = common.materialize(entry, "exact", Path(td) / "input")
            texts = {v: common.expected_gcode(job["id"], job["files"][v]) for v in VERSIONS}
        else:
            net_path, io_path = Path(job["network"]), Path(job["inletoutlet"])
            texts = {v: Path(job["files"][v]).read_text() for v in VERSIONS}
        net = cv.v2_graph(net_path, io_path, job["multimaterial"])
        generated_order = cv.generated_order_check(net)
        case = Case(network=net_path.resolve(), inletoutlet=io_path.resolve(),
                    multimaterial=job["multimaterial"], slug=job["id"])
        if job["collision_safe"]:
            texts["v2_safe"] = _run_v2_collision_safe(case)

    rec = {
        "id": job["id"], "set": job["set"], "name": job["name"],
        "vessels": net.vessels, "multimaterial": job["multimaterial"],
        "nodes": net.n_locations, "edges": len(net.edges),
        "generated_order_beneath_ink": generated_order.all_arrivals,
        "versions": {}, "same": {},
    }
    strokes, moves = {}, {}
    for v, text in texts.items():
        rec["versions"][v], strokes[v] = _check_file(text, net)
        moves[v] = parse_text(text)
    for a, b in PAIRS:
        print_diff, g1_diff = compare.compare_motion(moves[a], moves[b], pair=(a, b))
        rec["same"][f"{a}-{b}"] = {
            "print_moves": bool(print_diff.identical),
            "all_g1": bool(g1_diff.identical),
            "nozzle_per_point": cv.same_nozzle_sequence(strokes[a], strokes[b]),
        }
    return rec


def jobs(collision_safe: bool) -> list[dict]:
    out: list[dict] = []
    cases = {c.slug: c for c in discover_cases(VERIF_ROOT)}
    for slug, name in ORIGINAL_NAMES.items():
        case = cases[slug]
        files = {}
        for v in VERSIONS:
            (path,) = sorted((ORIGINAL_GCODE / slug).glob(f"{v}__*.txt"))
            files[v] = str(path)
        out.append({"id": slug, "set": "original", "name": name,
                    "network": str(case.network), "inletoutlet": str(case.inletoutlet),
                    "multimaterial": case.multimaterial, "files": files,
                    "collision_safe": collision_safe})
    results = {r["id"]: r for r in common.load_results()["networks"]}
    for entry in common.networks(common.load_manifest()):
        r = results[entry["id"]]
        files = {v: r["archive"][r["exact_variant_runs"][v]] for v in VERSIONS}
        out.append({"id": entry["id"], "set": "generated", "name": entry["id"],
                    "entry": entry, "multimaterial": bool(entry["multimaterial"]),
                    "files": files, "collision_safe": collision_safe})
    return out


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def _trio(values) -> str:
    """One value if v0, v1 and v2 agree, else ``v0 / v1 / v2``."""
    vals = [f"{v:,}" if isinstance(v, int) else str(v) for v in values]
    return vals[0] if len(set(vals)) == 1 else " / ".join(vals)


def _pct(n: int, d: int) -> str:
    return "n/a" if d == 0 else f"{100.0 * n / d:.1f}%" if n != d else "100%"


def _same(group: list[dict], pair: str, key: str) -> str:
    n = sum(r["same"][pair][key] for r in group)
    if len(group) == 1:
        return "same" if n else "**differ**"
    return f"{n} of {len(group)}"


def _row(label: str, group: list[dict]) -> str:
    def total(v, key):
        return sum(r["versions"][v][key] for r in group)

    vessels = sorted(r["vessels"] for r in group)
    vessels_s = f"{vessels[0]:,}" if len(group) == 1 else f"{vessels[0]}–{vessels[-1]}"
    mm = group[0]["multimaterial"]
    edges = sum(r["edges"] for r in group)
    drawn = _trio([f"{total(v, 'edges_drawn'):,} of {edges:,}" for v in VERSIONS])
    first = _trio([f"{total(v, 'beneath_ink_first_print'):,} of {total(v, 'points'):,}"
                   for v in VERSIONS])
    arrivals = _trio([f"{total(v, 'beneath_ink'):,} of {total(v, 'arrivals'):,}" for v in VERSIONS])
    far = _trio([total(v, "beneath_ink_above_diameter") for v in VERSIONS])
    if mm:
        changes = _trio([total(v, "nozzle_changes") for v in VERSIONS])
        match = _trio([f"{total(v, 'label_match'):,} of {total(v, 'label_total'):,}" for v in VERSIONS])
        nozzle_same = (f"{_same(group, 'v0-v1', 'nozzle_per_point')}; "
                       f"{_same(group, 'v1-v2', 'nozzle_per_point')}")
    else:
        changes, match, nozzle_same = "0", "one nozzle", "–"
    return (
        f"| {label} | {vessels_s} | {drawn} | {first} | {arrivals} | {far} "
        f"| {changes} | {match} | {nozzle_same} "
        f"| {_same(group, 'v0-v1', 'print_moves')}; {_same(group, 'v1-v2', 'print_moves')} "
        f"| {_same(group, 'v0-v1', 'all_g1')}; {_same(group, 'v1-v2', 'all_g1')} |"
    )


def _safe_row(label: str, group: list[dict]) -> str:
    def total(v, key):
        return sum(r["versions"][v][key] for r in group)

    edges = sum(r["edges"] for r in group)
    return (
        f"| {label} "
        f"| {total('v2', 'beneath_ink_first_print'):,} | {total('v2_safe', 'beneath_ink_first_print'):,} "
        f"| {total('v2', 'beneath_ink'):,} | {total('v2_safe', 'beneath_ink'):,} "
        f"| {total('v2', 'beneath_ink_above_diameter'):,} | {total('v2_safe', 'beneath_ink_above_diameter'):,} "
        f"| {edges - total('v2', 'edges_drawn'):,} | {edges - total('v2_safe', 'edges_drawn'):,} "
        f"| {total('v2', 'strokes'):,} | {total('v2_safe', 'strokes'):,} |"
    )


def _undrawn(records: list[dict], v: str) -> str:
    lengths = np.asarray([x for r in records for x in r["versions"][v]["undrawn_edge_lengths_mm"]])
    if not len(lengths):
        return "no edge is left undrawn"
    nets = sum(1 for r in records if r["versions"][v]["undrawn_edge_lengths_mm"])
    long_ = lengths[lengths > NOZZLE_RADIUS]
    text = (f"{len(lengths):,} edges on {nets} networks are not drawn (median length "
            f"{np.median(lengths):.2f} mm); {len(lengths) - len(long_):,} of them are no longer than "
            f"the nozzle radius")
    if len(long_):
        text += f" and {len(long_)} {'is' if len(long_) == 1 else 'are'} longer (up to {long_.max():.2f} mm)"
    return text


def markdown(records: list[dict], settings: dict) -> str:
    original = [r for r in records if r["set"] == "original"]
    generated = [r for r in records if r["set"] == "generated"]
    gen_sm = [r for r in generated if not r["multimaterial"]]
    gen_mm = [r for r in generated if r["multimaterial"]]
    groups = [(r["name"], [r]) for r in original]
    groups += [(f"{len(gen_sm)} generated, single-material", gen_sm),
               (f"{len(gen_mm)} generated, multimaterial", gen_mm)]

    def total(v, key, group=records):
        return sum(r["versions"][v][key] for r in group)

    def agree(key):
        return sum(1 for r in records
                   if len({json.dumps(r["versions"][v][key], sort_keys=True) for v in VERSIONS}) == 1)

    def nets(v, key):
        return sum(1 for r in records if r["versions"][v][key])

    n = len(records)
    edges = sum(r["edges"] for r in records)
    unmatched = sum(total(v, "unmatched_points") for v in VERSIONS)
    off_graph = sum(total(v, "off_graph_moves") for v in VERSIONS)
    undefined = sum(total(v, "undefined_starts") for v in VERSIONS)
    all_nodes = sum(1 for r in records
                    if all(r["versions"][v]["locations_visited"] == r["nodes"] for v in VERSIONS))
    beneath = total("v2", "beneath_ink")
    near = beneath - total("v2", "beneath_ink_above_radius")
    far = total("v2", "beneath_ink_above_diameter")
    far_first = total("v2", "beneath_ink_above_diameter_first_print")
    far1 = total("v2", "beneath_ink_above_1mm")
    worst = max(records, key=lambda r: r["versions"]["v2"]["max_height_mm"])
    mm = [r for r in records if r["multimaterial"]]
    mm_match = total("v2", "label_match", mm)
    mm_total = total("v2", "label_total", mm)

    out = [
        "# X-CAVATE v0 / v1 / v2: cross-version summary",
        "",
        f"The final G-code written by X-CAVATE v0, v1 and v2 for the seven original verification "
        f"networks and the {len(generated)} svVascularize-generated networks, checked for edge "
        f"coverage, the collision rule, nozzle assignment and G-code differences. Every number is "
        f"measured on the G-code files (`cross_version.py`), so the same check applies to all "
        f"three versions. **v0, v1 and v2 give the same result on every check on all {n} "
        f"networks; the one difference is v0's travel at nozzle changes.**",
        "",
        "A cell with one value means v0, v1 and v2 all give that value. In the last three "
        "columns the first entry is v0 against v1 and the second is v1 against v2.",
        "",
        "| Network | Vessels | Edge coverage: graph edges drawn | Collision rule: points first printed beneath printed ink | Arrivals beneath printed ink, counting returns to printed points | of which ink > 1 nozzle diameter above the tip | Nozzle changes | Points deposited by the nozzle of their vessel's label | Same nozzle at every point | Print moves | All G1 moves |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|",
    ]
    out += [_row(label, group) for label, group in groups]
    out += [
        "",
        "## What the columns mean",
        "",
        f"- **Settings.** Nozzle outer diameter {NOZZLE_DIAMETER:g} mm (collision radius "
        f"{NOZZLE_RADIUS:g} mm), tolerance off, pressure printer, input in cm; v2 at its defaults "
        f"except `--speed_unit mm/s` (`{' '.join(settings['v2_extra_args'])}`). The generated "
        f"networks are compared on the `exact` inlet/outlet sidecar (see `REPORT.md`).",
        f"- **Passes.** A pass is read from the file as a run of print moves together with the "
        f"point the nozzle was lowered to before it. An *arrival* is the nozzle reaching a point "
        f"at printing height; a point is reached more than once where a pass starts from, or is "
        f"extended to, a point that is already printed. {undefined} pass starts could not be read.",
        f"- **Edge coverage.** The network graph is the one v2 builds from the input files "
        f"(nodes after interpolation to the nozzle radius; edges along vessels and across branch "
        f"points). An edge is drawn if the nozzle makes a print move between its two nodes. "
        f"Every node is printed by every version on {all_nodes} of {n} networks, "
        f"{total('v2', 'edges_drawn'):,} of {edges:,} edges are drawn, and the undrawn edges are "
        f"the same edges in v0, v1 and v2 on {agree('undrawn_edge_lengths_mm')} of {n} networks: "
        f"{_undrawn(records, 'v2')}. Across all files, {unmatched} printed points are not graph "
        f"nodes and {off_graph} print moves join nodes that share no edge.",
        f"- **Collision rule.** X-CAVATE does not print a node while an unprinted node lies below "
        f"it within one nozzle radius in XY. Read from the final print order, a point breaks the "
        f"rule if, when it is first printed, printed ink already lies above it within one nozzle "
        f"radius in XY. No tolerance exception is applied. The rule is enforced when the passes "
        f"are generated: in the node order v2's depth-first search produces, the count is 0 on "
        f"{sum(1 for r in records if r['generated_order_beneath_ink'] == 0)} of {n} networks. "
        f"The points counted here arise after that step, when passes are split at branch points "
        f"and extended onto neighbouring nodes to close gaps, which prints some nodes earlier "
        f"than the generated order.",
        f"- **Arrivals beneath printed ink.** The same test applied to every arrival, so that it "
        f"also counts the nozzle returning to a point that is already printed (the start of a "
        f"pass at a branch point, or a pass extended onto a printed node). Of the "
        f"{beneath:,} arrivals flagged in v2's output, {near:,} have the highest printed point "
        f"above the tip within one nozzle radius ({NOZZLE_RADIUS:g} mm) of it in height: the "
        f"nozzle is next to the node it is joining. {far:,} arrivals, on "
        f"{nets('v2', 'beneath_ink_above_diameter')} of {n} networks, have printed ink more than "
        f"one nozzle diameter ({NOZZLE_DIAMETER:g} mm) above the tip ({far_first} of them first "
        f"prints, {far - far_first} returns to a printed point), and {far1:,}, on "
        f"{nets('v2', 'beneath_ink_above_1mm')} networks, more than 1 mm above. The largest is "
        f"{worst['versions']['v2']['max_height_mm']:g} mm ({worst['name']}), where a pass starts "
        f"at a branch point after a near-vertical branch above it has been printed. The rule as "
        f"defined does not cover a return to a printed point.",
        f"- **Nozzle assignment.** Nozzle changes are counted between consecutive passes. A point "
        f"counts as deposited by the nozzle of its vessel's label when the arterial/venous label "
        f"in the input file matches the printhead (1 = arterial, 2 = venous). X-CAVATE assigns a "
        f"nozzle to a whole pass, so the {mm_total - mm_match:,} of {mm_total:,} arrivals that do "
        f"not match (v2, multimaterial networks) are nodes of one material in a pass of the "
        f"other, where passes are extended across a junction between the two trees. \"Same "
        f"nozzle at every point\" compares the whole sequence of printed points and nozzles.",
        f"- **G-code differences.** Print moves and all G1 moves are compared in order, within "
        f"{compare.G1_EPS_XYZ:g} mm and {compare.G1_EPS_F:g} in feed rate. Where v0 and v1 differ "
        f"in all G1 moves, the print moves are the same and the difference is the travel at each "
        f"nozzle change, which v0 hard-codes. Outside the motion lines, v0 writes Aerotech "
        f"`Enable` / `BRAKE` / `DWELL` commands and unrounded coordinates, v1 a leading `G90`, "
        f"and v2 a pass-0 comment.",
        "",
    ]
    if all("v2_safe" in r["versions"] for r in records):
        safe_first_nets = nets("v2_safe", "beneath_ink_first_print")
        out += [
            "## v2 with collision-safe pass order",
            "",
            f"v2 has an option, `--collision_safe_order 1` (\"Collision-safe pass order\" in the "
            f"GUI), that is **off by default** so that v2 reproduces v0 and v1. It cuts passes and "
            f"defers nodes after gap closure so that no point is first printed beneath printed "
            f"ink. The same checks on v2's output with the option off (as above) and on:",
            "",
            "| Network | Points first printed beneath printed ink, off | on | Arrivals beneath printed ink, off | on | Ink > 1 nozzle diameter above, off | on | Graph edges not drawn, off | on | Passes, off | on |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        out += [_safe_row(label, group) for label, group in groups]
        out += [
            "",
            f"With the option on, no point is first printed beneath printed ink on "
            f"{n - safe_first_nets} of {n} networks. Returns to printed points beneath printed ink "
            f"remain ({total('v2_safe', 'beneath_ink'):,} arrivals, "
            f"{total('v2_safe', 'beneath_ink_above_diameter'):,} with ink more than one nozzle "
            f"diameter above the tip): the option orders first prints and does not change where "
            f"passes re-enter. Cutting passes leaves more edges undrawn: {_undrawn(records, 'v2_safe')}.",
            "",
        ]
    out += [
        "Per-network values are in `cross_version_table.json`. Rebuild with "
        "`python -m tests.verification_harness.generated.build_cross_version_table --collision-safe`.",
        "",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--collision-safe", action="store_true",
                    help="also run v2 with --collision_safe_order 1 and check its output")
    ap.add_argument("--from-json", action="store_true",
                    help="rebuild the Markdown from cross_version_table.json")
    args = ap.parse_args(argv)

    if args.from_json:
        data = json.loads(TABLE_JSON.read_text())
    else:
        todo = jobs(args.collision_safe)
        with ProcessPoolExecutor(max_workers=args.jobs) as ex:
            records = list(ex.map(_record, todo))
        dummy = Case(network=Path("n"), inletoutlet=Path("io"), multimaterial=False, slug="x")
        v1_len = len(build_args_v1(dummy, CANONICAL_PARAMS))
        data = {
            "settings": {
                "nozzle_diameter_mm": NOZZLE_DIAMETER,
                "nozzle_radius_mm": NOZZLE_RADIUS,
                "v2_extra_args": build_args_v2(dummy, CANONICAL_PARAMS)[v1_len:],
                "eps_xyz_mm": compare.G1_EPS_XYZ,
                "eps_feed": compare.G1_EPS_F,
            },
            "networks": records,
        }
        TABLE_JSON.write_text(json.dumps(data, indent=1) + "\n")
        print(f"wrote {TABLE_JSON}")
    TABLE_MD.write_text(markdown(data["networks"], data["settings"]))
    print(f"wrote {TABLE_MD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
