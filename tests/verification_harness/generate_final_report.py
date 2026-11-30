"""Build ``final_report/FINAL_REPORT.md`` from the collected G-code.

Two ways to get here.

After a live sweep (re-runs all three pipelines)::

    python -m tests.verification_harness.run_verification --timeout 1800
    python -m tests.verification_harness.collect_artifacts
    python -m tests.verification_harness.generate_final_report

Without re-running any pipeline (re-analyses the G-code already under
``final_report/gcode/``, rewriting the per-case reports and ``summary.md``
as well)::

    python -m tests.verification_harness.generate_final_report --from-gcode

Either way every number in the report's tables and in its "What the
comparison shows" section is computed from the files under
``final_report/gcode/``; nothing there is typed in by hand.

Reads:
  final_report/gcode/<case>/v{0,1,2}__*.txt
  final_report/summary.md
  final_report/per_case_reports/<case>.md

Writes:
  final_report/FINAL_REPORT.md
  (with ``--from-gcode``) final_report/summary.md and per_case_reports/*.md
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .compare import G1_EPS_F, G1_EPS_XYZ, DiffReport, Metrics, aggregate
from .parse_gcode import parse
from .pipelines import (
    CANONICAL_PARAMS, REPO_ROOT, VERIF_ROOT, Case, build_args_v1, build_args_v2,
    discover_cases,
)
from .report import PipelineResult, append_summary_row, write_case_report
from .run_verification import compare_parsed

_HARNESS_DIR = Path(__file__).resolve().parent
OUT_DIR = _HARNESS_DIR / "final_report"

PIPELINE_NAMES = ("v0", "v1", "v2")
PAIRS = (("v0", "v1"), ("v1", "v2"), ("v0", "v2"))


# ---------------------------------------------------------------------------
# Loading the collected G-code
# ---------------------------------------------------------------------------

def _case_gcode_files(out_dir: Path, slug: str) -> dict[str, Path]:
    """``{pipeline: path}`` for the G-code collected for one case."""
    files: dict[str, Path] = {}
    case_dir = out_dir / "gcode" / slug
    for name in PIPELINE_NAMES:
        matches = sorted(case_dir.glob(f"{name}__*.txt"))
        if matches:
            files[name] = matches[0]
    return files


def _ordered_cases(out_dir: Path) -> list[Case]:
    """Cases that have collected G-code, in the harness's discovery order."""
    gcode_root = out_dir / "gcode"
    have = {p.name for p in gcode_root.iterdir() if p.is_dir()} if gcode_root.exists() else set()
    cases = [c for c in discover_cases(VERIF_ROOT) if c.slug in have]
    known = {c.slug for c in cases}
    # G-code whose input network is no longer under data/verification/
    for slug in sorted(have - known):
        cases.append(Case(
            network=Path(slug), inletoutlet=Path(""),
            multimaterial="multimaterial" in slug.lower(), slug=slug,
        ))
    return cases


def analyse(out_dir: Path = OUT_DIR) -> list[dict]:
    """Parse and compare the collected G-code for every case.

    Returns one dict per case: ``case``, ``results`` (PipelineResult per
    pipeline), ``diffs`` (print-move comparison per pair) and ``g1_diffs``
    (all-G1 comparison per pair).
    """
    out = []
    for case in _ordered_cases(out_dir):
        files = _case_gcode_files(out_dir, case.slug)
        parsed = {name: parse(path) for name, path in files.items()}
        results = {
            name: PipelineResult(
                name=name, status="OK",
                # original file name, without the "<pipeline>__" artifact prefix
                gcode_paths=[Path(files[name].name.split("__", 1)[1])],
                metrics=aggregate(parsed[name]),
                stderr_excerpt="", exit_code=0,
            )
            for name in parsed
        }
        diffs, g1_diffs = compare_parsed(parsed)
        out.append(dict(case=case, results=results, diffs=diffs, g1_diffs=g1_diffs))
    return out


