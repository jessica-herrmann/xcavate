"""Defaults that must agree between the API, the CLI and the GUI, and with
X-CAVATE v0/v1 where those versions hard-code a value."""

import re
from pathlib import Path

import numpy as np

from xcavate.cli import args_to_config, build_parser
from xcavate.config import SpeedUnit, XcavateConfig
from xcavate.io.reader import preprocess_coordinates

GUI_SOURCE = Path(__file__).resolve().parents[1] / "xcavate" / "gui" / "app.py"

_REQUIRED_CLI = [
    "--network_file", "n.txt", "--inletoutlet_file", "io.txt",
    "--multimaterial", "0", "--tolerance_flag", "0",
    "--nozzle_diameter", "0.41", "--container_height", "50",
    "--num_decimals", "6", "--speed_calc", "0", "--plots", "0",
    "--downsample", "0", "--custom", "0", "--printer_type", "0",
    "--amount_up", "10",
]


def _api_config(**kwargs):
    return XcavateConfig(
        network_file=Path("n.txt"), inletoutlet_file=Path("io.txt"),
        nozzle_diameter=0.41, container_height=50.0, num_decimals=6, **kwargs,
    )


def _cli_config(*extra):
    return args_to_config(build_parser().parse_args(_REQUIRED_CLI + list(extra)))


def _gui_number_input(label):
    """Source text of the ``st.number_input`` call with the given label."""
    src = GUI_SOURCE.read_text()
    start = src.index(f'"{label}"')
    return src[start:src.index("help=", start)]


def test_convert_factor_defaults_to_cm_input():
    """v0 and v1 hard-code a x10 (cm -> mm) conversion; v2 defaults to it."""
    assert _api_config().convert_factor == 10.0
    assert _cli_config().convert_factor == 10.0
    assert '_scene_val("convert_factor", 10.0)' in _gui_number_input("Unit conversion factor")


def test_convert_factor_one_means_input_already_in_mm():
    assert _cli_config("--convert_factor", "1").convert_factor == 1.0


def test_reader_converts_cm_to_mm_by_default():
    # two decimals throughout: the reader rounds to the precision of the first x value
    pts = np.array([[0.11, 0.22, 0.33, 0.05], [1.51, 2.52, 3.53, 0.05]])
    io = np.array([[0.11, 0.22, 0.33]])
    out, inl, outl, _ = preprocess_coordinates(pts.copy(), io.copy(), io.copy(), _api_config())
    np.testing.assert_allclose(out, pts * 10.0)
    np.testing.assert_allclose(inl, io * 10.0)
    out_mm, *_ = preprocess_coordinates(
        pts.copy(), io.copy(), io.copy(), _api_config(convert_factor=1.0),
    )
    np.testing.assert_allclose(out_mm, pts)


def test_reader_fallback_matches_config_default():
    """A config object without the attribute gets the same default."""
    class _Bare:
        scale_factor = 1.0

    pts = np.array([[0.11, 0.22, 0.33]])
    out, *_ = preprocess_coordinates(pts.copy(), pts.copy(), pts.copy(), _Bare())
    np.testing.assert_allclose(out, pts * XcavateConfig.__dataclass_fields__["convert_factor"].default)


def test_branchpoint_distance_threshold_is_disabled_by_default_everywhere():
    """0 = disabled, as in v0/v1 (which have no such threshold)."""
    assert _api_config().branchpoint_distance_threshold == 0.0
    assert _cli_config().branchpoint_distance_threshold == 0.0
    gui = _gui_number_input("Branchpoint distance threshold (mm)")
    assert re.search(r"value=0\.0\b", gui), gui


def test_pass_reordering_options_are_off_by_default():
    for cfg in (_api_config(), _cli_config()):
        assert cfg.reorder_passes is False
        assert cfg.collision_safe_order is False


def test_speed_unit_default_is_mm_per_min_for_pressure_printer():
    """Deliberately not the v0/v1 behaviour (they wrote mm/s)."""
    assert _api_config().speed_unit is SpeedUnit.MM_PER_MIN
    assert _cli_config().speed_unit is SpeedUnit.MM_PER_MIN
    # Aerotech printer type switches the CLI default to mm/s
    aerotech = [a if a != "0" or _REQUIRED_CLI[i - 1] != "--printer_type" else "2"
                for i, a in enumerate(_REQUIRED_CLI)]
    cfg = args_to_config(build_parser().parse_args(aerotech))
    assert cfg.speed_unit is SpeedUnit.MM_PER_S
