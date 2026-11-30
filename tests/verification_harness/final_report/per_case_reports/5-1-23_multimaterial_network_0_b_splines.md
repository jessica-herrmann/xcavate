# Case `5-1-23_multimaterial_network_0_b_splines`

## Pipelines
### v0 — OK
- exit_code: `0`
- emitted: `gcode_multimaterial.txt`
- metrics: `lines=3110 g1=2424 (print=2118 travel=306) path=7397.108 mm (print=289.516 travel=7107.592) print_points=2091 mm_trans=33 t_est=1688.64 s`

### v1 — OK
- exit_code: `0`
- emitted: `gcode_MM_pressure.txt`
- metrics: `lines=2525 g1=2457 (print=2118 travel=339) path=9333.608 mm (print=289.516 travel=9044.092) print_points=2091 mm_trans=33 t_est=1746.34 s`

### v2 — OK
- exit_code: `0`
- emitted: `gcode_MM_pressure.txt`
- metrics: `lines=2524 g1=2457 (print=2118 travel=339) path=9333.608 mm (print=289.516 travel=9044.092) print_points=2091 mm_trans=33 t_est=1746.34 s`

## Pairwise diffs

Pipelines are compared on motion (G1) lines only; non-motion lines (`G90`/`G91`/`G92`, Aerotech `Enable`/`BRAKE`/`DWELL`, comments) differ by pipeline and are ignored. **print moves** are the absolute G1 lines that carry X, Y, one nozzle-height word (A or B; these files have no Z word) and F — the deposited toolpath. **all G1 moves** adds the travel moves between passes (lift, jog, lower, nozzle change). Two moves match when their coordinates agree within 1e-06 mm and their feed rates within 1e-06; `identical=True` means the same number of moves and every pair matching. `max_xyz_dev` / `max_f_dev` are the largest index-wise deviations (rounding only, ≤ 5e-07, when identical; not meaningful as a distance when the order differs). `first_divergence` is the 0-based index of the first non-matching move.

### v0 vs v1
- print moves: `counts=(2118,2118) identical=True aligned=True max_xyz_dev=4.999e-07 max_f_dev=0 max_e_dev=0 out_of_tol=0 first_divergence=none same_point_set=True same_point_multiset=True unique_points=(2091,2091) extra_visits=(0,0)`
- all G1 moves: `counts=(2424,2457) identical=False aligned=False max_xyz_dev=90 max_f_dev=9.75 max_e_dev=0 out_of_tol=2418 first_divergence=2`
- first divergences (all G1 moves):

```
  [    2] A: G91 G1 A-60 B-60 F5
        B: G91 G1 Y0.5 F5.0
  [    3] A: G1 X-10.405079990704829 Y1.7564312892943552 B-9.896561013084437 F2.5489302641007896
        B: G91 G1 A-60.0 B-60.0 F5.0
  [    4] A: G1 X-10.434402771636679 Y1.854763086482289 B-9.892032477480075 F2.548927368182767
        B: G1 X-10.40508 Y1.756431 B-9.896561 F2.5489302641007896
  [    5] A: G1 X-10.463725552568528 Y1.953094883670223 B-9.887503941875716 F2.548927368182767
        B: G1 X-10.434403 Y1.854763 B-9.892032 F2.548927368182767
  [    6] A: G1 X-10.484906279849646 Y2.052770793112736 B-9.874410201254499 F2.548927714607718
        B: G1 X-10.463726 Y1.953095 B-9.887504 F2.548927368182767
```

### v0 vs v2
- print moves: `counts=(2118,2118) identical=True aligned=True max_xyz_dev=4.999e-07 max_f_dev=4.994e-07 max_e_dev=0 out_of_tol=0 first_divergence=none same_point_set=True same_point_multiset=True unique_points=(2091,2091) extra_visits=(0,0)`
- all G1 moves: `counts=(2424,2457) identical=False aligned=False max_xyz_dev=90 max_f_dev=9.75 max_e_dev=0 out_of_tol=2418 first_divergence=2`
- first divergences (all G1 moves):

