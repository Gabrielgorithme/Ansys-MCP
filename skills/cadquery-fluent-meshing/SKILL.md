---
name: cadquery-fluent-meshing
description: Scripted CAD (CadQuery) -> Fluent Meshing watertight workflow through the fluent MCP from the Ansys-MCP repo (PyFluent). Use when building geometry in Python for Fluent, importing STEP into Fluent Meshing, sizing/meshing via the workflow API, or when a Fluent Meshing step hangs. Learned on a HAWT swept-blade FSI project (examples/hawt-fsi in the repo, Dec 2026).
---

# CadQuery -> Fluent Meshing (watertight)

Companion to the `ansys-fluent-mcp` skill (pre-flight, launch, solver API). This one covers
the CAD -> mesh part. Ansys Student 2026 R1 (v261).

## 1. CadQuery setup
- Use a venv, not the system Python: `python -m venv <proj>\.venv` then
  `pip install cadquery matplotlib numpy scipy` (~2 min, cadquery 2.7 on Python 3.10).
- Model in **mm** (CadQuery STEP export writes mm; Fluent import then uses `LengthUnit: "mm"`).

## 2. Lofted surfaces (blades, wings, ducts): keep them light
- **Give every section spline the same parameter vector**:
  `cq.Edge.makeSpline(pts, parameters=par, scale=False)` with one shared `par` (e.g. normalised
  chord length of a reference section). Without it, each section gets its own knots, the loft
  merges them all (27 sections x 69 pts -> ~1800 knots), the STEP is 5+ MB per blade and
  **Fluent's CAD faceting hangs for 15+ min at "16 %"** (single-threaded `CADReaders.py` python
  process). With shared parameters: 0.22 MB per blade, surface within 0.5 %.
- Same point count and ordering on every section (TE -> upper -> LE -> lower -> TE); blend
  shapes (root circle -> airfoil) point-by-point with that same ordering.
- Sharp closed TE: a non-periodic spline whose last point equals the first keeps the corner.
- Check validity: `solid.isValid()`, re-import the STEP (`cq.importers.importStep`) and compare
  areas/volumes.

## 3. Fluid domain in CadQuery
- Build the domain solid and boolean-subtract the bodies (`frustum.cut(rotor)`); sectors with
  `.intersect(wedge)`. One fluid body -> Describe Geometry "fluid only, no voids".
- **Face names in the STEP do NOT reach Fluent.** `cq.Assembly.addSubshape(face, name=...)` is
  written, but Fluent's importer only transfers *named collections*; zones come out as
  `origin-<part>-solid`, `.1`, `.2`, ... in **CadQuery `Faces()` order**. Print the face list
  (type, area, centroid) from CadQuery, then confirm in Fluent with
  `/report/face-zone-area <zone>` and rename later (solver side).
- Zone **ids** are offset from the name suffix (`origin-fluid-solid.1` is zone id 3): build
  lists from names, not ids.

## 4. Watertight workflow via `fluent_execute` (meshing mode)
```python
workflow.InitializeWorkflow(WorkflowType="Watertight Geometry")
ig = workflow.TaskObject["Import Geometry"]
ig.Arguments.set_state({"FileName": r"C:\...\domain.step", "LengthUnit": "mm",
                        "CadImportOptions": {"OneZonePer": "face"}})   # default is per body
ig.Execute()
ls = workflow.TaskObject["Add Local Sizing"]
ls.Arguments.set_state({"AddChild": "yes", "BOIControlName": "blades",
                        "BOIZoneorLabel": "zone", "BOIFaceZoneList": [...zone names...],
                        "BOISize": 120, "BOIGrowthRate": 1.15, "BOIExecution": "Face Size"})
ls.AddChildAndUpdate()
sm = workflow.TaskObject["Generate the Surface Mesh"]
sm.Arguments.set_state({"CFDSurfaceMeshControls": {"MinSize": 30, "MaxSize": 12000,
                        "GrowthRate": 1.2, "SizeFunctions": "Curvature", "CurvatureNormalAngle": 15}})
sm.Execute()
```
Gotchas:
- Changing arguments of a task that is already "Up-to-date" and calling `Execute()` does
  **nothing**. Re-run `InitializeWorkflow` and redo the import instead.
- Local sizing with zone names needs `"BOIZoneorLabel": "zone"` + `BOIFaceZoneList`; the
  default label mode fails with "Scoped sizing controls ... does not evaluate to valid zone(s)".
- A failed surface-mesh attempt leaves scoped sizings behind (`import_curvature_0 already
  exists`). Clear with TUI `/scoped-sizing/delete-all` (no extra "yes"), then re-initialise.
- `session.tui.<menu>` may say "menu not found" in meshing mode: use `fluent_tui` with the
  plain TUI path instead.
