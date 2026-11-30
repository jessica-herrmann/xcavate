# X-CAVATE v0 / v1 / v2: cross-version summary

The final G-code written by X-CAVATE v0, v1 and v2 for the seven original verification networks and the 100 svVascularize-generated networks, checked for edge coverage, the collision rule, nozzle assignment and G-code differences. Every number is measured on the G-code files (`cross_version.py`), so the same check applies to all three versions. **v0, v1 and v2 give the same result on every check on all 107 networks; the one difference is v0's travel at nozzle changes.**

A cell with one value means v0, v1 and v2 all give that value. In the last three columns the first entry is v0 against v1 and the second is v1 against v2.

| Network | Vessels | Edge coverage: graph edges drawn | Collision rule: points first printed beneath printed ink | Arrivals beneath printed ink, counting returns to printed points | of which ink > 1 nozzle diameter above the tip | Nozzle changes | Points deposited by the nozzle of their vessel's label | Same nozzle at every point | Print moves | All G1 moves |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| 4-vessel | 4 | 1,782 of 1,782 | 4 of 1,780 | 22 of 1,805 | 0 | 0 | one nozzle | – | same; same | same; same |
| 9-vessel | 9 | 3,283 of 3,283 | 8 of 3,276 | 36 of 3,316 | 0 | 0 | one nozzle | – | same; same | same; same |
| 14-vessel | 14 | 4,090 of 4,090 | 14 of 4,078 | 63 of 4,148 | 0 | 0 | one nozzle | – | same; same | same; same |
| "5-1-23" multimaterial | 11 | 2,096 of 2,096 | 16 of 2,087 | 47 of 2,150 | 0 | 32 | 2,129 of 2,150 | same; same | same; same | **differ**; same |
| 61-vessel multimaterial | 61 | 7,739 of 7,740 | 109 of 7,681 | 338 of 8,101 | 1 | 183 | 7,977 of 8,101 | same; same | same; same | **differ**; same |
| CNET 100-vessel | 101 | 14,231 of 14,234 | 132 of 14,134 | 494 of 14,649 | 3 | 0 | one nozzle | – | same; same | same; same |
| 500-vessel | 501 | 64,373 of 64,411 | 783 of 63,904 | 3,360 of 67,521 | 41 | 0 | one nozzle | – | same; same | same; same |
| 65 generated, single-material | 4–41 | 121,795 of 121,828 | 937 of 121,202 | 4,468 of 125,980 | 47 | 0 | one nozzle | – | 65 of 65; 65 of 65 | 65 of 65; 65 of 65 |
| 35 generated, multimaterial | 4–51 | 67,783 of 67,795 | 549 of 67,440 | 2,438 of 70,517 | 32 | 1,210 | 69,925 of 70,517 | 35 of 35; 35 of 35 | 35 of 35; 35 of 35 | 0 of 35; 35 of 35 |

## What the columns mean