def regenerate_from_gcode(out_dir: Path = OUT_DIR) -> list[dict]:
    """Rewrite per-case reports and summary.md from the collected G-code."""
    analysed = analyse(out_dir)
    summary = out_dir / "summary.md"
    if summary.exists():
        summary.unlink()
    for item in analysed:
        slug = item["case"].slug
        write_case_report(
            out_dir / "per_case_reports", slug, item["results"], item["diffs"],
            case=item["case"], g1_diffs=item["g1_diffs"],
            out_path=out_dir / "per_case_reports" / f"{slug}.md",
        )
        append_summary_row(summary, slug, item["results"], item["diffs"], item["g1_diffs"])
    return analysed


# ---------------------------------------------------------------------------
# Static narrative
# ---------------------------------------------------------------------------

_NARRATIVE_HEADER = """# X-CAVATE Verification Harness — Final Report

This report compares three X-CAVATE pipelines on the seven networks under
`data/verification/` and documents the bugs found, the fixes applied, and
the differences that remain. Every table below is computed from the G-code
committed under `tests/verification_harness/final_report/gcode/`.

## Pipelines

| ID | Source | Notes |
|---|---|---|
| **v0** | `xcavate_Science.py` (June 2023, Herrmann) | 4,249-line monolithic script. Three logging/typo bugs patched in memory by `tests/verification_harness/v0_runner.py` so it can run end-to-end. |
| **v1** | `xcavate_11_30_25.py` (Nov 30 2025) | 5,568-line fork of Science.py. Two in-memory patches in `tests/verification_harness/v1_runner.py`: the `custom_gcode == 1` gate on multimaterial-pressure emission, and an unguarded `graph[i].remove()` on the 500-vessel network. |
| **v2** | `jessica-herrmann/xcavate` `xcavate/` package, branch `xcavate-v2` | Modular refactor with iterative DFS, KD-tree spatial queries, and dataclass-based config. Five changes were made to v2 so that it reproduces v0/v1 — see "Changes made to v2" below. |

The harness invokes each pipeline as a subprocess in an isolated working
directory, parses the emitted G-code, and computes aggregate metrics and
pairwise comparisons. Only pressure-printer G-code is compared.

## How the pipelines are compared

The comparison is made on **motion (G1) lines only**, at two levels:

- **Print moves** — absolute G1 lines that carry X, Y, one nozzle-height
  word and a feed rate. These are the deposited toolpath. The nozzle height
  is on the Aerotech `A` axis (nozzle 1) or `B` axis (nozzle 2); the files
  contain no `Z` word.
- **All G1 moves** — the print moves plus the travel moves between passes
  (lift, jog, lower, and the nozzle change in multimaterial files).

Two moves match when their coordinates agree within {eps_xyz:g} mm and their
feed rates within {eps_f:g} (the pipelines were run with 6 output decimals;
v0 writes unrounded coordinates and v0/v1 unrounded feed rates, so
agreement to 5×10⁻⁷ is rounding only). Two versions are **identical** at a
level when they have the same number of moves and every pair matches, in
order.

Non-motion lines are not compared. They differ by pipeline: v0 writes
Aerotech `VELOCITY ON`, `ROUNDING ON`, `Enable`, `BRAKE` and `DWELL` lines
(and pressure-box calls in multimaterial files), v1 a leading `G90`, v2 a
comment on the first pass. Earlier versions of this report compared whole
files line by line; because of those extra lines every comparison against
v0 was offset, and the 32–90 mm "v0 deviations" it listed were an artifact
of that offset, not a difference in toolpath.

Path lengths are 3-D: they include the vertical (`A`/`B`) axis and honour
relative (`G91`) moves and `G92` position resets. Earlier versions of this
report listed an X/Y-only figure that also treated relative moves as
absolute.

"""

