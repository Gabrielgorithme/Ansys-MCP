# Ansys Fluent MCP

Lets Claude drive Ansys Fluent: launch it, or connect to one you started, then set up, solve and post-process
(tested on Ansys Student 2026 R1).

```
Claude ──stdio──> fluent_mcp_server.py ──gRPC──> Fluent (its built-in server)
                  (Ansys' own Python + bundled PyFluent 0.37)
```

Nothing is installed. The server runs with the Python that ships with Ansys
(`v261\commonfiles\CPython\3_10\winx64\Release\python\python.exe`). Next to it, Ansys bundles PyFluent,
grpc and numpy (`...\Release\Ansys\PyFluentCore`).

## Install

1. Keep this folder where it is (it is the `fluent/` folder of this repo; the installer registers its current path).
2. `python fluent\install.py` (any Python). This registers `fluent` in Claude Desktop's config, writing a backup first.
3. Fully quit Claude Desktop (tray icon > Quit) and reopen it.

## Two ways to get a session

- **Claude launches Fluent:** `fluent_launch` (GUI by default; pick 2D/3D, processors, meshing or solver mode,
  and optionally a case file). It takes about 40 s.
- **You started Fluent yourself:** type this in the Fluent console:
  ```
  /server/start-grpc-server "C:/Users/<you>/AppData/Local/Temp/claude_fluent_server_info.txt"
  ```
  then ask Claude to `fluent_connect`. If Fluent answers *invalid command*, a server is already running.
  In that case use `/server/write-or-reset-grpc-server-info "<same path>"`. This resets the server's password,
  so any earlier client is disconnected.

The connection details are saved in `%TEMP%\claude_fluent_server_info.txt`. After Claude restarts it reconnects
on its own.

Student licence: **one Fluent at a time**. A second Fluent stops with "Unexpected license problem".

## Tools

| Tool | What it does |
|---|---|
| `fluent_status` | Connected? Mode, version, working dir, running solve, last console lines |
| `fluent_launch` | Start Fluent (GUI/no GUI, 2D/3D, processors, meshing/solver, case) and connect |
| `fluent_connect` | Connect to a Fluent you started (see above) |
| `fluent_execute` | Run PyFluent Python: `solver.setup...`, `solver.solution...`, `session`, `workflow` |
| `fluent_tui` | Run TUI commands and get their console output back |
| `fluent_case_summary` | Mesh size, solver, models, materials, cell zones, BCs by type, report definitions |
| `fluent_solve` | Iterations or time steps in the background (optional hybrid/standard init) |
| `fluent_solve_status` | Running/done/interrupted, last residual lines, convergence and warning messages |
| `fluent_interrupt` | Stop the solve at the end of the current iteration |
| `fluent_screenshot` | Contour of a field (2D: filled over the cell zones; 3D: on all boundaries) as PNG |

## Notes

- While a solve runs, only `fluent_status`, `fluent_solve_status` and `fluent_interrupt` work. Everything else
  answers "busy" straight away, so nothing can disturb the solve's connection.
- Console output is captured through the Fluent transcript, in `%TEMP%\claude_fluent_transcript.txt`.
  The protocol only uses stdout; everything PyFluent prints goes to stderr.
- In GUI mode, a failing TUI command can open a modal error dialog in Fluent. Every later call then reports
  "not answering" until someone clicks OK.
- PyFluent prints a warning that it is 0.37 and not built for 2026 R1. This is the copy Ansys ships with 2026 R1,
  and it worked in the tests (launch, connect, setup, solve, interrupt, contours, reports).
