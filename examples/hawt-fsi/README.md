# Worked example: HAWT blade one-way FSI (CadQuery → Fluent → Mechanical)

These scripts came out of a student project. It reproduces a published 3-blade horizontal-axis wind turbine
study (Thangavelu et al. 2021 / Dai et al. 2017): steady RANS in a rotating frame, yawed inflow, unswept vs
swept blades, then a one-way transfer of the blade loads to a Mechanical shell model. Everything ran through
the `fluent` and `ansys` MCP servers in this repo, on Ansys Student 2026 R1.

They are project scripts, not a polished library. Read them for working API calls, and reuse the general
parts (mesh writer, meshing pipeline, load mapping, batch journals).

## Paths

The scripts use the project root `C:\path\to\hawt-fsi`, with `geometry\`, `cfd\`, `fea\` and `figures\` inside.
Replace it with your own folder (search and replace) before running.

## Files

| File | What it does |
|---|---|
| `scripts/blade_geometry.py` | Parametric blade (chord, twist, NACA 44xx sections, optional sweep) → STEP via CadQuery |
| `scripts/bem_check.py` | Quick BEM estimate to catch a wrong twist or rotation sign before running CFD |
| `scripts/fluid_domain.py` | Frustum fluid domain, full rotor or 120° sector, minus the blades |
| `scripts/check_step.py`, `check_loft.py` | STEP validity and loft-accuracy checks |
| `scripts/surface_mesh_export.py` | Writes a Fluent ASCII **boundary mesh** straight from the analytic blade (no CAD tessellation); this is the route that worked |
| `scripts/fm_pipeline.py` | Fluent Meshing watertight pipeline in one call: `mesh_case(...)` (import, sizing, periodics, prisms, poly-hexcore) |
| `scripts/fluent_case_setup.py` | Solver setup (k-ω SST, rotating frame, yaw), report files, figures, blade CSV export, `mesh_figures(...)` |
| `scripts/map_loads.py` | Fluent blade-wall CSV → lumped nodal forces → APDL `F` commands for Mechanical |
| `scripts/spanwise_loads.py`, `case_stats.py`, `yplus_stats.py`, `report_charts.py` | Post-processing: spanwise loads, report statistics, y+, summary charts |
| `fea/fea_run.wbjn` + `fea/fea_mech.py` | Workbench **batch** journal (`RunWB2.exe -B -R fea_run.wbjn`) that builds the Static Structural system and drives Mechanical through `SendCommand` |
| `fea/batch_test.wbjn` | Minimal batch-mode smoke test |

`fluent_case_setup.py` and `fm_pipeline.py` run inside the `fluent` MCP: call
`exec(open(r"...\fm_pipeline.py").read())` through `fluent_execute`, then call their functions.
The others are plain Python (CadQuery, numpy, matplotlib).
