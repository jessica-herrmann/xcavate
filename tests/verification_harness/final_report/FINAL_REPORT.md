# X-CAVATE Verification Harness — Final Report

This report compares three X-CAVATE pipelines on the seven networks under
`data/verification/` and documents the bugs found, the fixes applied, and
the differences that remain. Every table below is computed from the G-code
committed under `tests/verification_harness/final_report/gcode/`.

## Pipelines

| ID | Source | Notes |
|---|---|---|
| **v0** | `xcavate_Science.py` (June 2023, Herrmann) | 4,249-line monolithic script. Three logging/typo bugs patched in memory by `tests/verification_harness/v0_runner.py` so it can run end-to-end. |
| **v1** | `xcavate_11_30_25.py` (Nov 30 2025) | 5,568-line fork of Science.py. Two in-memory patches in `tests/verification_harness/v1_runner.py`: the `custom_gcode == 1` gate on multimaterial-pressure emission, and an unguarded `graph[i].remove()` on the 500-vessel network. |
| **v2** | `jessica-herrmann/xcavate` `xcavate/` package, branch `xcavate-v2` | Modular refactor with iterative DFS, KD-tree spatial queries, and dataclass-based config. Five changes were made to v2 so that it reproduces v0/v1 — see "Changes made to v2" below. |

The harness invokes each pipeline as a subprocess in an isolated working
directory, parses the emitted G-code, and computes aggregate metrics and
pairwise comparisons. Only pressure-printer G-code is compared.

## How the pipelines are compared

The comparison is made on **motion (G1) lines only**, at two levels:

- **Print moves** — absolute G1 lines that carry X, Y, one nozzle-height
  word and a feed rate. These are the deposited toolpath. The nozzle height
  is on the Aerotech `A` axis (nozzle 1) or `B` axis (nozzle 2); the files
  contain no `Z` word.
- **All G1 moves** — the print moves plus the travel moves between passes
  (lift, jog, lower, and the nozzle change in multimaterial files).

Two moves match when their coordinates agree within 1e-06 mm and their
feed rates within 1e-06 (the pipelines were run with 6 output decimals;
v0 writes unrounded coordinates and v0/v1 unrounded feed rates, so
agreement to 5×10⁻⁷ is rounding only). Two versions are **identical** at a
level when they have the same number of moves and every pair matches, in
order.

Non-motion lines are not compared. They differ by pipeline: v0 writes
Aerotech `VELOCITY ON`, `ROUNDING ON`, `Enable`, `BRAKE` and `DWELL` lines
(and pressure-box calls in multimaterial files), v1 a leading `G90`, v2 a
comment on the first pass. Earlier versions of this report compared whole
files line by line; because of those extra lines every comparison against
v0 was offset, and the 32–90 mm "v0 deviations" it listed were an artifact
of that offset, not a difference in toolpath.

Path lengths are 3-D: they include the vertical (`A`/`B`) axis and honour
relative (`G91`) moves and `G92` position resets. Earlier versions of this
report listed an X/Y-only figure that also treated relative moves as
absolute.


## Inputs

7 networks under `data/verification/`. The second column counts the `Vessel:` headers in each file (the files named "100 points" and "500 vessels" contain 101 and 501 entries).

| Network | Vessel entries in file | Type |
|---|---:|---|
| `CNET Network/cnet_network_0_b_splines_100_points.txt` | 101 | single |
| `Figure 2 (A-C), Figure 4 (G)/multimaterial_test_network_61_vessels.txt` | 61 | **multi** |
| `Figure 2 (D-E)/5-1-23_multimaterial_network_0_b_splines.txt` | 11 | **multi** |
| `Figure 4 (F)/network_0_b_splines_14_vessels.txt` | 14 | single |
| `Figure 4 (F)/network_0_b_splines_4_vessels.txt` | 4 | single |
| `Figure 4 (F)/network_0_b_splines_9_vessels.txt` | 9 | single |
| `network_0_b_splines_500_vessels.txt` | 501 | single (no inlet/outlet file supplied; one is synthesized) |

## Run settings

