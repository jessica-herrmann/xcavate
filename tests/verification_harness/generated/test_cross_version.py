"""Tests for the checks behind ``CROSS_VERSION_TABLE.md``."""
import json

import numpy as np
import pytest

from . import build_cross_version_table as table
from . import cross_version as cv

R = 0.205


def _strokes(text: str) -> cv.Strokes:
    return cv.strokes_from_text(text)


# --- deposition strokes -----------------------------------------------------

TWO_PASSES = """\
G90
G92 X0 Y0 A0 B0
G1 X0 Y0 A0 F1
G1 X1 Y0 A0 F1
G1 X2 Y0 A0 F1
G91 G1 A0.5 F0.25
G90 G1 A10 B10 F5
G90 G1 X5 Y5
G90 G1 X5 Y5 A1
G1 X6 Y5 A1 F1
G91 G1 A0.5 F0.25
"""


def test_strokes_include_the_point_the_nozzle_is_lowered_to():
    s = _strokes(TWO_PASSES)
    assert s.n_strokes == 2
    assert s.undefined_starts == 0
    # pass 0: its first print move goes to the G92 position, counted once
    # pass 1: starts at (5, 5, 1), which is reached by a travel move
    assert s.xyz.tolist() == [[0, 0, 0], [1, 0, 0], [2, 0, 0], [5, 5, 1], [6, 5, 1]]
    assert s.stroke.tolist() == [0, 0, 0, 1, 1]
    assert s.axis == ["a"] * 5


def test_strokes_follow_the_position_redeclared_after_a_nozzle_change():
    text = TWO_PASSES + """\
G91 G1 X-103 F10
G90
G92 X6 Y5
G90 G1 X6 Y5 B1
G1 X7 Y5 B1 F1
"""
    s = _strokes(text)
    assert s.n_strokes == 3
    assert s.xyz[-2:].tolist() == [[6, 5, 1], [7, 5, 1]]
    assert s.axis[-2:] == ["b", "b"]
    assert cv.nozzle_use(s).changes == 1
    assert cv.nozzle_use(s).points_by_axis == {"A": 5, "B": 2}


# --- collision rule ---------------------------------------------------------

def _column(zs):
    return np.array([[0.0, 0.0, z] for z in zs])


def test_bottom_up_column_is_not_flagged():
    c = cv.collision_check(_column([0.0, 0.1, 0.2, 0.3]), R)
    assert (c.points, c.arrivals, c.first_print, c.all_arrivals) == (4, 4, 0, 0)


def test_top_down_column_is_flagged_at_every_point_below_the_first():
    c = cv.collision_check(_column([0.3, 0.2, 0.1, 0.0]), R)
    assert (c.first_print, c.all_arrivals) == (3, 3)
    assert c.heights == pytest.approx([0.1, 0.2, 0.3])


def test_ink_outside_the_nozzle_radius_does_not_count():
    xyz = np.array([[0.0, 0.0, 1.0], [R + 0.01, 0.0, 0.0]])
    assert cv.collision_check(xyz, R).all_arrivals == 0
    xyz[1, 0] = R - 0.01
    assert cv.collision_check(xyz, R).all_arrivals == 1


def test_returning_to_a_printed_point_under_new_ink_is_flagged_as_a_revisit_only():
    # print the base, climb, then come back to the base
    xyz = _column([0.0, 0.1, 0.2, 0.0])
    c = cv.collision_check(xyz, R)
    assert c.points == 3 and c.arrivals == 4
    assert c.first_print == 0
    assert c.all_arrivals == 1
    assert c.heights == pytest.approx([0.2])


# --- the committed table ----------------------------------------------------

pytestmark_table = pytest.mark.skipif(
    not table.TABLE_JSON.exists(), reason="cross_version_table.json not present")


@pytestmark_table
def test_markdown_is_what_the_json_produces():
    data = json.loads(table.TABLE_JSON.read_text())
    assert table.TABLE_MD.read_text() == table.markdown(data["networks"], data["settings"])


@pytestmark_table
def test_table_covers_the_seven_original_and_100_generated_networks():
    data = json.loads(table.TABLE_JSON.read_text())
    sets = [r["set"] for r in data["networks"]]
    assert sets.count("original") == 7
    assert sets.count("generated") == 100


@pytestmark_table
@pytest.mark.parametrize("net_id", ["g001", "g002", "g030"])
def test_records_are_reproduced_from_the_archive(net_id):
    data = json.loads(table.TABLE_JSON.read_text())
    stored = {r["id"]: r for r in data["networks"]}[net_id]
    (job,) = [j for j in table.jobs(collision_safe=False) if j["id"] == net_id]
    fresh = table._record(job)
    for v in table.VERSIONS:
        assert fresh["versions"][v] == stored["versions"][v], (net_id, v)
    assert fresh["same"] == stored["same"]
    assert (fresh["edges"], fresh["nodes"]) == (stored["edges"], stored["nodes"])


@pytestmark_table
def test_v0_v1_v2_agree_on_every_check():
    data = json.loads(table.TABLE_JSON.read_text())
    for r in data["networks"]:
        v0, v1, v2 = (r["versions"][v] for v in table.VERSIONS)
        for key in ("edges_drawn", "beneath_ink", "beneath_ink_above_diameter",
                    "nozzle_changes", "points_by_axis"):
            assert v0[key] == v1[key] == v2[key], (r["id"], key)
        assert r["same"]["v0-v1"]["print_moves"] and r["same"]["v1-v2"]["print_moves"], r["id"]
        assert r["same"]["v1-v2"]["all_g1"], r["id"]
        assert r["same"]["v0-v1"]["nozzle_per_point"] and r["same"]["v1-v2"]["nozzle_per_point"], r["id"]
