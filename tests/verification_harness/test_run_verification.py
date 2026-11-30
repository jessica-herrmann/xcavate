"""Smoke tests for the orchestrator (no real subprocess execution)."""
from pathlib import Path
from unittest.mock import patch, MagicMock

from . import pipelines as pmod
from . import run_verification as rv
from .run_verification import (
    compare_parsed,
    plan_matrix,
    reuse_collected,
    run_one,
)
from .parse_gcode import parse_text


def test_plan_matrix_filters_by_only_glob():
    cases = [
        pmod.Case(network=Path("a/4_vessels.txt"), inletoutlet=Path("a/io.txt"),
                  multimaterial=False, slug="case_4"),
        pmod.Case(network=Path("a/9_vessels.txt"), inletoutlet=Path("a/io.txt"),
                  multimaterial=False, slug="case_9"),
    ]
    filtered = plan_matrix(cases, only="*4*")
    assert len(filtered) == 1
    assert filtered[0].slug == "case_4"


def test_run_one_marks_failed_pipeline_when_subprocess_returns_nonzero(tmp_path):
    case = pmod.Case(
        network=tmp_path / "n.txt",
        inletoutlet=tmp_path / "io.txt",
        multimaterial=False,
        slug="x",
    )
    case.network.write_text("Vessel: 0, Number of Points: 1\n\n1.0, 2.0, 3.0, 0.05\n")
    case.inletoutlet.write_text("inlet\n1.0, 2.0, 3.0\noutlet\n1.0, 2.0, 3.0\n")
    pipeline = pmod.PIPELINES[0]  # v0

    fake = MagicMock()
    fake.returncode = 1
    fake.stdout = b""
    fake.stderr = b"argparse error\n"
    with patch("subprocess.run", return_value=fake):
        result = run_one(case, pipeline, tmp_path / "wd", timeout=10)

    assert result.status == "FAIL"
    assert result.exit_code == 1
    assert "argparse error" in result.stderr_excerpt


def test_compare_parsed_compares_on_motion_lines():
    """Extra non-motion lines in one pipeline must not produce a difference."""
    v0 = parse_text("G92 X1 Y2 A3\nEnable Aa\nBRAKE Aa 0\nDWELL 0.08\nG1 X1 Y2 A3 F1\nG1 X2 Y2 A3 F1\nM2\n")
    v1 = parse_text("G90\nG92 X1 Y2 A3\nG1 X1 Y2 A3 F1\nG1 X2 Y2 A3 F1\n")
    diffs, g1_diffs = compare_parsed({"v0": v0, "v1": v1})
    assert set(diffs) == set(g1_diffs) == {("v0", "v1")}
    assert diffs[("v0", "v1")].scope == "print"
    assert g1_diffs[("v0", "v1")].scope == "g1"
    assert diffs[("v0", "v1")].identical and g1_diffs[("v0", "v1")].identical
    assert diffs[("v0", "v1")].max_xyz_dev == 0.0


def test_reuse_collected_reads_committed_gcode(tmp_path, monkeypatch):
    case = pmod.Case(network=Path("n.txt"), inletoutlet=Path("io.txt"),
                     multimaterial=False, slug="case_x")
    (tmp_path / "case_x").mkdir()
    (tmp_path / "case_x" / "v0__gcode.txt").write_text("G92 X0 Y0 A0\nG1 X3 Y4 A0 F1\n")
    monkeypatch.setattr(rv, "COLLECTED_ROOT", tmp_path)
    v0 = next(p for p in pmod.PIPELINES if p.name == "v0")
    v1 = next(p for p in pmod.PIPELINES if p.name == "v1")
    res = reuse_collected(case, v0)
    assert res.status == "OK"
    assert res.metrics.g1_count == 1 and res.metrics.total_path_length_mm == 5.0
    # nothing collected for v1: reported as skipped, not as a failure
    assert reuse_collected(case, v1).status == "SKIP"
