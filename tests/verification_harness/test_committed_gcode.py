"""Regression tests on the G-code committed under ``final_report/gcode/``.

These read the archived v0/v1/v2 outputs (they do not run the legacy
scripts) and check that the archive agrees with itself and with the
current v2 code.  Tests that parse all 21 files or run the 500-vessel
network are marked ``slow`` (about 20 s together; deselect with
``-m "not slow"``).
"""
import pytest

from xcavate.cli import args_to_config, build_parser
from xcavate.pipeline import run_xcavate

from . import generate_final_report as gfr
from .pipelines import CANONICAL_PARAMS, VERIF_ROOT, build_args_v2, discover_cases
from .report import append_summary_row

EXPECTED_CASES = {
    "cnet_network_0_b_splines_100_points",
    "multimaterial_test_network_61_vessels",
    "5-1-23_multimaterial_network_0_b_splines",
    "network_0_b_splines_14_vessels",
    "network_0_b_splines_4_vessels",
    "network_0_b_splines_9_vessels",
    "network_0_b_splines_500_vessels",
}

pytestmark = pytest.mark.skipif(
    not (gfr.OUT_DIR / "gcode").exists() or not VERIF_ROOT.exists(),
    reason="committed verification G-code / inputs not present",
)


@pytest.fixture(scope="module")
def analysed():
    return {item["case"].slug: item for item in gfr.analyse(gfr.OUT_DIR)}


@pytest.mark.slow
def test_all_seven_cases_are_archived(analysed):
    assert set(analysed) == EXPECTED_CASES
    for item in analysed.values():
        assert set(item["results"]) == {"v0", "v1", "v2"}


@pytest.mark.slow
def test_print_moves_identical_across_all_versions(analysed):
    """The deposited toolpath is the same, move for move, in v0, v1 and v2."""
    for slug, item in analysed.items():
        for pair, d in item["diffs"].items():
            assert d.identical, (slug, pair, d.first_divergence_index)
            assert d.same_point_multiset, (slug, pair)
            assert d.max_xyz_dev <= 5.0e-7 + 1e-12, (slug, pair)


@pytest.mark.slow
def test_v1_and_v2_write_the_same_g1_moves(analysed):
    """Print and travel moves, on all seven networks."""
    for slug, item in analysed.items():
        assert item["g1_diffs"][("v1", "v2")].identical, slug


@pytest.mark.slow
def test_v0_all_g1_differs_only_on_multimaterial_networks(analysed):
    """v0's nozzle-change travel is hardcoded differently from v1/v2."""
    for slug, item in analysed.items():
        for pair in (("v0", "v1"), ("v0", "v2")):
            assert item["g1_diffs"][pair].identical == (not item["case"].multimaterial), (slug, pair)


@pytest.mark.slow
def test_committed_summary_matches_committed_gcode(analysed, tmp_path):
    """summary.md must be what the harness computes from the archived G-code."""
    summary = tmp_path / "summary.md"
    for item in analysed.values():      # insertion order = harness case order
        append_summary_row(
            summary, item["case"].slug, item["results"], item["diffs"], item["g1_diffs"],
        )
    assert summary.read_text() == (gfr.OUT_DIR / "summary.md").read_text()


def _run_v2(slug, tmp_path, monkeypatch):
    case = next(c for c in discover_cases(VERIF_ROOT) if c.slug == slug)
    monkeypatch.chdir(tmp_path)
    config = args_to_config(build_parser().parse_args(build_args_v2(case, CANONICAL_PARAMS)))
    run_xcavate(config)
    committed = sorted((gfr.OUT_DIR / "gcode" / slug).glob("v2__*.txt"))[0]
    produced = tmp_path / "outputs" / "gcode" / committed.name.split("__", 1)[1]
    return produced.read_text(), committed.read_text()


@pytest.mark.parametrize("slug", [
    "network_0_b_splines_4_vessels",
    "5-1-23_multimaterial_network_0_b_splines",
])
def test_v2_reproduces_committed_gcode(slug, tmp_path, monkeypatch):
    produced, committed = _run_v2(slug, tmp_path, monkeypatch)
    assert produced == committed


@pytest.mark.slow
def test_v2_reproduces_committed_gcode_500_vessels(tmp_path, monkeypatch):
    """The network that exercises the legacy daughter rule and the
    Condition #2 single-node case (about 10 s)."""
    produced, committed = _run_v2("network_0_b_splines_500_vessels", tmp_path, monkeypatch)
    assert produced == committed