```
  [    2] A: G91 G1 A-60 B-60 F5
        B: G91 G1 Y0.5 F5.0
  [    3] A: G1 X-10.405079990704829 Y1.7564312892943552 B-9.896561013084437 F2.5489302641007896
        B: G91 G1 A-60.0 B-60.0 F5.0
  [    4] A: G1 X-10.434402771636679 Y1.854763086482289 B-9.892032477480075 F2.548927368182767
        B: G1 X-10.40508 Y1.756431 B-9.896561 F2.54893
  [    5] A: G1 X-10.463725552568528 Y1.953094883670223 B-9.887503941875716 F2.548927368182767
        B: G1 X-10.434403 Y1.854763 B-9.892032 F2.548927
  [    6] A: G1 X-10.484906279849646 Y2.052770793112736 B-9.874410201254499 F2.548927714607718
        B: G1 X-10.463726 Y1.953095 B-9.887504 F2.548927
```

### v1 vs v2
- print moves: `counts=(2118,2118) identical=True aligned=True max_xyz_dev=0 max_f_dev=4.994e-07 max_e_dev=0 out_of_tol=0 first_divergence=none same_point_set=True same_point_multiset=True unique_points=(2091,2091) extra_visits=(0,0)`
- all G1 moves: `counts=(2457,2457) identical=True aligned=True max_xyz_dev=0 max_f_dev=4.994e-07 max_e_dev=0 out_of_tol=0 first_divergence=none`

## Known residual deltas

These are documented, characterized differences between the pipelines, or harness-side mitigations that make their outputs comparable.

### v1 ignores its own `--flow` argument (mitigated)
`id: v1-flow-override`

`xcavate_11_30_25.py` line 3705 hardcodes `flow = 0.1609429886081009`, overriding the `--flow` argparse value (`xcavate_Science.py` does the same at its line 3576). The harness sets `CANONICAL_PARAMS['flow'] = 0.1609429...` so all pipelines compute feedrates on the same flow constant; without this match the F values would diverge by the 0.1609/0.1272 = 1.265× ratio across every G1 move.

### Non-motion lines differ by pipeline and are excluded from the comparison
`id: non-motion-lines`

v0 writes Aerotech commands that v1 and v2 do not: `VELOCITY ON`, `ROUNDING ON`, and `Enable` / `BRAKE` / `DWELL` around every pass (plus `DVAR`, `$COM=`, `$AP=` and `Call setPress` in multimaterial files). v1 starts with a `G90` that v2 omits, and v2 labels the first pass of a single-material file with a comment. A line-by-line comparison of whole files is therefore offset from the first such line onward; that offset, not a difference in toolpath, produced the 32–90 mm `v0` deviations listed in earlier versions of this report. The harness now compares G1 lines only (`scope="print"` and `scope="g1"` in `compare.numerical_diff`). The non-motion lines themselves are not compared.

### v1's multimaterial-pressure writer is gated on `custom_gcode == 1` (patched)
`id: v1-mm-pressure-gate`

Script line 4717 reads `if multimaterial == 1 and custom_gcode == 1 and printer_type == 0:`. Without `--custom 1` (and the auxiliary `inputs/custom/*.txt` template files it would then read), v1 silently skipped MM emission and only wrote `gcode_SM_pressure.txt` even for MM inputs — leading to `mm_trans=0` in our metrics. `v1_runner.py` rewrites that gate in memory so the MM writer runs without requiring custom template files. After the patch, v1 and v2 write the same G1 moves on both multimaterial networks (184 nozzle transitions on the 61-vessel network in each).

### v0's nozzle-change travel moves differ from v1/v2 on multimaterial networks
`id: v0-mm-nozzle-change-travel`

On multimaterial networks the print (deposition) moves of v0, v1 and v2 are the same, but the travel moves written at each nozzle change are not, so the `all G1` comparison against v0 is not identical. `xcavate_Science.py` hardcodes the nozzle change (script lines ~4027–4126): both heads are raised by `amount_up = 30` mm (60 mm before the first pass), the stage shifts 103 mm in X at `F5` (`F10` before the first pass), and the heads are lowered again. v1 and v2 take these from their arguments: they raise by `container_height + amount_up` (50 + 10 = 60 mm at the harness settings), shift X at the `jog_translation` speed (`F10`), and add a Y shift of `offset_y` (±0.5 mm) that v0 does not have. v0 has no command-line arguments for these values, so the harness cannot make them match.
