---
name: "ansys-fluent-mcp"
description: "Working in Ansys Fluent / Workbench through the local fluent and ansys MCP servers from the Ansys-MCP repo: checks, launch, PyFluent setup, solving, post-processing, gotchas."
---

# Ansys Fluent & Workbench through the Ansys-MCP servers

The user's Windows PC runs two local MCP servers from https://github.com/Gabrielgorithme/Ansys-MCP. In the desktop app the tools are `mcp__fluent__*` / `mcp__ansys__*`; from cloud sessions (remote-devices bridge) they are named as below:

- `fluent` → tools `mcp__remote-devices__fluent__fluent_*` (PyFluent over gRPC). Server source: `fluent/fluent_mcp_server.py` in the repo (install.bat puts it in `%USERPROFILE%\Ansys-MCP`).
- `ansys` → tools `mcp__remote-devices__ansys__ansys_*` (Workbench scripting bridge on `127.0.0.1:48240`, plus Mechanical).

They are deferred tools: load every tool you need in ONE ToolSearch `select:` call.

Install: Ansys Student 2026 R1 (v261), `C:\Program Files\ANSYS Inc\ANSYS Student\v261\`. Fluent exe: `...\v261\fluent\ntbin\win64\fluent.exe`. PyFluent ships with Ansys: `...\v261\commonfiles\CPython\3_10\winx64\Release\Ansys\PyFluentCore`.

## 1. Pre-flight (always, before any work)

1. From a cloud session: `get_device_info` → check `localMcpServers`: `fluent` and `ansys` must be `announced`. If not, tell the user immediately with the actual state.
2. `ansys_ping` (Workbench) and/or `fluent_status` (Fluent), in parallel.
3. If a call fails, report it at once with the fix below. No silent retries.

Typical states:
- `ansys_ping` → "bridge not reachable on 127.0.0.1:48240": Workbench isn't open or the bridge isn't running. Fix: the user opens the **"Ansys Workbench + Claude"** shortcut, or in Workbench **File > Scripting > Run Script File > claude_wb_bridge.py**. If the bridge code was edited, use `ansys_bridge_reload`.
- `fluent_status` → `connected: false`: not an error. Ask whether to `fluent_launch` or `fluent_connect` to a Fluent they opened themselves. `fluent_status` auto-reconnects from `%TEMP%\claude_fluent_server_info.txt` after an MCP restart.

## 2. Launching Fluent

`fluent_launch` (GUI by default so the user sees it; ~25 s startup measured):
- **Always pass `cwd`** (e.g. `C:\Users\<you>\fluent_demo` or the project folder). Without it Fluent's working dir is `C:\WINDOWS\system32` and any relative write fails with PermissionError.
- **Student licence: processors ≤ 4.** Don't ask for more.
- Student licence also caps mesh size (cells/nodes). Check the mesh size against the limit before building big meshes.
- `dimension` 2 or 3, `mode` solver/meshing, `precision` default double.
- Transcript file: `%TEMP%\claude_fluent_transcript.txt`.

## 3. Setting up: prefer `fluent_execute` (PyFluent settings API)

Namespace: `session`, `solver` (= session.settings: setup, solution, results, file, mesh), `pyfluent`, `ARGS`; meshing mode adds `meshing`, `workflow`. Assign to `result` to return data. Variables persist between calls. Fluent console output comes back as `fluent_transcript` — read it, it contains warnings and auto-adjustments.

Explore the tree instead of guessing: `obj()` returns state, `obj.child_names`, `obj.allowed_values()`.

Working snippets (verified on v261):

```python
# read a case / mesh (absolute paths)
solver.file.read_case(file_name=r"C:\...\case.msh.h5")

s = solver.setup
s.models.energy.enabled = True
s.models.viscous.model = "k-epsilon"
s.models.viscous.k_epsilon_model = "realizable"
s.materials.database.copy_by_name(type="fluid", name="water-liquid")
s.cell_zone_conditions.fluid["zone"].general.material = "water-liquid"

bc = s.boundary_conditions
i = bc.velocity_inlet["inlet"]
i.momentum.velocity_magnitude.value = 0.4
i.turbulence.turbulence_specification = "Intensity and Hydraulic Diameter"   # NEW name; turbulent_specification is deprecated
i.turbulence.turbulent_intensity = 0.05
i.turbulence.hydraulic_diameter = 0.1016
i.thermal.temperature.value = 293.15
bc.pressure_outlet["outlet"].turbulence.backflow_turbulent_viscosity_ratio = 4

