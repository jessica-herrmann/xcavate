"""Shared helpers for the generated-network verification set.

Layout (everything under ``tests/verification_harness/generated/``)::

    manifest.json                 how each network was generated (inputs + settings)
    sweep_results.json            what v0, v1 and v2 produced on each (outcomes, runtimes)
    inputs/<id>.txt.xz            network file as written by svVascularize
    inputs/<id>_inlet_outlet.txt  inlet/outlet sidecar as written by svVascularize
    inputs/<id>_inlet_outlet_exact.txt   sidecar with bit-exact root coordinates
    expected/<id>/<name>.xz       G-code written by each pipeline
    work/                         scratch (gitignored)

Two input *variants* exist for every network; they share the network file
and differ only in the inlet/outlet sidecar:

``exported``
    The sidecar exactly as svVascularize writes it.
``exact``
    Each root coordinate replaced by the text of the nearest point in the
    network file.  v0 and v1 recognise an inlet/outlet only if its
    coordinates are bit-for-bit equal to a network point; the sidecar is
    written with 16 significant digits and the network file with up to 17,
    so the exported sidecar often fails that test.  v2 matches the nearest
    point and is unaffected.
"""
from __future__ import annotations

import hashlib
import json
import lzma
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"
RESULTS = HERE / "sweep_results.json"
INPUTS = HERE / "inputs"
EXPECTED = HERE / "expected"
WORK = HERE / "work"

VARIANTS = ("exported", "exact")
PIPELINE_NAMES = ("v0", "v1", "v2")


# --- compression (deterministic: no timestamps in the .xz container) -------

def write_xz(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(lzma.compress(data, format=lzma.FORMAT_XZ, preset=9))


def read_xz(path: Path) -> bytes:
    return lzma.decompress(Path(path).read_bytes())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- manifest / results -----------------------------------------------------

def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text())


def load_results() -> dict:
    return json.loads(RESULTS.read_text())


def networks(manifest: dict | None = None, *, kind: str | None = "connected") -> list[dict]:
    """Manifest entries; ``kind`` filters on ``"connected"`` / ``"single_tree"``."""
    manifest = manifest or load_manifest()
    entries = manifest["networks"]
    if kind is not None:
        entries = [e for e in entries if e["kind"] == kind]
    return entries


# --- inputs -----------------------------------------------------------------

def exact_root_sidecar(network_text: str, sidecar_text: str) -> str:
    """Sidecar whose root coordinates are copied from the network file.

    Every coordinate line of ``sidecar_text`` is replaced by the first three
    fields, verbatim, of the nearest data row of ``network_text``.
    """
    rows: list[tuple[float, float, float, str]] = []
    for line in network_text.splitlines():
        if not line.strip() or line.startswith("Vessel"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        rows.append((float(parts[0]), float(parts[1]), float(parts[2]),
                     ", ".join(parts[:3])))
    out = []
    for line in sidecar_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.lower() in ("inlet", "outlet"):
            out.append(stripped)
            continue
        x, y, z = (float(v) for v in stripped.split(","))
        best = min(rows, key=lambda r: (r[0] - x) ** 2 + (r[1] - y) ** 2 + (r[2] - z) ** 2)
        out.append(best[3])
    return "\n".join(out) + "\n"


def network_bytes(entry: dict) -> bytes:
    return read_xz(INPUTS / f"{entry['id']}.txt.xz")


def sidecar_text(entry: dict, variant: str) -> str:
    suffix = "_inlet_outlet.txt" if variant == "exported" else "_inlet_outlet_exact.txt"
    return (INPUTS / f"{entry['id']}{suffix}").read_text()


def materialize(entry: dict, variant: str, dest: Path) -> tuple[Path, Path]:
    """Write the network file and the chosen sidecar into ``dest``.

    Returns ``(network_path, inletoutlet_path)``.
    """
    assert variant in VARIANTS, variant
    dest.mkdir(parents=True, exist_ok=True)
    net = dest / f"{entry['id']}.txt"
    io = dest / f"{entry['id']}_inlet_outlet.txt"
    net.write_bytes(network_bytes(entry))
    io.write_text(sidecar_text(entry, variant))
    return net, io


# --- expected outputs -------------------------------------------------------

def expected_path(net_id: str, name: str) -> Path:
    """``name`` is e.g. ``v1_exact``, ``v0_exported`` or ``v2``."""
    return EXPECTED / net_id / f"{name}.gcode.xz"


def expected_gcode(net_id: str, name: str) -> str:
    return read_xz(expected_path(net_id, name)).decode()
