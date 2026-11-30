"""Tests for aggregate metrics on parsed G-code."""
from .parse_gcode import parse_text
from .compare import aggregate


def test_metrics_count_g0_g1_g4():
    moves = parse_text(
        "G90\nG0 X0 Y0\nG1 X1 Y0 F60\nG1 X1 Y1 F60\nG4 P0.08\n"
    )
    m = aggregate(moves)
    assert m.move_count == 5
    assert m.g0_count == 1
    assert m.g1_count == 2
    assert m.g4_count == 1


def test_metrics_total_path_length_sums_g1_steps():
    moves = parse_text(
        "G90\nG92 X0 Y0 Z0\nG1 X3 Y0 Z0 F60\nG1 X3 Y4 Z0 F60\n"
    )
    m = aggregate(moves)
    # First G1: 3 mm. Second G1: 4 mm. Total: 7 mm.
    assert m.total_path_length_mm == 7.0


def test_metrics_estimated_print_time_uses_feedrate():
    # feedrate is in mm/s for legacy scripts and v2 with --speed_unit mm/s
    moves = parse_text(
        "G92 X0 Y0 Z0\nG1 X10 Y0 Z0 F2\n"  # 10 mm at 2 mm/s = 5 s
    )
    m = aggregate(moves)
    assert m.est_print_time_s == 5.0


def test_metrics_multimat_transitions_counts_axis_switches():
    # Aerotech-style multimaterial uses A then B; transitions = number of switches
    moves = parse_text(
        "G92 X0 Y0 A0 B0\n"
        "G1 X1 Y0 A0.1 F60\n"   # arterial
        "G1 X2 Y0 A0.2 F60\n"   # arterial
        "G1 X3 Y0 B0.1 F60\n"   # switch to venous (1)
        "G1 X4 Y0 B0.2 F60\n"   # venous
        "G1 X5 Y0 A0.3 F60\n"   # switch to arterial (2)
    )
    m = aggregate(moves)
    assert m.multimat_transitions == 2


def test_path_length_includes_the_vertical_a_axis():
    # Pressure-printer files carry the nozzle height on A (no Z word).
    moves = parse_text(
        "G92 X0 Y0 A0\nG1 X3 Y0 A4 F1\n"   # 3-4-5 triangle in X/A
    )
    m = aggregate(moves)
    assert m.total_path_length_mm == 5.0


def test_path_length_honours_relative_moves_and_g92():
    moves = parse_text(
        "G90\n"
        "G92 X10 Y10 A-5\n"       # declares the position; no motion
        "G1 X10 Y10 A-5 F1\n"     # zero-length print move at the start point
        "G1 X13 Y14 A-5 F1\n"     # 5 mm print move
        "G91\n"
        "G1 A0.5 F0.25\n"         # relative lift: 0.5 mm, not a jump to A=0.5
        "G90\n"
        "G1 A20 F10\n"            # absolute raise from -4.5 to 20: 24.5 mm
    )
    m = aggregate(moves)
    assert m.print_move_count == 2
    assert m.print_path_length_mm == 5.0
    assert m.travel_path_length_mm == 25.0
    assert m.total_path_length_mm == 30.0


def test_print_and_travel_moves_are_separated():
    moves = parse_text(
        "G92 X0 Y0 A0 B0\n"
        "G1 X1 Y0 A0 F1\n"          # print
        "G1 X2 Y0 A0 F1\n"          # print
        "G91 G1 A60 B60 F5\n"       # travel: both heads lifted, counted once
        "G91 G1 X-103 F10\n"        # travel: relative shift
        "G90 G1 X5 Y5\n"            # travel: jog, no height word
        "G90 G1 X5 Y5 B0\n"         # travel: lowering move has no F
        "G1 X6 Y5 B0 F1\n"          # print, other nozzle
    )
    m = aggregate(moves)
    assert m.g1_count == 7
    assert m.print_move_count == 3
    assert m.unique_print_points == 3
    assert m.multimat_transitions == 1


def test_simultaneous_lift_of_both_heads_counts_once():
    moves = parse_text("G92 X0 Y0 A0 B0\nG91 G1 A30 B30 F5\n")
    assert aggregate(moves).total_path_length_mm == 30.0