_BUGS_FIXED_BLOCK = """
## Changes made to v2 (`jessica-herrmann/xcavate`)

Items 1–3 were made while this harness was first built (April 2026) and
are in v2.1.0. Items 4–5 were made afterwards, to remove the one remaining
difference from v0/v1; they are behaviour changes relative to v2.1.0.

1. **Inlet/outlet matching ran on the pre-interpolation coordinate array
   but the indices were used post-interpolation.** Fixed by moving the
   `match_inlet_outlet_nodes` call to AFTER `interpolate_network`
   (`xcavate/pipeline.py`). Eliminated the spurious branchpoint edges
   through misidentified outlets and the resulting +1 raw-DFS pass per
   network on every single-material case.

2. **`classify_passes_by_material` indexed the LAST node of each pass
   (`nodes[-1]`) but the docstring said "second node".** The second-node
   choice in xcavate_11_30_25.py is more robust against material outliers
   at the tail of long passes. Implementation now matches the docstring
   and v1's behavior (`xcavate/core/multimaterial.py`).

3. **`_subdivide_by_material` wrote swapped artven values back to the
   shared `points[n, 4]` column.** Branchpoint nodes appear in multiple
   passes; a swap performed for pass A leaked the mutated value into
   pass B's break detection, producing extra material-transition splits.
   v1 keeps swap state in a per-pass-local `print_passes_processed_artven`
   dict. Fix: v2 now uses an `artven_local` dict per pass and never
   touches `points`. Result: v2's nozzle-transition count matches v1's on
   both multimaterial networks, and the two write the same G1 moves there
   (`xcavate/pipeline.py:_subdivide_by_material`).

4. **Non-consecutive daughter nodes: v2 chose a different first daughter
   from v0/v1.** When the two nodes nearest a vessel endpoint (in other
   vessels) are not consecutive, v0 and v1 take the *lower-numbered* of the
   two as the first daughter (`true_daughter1 = min(lowest_index,
   second_lowest_index)`; `xcavate_11_30_25.py` line 630,
   `xcavate_Science.py` line 518) and a neighbour of the nearest node as
   the second. v2 took the *nearest* node as the first daughter, which is
   what the legacy comment describes but not what the legacy code does.
   The two rules differ only when the second-nearest node has the lower
   index. That happens at 3 of the 1,000 branch endpoints of the 500-vessel
   network (and at none on the other six), where it changed three daughter
   pairs, 11 adjacency lists, and through them the order in which the
   collision-checked depth-first search visits the network.
   `xcavate/core/graph.py::_resolve_nonconsecutive` now applies the v0/v1
   rule. No two candidates are exactly equidistant on any of the seven
   networks, so tie-breaking plays no part in this (an earlier version of
   this report attributed the difference to tie-breaking). When the two
   nearest nodes *are* exactly equidistant, v0/v1's choice depends on
   NumPy's unstable sort and is not reproducible, so v2 keeps the nearest
   node as returned by its KD-tree.

5. **Branchpoint Condition #2 skipped single-node passes at their end.**
   v0/v1 add the parent branch point to the end of a pass only if the pass
   has more than one node in Condition #1 ("backwards"), but have no such
   exclusion in Condition #2 ("forwards"), where a single-node pass whose
   node is a daughter becomes `[parent, daughter, parent]`. v2 applied the
   exclusion in both directions and produced `[parent, daughter]`. With the
   graphs made identical by item 4, this still changed 3 of 2,903 final
   passes on the 500-vessel network.
   `xcavate/core/gap_closure.py::close_gaps_branchpoint` now follows v0/v1.

Before items 4–5 (v2.1.0), v2's output on the 500-vessel network differed
from v0/v1: 79,145 G1 moves (67,526 print moves) against 79,132 (67,521),
the same 63,904 distinct printed points in a different order from the
5,355th print move on. The other six networks were already identical and
are unchanged by items 4–5.

Regression tests under `tests/`:
- `tests/test_inlet_outlet_remap.py`
- `tests/test_multimaterial.py::test_multinode_uses_second_node`
- `tests/test_subdivide_by_material_swap_order.py`
- `tests/test_graph.py` (legacy daughter rule)
- `tests/test_gap_closure.py` (Condition #2 on single-node passes)
- `tests/verification_harness/test_committed_gcode.py` (v2 reproduces the
  committed G-code; committed v0/v1/v2 agree)

A separate fix (April 2026) to `xcavate/core/multimaterial.py::classify_passes_by_material`
made it tolerate empty sub-passes that survive `_subdivide_by_material`'s
slicing — this allowed the multimaterial path to run at all on the
61-vessel network (previously crashed with `IndexError: list index out
of range`).

"""

