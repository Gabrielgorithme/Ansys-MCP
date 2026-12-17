# Ansys MCP servers for Claude

**New here? Follow the step-by-step [install guide](INSTALL.md): download, double-click `install.bat`, done.**

Two independent MCP servers, each with its own installer:

| Folder | App | How it connects |
|---|---|---|
| this folder | Ansys Workbench + Mechanical | IronPython bridge inside Workbench, TCP 127.0.0.1:48240 |
| [`fluent/`](fluent/README.md) | Ansys Fluent | PyFluent (bundled with Ansys) over Fluent's gRPC server |

Also in this repo:

- [`skills/`](skills/README.md): two Claude skills that teach Claude how to use these servers well.
- [`examples/hawt-fsi/`](examples/hawt-fsi/README.md): a worked wind-turbine-blade one-way FSI project
  (CadQuery → Fluent Meshing → Fluent → Mechanical), with the scripts that drove it.

Install either or both: `python install.py` for Workbench/Mechanical, `python fluent\install.py` for Fluent.
Then fully quit and reopen Claude Desktop.

---

# Ansys Workbench / Mechanical MCP bridge

Lets Claude drive the Ansys Workbench you already have open, and the Mechanical models in it
(tested on Ansys Student 2026 R1, Workbench IronPython 2.7, Mechanical IronPython scripting).

```
Claude ──stdio──> ansys_mcp_server.py ──TCP 127.0.0.1:48240──> claude_wb_bridge.py (inside Workbench)
                                                                 ├─ Workbench journal API (GetAllSystems, Parameters, ...)
                                                                 └─ Model.SendCommand ──> Mechanical (ExtAPI, Model, ...)
```

No packages needed: the server is plain Python 3.8+, the bridge is plain Workbench IronPython.

## Install

1. Keep this folder where it is (`C:\Users\<you>\source\ansys-mcp`). The MCP server runs from here.
2. `python install.py`. This registers the `ansys` server in Claude Desktop's config, writing a backup first,
   and creates the desktop shortcut **Ansys Workbench + Claude**.
3. Fully quit Claude Desktop (tray icon > Quit) and reopen it.

## Starting the bridge

- Open Workbench with the **Ansys Workbench + Claude** shortcut (`RunWB2 -I -R claude_wb_bridge.py`), or
- in an open Workbench: **File > Scripting > Run Script File...** and pick `workbench_bridge\claude_wb_bridge.py`.
  The file dialog filters on *.wbjn; type the full path in the name box.

Running the script again is safe: it stops the previous listener first.

## Tools

| Tool | What it does |
|---|---|
| `ansys_ping` | Bridge health and what is in flight, project file, systems |
| `ansys_wb_execute` | Run IronPython in Workbench (journal API); set `result` to return data |
| `ansys_mech_execute` | Run Python in Mechanical for a system's Model cell (opens Mechanical if needed) |
| `ansys_project_summary` | Systems, cell states (UpToDate/OutOfDate/...), parameters, design points |
| `ansys_model_summary` | Bodies, materials, contacts, named selections, mesh size, loads/supports, results |
| `ansys_solve` | Solve as a background job and return at once |
| `ansys_solve_status` | While solving: `solve.out` tail and warnings. When done: outcome, state, messages |
| `ansys_results_summary` | Evaluate results; min/max/avg (adds Total Deformation + Equivalent Stress if missing) |
| `ansys_screenshot` | Mechanical graphics as PNG, optionally showing a given result first |
| `ansys_bridge_reload` | Reload the bridge from disk after editing it, without restarting Workbench |

## Notes

- Mechanical cannot solve locally without waiting, so `ansys_solve` runs the solve in a bridge thread. Other
  Mechanical calls answer "busy" until it finishes. `ansys_ping` and `ansys_solve_status` always answer.
- One Mechanical call runs at a time. A call that can't get Mechanical within 20 s returns "busy" instead of hanging.
- Student limits: about 128k nodes/elements (structural) and 1M cells (fluids).
- First Mechanical call per system opens Mechanical (about 50 s the first time).
- Port: set `CLAUDE_ANSYS_PORT` (for Workbench and in the Claude config `env`) to change it.
- Log: `%TEMP%\claude_ansys_bridge.log`.
- Only listens on 127.0.0.1. It does run arbitrary Python in Workbench/Mechanical, so close Workbench
  or send `bridge_stop` if you don't want Claude acting in the session.