Canonical parameters (`pipelines.CANONICAL_PARAMS`), passed to each pipeline through whichever of its arguments exist:

`nozzle_diameter=0.41`, `container_height=50.0`, `container_x=50.0`, `container_y=50.0`, `container_z=50.0`, `print_speed=1.0`, `jog_speed=5.0`, `flow=0.1609429886081009`, `dwell_start=0.08`, `dwell_end=0.08`, `tolerance_flag=0`, `tolerance=0.0`, `speed_calc=1`, `downsample=0`, `plots=0`, `num_decimals=6`, `scale_factor=1.0`, `top_padding=0.0`, `amount_up=10.0`, `custom=0`, `printer_type=0`, `convert_factor=10.0`

v2 is additionally run with:

`--convert_factor 10.0 --algorithm dfs --reorder_passes 0 --branchpoint_distance_threshold 0 --speed_unit mm/s --output_dir outputs`

One of these is **not** a v2 default: `--speed_unit mm/s` writes feed rates in mm/s, as v0 and v1 do; v2's default for the pressure printer is mm/min, so a default v2 run writes the same moves with feed rates 60 times larger in number. The others restate v2 defaults: `--convert_factor 10` (centimetre input converted to millimetres, which v0 and v1 hardcode), `--branchpoint_distance_threshold 0` (disabled) and `--reorder_passes 0`. `flow` is set to the value v0 and v1 hardcode. v0 has no arguments for print speed, jog speed, dwell or lift height and uses its own hardcoded values.

## What the comparison shows

| Pair | Print moves identical | All G1 moves identical |
|---|---|---|
| v0 ↔ v1 | 7 of 7 | 5 of 7 (differs: `multimaterial_test_network_61_vessels`, `5-1-23_multimaterial_network_0_b_splines`) |
| v1 ↔ v2 | 7 of 7 | 7 of 7 |
| v0 ↔ v2 | 7 of 7 | 5 of 7 (differs: `multimaterial_test_network_61_vessels`, `5-1-23_multimaterial_network_0_b_splines`) |

Where two versions are identical, the largest coordinate deviation is 5e-07 mm and the largest feed-rate deviation 5e-07 (output rounding).

- **`multimaterial_test_network_61_vessels`, v0 ↔ v1, travel moves differ; print moves identical.** v0 writes 1916 travel moves (39929.316 mm), v1 2099 (51002.332 mm). See the `v0-mm-nozzle-change-travel` note in the per-case report.
- **`multimaterial_test_network_61_vessels`, v0 ↔ v2, travel moves differ; print moves identical.** v0 writes 1916 travel moves (39929.316 mm), v2 2099 (51002.332 mm). See the `v0-mm-nozzle-change-travel` note in the per-case report.
- **`5-1-23_multimaterial_network_0_b_splines`, v0 ↔ v1, travel moves differ; print moves identical.** v0 writes 306 travel moves (7107.592 mm), v1 339 (9044.092 mm). See the `v0-mm-nozzle-change-travel` note in the per-case report.
- **`5-1-23_multimaterial_network_0_b_splines`, v0 ↔ v2, travel moves differ; print moves identical.** v0 writes 306 travel moves (7107.592 mm), v2 339 (9044.092 mm). See the `v0-mm-nozzle-change-travel` note in the per-case report.

The print (deposition) moves of all compared pipelines are identical, in order, on every network.

The reason for each remaining difference is recorded in `tests/verification_harness/known_deltas.py` and printed in the per-case reports.