_LEGACY_PATCHES_BLOCK = """
## Legacy-script patches (in `tests/verification_harness/`)

The two legacy scripts are not modified on disk. Each is invoked through
a wrapper that applies in-memory patches before `exec`:

### `v0_runner.py` (3 patches)

1. **`KeyError` in Branchpoint Condition #1 logging** (script line ~1781):
   the f-string referenced `append_first_branch[i]` inside a loop iterating
   `append_last_branch`. Fixed by mirroring the correct dict reference.
2. **`FileNotFoundError` in Branchpoint Condition #2** (script line ~2127):
   `open('changelog.txt,' 'a')` — comma INSIDE the filename literal
   produced the path `'changelog.txt,a'`. Fixed by moving the comma.
3. **`ValueError: list.remove(x): x not in list`** in daughter-pair
   dedup (script line ~766): unguarded `graph[i].remove(daughter_to_remove)`.
   Fixed with an `if x in graph[i]:` guard.

### `v1_runner.py` (2 patches)

1. **`gcode_MM_pressure.txt` never emitted** (script line 4717): the
   multimaterial-pressure writer was gated on `custom_gcode == 1`.
   Without `--custom 1`, v1 silently skipped MM emission and only
   wrote `gcode_SM_pressure.txt`, reporting 0 nozzle transitions on
   multimaterial inputs. Fixed by dropping the `custom_gcode == 1`
   condition.
2. **Same `graph[i].remove()` bug** as v0 (script line ~878).
   Fixed with the same `if x in graph[i]:` guard.

Both legacy scripts also hardcode `flow = 0.1609429886081009` (v1 at
script line 3705, v0 at line 3576), overriding their own `--flow`
argument. This is not patched; the harness's `CANONICAL_PARAMS["flow"]`
is set to the same value so all three pipelines compute feed rates on
identical flow.

"""

_REPRODUCTION_BLOCK = """## Reproduction

```bash
git checkout xcavate-v2
pytest tests/
# Full sweep: re-runs v0, v1 and v2 on every network
python -m tests.verification_harness.run_verification --timeout 1800
python -m tests.verification_harness.collect_artifacts
python -m tests.verification_harness.generate_final_report
# Or, after a change to v2 only: re-run v2 and reuse the committed v0/v1 G-code
python -m tests.verification_harness.run_verification --pipelines v2
python -m tests.verification_harness.collect_artifacts
python -m tests.verification_harness.generate_final_report --from-gcode
# Or: re-analyse the committed G-code without running any pipeline
python -m tests.verification_harness.generate_final_report --from-gcode
```

The legacy scripts are frozen and slow on the 500-vessel network (tens of
minutes each), so the committed v0 and v1 G-code is from the full sweep of
1 July 2026; the committed v2 G-code is from a `--pipelines v2` run after
items 4–5 above.

A full sweep writes to `tests/verification_harness/reports/` (per-case
scratch directories, gitignored); `collect_artifacts` copies the G-code,
per-case reports and summary into
`tests/verification_harness/final_report/` (the committed copy).
"""


# ---------------------------------------------------------------------------
# Computed sections
# ---------------------------------------------------------------------------

def _count_vessels(network: Path) -> str:
    try:
        text = network.read_text()
    except OSError:
        return "?"
    return str(sum(1 for line in text.splitlines() if line.strip().startswith("Vessel")))