- Import changes Fluent's working directory to the STEP's folder (`FM_<host>_<pid>` temp
  folders appear there). Always write outputs with absolute paths.
- When a step hangs: Fluent's gRPC answers "Deadline Exceeded"; look for a busy
  `python.exe ... TGrid\CADReaders.py` process (CPU time climbing). Killing that process
  aborts the task but leaves Fluent alive and reconnectable (`fluent_status`).
- Test sizing on the smallest domain variant first (e.g. one-blade sector) before the full model.

## 5. When the CAD route fails: write the faceted boundary mesh yourself (what worked)
For lofted blades the CAD route kept failing in Fluent's tessellator (closed seam at a sharp
TE -> "conformal tessellation failed", skin dropped, caps left as baffles; split upper/lower
faces -> "Front could not be closed" at the root-blend TE). The robust route:
- Build the surface directly from the analytic definition (structured quads: chordwise cosine
  spacing, spanwise clustering at root/tip; caps as quad strips pairing upper/lower points of
  equal x/c), coarse structured grids for the outer boundaries, merge coincident nodes.
- Write a Fluent ASCII boundary mesh: `(10 ...)` nodes, `(13 (zid first last 3 0)(n v1..vn 0 0 ...))`
  mixed faces, `(45 (zid wall <name>)())` zone names. Indices in hex, nodes 1-based.
  Script: `examples/hawt-fsi/scripts/surface_mesh_export.py`.
- **Coordinates in metres.** Fluent .msh is always SI; `LengthUnit: "mm"` only sets display
  units. Check the import message "Model bounding box diagonal is ... mm".
- **Node-merge tolerance tiny (1e-3 mm).** 0.5 mm merged upper/lower nodes next to a sharp TE
  -> "overlapping faces sharing edge ... Fix the overlaps" and the import fails.
- Import: `Import Geometry` with `{"FileFormat": "Mesh", "MeshFileName": ..., "LengthUnit": "mm"}`.
  Each connected shell becomes an object `origin-<first zone name>`, with ONE label per object.
  Make one label per zone (labels = zone names):
  `tui.objects.labels.remove_all_labels_on_zones(obj, "*")` then
  `tui.objects.labels.create_label_per_zone(obj, "*")`; check with
  `session.meshing_utilities.get_labels(object_name=obj)`.
- Before re-importing in the same session: `session.tui.objects.delete_all()`.
- Then: Add Local Sizing by label (`BOIFaceLabelList`) -> Generate the Surface Mesh (7 s for a
  one-blade sector, vs. failures/15-min hangs with CAD) -> Describe Geometry
  ("both fluid and solid regions and/or voids"; auto-types *inlet*/*outlet*/*far*field*) ->
  `dg.InsertNextTask(CommandName="SetUpPeriodicBoundaries")` with `Type: Rotational`,
  `PeriodicityAngle`, `LabelList: [side-a, side-b]`, `LCSVector` = axis, `MeshObject` ->
  Update Regions (body interior `dead`) -> Add Boundary Layers (`AddChild`, `OffsetMethodType:
  "uniform"`, `FirstHeight` in mm, `NumberOfLayers`, `Rate`, then `AddChildAndUpdate()`) ->
  Generate the Volume Mesh (`VolumeFill: "poly-hexcore"`).
- Set Up Periodic Boundaries **cannot** come before the surface mesh when the geometry has no
  labels, and once inserted with missing args it blocks every later `AddChildAndUpdate`:
  re-initialise the workflow.
- Long tasks (Improve Volume Mesh, big volume meshes) exceed the gRPC deadline ("Request timed
  out", status "Deadline Exceeded") while the fl_mpi processes keep working: wait on the
  transcript file growing instead of re-sending commands.

## 6. Mesh quality and the handoff to the solver
- Prisms at a **sharp closed TE** and a sector **wedge apex on the axis** give low orthogonal
  quality (min 0.014 on the HAWT sector). `Improve Volume Mesh` ran 40 min and only reached
  0.022: don't use it as a fix, change the geometry (blunt TE / stop prisms at the TE).
  Fluent solves with min OQ > ~0.01.
- Save the mesh: `fluent_tui "/file/write-mesh \"C:/.../name.msh.h5\""`.
- Meshing -> solver: `session.exit()` only **disconnects** (Fluent keeps running), `/exit yes`
  and `session.tui.exit()` don't exist in meshing mode. Stop the meshing processes
  (`fl2610`, `fl_mpi2610`, `cx2610` of that run) once the mesh is written.
- `fluent_launch` works after an earlier session (the old `healthy()` bug is fixed). To start a
  specific Fluent yourself and attach instead:
  `Start-Process fluent.exe -ArgumentList "3ddp","-t4","-sifile=<dir>\server_info.txt" -WorkingDirectory <dir>`
  (~15 s), then `fluent_connect(server_info_file=...)`.
- Whole pipeline as one call: `examples/hawt-fsi/scripts/fm_pipeline.py` `mesh_case(...)` (~2-2.5 min
  per case, fits in one MCP call). Numbers (HAWT, R=30.6 m, domain 9D long): sector 1 blade,
  100 mm blade faces, 14 layers -> 0.60 M cells; full rotor 3 blades, 160 mm -> 1.19 M (over the
  student cap), 220 mm + 10 layers -> 0.94 M.
- A blunt TE alone doesn't fix OQ: the worst cell sits where the thin TE strip (8 mm) meets the
  100 mm blade faces. Fluent's `report quality` names the worst cell's location; read it from a
  transcript (`/file/start-transcript` first: TUI output does not come back through the MCP
  in meshing mode).
- In the solver namespace `solver` is the settings root (no `.tui`): use `fluent_tui` for TUI.
  Initialization defaults are only settable after `initialization_type = "standard"`.
- Zones may get suffixes after meshing (`farfield:1`, `blade1-suction:1`): rename with
  `/define/boundary-conditions/zone-name old new`.

## 7. Student limits
- Fluent Student cap: **1,048,576 cells** (or unmeshed faces). Nodes don't count (a 0.6 M-cell
  poly mesh with 1.4 M nodes solves fine). Processors <= 4.