- **Settings.** Nozzle outer diameter 0.41 mm (collision radius 0.205 mm), tolerance off, pressure printer, input in cm; v2 at its defaults except `--speed_unit mm/s` (`--convert_factor 10.0 --algorithm dfs --reorder_passes 0 --branchpoint_distance_threshold 0 --speed_unit mm/s --output_dir outputs`). The generated networks are compared on the `exact` inlet/outlet sidecar (see `REPORT.md`).
- **Passes.** A pass is read from the file as a run of print moves together with the point the nozzle was lowered to before it. An *arrival* is the nozzle reaching a point at printing height; a point is reached more than once where a pass starts from, or is extended to, a point that is already printed. 0 pass starts could not be read.
- **Edge coverage.** The network graph is the one v2 builds from the input files (nodes after interpolation to the nozzle radius; edges along vessels and across branch points). An edge is drawn if the nozzle makes a print move between its two nodes. Every node is printed by every version on 107 of 107 networks, 287,172 of 287,259 edges are drawn, and the undrawn edges are the same edges in v0, v1 and v2 on 107 of 107 networks: 87 edges on 31 networks are not drawn (median length 0.11 mm); 86 of them are no longer than the nozzle radius and 1 is longer (up to 3.30 mm). Across all files, 0 printed points are not graph nodes and 0 print moves join nodes that share no edge.
- **Collision rule.** X-CAVATE does not print a node while an unprinted node lies below it within one nozzle radius in XY. Read from the final print order, a point breaks the rule if, when it is first printed, printed ink already lies above it within one nozzle radius in XY. No tolerance exception is applied. The rule is enforced when the passes are generated: in the node order v2's depth-first search produces, the count is 0 on 107 of 107 networks. The points counted here arise after that step, when passes are split at branch points and extended onto neighbouring nodes to close gaps, which prints some nodes earlier than the generated order.
- **Arrivals beneath printed ink.** The same test applied to every arrival, so that it also counts the nozzle returning to a point that is already printed (the start of a pass at a branch point, or a pass extended onto a printed node). Of the 11,266 arrivals flagged in v2's output, 10,976 have the highest printed point above the tip within one nozzle radius (0.205 mm) of it in height: the nozzle is next to the node it is joining. 124 arrivals, on 45 of 107 networks, have printed ink more than one nozzle diameter (0.41 mm) above the tip (7 of them first prints, 117 returns to a printed point), and 46, on 20 networks, more than 1 mm above. The largest is 11.914 mm (g056), where a pass starts at a branch point after a near-vertical branch above it has been printed. The rule as defined does not cover a return to a printed point.
- **Nozzle assignment.** Nozzle changes are counted between consecutive passes. A point counts as deposited by the nozzle of its vessel's label when the arterial/venous label in the input file matches the printhead (1 = arterial, 2 = venous). X-CAVATE assigns a nozzle to a whole pass, so the 737 of 80,768 arrivals that do not match (v2, multimaterial networks) are nodes of one material in a pass of the other, where passes are extended across a junction between the two trees. "Same nozzle at every point" compares the whole sequence of printed points and nozzles.
- **G-code differences.** Print moves and all G1 moves are compared in order, within 1e-06 mm and 1e-06 in feed rate. Where v0 and v1 differ in all G1 moves, the print moves are the same and the difference is the travel at each nozzle change, which v0 hard-codes. Outside the motion lines, v0 writes Aerotech `Enable` / `BRAKE` / `DWELL` commands and unrounded coordinates, v1 a leading `G90`, and v2 a pass-0 comment.

## v2 with collision-safe pass order

v2 has an option, `--collision_safe_order 1` ("Collision-safe pass order" in the GUI), that is **off by default** so that v2 reproduces v0 and v1. It cuts passes and defers nodes after gap closure so that no point is first printed beneath printed ink. The same checks on v2's output with the option off (as above) and on:

| Network | Points first printed beneath printed ink, off | on | Arrivals beneath printed ink, off | on | Ink > 1 nozzle diameter above, off | on | Graph edges not drawn, off | on | Passes, off | on |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4-vessel | 4 | 0 | 22 | 16 | 0 | 0 | 0 | 9 | 23 | 23 |
| 9-vessel | 8 | 0 | 36 | 24 | 0 | 0 | 0 | 13 | 33 | 33 |
| 14-vessel | 14 | 0 | 63 | 45 | 0 | 0 | 0 | 19 | 55 | 55 |
| "5-1-23" multimaterial | 16 | 0 | 47 | 30 | 0 | 0 | 0 | 14 | 52 | 52 |
| 61-vessel multimaterial | 109 | 0 | 338 | 202 | 1 | 2 | 1 | 106 | 342 | 358 |
| CNET 100-vessel | 132 | 0 | 494 | 295 | 3 | 4 | 3 | 164 | 370 | 419 |
| 500-vessel | 783 | 0 | 3,360 | 2,249 | 41 | 48 | 38 | 846 | 2,903 | 3,260 |
| 65 generated, single-material | 937 | 0 | 4,468 | 3,336 | 47 | 50 | 33 | 875 | 3,910 | 4,088 |
| 35 generated, multimaterial | 549 | 0 | 2,438 | 1,763 | 32 | 35 | 12 | 554 | 2,597 | 2,630 |

With the option on, no point is first printed beneath printed ink on 107 of 107 networks. Returns to printed points beneath printed ink remain (7,960 arrivals, 139 with ink more than one nozzle diameter above the tip): the option orders first prints and does not change where passes re-enter. Cutting passes leaves more edges undrawn: 2,600 edges on 107 networks are not drawn (median length 0.12 mm); 2,591 of them are no longer than the nozzle radius and 9 are longer (up to 3.30 mm).

Per-network values are in `cross_version_table.json`. Rebuild with `python -m tests.verification_harness.generated.build_cross_version_table --collision-safe`.
