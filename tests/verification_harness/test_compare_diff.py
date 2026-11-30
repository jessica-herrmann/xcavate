"""Tests for pairwise numerical diff."""
from .parse_gcode import parse_text
from .compare import compare_motion, numerical_diff


def _parse(s):
    return parse_text(s)


def test_identical_gcode_has_zero_deviation():
    text = "G90\nG1 X1 Y2 Z0 F60\n"
    a = _parse(text)
    b = _parse(text)
    d = numerical_diff(a, b, pair=("p1", "p2"))
    assert d.aligned is True
    assert d.max_xyz_dev == 0.0
    assert d.max_f_dev == 0.0
    assert d.byte_equal is True
    assert d.out_of_tol_count == 0


def test_small_xyz_difference_within_tolerance_is_zero_outliers():
    a = _parse("G1 X1.0000 Y2.0 F60\n")
    b = _parse("G1 X1.0005 Y2.0 F60\n")
    d = numerical_diff(a, b, pair=("a", "b"), eps_xyz=1e-3)
    assert d.out_of_tol_count == 0


def test_large_xyz_difference_is_flagged():
    a = _parse("G1 X1.0 Y2.0 F60\n")
    b = _parse("G1 X1.5 Y2.0 F60\n")
    d = numerical_diff(a, b, pair=("a", "b"), eps_xyz=1e-3)
    assert d.out_of_tol_count == 1
    assert d.max_xyz_dev == 0.5


def test_length_mismatch_marks_unaligned():
    a = _parse("G1 X1 Y1 F60\nG1 X2 Y2 F60\n")
    b = _parse("G1 X1 Y1 F60\n")
    d = numerical_diff(a, b, pair=("a", "b"))
    assert d.aligned is False
    assert d.move_count_a == 2
    assert d.move_count_b == 1


def test_first_divergences_caps_at_n():
    a_text = "\n".join(f"G1 X{i} Y0 F60" for i in range(50)) + "\n"
    b_text = "\n".join(f"G1 X{i + 10} Y0 F60" for i in range(50)) + "\n"
    d = numerical_diff(_parse(a_text), _parse(b_text), pair=("a", "b"), max_listed=5)
    assert len(d.first_divergences) == 5


def test_align_on_first_g1_skips_preamble_offset():
    """A's preamble is one line longer (G90 leader); aligned diff should still
    return zero deviation since the actual G1 trajectories agree."""
    a = _parse(
        "G90\n"          # extra leader
        "G92 X0 Y0\n"
        "G90 F60\n"
        "G1 X1 Y2 F60\n"
        "G1 X3 Y4 F60\n"
    )
    b = _parse(
        "G92 X0 Y0\n"   # no extra G90
        "G90 F60\n"
        "G1 X1 Y2 F60\n"
        "G1 X3 Y4 F60\n"
    )
    d = numerical_diff(a, b, pair=("a", "b"), align_on_first_g1=True)
    assert d.max_xyz_dev == 0.0
    assert d.out_of_tol_count == 0


def test_align_on_first_g1_preserves_real_drift():
    a = _parse(
        "G90\nG92 X0 Y0\nG90 F60\n"
        "G1 X1 Y2 F60\nG1 X3 Y4 F60\n"
    )
    b = _parse(
        "G92 X0 Y0\nG90 F60\n"
        "G1 X1 Y2 F60\nG1 X3.5 Y4 F60\n"   # 0.5mm drift on second G1
    )
    d = numerical_diff(a, b, pair=("a", "b"), align_on_first_g1=True)
    assert d.max_xyz_dev == 0.5
    assert d.out_of_tol_count == 1


# --- comparison on motion (G1) lines ---------------------------------------

# The same two-pass toolpath as each pipeline writes it. v0 adds Aerotech
# non-motion lines around every pass and prints unrounded numbers; v1 has a
# leading G90; v2 rounds the feed rate and labels the first pass.
V0_STYLE = """\
VELOCITY ON
ROUNDING ON
G90
G92 X1.0000004 Y2 A-5
Enable Aa
G90 F0.5
BRAKE Aa 0
DWELL 0.08
G1 X1.0000004 Y2 A-5 F0.5316508378133167
G1 X2 Y2 A-5 F0.5316508378133167
G91
DWELL 0.08
BRAKE Aa 1
G1 A0.5 F0.25
G90
G1 A20 F10
;Print pass 1
G90
BRAKE Aa 1
G1 X7 Y8
G90
G1 X7 Y8 A-4
Enable Aa
G91
BRAKE Aa 0
DWELL 0.08
G90
G1 X7 Y8 A-4 F0.5
G1 X7 Y9 A-4 F0.5
M2
"""

V1_STYLE = """\
G90
G92 X1 Y2 A-5
G90 F0.5
G1 X1 Y2 A-5 F0.5316508378133167
G1 X2 Y2 A-5 F0.5316508378133167
G91
G1 A0.5 F0.25
G90
G1 A20 F10
;Print pass 1
G90
G1 X7 Y8
G90
G1 X7 Y8 A-4
G91
G90
G1 X7 Y8 A-4 F0.5
G1 X7 Y9 A-4 F0.5
"""

