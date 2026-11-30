# Case `network_0_b_splines_500_vessels`

## Pipelines
### v0 — OK
- exit_code: `0`
- emitted: `gcode.txt`
- metrics: `lines=116873 g1=79132 (print=67521 travel=11611) path=199930.006 mm (print=7308.610 travel=192621.396) print_points=63904 mm_trans=0 t_est=26035.19 s`

### v1 — OK
- exit_code: `0`
- emitted: `gcode_SM_pressure.txt`
- metrics: `lines=96550 g1=79132 (print=67521 travel=11611) path=199930.006 mm (print=7308.610 travel=192621.396) print_points=63904 mm_trans=0 t_est=26035.19 s`

### v2 — OK
- exit_code: `0`
- emitted: `gcode_SM_pressure.txt`
- metrics: `lines=96549 g1=79132 (print=67521 travel=11611) path=199930.006 mm (print=7308.610 travel=192621.396) print_points=63904 mm_trans=0 t_est=26035.19 s`

## Pairwise diffs

Pipelines are compared on motion (G1) lines only; non-motion lines (`G90`/`G91`/`G92`, Aerotech `Enable`/`BRAKE`/`DWELL`, comments) differ by pipeline and are ignored. **print moves** are the absolute G1 lines that carry X, Y, one nozzle-height word (A or B; these files have no Z word) and F — the deposited toolpath. **all G1 moves** adds the travel moves between passes (lift, jog, lower, nozzle change). Two moves match when their coordinates agree within 1e-06 mm and their feed rates within 1e-06; `identical=True` means the same number of moves and every pair matching. `max_xyz_dev` / `max_f_dev` are the largest index-wise deviations (rounding only, ≤ 5e-07, when identical; not meaningful as a distance when the order differs). `first_divergence` is the 0-based index of the first non-matching move.

### v0 vs v1
- print moves: `counts=(67521,67521) identical=True aligned=True max_xyz_dev=5e-07 max_f_dev=0 max_e_dev=0 out_of_tol=0 first_divergence=none same_point_set=True same_point_multiset=True unique_points=(63904,63904) extra_visits=(0,0)`
- all G1 moves: `counts=(79132,79132) identical=True aligned=True max_xyz_dev=5e-07 max_f_dev=0 max_e_dev=0 out_of_tol=0 first_divergence=none`

### v0 vs v2
- print moves: `counts=(67521,67521) identical=True aligned=True max_xyz_dev=5e-07 max_f_dev=5e-07 max_e_dev=0 out_of_tol=0 first_divergence=none same_point_set=True same_point_multiset=True unique_points=(63904,63904) extra_visits=(0,0)`
- all G1 moves: `counts=(79132,79132) identical=True aligned=True max_xyz_dev=5e-07 max_f_dev=5e-07 max_e_dev=0 out_of_tol=0 first_divergence=none`

### v1 vs v2
- print moves: `counts=(67521,67521) identical=True aligned=True max_xyz_dev=0 max_f_dev=5e-07 max_e_dev=0 out_of_tol=0 first_divergence=none same_point_set=True same_point_multiset=True unique_points=(63904,63904) extra_visits=(0,0)`
- all G1 moves: `counts=(79132,79132) identical=True aligned=True max_xyz_dev=0 max_f_dev=5e-07 max_e_dev=0 out_of_tol=0 first_divergence=none`

## Known residual deltas

These are documented, characterized differences between the pipelines, or harness-side mitigations that make their outputs comparable.

### v1 ignores its own `--flow` argument (mitigated)
`id: v1-flow-override`

`xcavate_11_30_25.py` line 3705 hardcodes `flow = 0.1609429886081009`, overriding the `--flow` argparse value (`xcavate_Science.py` does the same at its line 3576). The harness sets `CANONICAL_PARAMS['flow'] = 0.1609429...` so all pipelines compute feedrates on the same flow constant; without this match the F values would diverge by the 0.1609/0.1272 = 1.265× ratio across every G1 move.

### Non-motion lines differ by pipeline and are excluded from the comparison
`id: non-motion-lines`

v0 writes Aerotech commands that v1 and v2 do not: `VELOCITY ON`, `ROUNDING ON`, and `Enable` / `BRAKE` / `DWELL` around every pass (plus `DVAR`, `$COM=`, `$AP=` and `Call setPress` in multimaterial files). v1 starts with a `G90` that v2 omits, and v2 labels the first pass of a single-material file with a comment. A line-by-line comparison of whole files is therefore offset from the first such line onward; that offset, not a difference in toolpath, produced the 32–90 mm `v0` deviations listed in earlier versions of this report. The harness now compares G1 lines only (`scope="print"` and `scope="g1"` in `compare.numerical_diff`). The non-motion lines themselves are not compared.
