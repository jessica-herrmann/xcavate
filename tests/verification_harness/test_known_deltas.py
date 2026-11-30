"""Tests for the known-deltas catalog and report formatter."""
from dataclasses import dataclass
from pathlib import Path

from .compare import Metrics
from .known_deltas import KNOWN_DELTAS, format_for_case
from .report import PipelineResult


@dataclass
class _Case:
    multimaterial: bool


def _ok(name: str) -> PipelineResult:
    return PipelineResult(
        name=name, status="OK", gcode_paths=[Path("/tmp/x.txt")],
        metrics=Metrics(0, 0, 0, 0, 0.0, 0, 0.0),
        stderr_excerpt="", exit_code=0,
    )


def _fail(name: str) -> PipelineResult:
    return PipelineResult(
        name=name, status="FAIL", gcode_paths=[], metrics=None,
        stderr_excerpt="boom", exit_code=1,
    )


def test_catalog_has_expected_ids():
    ids = {d.id for d in KNOWN_DELTAS}
    assert ids == {
        "v1-flow-override",
        "non-motion-lines",
        "v1-mm-pressure-gate",
        "v0-mm-nozzle-change-travel",
        "v0-keyerror",
    }


def test_catalog_has_no_entry_contradicted_by_the_committed_gcode():
    """Notes removed because the committed G-code contradicts them: v1 and v2
    write the same G1 moves on every network, so there is no extra DFS pass,
    no different gap-closure distribution and no 500-vessel reordering."""
    ids = {d.id for d in KNOWN_DELTAS}
    assert not ids & {
        "dfs-extra-pass",
        "gap-closure-branchpoint-distribution",
        "branchpoint-tiebreak-large-network",
        "preamble-line-shift",
    }
    text = " ".join(d.description for d in KNOWN_DELTAS)
    assert "one more raw pass" not in text
    assert "14 raw passes" not in text


def test_mm_only_deltas_suppress_on_sm_case():
    case = _Case(multimaterial=False)
    results = {"v0": _ok("s"), "v1": _ok("x"), "v2": _ok("m")}
    section = format_for_case(case, results, {})
    # MM-only deltas must NOT appear
    assert "v1-mm-pressure-gate" not in section
    # universally-relevant deltas SHOULD appear
    assert "v1-flow-override" in section


def test_mm_deltas_appear_on_mm_case():
    case = _Case(multimaterial=True)
    results = {"v0": _fail("s"), "v1": _ok("x"), "v2": _ok("m")}
    section = format_for_case(case, results, {})
    assert "v1-mm-pressure-gate" in section


def test_v0_keyerror_only_when_v0_failed():
    case = _Case(multimaterial=False)
    section_ok = format_for_case(case, {"v0": _ok("s"), "v2": _ok("m")}, {})
    assert "v0-keyerror" not in section_ok
    section_fail = format_for_case(case, {"v0": _fail("s"), "v2": _ok("m")}, {})
    assert "v0-keyerror" in section_fail


def test_v0_nozzle_change_delta_only_on_mm_cases_with_v0_output():
    results = {"v0": _ok("s"), "v1": _ok("x"), "v2": _ok("m")}
    assert "v0-mm-nozzle-change-travel" in format_for_case(_Case(multimaterial=True), results, {})
    assert "v0-mm-nozzle-change-travel" not in format_for_case(_Case(multimaterial=False), results, {})
    no_v0 = {"v0": _fail("s"), "v1": _ok("x"), "v2": _ok("m")}
    assert "v0-mm-nozzle-change-travel" not in format_for_case(_Case(multimaterial=True), no_v0, {})


def test_non_motion_lines_note_always_present():
    section = format_for_case(_Case(multimaterial=False), {"v2": _ok("m")}, {})
    assert "non-motion-lines" in section


def test_section_starts_with_documented_header():
    case = _Case(multimaterial=True)
    section = format_for_case(case, {"v1": _ok("x"), "v2": _ok("m")}, {})
    assert section.startswith("## Known residual deltas\n")
