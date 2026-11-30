"""Archive the generated networks: compress the inputs and write ``manifest.json``.

    python -m tests.verification_harness.generated.build_manifest

Reads the raw files and ``generation_results.json`` that
``generate_networks.py`` left in ``work/inputs/`` and writes:

* ``inputs/<id>.txt.xz``                    the network file, compressed;
* ``inputs/<id>_inlet_outlet.txt``          the sidecar as exported;
* ``inputs/<id>_inlet_outlet_exact.txt``    the sidecar with bit-exact roots;
* ``manifest.json``                         one record per network.

The comparison set is the first 100 connected networks, in id order, that
were generated successfully (spares g101... fill in for any planned network
that could not be generated).  Networks that could not be generated stay in
the manifest under ``not_generated`` with the seeds tried and why they failed.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import common, specs

N_CONNECTED = 100


def _sidecar_counts(text: str) -> tuple[int, int]:
    counts = {"inlet": 0, "outlet": 0}
    section = None
    for line in text.splitlines():
        s = line.strip().lower()
        if s in counts:
            section = s
        elif s and section:
            counts[section] += 1
    return counts["inlet"], counts["outlet"]


def _roots_bit_exact(network_text: str, sidecar_text: str) -> bool:
    """True if every sidecar coordinate is, as a double, equal to the nearest network point's."""
    exact = common.exact_root_sidecar(network_text, sidecar_text)

    def values(text):
        return [tuple(float(v) for v in line.split(","))
                for line in text.splitlines()
                if line.strip() and line.strip().lower() not in ("inlet", "outlet")]

    return values(exact) == values(sidecar_text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", default=str(common.WORK / "inputs"))
    args = ap.parse_args(argv)
    raw_dir = Path(args.raw)
    gen = json.loads((raw_dir / "generation_results.json").read_text())
    by_id = {n["id"]: n for n in gen["networks"]}

    planned = specs.all_specs(include_spares=True)
    chosen, not_generated = [], []
    n_connected = 0
    for spec in planned:
        rec = by_id.get(spec["id"])
        if rec is None:
            continue                       # spare that was never needed
        if not rec.get("ok"):
            not_generated.append({**spec, "failed_seeds": rec.get("failed_seeds", [])})
            continue
        if spec["kind"] == "connected":
            if n_connected >= N_CONNECTED:
                continue
            n_connected += 1
        chosen.append(rec)

    if common.INPUTS.exists():
        shutil.rmtree(common.INPUTS)
    common.INPUTS.mkdir(parents=True)
    entries = []
    for rec in chosen:
        nid = rec["id"]
        net_bytes = (raw_dir / rec["network_file"]).read_bytes()
        side_text = (raw_dir / rec["inletoutlet_file"]).read_text()
        assert common.sha256(net_bytes) == rec["network_sha256"], nid
        net_text = net_bytes.decode()
        exact_text = common.exact_root_sidecar(net_text, side_text)
        common.write_xz(common.INPUTS / f"{nid}.txt.xz", net_bytes)
        (common.INPUTS / f"{nid}_inlet_outlet.txt").write_text(side_text)
        (common.INPUTS / f"{nid}_inlet_outlet_exact.txt").write_text(exact_text)
        n_in, n_out = _sidecar_counts(side_text)
        first_row = next(line for line in net_text.splitlines()
                         if line.strip() and not line.startswith("Vessel"))
        entries.append({
            "id": nid,
            "kind": rec["kind"],
            "seed": rec["seed"],
            "planned_seed": next(s["seed"] for s in planned if s["id"] == nid),
            "failed_seeds": rec.get("failed_seeds", []),
            "domain": {**rec["domain"], "convex": rec.get("domain_convex")},
            "n_networks": rec["n_networks"],
            "n_trees_per_network": rec["n_trees_per_network"],
            "vessels_requested": rec["vessels_requested"],
            "terminals_per_tree": rec["terminals_per_tree"],
            "vessels_written": rec["vessels_written"],
            "compete": rec["compete"],
            "curve_type": rec["curve_type"],
            "multimaterial": rec["multimaterial"],
            "columns": len(first_row.split(",")),
            "n_inlets": n_in,
            "n_outlets": n_out,
            "roots_bit_exact_as_exported": _roots_bit_exact(net_text, side_text),
            "svv_version": rec["svv_version"],
            "network_file": f"inputs/{nid}.txt.xz",
            "network_sha256": rec["network_sha256"],
            "network_bytes": rec["network_bytes"],
            "inletoutlet_file": f"inputs/{nid}_inlet_outlet.txt",
            "inletoutlet_sha256": rec["inletoutlet_sha256"],
            "inletoutlet_exact_file": f"inputs/{nid}_inlet_outlet_exact.txt",
            "generation_seconds": rec.get("seconds"),
        })

    manifest = {
        "description": (
            "svVascularize networks for the X-CAVATE v0/v1/v2 comparison. Generated by "
            "generate_networks.py from specs.py; see README.md in this directory."
        ),
        "generator": {
            "svv_version": gen["environment"].get("svv"),
            "environment": gen["environment"],
            "gui_defaults": gen["gui_defaults"],
            "export_call": (
                "svv.visualize.spline_export.export_spline_files(forest, path, "
                "spline_sample_points=100, separate=<multimaterial>, "
                "export_inlet_outlet_roots=True, inlet_tree_indices_by_network={0: {0}})"
            ),
            "seeding": (
                "random.seed(seed); numpy.random.seed(seed); Domain.set_random_seed(seed); "
                "tree.random_seed = seed (the GUI's 'Random Seed' sets only the last, which "
                "svVascularize 0.0.48 stores but does not use)"
            ),
            "units": "cm (X-CAVATE convert_factor 10)",
        },
        "counts": {
            "connected": sum(e["kind"] == "connected" for e in entries),
            "single_tree": sum(e["kind"] == "single_tree" for e in entries),
            "multimaterial": sum(e["multimaterial"] for e in entries if e["kind"] == "connected"),
            "not_generated": len(not_generated),
        },
        "networks": entries,
        "not_generated": not_generated,
    }
    common.MANIFEST.write_text(json.dumps(manifest, indent=1))
    size = sum(p.stat().st_size for p in common.INPUTS.iterdir())
    print(f"{manifest['counts']} -> {common.MANIFEST.name}; inputs/ = {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