V2_STYLE = """\
; Print Pass 0
G92 X1 Y2 A-5
G90 F0.5
G1 X1 Y2 A-5 F0.531651
G1 X2 Y2 A-5 F0.531651
G91
G1 A0.5 F0.25
G90
G1 A20 F10
; Print pass 1
G90
G1 X7 Y8
G90
G1 X7 Y8 A-4
G91
G90
G1 X7 Y8 A-4 F0.5
G1 X7 Y9 A-4 F0.5
"""


def test_line_by_line_diff_is_offset_by_non_motion_lines():
    """The failure being fixed: v0's Enable/BRAKE/DWELL lines shift every
    later line, so a whole-file comparison reports a large deviation for a
    toolpath that is in fact the same."""
    d = numerical_diff(
        _parse(V0_STYLE), _parse(V1_STYLE), pair=("v0", "v1"),
        align_on_first_g1=True,
    )
    assert d.aligned is False
    assert d.out_of_tol_count > 0
    assert d.max_xyz_dev > 1.0


def test_motion_comparison_ignores_non_motion_lines():
    for a, b in ((V0_STYLE, V1_STYLE), (V1_STYLE, V2_STYLE), (V0_STYLE, V2_STYLE)):
        print_diff, g1_diff = compare_motion(_parse(a), _parse(b), pair=("a", "b"))
        assert print_diff.scope == "print" and g1_diff.scope == "g1"
        assert (print_diff.move_count_a, print_diff.move_count_b) == (4, 4)
        assert (g1_diff.move_count_a, g1_diff.move_count_b) == (8, 8)
        for d in (print_diff, g1_diff):
            assert d.identical is True
            assert d.first_divergence_index is None
            assert d.max_xyz_dev < 1e-6       # rounding only
            assert d.max_f_dev < 1e-6
        assert print_diff.same_point_set is True
        assert print_diff.same_point_multiset is True


def test_motion_comparison_flags_a_moved_point():
    moved = V1_STYLE.replace("G1 X7 Y9 A-4 F0.5", "G1 X7 Y9.5 A-4 F0.5")
    print_diff, g1_diff = compare_motion(_parse(V0_STYLE), _parse(moved), pair=("a", "b"))
    assert print_diff.identical is False
    assert print_diff.first_divergence_index == 3
    assert print_diff.max_xyz_dev == 0.5
    assert print_diff.same_point_set is False
    assert g1_diff.identical is False
    assert g1_diff.first_divergence_index == 7


def test_motion_comparison_flags_a_changed_feed_rate():
    faster = V1_STYLE.replace("G1 X7 Y9 A-4 F0.5", "G1 X7 Y9 A-4 F0.6")
    print_diff, _ = compare_motion(_parse(V1_STYLE), _parse(faster), pair=("a", "b"))
    assert print_diff.identical is False
    assert print_diff.out_of_tol_count == 1
    assert print_diff.same_point_set is True     # same points, different speed


def test_travel_only_difference_leaves_print_moves_identical():
    """v0's multimaterial nozzle change differs from v1/v2 (lift height, an
    extra Y shift) while the deposited path is the same."""
    a = "G92 X0 Y0 A0 B0\nG1 X1 Y0 A0 F1\nG91 G1 A30 B30 F5\nG91 G1 X-103 F5\nG90\nG1 X2 Y0 B0 F1\n"
    b = ("G92 X0 Y0 A0 B0\nG1 X1 Y0 A0 F1\nG91 G1 A60 B60 F5\nG91 G1 X-103 F10\n"
         "G91 G1 Y0.5 F5\nG90\nG1 X2 Y0 B0 F1\n")
    print_diff, g1_diff = compare_motion(_parse(a), _parse(b), pair=("a", "b"))
    assert print_diff.identical is True
    assert g1_diff.identical is False
    assert (g1_diff.move_count_a, g1_diff.move_count_b) == (4, 5)
    assert g1_diff.first_divergence_index == 1


def test_same_points_in_a_different_order():
    """The 500-vessel situation: both versions print the same points, in a
    different order, one of them visiting a point twice."""
    a = "G92 X0 Y0 A0\n" + "".join(f"G1 X{i} Y0 A0 F1\n" for i in (0, 1, 2, 3))
    b = "G92 X0 Y0 A0\n" + "".join(f"G1 X{i} Y0 A0 F1\n" for i in (0, 1, 3, 2, 3))
    print_diff, _ = compare_motion(_parse(a), _parse(b), pair=("a", "b"))
    assert print_diff.identical is False
    assert print_diff.aligned is False
    assert print_diff.first_divergence_index == 2
    assert print_diff.same_point_set is True
    assert print_diff.same_point_multiset is False
    assert (print_diff.unique_points_a, print_diff.unique_points_b) == (4, 4)
    assert (print_diff.extra_visits_a, print_diff.extra_visits_b) == (0, 1)


def test_prefix_stream_diverges_at_the_shorter_length():
    a = "G1 X1 Y1 A0 F1\nG1 X2 Y2 A0 F1\n"
    b = "G1 X1 Y1 A0 F1\n"
    d = numerical_diff(_parse(a), _parse(b), pair=("a", "b"), scope="g1")
    assert d.identical is False
    assert d.out_of_tol_count == 0
    assert d.first_divergence_index == 1


def test_relative_and_absolute_moves_do_not_match():
    a = "G91\nG1 A0.5 F0.25\n"
    b = "G90\nG1 A0.5 F0.25\n"
    d = numerical_diff(_parse(a), _parse(b), pair=("a", "b"), scope="g1")
    assert d.identical is False
    assert d.first_divergence_index == 0