# save case + data
solver.file.write(file_type="case-data", file_name=r"C:\...\name.cas.h5")
```

`fluent_tui` is the fallback for anything easier as a TUI command (`/mesh/check`, `/report/surface-integrals/...`). It returns console output.

`fluent_case_summary` gives mesh size, models, materials, zones, BCs and report definitions in one call. Use it after loading a case the user made.

### Downloading example meshes
`ansys.fluent.core.examples.download_file(name, "pyfluent/<dir>", save_path=<absolute dir>)` works locally, but **always pass `save_path`** (same system32 issue). Example: `mixing_elbow.msh.h5` in `pyfluent/mixing_elbow` (17.8k cells, zones: cold-inlet, hot-inlet, outlet, wall-elbow, wall-inlet, symmetry-xyplane, fluid zone `elbow-fluid`).

## 4. Solving

- `fluent_solve(initialize="hybrid", iterations=N)` (or `time_steps` + `max_iter_per_step` for transient) runs in the background and returns immediately. Other calls answer "busy" until it ends.
- Poll `fluent_solve_status` every 10–30 s. Don't poll back-to-back: the first polls show 0 iterations. A `sleep 20` in the cloud shell between polls works well.
- The status gives residual header/lines and `notable_messages` (e.g. "solution is converged", warnings). The run stops early when converged.
- `fluent_interrupt` stops at the end of the current iteration.
- Reference: mixing elbow, 17.8k cells, 4 cores, realizable k-ε + energy → converged in 87 iterations, ~17 s.

## 5. Post-processing & pictures

`fluent_screenshot` saves the graphics window to PNG and returns the image (needs GUI session):
- quick contour: `field="temperature"` / `"velocity-magnitude"` / `"pressure"`, `surfaces=[...]`, `view="front"|"top"|"isometric"`, `path=` absolute PNG path. It creates a graphics object named `claude-contour`.
- existing object: `object="contour/name"`, `"vector/name"`, `"pathline/name"`, `"mesh/name"`.

Pathlines (verified):
```python
g = solver.results.graphics
g.pathline["jet"] = {}
pl = g.pathline["jet"]
pl.field = "temperature"
pl.release_from_surfaces = ["hot-inlet", "cold-inlet"]
pl.step = 2000
pl.skip = 2
pl.display()
```
then `fluent_screenshot(object="pathline/jet", view="isometric")`.

For a "looks cool" demo: a 2D symmetry-plane contour (front view) plus isometric pathlines coloured by the scalar of interest.

## 6. Workbench / Mechanical (`ansys` server)

Tools: `ansys_ping` (call first), `ansys_project_summary`, `ansys_wb_execute` (Workbench IronPython journal commands), `ansys_mech_execute` (Mechanical scripting), `ansys_model_summary`, `ansys_solve`, `ansys_solve_status`, `ansys_results_summary`, `ansys_screenshot`, `ansys_bridge_reload`. Read each tool's description on first use. The server needs Workbench open with the bridge script running (section 1).

## 7. Physics/setup lessons from course work

- Check which geometry tool the user's Workbench opens (**Ansys Discovery** or SpaceClaim): their UIs differ. Don't give SpaceClaim menu paths. If you must give UI steps, be sure they match the exact software. Prefer doing it through the API, and create Named Selections in Ansys Meshing, which has a reliable workflow.
- External urban flow (building cluster): realizable k-ε + scalable wall functions on a coarse far field gave turbulent-viscosity-ratio limiter clipping and outlet backflow. Things to check: domain width/height vs blockage, far-field cell size near the outlet, Prevent Reverse Flow at the outlet, start first-order then switch to second, and look at velocity and turbulent-viscosity-ratio contours to find where the clipping is.
- Low-Re external flow (Re = 0.1 cylinder): results depend on the domain size (Stokes' paradox / Oseen length). Make the domain very large and present this as a discussion point.
- When packaging results for a report, flag anything not backed by sources (e.g. analytical claims that need a textbook citation) instead of making it up. Don't re-run simulations the user didn't ask for, and don't open several Fluent sessions in parallel without a reason.

## 8. Conduct

- Report tool failures right away, with the specific fix.
- Save case+data to an absolute path after meaningful work.
- Tell the user where files went.
- Leave the Fluent session open and connected at the end unless they say otherwise.