- Going over the cap in Fluent Meshing: the volume mesh is built, then "This is a student
  license..." -> "Exiting due to license issue" -> a modal **"Error"** dialog in the GUI and the
  gRPC calls hang ("Deadline Exceeded"), or the next TUI call fails with "menu not found".
  Restart the session. Check the size before writing: poly-hexcore cells ~ blade faces x prism
  layers + far field; HAWT full rotor (3 x 148 m2 blades): 220 mm faces + 50 mm TE + 10 layers ->
  1.38 M; 260 mm + 70 mm TE + 7 layers (rate 1.45) -> 1.00 M.
- A Qt dialog's text can be read without the screen: UI Automation
  (`[Windows.Automation.AutomationElement]::FromHandle(hwnd)`, Descendants, Name), after finding
  the window with EnumWindows on the cx2610 PID.
- Never run two long meshing tasks in one MCP call: the gRPC deadline expires.
- The worst cells are where prisms meet a thin blunt TE strip next to large faces: a TE face
  sizing (25 mm on a 9 mm TE, blade 110 mm) took min OQ from 0.013 to 0.06, and a swept-blade
  case that kept diverging (k blow-up at it. ~120) needed it. Solver side, enable
  poor-mesh numerics (`/solve/set/poor-mesh-numerics`, OQ threshold 0.1) on such meshes.

## 8. Structural side: batch Workbench instead of the bridge
When the Workbench bridge hangs on writes, run journals in batch: `RunWB2.exe -B -R x.wbjn`
(IronPython 2.7; write your own log file, stdout is lost). Working templates:
`examples/hawt-fsi/fea/fea_run.wbjn` (systems, material, geometry, Mechanical via `SendCommand`) and
`fea_mech.py` (MKS units, shell thickness, root edges by radius from `GeoData`, rotational
velocity, APDL Commands object for mapped loads `F,NODE(x,y,z),FX,..` with `FCUM,ADD`, results to
JSON). Fluent -> Mechanical one-way loads without External Data: `examples/hawt-fsi/scripts/map_loads.py`.
Check a load path with the reactions: sum of applied forces + centrifugal m*w^2*r_cg.

## 9. Mesh pictures for a report (solver mode, PyFluent settings API)
- A mesh object on a plane surface displays BLANK with the defaults (faces on, no edges). Use:
  `g.mesh["m"] = {"surfaces_list": ["x-15"]}; m = g.mesh["m"]; m.options.edges, m.options.faces = True, False;
  m.edge_type.option = "all"; m.coloring.option = "manual"; m.coloring.manual.edges = "black"; m.display()`.
  `m.edge_type = "all"` fails (it is a group: set `.option`). For a blade surface mesh set faces True and
  `coloring.manual.faces = "light gray"`.
- Cell/node counts and quality: wrap `session.tui.mesh.size_info()` / `mesh.quality()` in
  `session.tui.file.start_transcript(path)` ... `stop_transcript()` and read the file (the MCP transcript tail can be stale).
- Camera on a plane x = const: up = +z, screen right = +y. Check which side the LE is from the rotation sense
  (omega x r), not from the CAD frame, before aiming close-ups.
- Contours of relative velocity: fix the range (auto range picks a spurious tip-cap maximum, 200 m/s for a 42 m/s tip).
- `mesh_figures(tag)` in examples/hawt-fsi/scripts/fluent_case_setup.py does the whole set (blade surface, sections,
  LE/TE close-ups, y=0 plane rotor + domain, periodic plane).