Scope of the result: it holds at the run settings above (v2's default feed-rate unit is mm/min, not the mm/s used here), for pressure-printer G-code, with the legacy scripts patched as described below, and for G1 lines only.

## Generated networks (svVascularize)

Besides the seven networks above, 100 networks generated with svVascularize are archived under `tests/verification_harness/generated/` with their inputs, settings and expected outputs.

**Headline.** 100 connected two-tree networks (4–51 vessels, 496–5,888 printed points; 65 single-material, 35 multimaterial) were generated with svVascularize 0.0.48 and run through X-CAVATE v0, v1 and v2; all three produced G-code on 100 of them. Given the same inlet and outlet, **v2 writes the same G1 moves as v1, in the same order, on 100 of 100 networks**. v0 and v1 write the same print moves on 100 of 100; all their G1 moves are the same on 65 of the 65 single-material networks and on 0 of the 35 multimaterial ones (v0 hard-codes the nozzle change). On the files exactly as svVascularize exports them, v0 and v1 failed to recognise the inlet or the outlet on 96 of 100 networks, because they require bit-for-bit equal coordinates and the exported sidecar is written with fewer digits than the network file; v2, which matches the nearest point, recognised both on all 100 and wrote the same file whichever sidecar it was given (100 of 100). On those 96 networks the legacy scripts wire the unrecognised vessel end to a neighbouring vessel as if it were a branch point; their G1 moves then match v2's on only 6 of 100 networks, and on all 100 once the sidecar is given the network file's own coordinates. The 6 single-tree exports, whose sidecar has no outlet, stop v0 and v1 with `pandas.errors.EmptyDataError` (6 of 6); v2 runs on all 6.

Per-network table, disagreements and how to re-run: `tests/verification_harness/generated/REPORT.md` and `README.md` there.

## Results

### Summary table

One row per network; for each pair of pipelines, the print-move comparison and the all-G1 comparison.

| case | v0 | v1 | v2 | v0↔v1 print moves | v0↔v1 all G1 | v1↔v2 print moves | v1↔v2 all G1 | v0↔v2 print moves | v0↔v2 all G1 |
|---|---|---|---|---|---|---|---|---|---|
| `cnet_network_0_b_splines_100_points` | OK | OK | OK | identical (14649 moves; max dev 5e-07 mm) | identical (16128 moves; max dev 5e-07 mm) | identical (14649 moves; max dev 0 mm) | identical (16128 moves; max dev 0 mm) | identical (14649 moves; max dev 5e-07 mm) | identical (16128 moves; max dev 5e-07 mm) |
| `multimaterial_test_network_61_vessels` | OK | OK | OK | identical (7918 moves; max dev 5e-07 mm) | **differs** from move 29 (9834 vs 10017 moves) | identical (7918 moves; max dev 0 mm) | identical (10017 moves; max dev 0 mm) | identical (7918 moves; max dev 5e-07 mm) | **differs** from move 29 (9834 vs 10017 moves) |
| `5-1-23_multimaterial_network_0_b_splines` | OK | OK | OK | identical (2118 moves; max dev 5e-07 mm) | **differs** from move 2 (2424 vs 2457 moves) | identical (2118 moves; max dev 0 mm) | identical (2457 moves; max dev 0 mm) | identical (2118 moves; max dev 5e-07 mm) | **differs** from move 2 (2424 vs 2457 moves) |
| `network_0_b_splines_14_vessels` | OK | OK | OK | identical (4148 moves; max dev 5e-07 mm) | identical (4367 moves; max dev 5e-07 mm) | identical (4148 moves; max dev 0 mm) | identical (4367 moves; max dev 0 mm) | identical (4148 moves; max dev 5e-07 mm) | identical (4367 moves; max dev 5e-07 mm) |
| `network_0_b_splines_4_vessels` | OK | OK | OK | identical (1805 moves; max dev 5e-07 mm) | identical (1896 moves; max dev 5e-07 mm) | identical (1805 moves; max dev 0 mm) | identical (1896 moves; max dev 0 mm) | identical (1805 moves; max dev 5e-07 mm) | identical (1896 moves; max dev 5e-07 mm) |
| `network_0_b_splines_9_vessels` | OK | OK | OK | identical (3316 moves; max dev 5e-07 mm) | identical (3447 moves; max dev 5e-07 mm) | identical (3316 moves; max dev 0 mm) | identical (3447 moves; max dev 0 mm) | identical (3316 moves; max dev 5e-07 mm) | identical (3447 moves; max dev 5e-07 mm) |
| `network_0_b_splines_500_vessels` | OK | OK | OK | identical (67521 moves; max dev 5e-07 mm) | identical (79132 moves; max dev 5e-07 mm) | identical (67521 moves; max dev 0 mm) | identical (79132 moves; max dev 0 mm) | identical (67521 moves; max dev 5e-07 mm) | identical (79132 moves; max dev 5e-07 mm) |

### G1 statistics per case and pipeline

| Case | Pipeline | G1 moves | Print moves | Travel moves | Print path (mm) | Travel path (mm) | All G1 path (mm) | Unique printed points | Nozzle transitions |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `cnet_network_0_b_splines_100_points` | v0 | 16128 | 14649 | 1479 | 1834.494 | 16390.996 | 18225.489 | 14134 | 0 |
| `cnet_network_0_b_splines_100_points` | v1 | 16128 | 14649 | 1479 | 1834.494 | 16390.996 | 18225.489 | 14134 | 0 |
| `cnet_network_0_b_splines_100_points` | v2 | 16128 | 14649 | 1479 | 1834.494 | 16390.996 | 18225.489 | 14134 | 0 |
| `multimaterial_test_network_61_vessels` | v0 | 9834 | 7918 | 1916 | 908.897 | 39929.316 | 40838.213 | 7695 | 184 |
| `multimaterial_test_network_61_vessels` | v1 | 10017 | 7918 | 2099 | 908.897 | 51002.332 | 51911.229 | 7695 | 184 |
| `multimaterial_test_network_61_vessels` | v2 | 10017 | 7918 | 2099 | 908.897 | 51002.332 | 51911.229 | 7695 | 184 |
| `5-1-23_multimaterial_network_0_b_splines` | v0 | 2424 | 2118 | 306 | 289.516 | 7107.592 | 7397.108 | 2091 | 33 |
| `5-1-23_multimaterial_network_0_b_splines` | v1 | 2457 | 2118 | 339 | 289.516 | 9044.092 | 9333.608 | 2091 | 33 |
| `5-1-23_multimaterial_network_0_b_splines` | v2 | 2457 | 2118 | 339 | 289.516 | 9044.092 | 9333.608 | 2091 | 33 |
| `network_0_b_splines_14_vessels` | v0 | 4367 | 4148 | 219 | 748.832 | 3059.461 | 3808.293 | 4078 | 0 |
| `network_0_b_splines_14_vessels` | v1 | 4367 | 4148 | 219 | 748.832 | 3059.461 | 3808.293 | 4078 | 0 |
| `network_0_b_splines_14_vessels` | v2 | 4367 | 4148 | 219 | 748.832 | 3059.461 | 3808.293 | 4078 | 0 |
| `network_0_b_splines_4_vessels` | v0 | 1896 | 1805 | 91 | 321.087 | 1207.364 | 1528.451 | 1780 | 0 |
| `network_0_b_splines_4_vessels` | v1 | 1896 | 1805 | 91 | 321.087 | 1207.364 | 1528.451 | 1780 | 0 |
| `network_0_b_splines_4_vessels` | v2 | 1896 | 1805 | 91 | 321.087 | 1207.364 | 1528.451 | 1780 | 0 |
| `network_0_b_splines_9_vessels` | v0 | 3447 | 3316 | 131 | 573.401 | 1829.739 | 2403.140 | 3276 | 0 |
| `network_0_b_splines_9_vessels` | v1 | 3447 | 3316 | 131 | 573.401 | 1829.739 | 2403.140 | 3276 | 0 |
| `network_0_b_splines_9_vessels` | v2 | 3447 | 3316 | 131 | 573.401 | 1829.739 | 2403.140 | 3276 | 0 |
| `network_0_b_splines_500_vessels` | v0 | 79132 | 67521 | 11611 | 7308.610 | 192621.396 | 199930.006 | 63904 | 0 |
| `network_0_b_splines_500_vessels` | v1 | 79132 | 67521 | 11611 | 7308.610 | 192621.396 | 199930.006 | 63904 | 0 |
| `network_0_b_splines_500_vessels` | v2 | 79132 | 67521 | 11611 | 7308.610 | 192621.396 | 199930.006 | 63904 | 0 |


### Per-case G-code metrics

#### `cnet_network_0_b_splines_100_points`

```
metrics: `lines=20940 g1=16128 (print=14649 travel=1479) path=18225.489 mm (print=1834.494 travel=16390.996) print_points=14134 mm_trans=0 t_est=6921.13 s`
metrics: `lines=18348 g1=16128 (print=14649 travel=1479) path=18225.489 mm (print=1834.494 travel=16390.996) print_points=14134 mm_trans=0 t_est=6921.13 s`
metrics: `lines=18347 g1=16128 (print=14649 travel=1479) path=18225.489 mm (print=1834.494 travel=16390.996) print_points=14134 mm_trans=0 t_est=6921.12 s`
```

#### `multimaterial_test_network_61_vessels`

```
metrics: `lines=14040 g1=9834 (print=7918 travel=1916) path=40838.213 mm (print=908.897 travel=39929.316) print_points=7695 mm_trans=184 t_est=9279.80 s`
metrics: `lines=10387 g1=10017 (print=7918 travel=2099) path=51911.229 mm (print=908.897 travel=51002.332) print_points=7695 mm_trans=184 t_est=9609.50 s`
metrics: `lines=10386 g1=10017 (print=7918 travel=2099) path=51911.229 mm (print=908.897 travel=51002.332) print_points=7695 mm_trans=184 t_est=9609.50 s`
```

#### `5-1-23_multimaterial_network_0_b_splines`

```
metrics: `lines=3110 g1=2424 (print=2118 travel=306) path=7397.108 mm (print=289.516 travel=7107.592) print_points=2091 mm_trans=33 t_est=1688.64 s`
metrics: `lines=2525 g1=2457 (print=2118 travel=339) path=9333.608 mm (print=289.516 travel=9044.092) print_points=2091 mm_trans=33 t_est=1746.34 s`
metrics: `lines=2524 g1=2457 (print=2118 travel=339) path=9333.608 mm (print=289.516 travel=9044.092) print_points=2091 mm_trans=33 t_est=1746.34 s`
```

#### `network_0_b_splines_14_vessels`

```
metrics: `lines=5084 g1=4367 (print=4148 travel=219) path=3808.293 mm (print=748.832 travel=3059.461) print_points=4078 mm_trans=0 t_est=2378.51 s`
metrics: `lines=4697 g1=4367 (print=4148 travel=219) path=3808.293 mm (print=748.832 travel=3059.461) print_points=4078 mm_trans=0 t_est=2378.51 s`
metrics: `lines=4696 g1=4367 (print=4148 travel=219) path=3808.293 mm (print=748.832 travel=3059.461) print_points=4078 mm_trans=0 t_est=2378.51 s`
```

#### `network_0_b_splines_4_vessels`

```
metrics: `lines=2197 g1=1896 (print=1805 travel=91) path=1528.451 mm (print=321.087 travel=1207.364) print_points=1780 mm_trans=0 t_est=895.68 s`
metrics: `lines=2034 g1=1896 (print=1805 travel=91) path=1528.451 mm (print=321.087 travel=1207.364) print_points=1780 mm_trans=0 t_est=895.68 s`
metrics: `lines=2033 g1=1896 (print=1805 travel=91) path=1528.451 mm (print=321.087 travel=1207.364) print_points=1780 mm_trans=0 t_est=895.68 s`
```

#### `network_0_b_splines_9_vessels`

```
metrics: `lines=3878 g1=3447 (print=3316 travel=131) path=2403.140 mm (print=573.401 travel=1829.739) print_points=3276 mm_trans=0 t_est=1706.39 s`
metrics: `lines=3645 g1=3447 (print=3316 travel=131) path=2403.140 mm (print=573.401 travel=1829.739) print_points=3276 mm_trans=0 t_est=1706.39 s`
metrics: `lines=3644 g1=3447 (print=3316 travel=131) path=2403.140 mm (print=573.401 travel=1829.739) print_points=3276 mm_trans=0 t_est=1706.39 s`
```

#### `network_0_b_splines_500_vessels`

```
metrics: `lines=116873 g1=79132 (print=67521 travel=11611) path=199930.006 mm (print=7308.610 travel=192621.396) print_points=63904 mm_trans=0 t_est=26035.19 s`
metrics: `lines=96550 g1=79132 (print=67521 travel=11611) path=199930.006 mm (print=7308.610 travel=192621.396) print_points=63904 mm_trans=0 t_est=26035.19 s`
metrics: `lines=96549 g1=79132 (print=67521 travel=11611) path=199930.006 mm (print=7308.610 travel=192621.396) print_points=63904 mm_trans=0 t_est=26035.19 s`
```


## Changes made to v2 (`jessica-herrmann/xcavate`)

Items 1–3 were made while this harness was first built (April 2026) and
are in v2.1.0. Items 4–5 were made afterwards, to remove the one remaining
difference from v0/v1; they are behaviour changes relative to v2.1.0.

1. **Inlet/outlet matching ran on the pre-interpolation coordinate array
   but the indices were used post-interpolation.** Fixed by moving the
   `match_inlet_outlet_nodes` call to AFTER `interpolate_network`
   (`xcavate/pipeline.py`). Eliminated the spurious branchpoint edges
   through misidentified outlets and the resulting +1 raw-DFS pass per
   network on every single-material case.

2. **`classify_passes_by_material` indexed the LAST node of each pass
   (`nodes[-1]`) but the docstring said "second node".** The second-node
   choice in xcavate_11_30_25.py is more robust against material outliers
   at the tail of long passes. Implementation now matches the docstring
   and v1's behavior (`xcavate/core/multimaterial.py`).

3. **`_subdivide_by_material` wrote swapped artven values back to the
   shared `points[n, 4]` column.** Branchpoint nodes appear in multiple
   passes; a swap performed for pass A leaked the mutated value into
   pass B's break detection, producing extra material-transition splits.
   v1 keeps swap state in a per-pass-local `print_passes_processed_artven`
   dict. Fix: v2 now uses an `artven_local` dict per pass and never
   touches `points`. Result: v2's nozzle-transition count matches v1's on
   both multimaterial networks, and the two write the same G1 moves there
   (`xcavate/pipeline.py:_subdivide_by_material`).

4. **Non-consecutive daughter nodes: v2 chose a different first daughter
   from v0/v1.** When the two nodes nearest a vessel endpoint (in other
   vessels) are not consecutive, v0 and v1 take the *lower-numbered* of the
   two as the first daughter (`true_daughter1 = min(lowest_index,
   second_lowest_index)`; `xcavate_11_30_25.py` line 630,
   `xcavate_Science.py` line 518) and a neighbour of the nearest node as
   the second. v2 took the *nearest* node as the first daughter, which is
   what the legacy comment describes but not what the legacy code does.
   The two rules differ only when the second-nearest node has the lower
   index. That happens at 3 of the 1,000 branch endpoints of the 500-vessel
   network (and at none on the other six), where it changed three daughter
   pairs, 11 adjacency lists, and through them the order in which the
   collision-checked depth-first search visits the network.
   `xcavate/core/graph.py::_resolve_nonconsecutive` now applies the v0/v1
   rule. No two candidates are exactly equidistant on any of the seven
   networks, so tie-breaking plays no part in this (an earlier version of
   this report attributed the difference to tie-breaking). When the two
   nearest nodes *are* exactly equidistant, v0/v1's choice depends on
   NumPy's unstable sort and is not reproducible, so v2 keeps the nearest
   node as returned by its KD-tree.

5. **Branchpoint Condition #2 skipped single-node passes at their end.**
   v0/v1 add the parent branch point to the end of a pass only if the pass
   has more than one node in Condition #1 ("backwards"), but have no such
   exclusion in Condition #2 ("forwards"), where a single-node pass whose
   node is a daughter becomes `[parent, daughter, parent]`. v2 applied the
   exclusion in both directions and produced `[parent, daughter]`. With the
   graphs made identical by item 4, this still changed 3 of 2,903 final
   passes on the 500-vessel network.
   `xcavate/core/gap_closure.py::close_gaps_branchpoint` now follows v0/v1.

Before items 4–5 (v2.1.0), v2's output on the 500-vessel network differed
from v0/v1: 79,145 G1 moves (67,526 print moves) against 79,132 (67,521),
the same 63,904 distinct printed points in a different order from the
5,355th print move on. The other six networks were already identical and
are unchanged by items 4–5.

Regression tests under `tests/`:
- `tests/test_inlet_outlet_remap.py`
- `tests/test_multimaterial.py::test_multinode_uses_second_node`
- `tests/test_subdivide_by_material_swap_order.py`
- `tests/test_graph.py` (legacy daughter rule)
- `tests/test_gap_closure.py` (Condition #2 on single-node passes)
- `tests/verification_harness/test_committed_gcode.py` (v2 reproduces the
  committed G-code; committed v0/v1/v2 agree)

A separate fix (April 2026) to `xcavate/core/multimaterial.py::classify_passes_by_material`
made it tolerate empty sub-passes that survive `_subdivide_by_material`'s
slicing — this allowed the multimaterial path to run at all on the
61-vessel network (previously crashed with `IndexError: list index out
of range`).



## Legacy-script patches (in `tests/verification_harness/`)

The two legacy scripts are not modified on disk. Each is invoked through
a wrapper that applies in-memory patches before `exec`:

### `v0_runner.py` (3 patches)

1. **`KeyError` in Branchpoint Condition #1 logging** (script line ~1781):
   the f-string referenced `append_first_branch[i]` inside a loop iterating
   `append_last_branch`. Fixed by mirroring the correct dict reference.
2. **`FileNotFoundError` in Branchpoint Condition #2** (script line ~2127):
   `open('changelog.txt,' 'a')` — comma INSIDE the filename literal
   produced the path `'changelog.txt,a'`. Fixed by moving the comma.
3. **`ValueError: list.remove(x): x not in list`** in daughter-pair
   dedup (script line ~766): unguarded `graph[i].remove(daughter_to_remove)`.
   Fixed with an `if x in graph[i]:` guard.

### `v1_runner.py` (2 patches)

1. **`gcode_MM_pressure.txt` never emitted** (script line 4717): the
   multimaterial-pressure writer was gated on `custom_gcode == 1`.
   Without `--custom 1`, v1 silently skipped MM emission and only
   wrote `gcode_SM_pressure.txt`, reporting 0 nozzle transitions on
   multimaterial inputs. Fixed by dropping the `custom_gcode == 1`
   condition.
2. **Same `graph[i].remove()` bug** as v0 (script line ~878).
   Fixed with the same `if x in graph[i]:` guard.

Both legacy scripts also hardcode `flow = 0.1609429886081009` (v1 at
script line 3705, v0 at line 3576), overriding their own `--flow`
argument. This is not patched; the harness's `CANONICAL_PARAMS["flow"]`
is set to the same value so all three pipelines compute feed rates on
identical flow.


## Reproduction

```bash
git checkout xcavate-v2
pytest tests/
# Full sweep: re-runs v0, v1 and v2 on every network
python -m tests.verification_harness.run_verification --timeout 1800
python -m tests.verification_harness.collect_artifacts
python -m tests.verification_harness.generate_final_report
# Or, after a change to v2 only: re-run v2 and reuse the committed v0/v1 G-code
python -m tests.verification_harness.run_verification --pipelines v2
python -m tests.verification_harness.collect_artifacts
python -m tests.verification_harness.generate_final_report --from-gcode
# Or: re-analyse the committed G-code without running any pipeline
python -m tests.verification_harness.generate_final_report --from-gcode
```

The legacy scripts are frozen and slow on the 500-vessel network (tens of
minutes each), so the committed v0 and v1 G-code is from the full sweep of
1 July 2026; the committed v2 G-code is from a `--pipelines v2` run after
items 4–5 above.

A full sweep writes to `tests/verification_harness/reports/` (per-case
scratch directories, gitignored); `collect_artifacts` copies the G-code,
per-case reports and summary into
`tests/verification_harness/final_report/` (the committed copy).
