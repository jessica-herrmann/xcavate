"""Catalog of documented differences between the three X-CAVATE pipelines.

Each entry describes a characterized difference between the codebases, or a
harness-side mitigation that makes their outputs comparable. The harness
prints the applicable entries in every per-case report rather than hiding
them. Entries must agree with the G-code committed under
``final_report/gcode/``; an entry whose predicate depends on a diff result
is printed only for the cases where that result occurs.

Each delta has:
  * ``id``           — short stable identifier
  * ``title``        — one-line summary
  * ``description``  — multi-line explanation, including any harness-side
                       mitigation that's already in place
  * ``applies``      — predicate ``(case, results, diffs) -> bool`` telling the
                       report writer whether this delta is relevant to a given
                       case (e.g., MM-only deltas suppress on SM-only inputs)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class KnownDelta:
    id: str
    title: str
    description: str
    applies: Callable[[object, dict, dict], bool]


def _both_ok(name_a: str, name_b: str):
    def f(_case, results: dict, _diffs: dict) -> bool:
        a = results.get(name_a)
        b = results.get(name_b)
        return bool(a and b and a.status == "OK" and b.status == "OK")
    return f


def _mm(case, _results, _diffs) -> bool:
    return bool(getattr(case, "multimaterial", False))


def _mm_with_v0(case, results, _diffs) -> bool:
    v0 = results.get("v0")
    return _mm(case, results, _diffs) and bool(v0 and v0.status == "OK")


def _v0_failed(_case, results, _diffs) -> bool:
    s = results.get("v0")
    return bool(s and s.status == "FAIL")


def _always(_case, _results, _diffs) -> bool:
    return True


KNOWN_DELTAS: list[KnownDelta] = [
    KnownDelta(
        id="v1-flow-override",
        title="v1 ignores its own `--flow` argument (mitigated)",
        description=(
            "`xcavate_11_30_25.py` line 3705 hardcodes "
            "`flow = 0.1609429886081009`, overriding the `--flow` argparse "
            "value (`xcavate_Science.py` does the same at its line 3576). "
            "The harness sets `CANONICAL_PARAMS['flow'] = 0.1609429...` "
            "so all pipelines compute feedrates on the same flow constant; "
            "without this match the F values would diverge by the 0.1609/0.1272 "
            "= 1.265× ratio across every G1 move."
        ),
        applies=_always,
    ),
    KnownDelta(
        id="non-motion-lines",
        title="Non-motion lines differ by pipeline and are excluded from the comparison",
        description=(
            "v0 writes Aerotech commands that v1 and v2 do not: "
            "`VELOCITY ON`, `ROUNDING ON`, and `Enable` / `BRAKE` / `DWELL` "
            "around every pass (plus `DVAR`, `$COM=`, `$AP=` and "
            "`Call setPress` in multimaterial files). v1 starts with a "
            "`G90` that v2 omits, and v2 labels the first pass of a "
            "single-material file with a comment. A line-by-line comparison of whole files is therefore "
            "offset from the first such line onward; that offset, not a "
            "difference in toolpath, produced the 32–90 mm `v0` deviations "
            "listed in earlier versions of this report. The harness now "
            "compares G1 lines only (`scope=\"print\"` and `scope=\"g1\"` "
            "in `compare.numerical_diff`). The non-motion lines themselves "
            "are not compared."
        ),
        applies=_always,
    ),
    KnownDelta(
        id="v1-mm-pressure-gate",
        title="v1's multimaterial-pressure writer is gated on `custom_gcode == 1` (patched)",
        description=(
            "Script line 4717 reads "
            "`if multimaterial == 1 and custom_gcode == 1 and printer_type == 0:`. "
            "Without `--custom 1` (and the auxiliary `inputs/custom/*.txt` "
            "template files it would then read), v1 silently skipped MM "
            "emission and only wrote `gcode_SM_pressure.txt` even for MM "
            "inputs — leading to `mm_trans=0` in our metrics. "
            "`v1_runner.py` rewrites that gate in memory so the MM writer "
            "runs without requiring custom template files. After the patch, "
            "v1 and v2 write the same G1 moves on both multimaterial "
            "networks (184 nozzle transitions on the 61-vessel network in "
            "each)."
        ),
        applies=_mm,
    ),
    KnownDelta(
        id="v0-mm-nozzle-change-travel",
        title="v0's nozzle-change travel moves differ from v1/v2 on multimaterial networks",
        description=(
            "On multimaterial networks the print (deposition) moves of v0, "
            "v1 and v2 are the same, but the travel moves written at each "
            "nozzle change are not, so the `all G1` comparison against v0 "
            "is not identical. `xcavate_Science.py` hardcodes the nozzle "
            "change (script lines ~4027–4126): both heads are raised by "
            "`amount_up = 30` mm (60 mm before the first pass), the stage "
            "shifts 103 mm in X at `F5` (`F10` before the first pass), and "
            "the heads are lowered again. v1 and v2 take these from their "
            "arguments: they raise by `container_height + amount_up` "
            "(50 + 10 = 60 mm at the harness settings), shift X at the "
            "`jog_translation` speed (`F10`), and add a Y shift of "
            "`offset_y` (±0.5 mm) that v0 does not have. v0 has no "
            "command-line arguments for these values, so the harness "
            "cannot make them match."
        ),
        applies=_mm_with_v0,
    ),
    KnownDelta(
        id="v0-keyerror",
        title="Science.py failed to run",
        description=(
            "Unpatched, `xcavate_Science.py` (June 2023) raises `KeyError` "
            "at script line 1781 (`f.write(f'Appending node "
            "{append_first_branch[i]} to end of pass {i}.')`) during "
            "'Branchpoint Condition #1' on the verification networks. "
            "`v0_runner.py` patches that line and two others in memory so "
            "the script runs end-to-end. This note appears only when v0 "
            "still fails for a case; see the stderr excerpt above. No diff "
            "rows are produced for a failed pipeline."
        ),
        applies=_v0_failed,
    ),
]


def format_for_case(case, results: dict, diffs: dict) -> str:
    """Build the 'Known residual deltas' markdown section for a single case.

    Returns an empty string if no deltas apply (which would happen if every
    pipeline succeeded with byte-equal output and no flagged categories).
    """
    applicable = [d for d in KNOWN_DELTAS if d.applies(case, results, diffs)]
    if not applicable:
        return ""

    lines = [
        "## Known residual deltas",
        "",
        "These are documented, characterized differences between the pipelines, "
        "or harness-side mitigations that make their outputs comparable.",
        "",
    ]
    for d in applicable:
        lines.append(f"### {d.title}")
        lines.append(f"`id: {d.id}`")
        lines.append("")
        lines.append(d.description)
        lines.append("")
    return "\n".join(lines)