def render_inputs(analysed: list[dict]) -> str:
    out = [
        "## Inputs",
        "",
        f"{len(analysed)} networks under `data/verification/`. The second "
        "column counts the `Vessel:` headers in each file (the files named "
        "\"100 points\" and \"500 vessels\" contain 101 and 501 entries).",
        "",
        "| Network | Vessel entries in file | Type |",
        "|---|---:|---|",
    ]
    for item in analysed:
        case: Case = item["case"]
        try:
            rel = case.network.resolve().relative_to(VERIF_ROOT.resolve())
        except ValueError:
            rel = case.network
        kind = "**multi**" if case.multimaterial else "single"
        if "synth" in case.inletoutlet.name:
            kind += " (no inlet/outlet file supplied; one is synthesized)"
        out.append(f"| `{rel}` | {_count_vessels(case.network)} | {kind} |")
    out.append("")
    return "\n".join(out)


def render_settings() -> str:
    dummy = Case(network=Path("N"), inletoutlet=Path("IO"), multimaterial=False, slug="x")
    v1_args = build_args_v1(dummy, CANONICAL_PARAMS)
    v2_extra = build_args_v2(dummy, CANONICAL_PARAMS)[len(v1_args):]
    params = ", ".join(f"`{k}={v}`" for k, v in CANONICAL_PARAMS.items())
    return "\n".join([
        "## Run settings",
        "",
        "Canonical parameters (`pipelines.CANONICAL_PARAMS`), passed to each "
        "pipeline through whichever of its arguments exist:",
        "",
        params,
        "",
        "v2 is additionally run with:",
        "",
        "`" + " ".join(v2_extra) + "`",
        "",
        "One of these is **not** a v2 default: `--speed_unit mm/s` writes "
        "feed rates in mm/s, as v0 and v1 do; v2's default for the pressure "
        "printer is mm/min, so a default v2 run writes the same moves with "
        "feed rates 60 times larger in number. The others restate v2 "
        "defaults: `--convert_factor 10` (centimetre input converted to "
        "millimetres, which v0 and v1 hardcode), "
        "`--branchpoint_distance_threshold 0` (disabled) and "
        "`--reorder_passes 0`. `flow` is set to the value v0 and v1 hardcode. "
        "v0 has no arguments for print speed, jog speed, dwell or lift "
        "height and uses its own hardcoded values.",
        "",
    ])


