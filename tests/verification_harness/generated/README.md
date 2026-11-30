# Generated-network verification set

One hundred vascular networks generated with svVascularize, run through
X-CAVATE v0, v1 and v2, with the inputs, the settings and the outputs archived
so the comparison can be re-checked without svVascularize and without the
legacy scripts. Results: [`REPORT.md`](REPORT.md). One-table summary across
versions (edge coverage, collision-rule check, nozzle assignment, G-code
differences), including the seven original verification networks:
[`CROSS_VERSION_TABLE.md`](CROSS_VERSION_TABLE.md).

## What is here

| Path | Contents |
|---|---|
| `specs.py` | The plan: for each network its seed, domain, vessel count, material mode and options. |
| `generate_networks.py` | Generates the networks with svVascularize (run it in an environment that has `svv`). |
| `build_manifest.py` | Compresses the generated files into `inputs/` and writes `manifest.json`. |
| `manifest.json` | One record per network: seed used (and seeds that failed), domain shape and size, trees, vessels requested and written, competition, connection curve, single/multimaterial, svVascularize version, SHA-256 of the files. |
| `inputs/<id>.txt.xz` | The network file exactly as svVascularize wrote it (xz-compressed). |
| `inputs/<id>_inlet_outlet.txt` | The inlet/outlet sidecar exactly as svVascularize wrote it. |
| `inputs/<id>_inlet_outlet_exact.txt` | The same sidecar with each root's coordinates copied from the network file (see below). |
| `sweep.py` | Runs v0, v1 and v2 through the harness pipelines and archives their G-code. |
| `sweep_results.json` | Settings, environment, and per network: status, runtime, move counts, path lengths and pairwise comparisons. |
| `expected/<id>/*.gcode.xz` | The G-code each pipeline wrote (xz-compressed). `sweep_results.json` → `archive` maps each run to its file; byte-identical outputs are stored once. |
| `build_report.py` → `REPORT.md` | Headline, distribution, disagreements, per-network table. |
| `cross_version.py` | Checks made on a pipeline's final G-code: deposition passes, collision rule, edge coverage, nozzle assignment. |
| `build_cross_version_table.py` → `CROSS_VERSION_TABLE.md`, `cross_version_table.json` | The cross-version table and its per-network values. |
| `test_generated_networks.py` | The tests (three tiers, below). |
| `test_cross_version.py` | Tests of the checks in `cross_version.py` and of the committed table. |
| `work/` | Scratch, gitignored. |

Network ids `g001`…`g100` are the comparison set (two trees, connected, one
inlet and one outlet), smallest first. `t01`…`t06` are single-tree exports,
kept as documented legacy failures.

### The two sidecar variants

X-CAVATE v0 and v1 recognise an inlet or outlet only if its coordinates are
bit-for-bit equal to a point of the network. svVascularize writes the sidecar
with 16 significant digits and the network file with up to 17, so the sidecar
as exported often does not pass that test; the legacy scripts then treat the
root as an ordinary vessel end and wire it to a neighbouring vessel. v2
matches each root to the nearest network point.

Every network therefore has two sidecars. `exported` is svVascularize's.
`exact` has the same roots with the network file's own digits
(`common.exact_root_sidecar`); it gives the legacy scripts the inlet and
outlet that v2 finds, and is the variant on which v1 and v2 are compared move
for move. v2 writes the same file for both.

## Running the tests

All commands from the repository root, in the X-CAVATE environment.

| Tier | Command | Needs | What it checks | Time |
|---|---|---|---|---|
| Default | `pytest tests/verification_harness/generated` | nothing extra | For all 100 networks: v2 is re-run and must reproduce its archived G-code byte for byte and have v1's G1 moves in v1's order; archived v0 vs v1; archive and manifest consistency; the documented exceptions below | about 25 s |
| svVascularize | `pytest tests/verification_harness/generated -m svv` | a Python with `svv` | Regenerates networks and compares them byte for byte with `inputs/` | about 75 s for the default six; roughly 1.5 h for all |
| Legacy | `pytest tests/verification_harness/generated -m legacy` | nothing extra | Re-runs the vendored v0 and v1 scripts and compares their G1 moves with `expected/` | about 15 s for the default six; about 11 min for all 100 |

Nothing in the default tier is marked `slow`, so `pytest -m "not slow"` runs it too.

The `svv` and `legacy` tiers are skipped unless the marker is named with `-m`.

- **svVascularize tier.** The interpreter is taken from `XCAVATE_SVV_PYTHON`,
  else the current one if it can import `svv`, else conda env `svv-gui`; the
  test is skipped if none is found or if the version differs from the one in
  the manifest. By default the six cheapest networks are regenerated; set
  `XCAVATE_SVV_IDS=g001,g050` or `XCAVATE_SVV_IDS=all` to choose.
  Byte-identical regeneration has been checked on the machine that produced
  the archive; it is not guaranteed across platforms or library versions.
- **Legacy tier.** By default the six cheapest networks; choose with
  `XCAVATE_LEGACY_IDS` in the same way (`all` for every network). The legacy
  scripts take time quadratic in network size (up to about half a minute per
  run for the largest network here).

### Exceptions the tests assert explicitly

1. **Files as exported.** v1 and v2 are compared move for move on the `exact`
   sidecar. On the `exported` sidecar the tests assert that v1 and v2 agree
   wherever v1 recognised both roots, that v1 recognised fewer than two roots
   everywhere else, and that v2 recognised both on every network.
2. **Multimaterial travel moves in v0.** v0 hard-codes the nozzle change, so
   on multimaterial networks the tests require v0's print moves to equal v1's
   and its travel moves to differ.
3. **Single-tree exports** (`t01`…`t06`). v0 and v1 are recorded as failing
   with `pandas.errors.EmptyDataError`; only v2 is run.

## Regenerating everything

```bash
# 1. networks (svVascularize environment)
PYVISTA_OFF_SCREEN=true MPLBACKEND=Agg \
  conda run -n svv-gui python tests/verification_harness/generated/generate_networks.py --jobs 4
# 2. archive inputs + manifest (X-CAVATE environment from here on)
python -m tests.verification_harness.generated.build_manifest
# 3. run v0, v1, v2 and archive the G-code
python -m tests.verification_harness.generated.sweep --jobs 4
# 4. report
python -m tests.verification_harness.generated.build_report
# 5. cross-version table (also runs v2 with --collision_safe_order 1)
python -m tests.verification_harness.generated.build_cross_version_table --collision-safe
```

`generate_networks.py` and `sweep.py` resume if interrupted. A network whose
seed fails in svVascularize is retried with seed + 1000, then + 2000; the
seeds tried are recorded in the manifest.

## Seeding

The svVascularize GUI's "Random Seed" field sets `tree.random_seed`, which
version 0.0.48 stores as metadata and does not pass to any random number
generator. The generator sets it as the GUI does and, to make the networks
reproducible, also seeds Python's `random`, NumPy's global generator and the
domain's generator (`Domain.set_random_seed`), and pins thread counts to 1.
