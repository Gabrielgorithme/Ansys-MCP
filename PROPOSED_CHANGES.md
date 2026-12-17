# Proposed changes to ansys-mcp / claude_wb_bridge.py (from the HAWT FSI session, examples/hawt-fsi, 2026-12-10)

Not implemented yet: notes for the next edit.

1. **Project-modifying journal commands hang when run from the bridge thread.**
   Seen on Workbench 2026 R1 Student, started from the "Ansys Workbench + Claude" shortcut:
   read-only calls (`GetAllSystems()`) answer in ms, but `Save(FilePath=..., Overwrite=True)`
   and `GetTemplate(...).CreateSystem()` never return. No dialog is visible, the window is
   "Ready" and responding. `wb_execute` runs `exec` on the bridge's background socket thread;
   project commands probably need the Workbench UI/command thread. Proposal: marshal
   `wb_execute` onto the UI thread (e.g. `Ansys.UI` dispatcher / `System.Windows.Threading`
   `Dispatcher.Invoke`, or Workbench's own command queue) and keep the background thread only
   for socket I/O. Test with `Save` + `CreateSystem` first.
   Update (fresh Workbench, 13:28): `Save(FilePath=...)` **did write** the .wbpj and _files
   folder, but the bridge call never returned and the window title stayed "Unsaved Project",
   i.e. the command runs, then something waits on the UI thread (title refresh / project
   events) while the bridge thread holds it. A visible top-level window with an empty title
   also appears. Strong sign the fix is to dispatch onto the UI thread.
   Workaround used meanwhile: Workbench in batch mode, `runwb2.exe -B -R journal.wbjn`, with
   Mechanical work sent from the journal via `model.SendCommand(Language="Python", Command=...)`.
2. **Orphaned in-flight calls.** A hung `wb_execute` keeps `wb_lock` forever; all later calls
   answer "busy" after 20 s until `bridge_reload`. Add a `bridge_cancel`/watchdog that reports
   the stuck call's code (first line) and age in `ansys_ping`, and lets the client drop the lock.
3. **Report the stuck call's code** in `in_flight` (first ~80 chars), so the client can tell
   its own call from another client's.
4. **Minimised window.** Bringing Workbench back from minimised did not help in this case, but
   `ansys_ping` could report window state (minimised / modal child window present) for faster
   diagnosis.
5. Client side: `open_application("ansysfww.exe")` from computer-use launches a **second**
   Workbench rather than focusing the existing one. Focus it through user32
   `ShowWindow/SetForegroundWindow` on the existing PID instead. (Note for skills, not the server.)

6. **Add a batch tool: `ansys_wb_batch(journal, timeout)`.** Verified 2026-12-10 that
   `RunWB2.exe -B -R journal.wbjn` does everything the hung bridge can't: CreateSystem,
   Engineering Data materials, SetFile on Geometry, `model.Edit(Interactive=False)`,
   `model.SendCommand(Language="Python", Command=...)` (full Mechanical scripting: mesh,
   supports, rotational velocity, Commands objects, Solve(True), results), `model.Exit()`, Save.
   A 6.7k-node shell case runs end to end in ~3 min. The tool would launch it, wait, return a
   log the journal writes and the exit code; it works while a GUI Workbench is open.
   Journal gotchas found: `CreateProperty(..., Qualifiers={...})` (plural; `Qualifier` ->
   "Unknown argument"), and `SetData(Variables=[a, b], Values=[[va], [vb]])` (one list per
   variable; easiest one `SetData` per variable).