def _g1_stats_table(analysed: list[dict]) -> str:
    out = [
        "### G1 statistics per case and pipeline",
        "",
        "| Case | Pipeline | G1 moves | Print moves | Travel moves | "
        "Print path (mm) | Travel path (mm) | All G1 path (mm) | "
        "Unique printed points | Nozzle transitions |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in analysed:
        for name in PIPELINE_NAMES:
            r = item["results"].get(name)
            if r is None or r.metrics is None:
                continue
            m: Metrics = r.metrics
            out.append(
                f"| `{item['case'].slug}` | {name} | {m.g1_count} | "
                f"{m.print_move_count} | {m.g1_count - m.print_move_count} | "
                f"{m.print_path_length_mm:.3f} | {m.travel_path_length_mm:.3f} | "
                f"{m.total_path_length_mm:.3f} | {m.unique_print_points} | "
                f"{m.multimat_transitions} |"
            )
    out.append("")
    return "\n".join(out)


def _tally(analysed: list[dict], key: str, pair: tuple[str, str]) -> tuple[int, int, list[str]]:
    """(identical, compared, slugs that differ) for one pair at one level."""
    same = total = 0
    differ: list[str] = []
    for item in analysed:
        d: DiffReport | None = item[key].get(pair)
        if d is None:
            continue
        total += 1
        if d.identical:
            same += 1
        else:
            differ.append(item["case"].slug)
    return same, total, differ


def render_findings(analysed: list[dict]) -> str:
    out = ["## What the comparison shows", ""]
    out.append("| Pair | Print moves identical | All G1 moves identical |")
    out.append("|---|---|---|")
    for pair in PAIRS:
        cells = []
        for key in ("diffs", "g1_diffs"):
            same, total, differ = _tally(analysed, key, pair)
            cell = f"{same} of {total}"
            if differ:
                cell += " (differs: " + ", ".join(f"`{s}`" for s in differ) + ")"
            cells.append(cell)
        out.append(f"| {pair[0]} ↔ {pair[1]} | {cells[0]} | {cells[1]} |")
    out.append("")

    # Largest rounding-level deviation among identical comparisons
    devs = [
        d.max_xyz_dev
        for item in analysed for key in ("diffs", "g1_diffs")
        for d in item[key].values() if d.identical
    ]
    fdevs = [
        d.max_f_dev
        for item in analysed for key in ("diffs", "g1_diffs")
        for d in item[key].values() if d.identical
    ]
    if devs:
        out.append(
            f"Where two versions are identical, the largest coordinate "
            f"deviation is {max(devs):.3g} mm and the largest feed-rate "
            f"deviation {max(fdevs):.3g} (output rounding)."
        )
        out.append("")

    # Print-move differences, case by case
    for item in analysed:
        slug = item["case"].slug
        for pair in PAIRS:
            d: DiffReport | None = item["diffs"].get(pair)
            if d is None or d.identical:
                continue
            ma: Metrics = item["results"][pair[0]].metrics
            mb: Metrics = item["results"][pair[1]].metrics
            out.append(
                f"- **`{slug}`, {pair[0]} ↔ {pair[1]}, print moves differ.** "
                f"{pair[0]} writes {d.move_count_a} print moves "
                f"({ma.print_path_length_mm:.3f} mm) and {ma.g1_count} G1 moves in all "
                f"({ma.total_path_length_mm:.3f} mm); "
                f"{pair[1]} writes {d.move_count_b} print moves "
                f"({mb.print_path_length_mm:.3f} mm) and {mb.g1_count} G1 moves in all "
                f"({mb.total_path_length_mm:.3f} mm). "
                f"The first {d.first_divergence_index} print moves match; the order differs after that. "
                + (
                    f"Both print the same set of {d.unique_points_a} distinct points"
                    if d.same_point_set else
                    f"The sets of printed points differ ({d.unique_points_a} vs {d.unique_points_b} distinct points)"
                )
                + (
                    "." if d.same_point_multiset else
                    f"; counted with repeats, {pair[0]} has {d.extra_visits_a} visits "
                    f"that {pair[1]} lacks and {pair[1]} has {d.extra_visits_b} that {pair[0]} lacks "
                    f"(points printed more than once where passes are joined)."
                )
            )
    # Travel-only differences
    for item in analysed:
        slug = item["case"].slug
        for pair in PAIRS:
            d = item["diffs"].get(pair)
            g = item["g1_diffs"].get(pair)
            if d is None or g is None or not d.identical or g.identical:
                continue
            ma = item["results"][pair[0]].metrics
            mb = item["results"][pair[1]].metrics
            out.append(
                f"- **`{slug}`, {pair[0]} ↔ {pair[1]}, travel moves differ; print moves identical.** "
                f"{pair[0]} writes {ma.g1_count - ma.print_move_count} travel moves "
                f"({ma.travel_path_length_mm:.3f} mm), {pair[1]} "
                f"{mb.g1_count - mb.print_move_count} ({mb.travel_path_length_mm:.3f} mm). "
                f"See the `v0-mm-nozzle-change-travel` note in the per-case report."
            )
    out.append("")
    any_print_diff = any(
        not d.identical for item in analysed for d in item["diffs"].values()
    )
    any_travel_diff = any(
        not g.identical for item in analysed for g in item["g1_diffs"].values()
    )
    if not any_print_diff:
        out.append(
            "The print (deposition) moves of all compared pipelines are "
            "identical, in order, on every network."
        )
        out.append("")
    if any_print_diff or any_travel_diff:
        out.append(
            "The reason for each remaining difference is recorded in "
            "`tests/verification_harness/known_deltas.py` and printed in the "
            "per-case reports."
        )
        out.append("")
    out.append(
        "Scope of the result: it holds at the run settings above (v2's "
        "default feed-rate unit is mm/min, not the mm/s used here), for "
        "pressure-printer G-code, with the legacy "
        "scripts patched as described below, and for G1 lines only."
    )
    out.append("")
    return "\n".join(out)


def render_generated_section() -> str:
    """Headline of the 100 svVascularize-generated networks, if that set is archived."""
    try:
        from .generated import common as gen_common
        from .generated.build_report import headline
    except ImportError:
        return ""
    if not (gen_common.MANIFEST.exists() and gen_common.RESULTS.exists()):
        return ""
    text, _ = headline(gen_common.load_manifest(), gen_common.load_results())
    return "\n".join([
        "## Generated networks (svVascularize)",
        "",
        "Besides the seven networks above, 100 networks generated with "
        "svVascularize are archived under `tests/verification_harness/generated/` "
        "with their inputs, settings and expected outputs.",
        "",
        text,
        "",
        "Per-network table, disagreements and how to re-run: "
        "`tests/verification_harness/generated/REPORT.md` and `README.md` there.",
        "",
    ])


def parse_summary(path: Path) -> tuple[list[str], list[list[str]]]:
    """Parse the markdown summary table into ``(header, rows)``."""
    header: list[str] = []
    rows: list[list[str]] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        if set(line.replace("|", "").strip()) <= set("-: "):
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        if not header:
            header = cols
        else:
            rows.append(cols)
    return header, rows


def render_results_table(header: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for cols in rows:
        cells = [f"`{cols[0]}`"] + cols[1:]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def _read_metric_lines_from_report(report_path: Path) -> list[str]:
    """Pull the bullet-list lines starting with '- metrics:' from a report."""
    if not report_path.exists():
        return []
    return [
        line for line in report_path.read_text().splitlines()
        if line.strip().startswith("- metrics:")
    ]


def render_per_case_metrics(slugs: list[str], reports_dir: Path) -> str:
    """For each case, pull the metrics lines (v0, v1, v2 in order)."""
    out = ["", "### Per-case G-code metrics", ""]
    for slug in slugs:
        metrics = _read_metric_lines_from_report(reports_dir / f"{slug}.md")
        if not metrics:
            continue
        out.append(f"#### `{slug}`")
        out.append("")
        out.append("```")
        out.extend(m.strip()[2:] for m in metrics)  # strip leading "- "
        out.append("```")
        out.append("")
    return "\n".join(out)


def build_report(analysed: list[dict], out_dir: Path = OUT_DIR) -> str:
    header, rows = parse_summary(out_dir / "summary.md")
    body = [
        _NARRATIVE_HEADER.format(eps_xyz=G1_EPS_XYZ, eps_f=G1_EPS_F),
        render_inputs(analysed),
        render_settings(),
        render_findings(analysed),
        render_generated_section(),
        "## Results",
        "",
        "### Summary table",
        "",
        "One row per network; for each pair of pipelines, the print-move "
        "comparison and the all-G1 comparison.",
        "",
        render_results_table(header, rows),
        "",
        _g1_stats_table(analysed),
        render_per_case_metrics([r[0] for r in rows], out_dir / "per_case_reports"),
        _BUGS_FIXED_BLOCK,
        _LEGACY_PATCHES_BLOCK,
        _REPRODUCTION_BLOCK,
    ]
    return "\n".join(body)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--from-gcode", action="store_true",
        help="Recompute the per-case reports and summary.md from the G-code "
             "under final_report/gcode/ instead of using the copies made by "
             "collect_artifacts. No pipeline is run.",
    )
    args = ap.parse_args(argv)

    if not (OUT_DIR / "gcode").exists():
        print(f"ERROR: {OUT_DIR / 'gcode'} not found. Run the sweep and collect_artifacts first.")
        return 1

    analysed = regenerate_from_gcode(OUT_DIR) if args.from_gcode else analyse(OUT_DIR)
    if not (OUT_DIR / "summary.md").exists():
        print(f"ERROR: {OUT_DIR / 'summary.md'} not found. "
              "Run collect_artifacts, or pass --from-gcode.")
        return 1

    out_path = OUT_DIR / "FINAL_REPORT.md"
    out_path.write_text(build_report(analysed, OUT_DIR))
    print(f"Wrote {out_path.relative_to(REPO_ROOT)}  ({out_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
