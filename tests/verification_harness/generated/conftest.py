"""Opt-in tiers for the generated-network tests.

Tests marked ``svv`` (regenerate with svVascularize) or ``legacy`` (re-run the
vendored v0/v1 scripts) are skipped unless the marker is named on the command
line: ``pytest -m svv`` / ``pytest -m legacy``.
"""
import pytest

OPT_IN_MARKERS = ("svv", "legacy")


def pytest_collection_modifyitems(config, items):
    markexpr = config.getoption("markexpr", "") or ""
    for name in OPT_IN_MARKERS:
        if name in markexpr:
            continue
        skip = pytest.mark.skip(reason=f"opt-in tier: run with `pytest -m {name}`")
        for item in items:
            if item.get_closest_marker(name) is not None:
                item.add_marker(skip)
