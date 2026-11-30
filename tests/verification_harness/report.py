"""Markdown report writers for case-level and summary outputs."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .compare import G1_EPS_F, G1_EPS_XYZ, DiffReport, Metrics
from .known_deltas import format_for_case as _format_known_deltas


@dataclass
class PipelineResult:
    name: str
    status: str        # "OK" | "FAIL" | "TIMEOUT" | "SKIP"
    gcode_paths: list[Path]
    metrics: Metrics | None
    stderr_excerpt: str
    exit_code: int


_SCOPE_LABEL = {
    "print": "print moves",
    "g1": "all G1 moves",
    "lines": "all lines",
}

_DIFF_LEGEND = (
    "Pipelines are compared on motion (G1) lines only; non-motion lines "
    "(`G90`/`G91`/`G92`, Aerotech `Enable`/`BRAKE`/`DWELL`, comments) differ by "
    "pipeline and are ignored. **print moves** are the absolute G1 lines that "
    "carry X, Y, one nozzle-height word (A or B; these files have no Z word) "
    "and F — the deposited toolpath. **all G1 moves** adds the travel moves "
    "between passes (lift, jog, lower, nozzle change). Two moves match when "
    f"their coordinates agree within {G1_EPS_XYZ:g} mm and their feed rates "
    f"within {G1_EPS_F:g}; `identical=True` means the same number of moves "
    "and every pair matching. `max_xyz_dev` / `max_f_dev` are the largest "
    "index-wise deviations (rounding only, ≤ 5e-07, when identical; not "
    "meaningful as a distance when the order differs). `first_divergence` "
    "is the 0-based index of the first non-matching move."
)


def _fmt_metrics(m: Metrics | None) -> str:
    if m is None:
        return "(no metrics)"
    return (
        f"lines={m.move_count} g1={m.g1_count} "
        f"(print={m.print_move_count} travel={m.g1_count - m.print_move_count}) "
        f"path={m.total_path_length_mm:.3f} mm "
        f"(print={m.print_path_length_mm:.3f} travel={m.travel_path_length_mm:.3f}) "
        f"print_points={m.unique_print_points} "
        f"mm_trans={m.multimat_transitions} "
        f"t_est={m.est_print_time_s:.2f} s"
    )


def _fmt_diff(d: DiffReport) -> str:
    first = "none" if d.first_divergence_index is None else str(d.first_divergence_index)
    text = (
        f"counts=({d.move_count_a},{d.move_count_b}) identical={d.identical} "
        f"aligned={d.aligned} "
        f"max_xyz_dev={d.max_xyz_dev:.4g} max_f_dev={d.max_f_dev:.4g} "
        f"max_e_dev={d.max_e_dev:.4g} out_of_tol={d.out_of_tol_count} "
        f"first_divergence={first}"
    )
    if d.scope == "print" and d.same_point_set is not None:
        text += (
            f" same_point_set={d.same_point_set} "
            f"same_point_multiset={d.same_point_multiset} "
            f"unique_points=({d.unique_points_a},{d.unique_points_b}) "
            f"extra_visits=({d.extra_visits_a},{d.extra_visits_b})"
        )
    if d.scope == "lines":
        text += f" byte_equal={d.byte_equal}"
    return text


def _divergence_block(d: DiffReport) -> list[str]:
    label = _SCOPE_LABEL.get(d.scope, d.scope)
    lines = [f"- first divergences ({label}):", "", "```"]
    for idx, ra, rb in d.first_divergences:
        lines.append(f"  [{idx:>5}] A: {ra}")
        lines.append(f"        B: {rb}")
    lines.append("```")
    return lines


def write_case_report(
    case_dir: Path,
    case_slug: str,
    results: dict,
    diffs: dict,
    case=None,
    *,
    g1_diffs: dict | None = None,
    out_path: Path | None = None,
) -> None:
    """Write the per-case markdown report.

    ``diffs`` maps ``(a, b)`` to the primary ``DiffReport`` for that pair
    (the print-move comparison in harness runs); ``g1_diffs`` optionally
    maps the same pairs to the all-G1 comparison.  The report is written to
    ``out_path`` if given, else ``case_dir / "report.md"``.
    """
    out = Path(out_path) if out_path is not None else case_dir / "report.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    g1_diffs = g1_diffs or {}
    lines = [f"# Case `{case_slug}`", ""]

    lines.append("## Pipelines")
    for name, r in results.items():
        lines.append(f"### {name} — {r.status}")
        lines.append(f"- exit_code: `{r.exit_code}`")
        if r.gcode_paths:
            lines.append("- emitted: " + ", ".join(f"`{p.name}`" for p in r.gcode_paths))
        lines.append(f"- metrics: `{_fmt_metrics(r.metrics)}`")
        if r.status != "OK" and r.stderr_excerpt:
            lines.append("- stderr (excerpt):")
            lines.append("")
            lines.append("```")
            lines.append(r.stderr_excerpt[-2000:])
            lines.append("```")
        lines.append("")

    if diffs:
        lines.append("## Pairwise diffs")
        if any(d.scope != "lines" for d in diffs.values()):
            lines.append("")
            lines.append(_DIFF_LEGEND)
            lines.append("")
        for (a, b), d in diffs.items():
            lines.append(f"### {a} vs {b}")
            per_pair = [d]
            extra = g1_diffs.get((a, b))
            if extra is not None:
                per_pair.append(extra)
            for item in per_pair:
                label = _SCOPE_LABEL.get(item.scope, item.scope)
                lines.append(f"- {label}: `{_fmt_diff(item)}`")
            for item in per_pair:
                if item.first_divergences:
                    lines.extend(_divergence_block(item))
            lines.append("")

    if case is not None:
        deltas_section = _format_known_deltas(case, results, diffs)
        if deltas_section:
            lines.append(deltas_section)

    out.write_text("\n".join(lines))


_PAIRS = (("v0", "v1"), ("v1", "v2"), ("v0", "v2"))

_SUMMARY_HEADER = (
    "| case | v0 | v1 | v2 | "
    + " | ".join(f"{a}↔{b} print moves | {a}↔{b} all G1" for a, b in _PAIRS)
    + " |\n"
    + "|---|---|---|---|" + "---|---|" * len(_PAIRS) + "\n"
)


def _verdict(d: DiffReport | None) -> str:
    """One summary-table cell for a pairwise comparison."""
    if d is None:
        return "—"
    if d.identical:
        return f"identical ({d.move_count_a} moves; max dev {d.max_xyz_dev:.1g} mm)"
    text = (
        f"**differs** from move {d.first_divergence_index} "
        f"({d.move_count_a} vs {d.move_count_b} moves"
    )
    if d.scope == "print" and d.same_point_set is not None:
        text += "; same point set" if d.same_point_set else "; different point set"
    return text + ")"


def append_summary_row(
    summary_path: Path,
    case_slug: str,
    results: dict,
    diffs: dict,
    g1_diffs: dict | None = None,
) -> None:
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    if not summary_path.exists():
        summary_path.write_text(_SUMMARY_HEADER)
    g1_diffs = g1_diffs or {}

    def _status(name: str) -> str:
        r = results.get(name)
        return r.status if r else "—"

    def _get(table: dict, a: str, b: str) -> DiffReport | None:
        return table.get((a, b)) or table.get((b, a))

    cells = []
    for a, b in _PAIRS:
        cells.append(_verdict(_get(diffs, a, b)))
        cells.append(_verdict(_get(g1_diffs, a, b)))
    row = (
        f"| {case_slug} | {_status('v0')} | {_status('v1')} | {_status('v2')} | "
        + " | ".join(cells) + " |\n"
    )
    with summary_path.open("a") as f:
        f.write(row)
