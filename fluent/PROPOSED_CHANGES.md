# Proposed changes to fluent-mcp (from the HAWT FSI session, examples/hawt-fsi, 2026-12-10)

Not implemented yet: notes for the next edit of `fluent_mcp_server.py`.

0. **DONE 2026-12-17.** ~~BUG (one line): `t_launch` calls an undefined `healthy()`~~ Fixed: it now refuses only
   while a solve runs or the old session still answers; a dead session is replaced. (`fluent_mcp_server.py:310`).
   Any `fluent_launch` after a session existed (e.g. after `session.exit()` from meshing, to
   start the solver) fails with `NameError: name 'healthy' is not defined`. Fix:
   `if S.session is not None and health(S.session) != "dead":`. Workaround until then:
   call `fluent_status` first (it drops the dead session), then `fluent_launch`.
   Also worth adding: a `fluent_switch_to_solver` tool (PyFluent `session.switch_to_solver()`)
   so meshing -> solver doesn't need exit + relaunch.

1. **Long workflow tasks block the MCP call.** `fluent_execute` running a meshing task
   (e.g. `Generate the Surface Mesh`, `Generate the Volume Mesh`, CAD import) holds the call
   until it finishes. When it hangs the client only sees an interrupted tool call, and Fluent's
   gRPC then answers "Deadline Exceeded". Proposal: a `fluent_run_task(name, args)` tool that
   runs a workflow task in a background thread (like `fluent_solve`) plus a status tool that
   reports task state, last transcript lines, and the CPU time of child processes
   (`CADReaders.py`, `fl_mpi*`).
2. **Detect the CAD faceting helper.** When importing/meshing, list child processes of the
   Fluent launcher; if `python.exe ... TGrid\CADReaders.py` has run > N minutes, report it with
   its PID in the status, and offer a `fluent_kill_cad_helper` tool (kills only that helper,
   Fluent stays alive).
3. **Modal error dialogs.** `fluent_tui` already warns that a Fluent error may open a modal
   dialog in GUI mode. Add detection (window enumeration for a Fluent "Error" dialog owned by
   `cx*.exe`) and report it in `fluent_status`.
4. **`fluent_status` working dir** follows Fluent's cwd, which the CAD import changes to the
   STEP folder. Report the launch cwd too, and warn when they differ.
5. **Zone info in meshing mode.** `meshing_utilities.get_face_zone_area(face_zone_id=...)`
   fails on `geometry`-type zones ("Illegitimate input"). Add a helper tool that lists face
   zones with area / bounding box / centroid in both meshing and solver mode (fall back to TUI
   `/report/face-zone-area` per zone), so CAD faces can be mapped to zones without guessing.
