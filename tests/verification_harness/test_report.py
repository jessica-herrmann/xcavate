"""Tests for the markdown report writers."""
from pathlib import Path

from .compare import Metrics, DiffReport
from .report import (
    PipelineResult,
    write_case_report,
    append_summary_row,
)


def _ok(name):
    return PipelineResult(
        name=name,
        status="OK",
        gcode_paths=[Path(f"/tmp/{name}.txt")],
        metrics=Metrics(
            move_count=10,
            g0_count=2,
            g1_count=7,
            g4_count=1,
            total_path_length_mm=12.34,
            multimat_transitions=0,
            est_print_time_s=5.5,
        ),
        stderr_excerpt="",
        exit_code=0,
    )


def _diff(p1, p2):
    return DiffReport(
        pair=(p1, p2),
        move_count_a=10,
        move_count_b=10,
        aligned=True,
        max_xyz_dev=0.0001,
        max_f_dev=0.0,
        max_e_dev=0.0,
        out_of_tol_count=0,
        first_divergences=(),
        byte_equal=False,
    )


def test_write_case_report_creates_markdown(tmp_path):
    case_dir = tmp_path / "case_a"
    case_dir.mkdir()
    results = {"v0": _ok("v0"), "v1": _ok("v1"), "v2": _ok("v2")}
    diffs = {("v0", "v1"): _diff("v0", "v1")}
    write_case_report(case_dir, "case_a", results, diffs)
    md = (case_dir / "report.md").read_text()
    assert "# Case `case_a`" in md
    assert "v0" in md
    assert "max_xyz_dev" in md


def test_append_summary_row_writes_header_once(tmp_path):
    summary = tmp_path / "summary.md"
    results = {"v0": _ok("v0"), "v1": _ok("v1"), "v2": _ok("v2")}
    diffs = {("v0", "v1"): _diff("v0", "v1")}
    append_summary_row(summary, "case_a", results, diffs)
    append_summary_row(summary, "case_b", results, diffs)
    text = summary.read_text()
    # Header appears exactly once
    assert text.count("| case ") == 1
    # Two rows
    assert text.count("| case_a") == 1
    assert text.count("| case_b") == 1


def test_failed_pipeline_renders_FAIL(tmp_path):
    case_dir = tmp_path / "case_b"
    case_dir.mkdir()
    failed = PipelineResult(
        name="v1", status="FAIL",
        gcode_paths=[], metrics=None,
        stderr_excerpt="boom\n", exit_code=1,
    )
    results = {"v0": _ok("v0"), "v1": failed, "v2": _ok("v2")}
    write_case_report(case_dir, "case_b", results, {})
    md = (case_dir / "report.md").read_text()
    assert "FAIL" in md
    assert "boom" in md


def test_known_deltas_section_appears_when_case_provided(tmp_path):
    """write_case_report should inject the known-deltas section when a Case is
    passed in. With no case (legacy callers), no deltas section is added."""
    from dataclasses import dataclass

    @dataclass
    class _Case:
        multimaterial: bool

    case_dir = tmp_path / "case_with_deltas"
    case_dir.mkdir()
    results = {"v0": _ok("v0"), "v1": _ok("v1"), "v2": _ok("v2")}
    diffs = {("v1", "v2"): _diff("v1", "v2")}
    write_case_report(
        case_dir, "case_with_deltas", results, diffs, case=_Case(multimaterial=True),
    )
    md = (case_dir / "report.md").read_text()
    assert "## Known residual deltas" in md
    # multimaterial-specific deltas should appear for an MM case
    assert "v1-mm-pressure-gate" in md


def test_known_deltas_section_omitted_when_no_case(tmp_path):
    case_dir = tmp_path / "case_legacy"
    case_dir.mkdir()
    results = {"v2": _ok("v2")}
    write_case_report(case_dir, "case_legacy", results, {})
    md = (case_dir / "report.md").read_text()
    assert "## Known residual deltas" not in md


def _motion_diff(p1, p2, *, scope, identical=True, first=None, same_set=True):
    return DiffReport(
        pair=(p1, p2),
        move_count_a=100,
        move_count_b=100 if identical else 103,
        aligned=identical,
        max_xyz_dev=5e-7 if identical else 70.0,
        max_f_dev=0.0,
        max_e_dev=0.0,
        out_of_tol_count=0 if identical else 40,
        first_divergences=() if identical else ((first, "G1 X1 Y1 A1 F1", "G1 X2 Y2 A2 F1"),),
        byte_equal=False,
        scope=scope,
        first_divergence_index=first,
        same_point_set=same_set,
        same_point_multiset=identical,
        unique_points_a=90,
        unique_points_b=90,
    )


def test_summary_row_reports_print_and_all_g1_verdicts(tmp_path):
    summary = tmp_path / "summary.md"
    results = {"v0": _ok("v0"), "v1": _ok("v1"), "v2": _ok("v2")}
    diffs = {
        ("v0", "v1"): _motion_diff("v0", "v1", scope="print"),
        ("v1", "v2"): _motion_diff("v1", "v2", scope="print", identical=False, first=42),
    }
    g1_diffs = {
        ("v0", "v1"): _motion_diff("v0", "v1", scope="g1", identical=False, first=7),
        ("v1", "v2"): _motion_diff("v1", "v2", scope="g1", identical=False, first=50),
    }
    append_summary_row(summary, "case_a", results, diffs, g1_diffs)
    header, row = summary.read_text().splitlines()[0], summary.read_text().splitlines()[2]
    assert "v0↔v1 print moves" in header and "v0↔v1 all G1" in header
    cells = [c.strip() for c in row.strip("|").split("|")]
    # case, 3 statuses, then (print, all G1) for v0-v1, v1-v2, v0-v2
    assert cells[4].startswith("identical (100 moves")
    assert "differs" in cells[5] and "move 7" in cells[5]
    assert "differs" in cells[6] and "move 42" in cells[6] and "same point set" in cells[6]
    assert cells[8] == "—" and cells[9] == "—"      # v0-v2 not compared
    # no spurious distance is reported for a pair that is identical
    assert "70" not in cells[4]


def test_case_report_lists_both_comparison_levels(tmp_path):
    results = {"v0": _ok("v0"), "v1": _ok("v1")}
    diffs = {("v0", "v1"): _motion_diff("v0", "v1", scope="print")}
    g1_diffs = {("v0", "v1"): _motion_diff("v0", "v1", scope="g1", identical=False, first=7)}
    out = tmp_path / "elsewhere" / "case_x.md"
    write_case_report(tmp_path, "case_x", results, diffs, g1_diffs=g1_diffs, out_path=out)
    md = out.read_text()
    assert not (tmp_path / "report.md").exists()
    assert "- print moves: `counts=(100,100) identical=True" in md
    assert "- all G1 moves: `counts=(100,103) identical=False" in md
    assert "first_divergence=7" in md
    assert "motion (G1) lines only" in md
    assert "first divergences (all G1 moves)" in md
