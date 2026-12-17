# -*- coding: utf-8 -*-
"""
Ansys Workbench / Mechanical MCP server (stdio, zero dependencies, Python 3.8+).

Claude Desktop starts this script; it forwards tool calls to the Claude bridge
script running inside the open Ansys Workbench (127.0.0.1:48240), which runs
Workbench journal code directly and Mechanical code through Model.SendCommand.
"""

import base64
import json
import os
import socket
import sys
import time

PORT = int(os.environ.get("CLAUDE_ANSYS_PORT", "48240"))
SERVER_INFO = {"name": "ansys", "version": "0.1.0"}
NOT_RUNNING = ("Ansys bridge not reachable on 127.0.0.1:%d. Is Workbench open with the bridge started "
               "(File > Scripting > Run Script File > claude_wb_bridge.py, or the 'Ansys Workbench + Claude' "
               "shortcut)?" % PORT)


class BridgeError(Exception):
    pass


# --------------------------------------------------------------------------
# Bridge client
# --------------------------------------------------------------------------

def bridge(msg, timeout=60.0):
    try:
        sock = socket.create_connection(("127.0.0.1", PORT), timeout=3)
    except OSError:
        raise BridgeError(NOT_RUNNING)
    try:
        sock.settimeout(timeout + 30)
        sock.sendall(json.dumps(msg).encode("utf-8") + b"\n")
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                raise BridgeError("bridge closed the connection without answering")
            buf += chunk
    except socket.timeout:
        raise BridgeError("no answer from Workbench within %.0f s (busy, or a dialog is open in "
                          "Workbench/Mechanical)" % (timeout + 30))
    finally:
        sock.close()
    return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))


def wb(code, args=None, timeout=60.0):
    return bridge({"method": "wb_execute", "code": code, "args": args or {}}, timeout)


def mech(code, args=None, system=None, timeout=120.0, open_editor=True):
    return bridge({"method": "mech_execute", "code": code, "args": args or {}, "system": system,
                   "open_editor": open_editor}, timeout)


# --------------------------------------------------------------------------
# Workbench-side snippets (IronPython 2.7, journal namespace)
# --------------------------------------------------------------------------

WB_PROJECT = r"""
def _s(f, default=None):
    try:
        return f()
    except Exception as e:
        return default if default is not None else "n/a (%s)" % type(e).__name__

systems = []
for s in GetAllSystems():
    comps = []
    for c in s.Components:
        st = _s(lambda: GetComponentState(Component=c), None)
        comps.append({"name": c.Name, "display": _s(lambda: c.DisplayText),
                      "state": str(getattr(st, "State", st)) if st is not None else None})
    systems.append({"name": s.Name, "display": s.DisplayText,
                    "type": _s(lambda: s.Type), "components": comps})
params = []
for p in _s(lambda: Parameters.GetAllParameters(), []):
    params.append({"name": p.Name, "display": _s(lambda: p.DisplayText),
                   "usage": _s(lambda: str(p.Usage)), "value": _s(lambda: str(p.Value)),
                   "expression": _s(lambda: p.Expression)})
dps = []
for d in _s(lambda: Parameters.GetAllDesignPoints(), []):
    dps.append({"name": d.Name, "retained": _s(lambda: d.Retained), "note": _s(lambda: d.Note)})
result = {
    "project_file": _s(lambda: GetProjectFile()),
    "project_dir": _s(lambda: GetProjectDirectory()),
    "framework_version": _s(lambda: GetFrameworkVersion()),
    "systems": systems,
    "parameters": params,
    "design_points": dps,
}
"""


# --------------------------------------------------------------------------
# Mechanical-side snippets (Mechanical Python: ExtAPI, Model, DataModel, Tree, Graphics)
# --------------------------------------------------------------------------

M_COMMON = r"""
def _s(f, default=None):
    try:
        return f()
    except Exception as e:
        return default if default is not None else "n/a (%s)" % type(e).__name__

def _q(x):
    try:
        return "%s %s" % (x.Value, x.Unit)
    except Exception:
        return None if x is None else str(x)

def _analysis(idx):
    an = list(Model.Analyses)
    if not an:
        raise ValueError("model has no analysis")
    if isinstance(idx, int) or (isinstance(idx, str) and idx.isdigit()):
        return an[int(idx)]
    for a in an:
        if a.Name == idx:
            return a
    raise ValueError("no analysis named %r; have %r" % (idx, [a.Name for a in an]))
"""

M_SUMMARY = M_COMMON + r"""
bodies = []
for b in Model.Geometry.GetChildren(DataModelObjectCategory.Body, True):
    bodies.append({"name": b.Name, "suppressed": _s(lambda: b.Suppressed),
                   "material": _s(lambda: b.Material),
                   "volume": _s(lambda: _q(b.Volume)), "mass": _s(lambda: _q(b.Mass)),
                   "nodes": _s(lambda: b.Nodes), "elements": _s(lambda: b.Elements)})
analyses = []
for a in Model.Analyses:
    items = []
    for c in a.Children:
        cat = str(c.DataModelObjectCategory)
        if "AnalysisSettings" in cat or cat == "Solution" or "InitialCondition" in cat:
            continue
        items.append({"name": c.Name, "type": str(c.DataModelObjectCategory),
                      "state": str(c.ObjectState), "suppressed": _s(lambda: c.Suppressed)})
    sol = a.Solution
    analyses.append({"name": a.Name, "type": str(a.AnalysisType), "physics": _s(lambda: str(a.PhysicsType)),
                     "work_dir": _s(lambda: a.WorkingDir),
                     "loads_and_supports": items,
                     "solution_state": str(sol.ObjectState), "solution_status": _s(lambda: str(sol.Status)),
                     "results": [{"name": r.Name, "type": str(r.DataModelObjectCategory),
                                  "state": str(r.ObjectState)} for r in sol.Children]})
mats = [m.Name for m in _s(lambda: Model.Materials.Children, [])]
contacts = (_s(lambda: len(Model.Connections.GetChildren(DataModelObjectCategory.ContactRegion, True)))
            if Model.Connections else 0)
ns_ = [n.Name for n in _s(lambda: Model.NamedSelections.Children, [])] if Model.NamedSelections else []
result = {
    "mechanical_version": _s(lambda: ExtAPI.DataModel.Project.ProductVersion),
    "unit_system": _s(lambda: str(ExtAPI.Application.ActiveUnitSystem)),
    "bodies": bodies,
    "materials": mats,
    "contact_regions": contacts,
    "named_selections": ns_,
    "mesh": {"nodes": _s(lambda: Model.Mesh.Nodes), "elements": _s(lambda: Model.Mesh.Elements),
             "element_size": _s(lambda: _q(Model.Mesh.ElementSize)),
             "state": _s(lambda: str(Model.Mesh.ObjectState)),
             "note": "Student limit: 128k nodes/elements (structural)"},
    "analyses": analyses,
}
"""

M_PRESOLVE = M_COMMON + r"""
a = _analysis(ARGS.get("analysis", 0))
result = {"analysis": a.Name, "work_dir": _s(lambda: a.WorkingDir, None),
          "solution_state": str(a.Solution.ObjectState),
          "mesh_nodes": _s(lambda: Model.Mesh.Nodes), "mesh_elements": _s(lambda: Model.Mesh.Elements)}
"""

M_SOLVE = M_COMMON + r"""
import time
a = _analysis(ARGS.get("analysis", 0))
t0 = time.time()
a.Solve(True)   # local solves must wait; the bridge runs this in a background job
result = {"analysis": a.Name, "solve_s": round(time.time() - t0, 1),
          "solution_state": str(a.Solution.ObjectState), "solution_status": _s(lambda: str(a.Solution.Status))}
"""

M_STATUS = M_COMMON + r"""
import os
a = _analysis(ARGS.get("analysis", 0))
wd = _s(lambda: a.WorkingDir, None)
tail = None
errors = None
if wd and os.path.isdir(wd):
    p = os.path.join(wd, "solve.out")
    if os.path.exists(p):
        with open(p, "r") as fh:
            lines = fh.read().splitlines()
        tail = lines[-int(ARGS.get("tail_lines") or 20):]
        errors = []
        for i, l in enumerate(lines):
            if "*** ERROR" in l or "*** WARNING" in l:
                body = []
                for m in lines[i + 1:i + 6]:
                    if not m.strip() or "***" in m:
                        break
                    body.append(m.strip())
                errors.append(("ERROR: " if "ERROR" in l else "WARNING: ") + " ".join(body))
        errors = errors[-10:]
msgs = []
for m in _s(lambda: list(ExtAPI.Application.Messages), [])[-15:]:
    msgs.append({"severity": _s(lambda: str(m.Severity)), "text": _s(lambda: m.DisplayString)})
result = {"analysis": a.Name, "solution_state": str(a.Solution.ObjectState),
          "solution_status": _s(lambda: str(a.Solution.Status)), "work_dir": wd,
          "solve_out_tail": tail, "solve_out_errors_warnings": errors, "mechanical_messages": msgs}
"""

M_RESULTS = M_COMMON + r"""
a = _analysis(ARGS.get("analysis", 0))
sol = a.Solution
added = []
if ARGS.get("add_defaults", True):
    have = [str(c.DataModelObjectCategory) for c in sol.Children]
    if "TotalDeformation" not in have:
        sol.AddTotalDeformation(); added.append("Total Deformation")
    if "EquivalentStress" not in have and str(a.PhysicsType) in ("Mechanical", "Structural"):
        sol.AddEquivalentStress(); added.append("Equivalent Stress")
if added or ARGS.get("evaluate", True):
    sol.EvaluateAllResults()
res = []
for r in sol.Children:
    d = {"name": r.Name, "type": str(r.DataModelObjectCategory), "state": str(r.ObjectState)}
    for attr in ("Minimum", "Maximum", "Average"):
        v = getattr(r, attr, None)
        if v is not None:
            d[attr.lower()] = _q(v)
    for attr in ("MinimumOccursOn", "MaximumOccursOn"):
        v = getattr(r, attr, None)
        if v:
            d[attr] = str(v)
    if len(d) > 3:
        res.append(d)
result = {"analysis": a.Name, "solution_state": str(sol.ObjectState), "added": added, "results": res}
"""

M_SHOT = M_COMMON + r"""
import os, tempfile
path = ARGS.get("path") or os.path.join(tempfile.gettempdir(), "claude_ansys_view.png")
target = ARGS.get("object")
if target:
    hits = [o for o in ExtAPI.DataModel.Tree.AllObjects if o.Name == target]
    if not hits:
        names = [o.Name for o in ExtAPI.DataModel.Tree.AllObjects
                 if "Result" in str(o.GetType()) or o.Parent is not None and "Solution" == str(o.Parent.DataModelObjectCategory)]
        raise ValueError("no tree object named %r; solution items: %r" % (target, names[:30]))
    Tree.Activate([hits[0]])
if ARGS.get("fit", True):
    Graphics.Camera.SetFit()
st = Ansys.Mechanical.Graphics.GraphicsImageExportSettings()
st.Resolution = GraphicsResolutionType.EnhancedResolution
st.Capture = GraphicsCaptureType.ImageAndLegend
st.Background = GraphicsBackgroundType.White
st.CurrentGraphicsDisplay = False
st.Width = 1400
st.Height = 900
Graphics.ExportImage(path, GraphicsImageExportFormat.PNG, st)
result = {"png": path, "active": _s(lambda: Tree.FirstActiveObject.Name)}
"""


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------

def _text(obj):
    return {"type": "text", "text": obj if isinstance(obj, str) else json.dumps(obj, indent=1, default=repr)}


def _checked(reply):
    if not reply.get("ok"):
        raise BridgeError(json.dumps({k: reply.get(k) for k in ("error", "traceback", "stdout", "system")
                                      if reply.get(k)}, indent=1))
    out = {"result": reply.get("result")}
    if reply.get("stdout"):
        out["stdout"] = reply["stdout"]
    return [_text(out)]


def t_ping(a):
    t0 = time.time()
    b = bridge({"method": "bridge_ping"}, timeout=5)
    bridge_ms = round((time.time() - t0) * 1000)
    p = wb("result = {'project_file': GetProjectFile(), 'systems': [(s.Name, s.DisplayText) "
           "for s in GetAllSystems()]}", timeout=15)
    return [_text({"bridge": b.get("result"), "bridge_ms": bridge_ms,
                   "workbench": p.get("result") if p.get("ok") else p,
                   "total_ms": round((time.time() - t0) * 1000)})]


def t_wb_execute(a):
    reply = wb(a["code"], a.get("args"), float(a.get("timeout") or 60))
    return [_text(reply)], not reply.get("ok")


def t_mech_execute(a):
    reply = mech(a["code"], a.get("args"), a.get("system"), float(a.get("timeout") or 120),
                 a.get("open_editor", True))
    return [_text(reply)], not reply.get("ok")


def t_project(a):
    return _checked(wb(WB_PROJECT, timeout=30))


def t_model(a):
    return _checked(mech(M_SUMMARY, {}, a.get("system"), timeout=float(a.get("timeout") or 180)))


def _read_solve_out(work_dir, n=20):
    p = os.path.join(work_dir or "", "solve.out")
    if not work_dir or not os.path.exists(p):
        return None, None
    with open(p, "r", errors="replace") as fh:
        lines = fh.read().splitlines()
    return lines[-n:], _messages(lines)


def _messages(lines, k=10):
    """MAPDL '*** ERROR ***' / '*** WARNING ***' blocks: header plus the message lines after it."""
    out = []
    for i, l in enumerate(lines):
        if "*** ERROR" in l or "*** WARNING" in l:
            body = []
            for m in lines[i + 1:i + 6]:
                if not m.strip() or "***" in m:
                    break
                body.append(m.strip())
            out.append(("ERROR: " if "ERROR" in l else "WARNING: ") + " ".join(body))
    return out[-k:]


def t_solve(a):
    args = {"analysis": a.get("analysis", 0)}
    pre = mech(M_PRESOLVE, args, a.get("system"), timeout=120)
    if not pre.get("ok"):
        return _checked(pre)
    info = pre["result"]
    if a.get("wait"):
        reply = mech(M_SOLVE, args, a.get("system"), timeout=float(a.get("timeout") or 1800))
        return _checked(reply)
    job = bridge({"method": "mech_start", "code": M_SOLVE, "args": args, "system": a.get("system"),
                  "label": "solve " + info["analysis"], "info": info}, timeout=10)
    if not job.get("ok"):
        return _checked(job)
    info.update(job["result"])
    info["next"] = "poll ansys_solve_status every 10-30 s; Mechanical is busy until the job is done"
    return [_text(info)]


def t_status(a):
    js = bridge({"method": "job_status", "id": a.get("job")}, timeout=10)
    job = js.get("result") if js.get("ok") else None
    if job and job["state"] == "running":
        tail, errs = _read_solve_out((job.get("info") or {}).get("work_dir"), int(a.get("tail_lines") or 20))
        return [_text({"job": job["id"], "label": job["label"], "state": "running",
                       "elapsed_s": job["elapsed_s"], "solve_out_tail": tail,
                       "solve_out_errors_warnings": errs})]
    out = {}
    if job:
        rep = job.get("reply") or {}
        out["job"] = {"id": job["id"], "label": job["label"], "state": job["state"],
                      "elapsed_s": job["elapsed_s"], "ok": rep.get("ok"),
                      "result": rep.get("result"), "error": rep.get("error")}
    args = {"analysis": a.get("analysis", 0), "tail_lines": a.get("tail_lines")}
    st = mech(M_STATUS, args, a.get("system"), timeout=60, open_editor=False)
    out["mechanical"] = st.get("result") if st.get("ok") else {"error": st.get("error")}
    return [_text(out)]


def t_results(a):
    return _checked(mech(M_RESULTS, a, a.get("system"), timeout=float(a.get("timeout") or 300)))


def t_shot(a):
    reply = mech(M_SHOT, a, a.get("system"), timeout=60)
    if not reply.get("ok"):
        raise BridgeError(json.dumps(reply, indent=1))
    png = reply["result"]["png"]
    with open(png, "rb") as fh:
        data = base64.b64encode(fh.read()).decode("ascii")
    return [{"type": "image", "data": data, "mimeType": "image/png"}, _text(reply["result"])]


def t_reload(a):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workbench_bridge", "claude_wb_bridge.py")
    return [_text(bridge({"method": "bridge_reload", "path": path}, timeout=20))]


SYSTEM_PROP = {"type": "string", "description": "Workbench system name (e.g. SYS) or display text; "
                                                "default: first system with a Model cell"}
ANALYSIS_PROP = {"description": "analysis index (0 = first) or tree name", "type": ["integer", "string"]}

TOOLS = [
    ("ansys_ping", t_ping,
     "Fast health check: bridge state, then Workbench (project file, systems). Call this first; if it "
     "fails, tell the user immediately instead of retrying.",
     {"type": "object", "properties": {}}),
    ("ansys_wb_execute", t_wb_execute,
     "Run IronPython 2.7 in the open Ansys Workbench, in the journal namespace (GetAllSystems, "
     "GetTemplate, Open, Save, Update, Parameters, ...; same API as Workbench journals). Assign to "
     "`result` to return JSON data; print() output comes back as stdout; variables persist between "
     "calls. Optional `args` dict is available as ARGS. For geometry/mesh/loads/results use "
     "ansys_mech_execute instead.",
     {"type": "object", "properties": {
         "code": {"type": "string"},
         "args": {"type": "object", "description": "JSON data exposed to the code as ARGS"},
         "timeout": {"type": "number", "description": "seconds, default 60"}},
      "required": ["code"]}),
    ("ansys_mech_execute", t_mech_execute,
     "Run Python in Ansys Mechanical for a Workbench system's Model cell (opens Mechanical if it is not "
     "open). Mechanical scripting namespace: ExtAPI, Model, DataModel, Tree, Graphics, Quantity, "
     "Ansys.*, enums like DataModelObjectCategory. Assign to `result` to return JSON data; print() "
     "output comes back as stdout; variables persist between calls; ARGS holds the optional `args`. "
     "Workbench waits while this runs, so do not solve with wait=True for long jobs: use ansys_solve "
     "then ansys_solve_status. Student limit: 128k nodes/elements.",
     {"type": "object", "properties": {
         "code": {"type": "string"},
         "args": {"type": "object"},
         "system": SYSTEM_PROP,
         "open_editor": {"type": "boolean", "description": "open Mechanical first if needed, default true"},
         "timeout": {"type": "number", "description": "seconds, default 120"}},
      "required": ["code"]}),
    ("ansys_project_summary", t_project,
     "Summarise the Workbench project: file, systems with their cells and states, parameters, "
     "design points.",
     {"type": "object", "properties": {}}),
    ("ansys_model_summary", t_model,
     "Summarise a Mechanical model: bodies (material, volume, mass, mesh counts), materials, contacts, "
     "named selections, mesh size and state, analyses with their loads/supports and results.",
     {"type": "object", "properties": {"system": SYSTEM_PROP, "timeout": {"type": "number"}}}),
    ("ansys_solve", t_solve,
     "Solve an analysis in Mechanical as a background job and return at once (job id, work dir, mesh "
     "size). Mechanical is busy until it finishes: poll ansys_solve_status. wait=true solves in the "
     "call instead (only for small models).",
     {"type": "object", "properties": {"system": SYSTEM_PROP, "analysis": ANALYSIS_PROP,
                                       "wait": {"type": "boolean"}, "timeout": {"type": "number"}}}),
    ("ansys_solve_status", t_status,
     "Progress of the last (or given) background solve: while running, the tail of solve.out and its "
     "errors/warnings; once done, the job outcome plus the solution state, solve.out tail and recent "
     "Mechanical messages.",
     {"type": "object", "properties": {"system": SYSTEM_PROP, "analysis": ANALYSIS_PROP,
                                       "job": {"type": "integer"}, "tail_lines": {"type": "integer"}}}),
    ("ansys_results_summary", t_results,
     "Evaluate results of a solved analysis and return min/max/average of every result object. By "
     "default adds Total Deformation and Equivalent Stress if they are missing.",
     {"type": "object", "properties": {"system": SYSTEM_PROP, "analysis": ANALYSIS_PROP,
                                       "add_defaults": {"type": "boolean"}, "evaluate": {"type": "boolean"},
                                       "timeout": {"type": "number"}}}),
    ("ansys_screenshot", t_shot,
     "Capture the Mechanical graphics window as PNG and return it as an image. Optionally activate a tree "
     "object first (e.g. a result named 'Equivalent Stress').",
     {"type": "object", "properties": {"system": SYSTEM_PROP,
                                       "object": {"type": "string", "description": "tree object name to show"},
                                       "fit": {"type": "boolean", "description": "zoom to fit, default true"},
                                       "path": {"type": "string", "description": "optional .png path"}}}),
    ("ansys_bridge_reload", t_reload,
     "Reload the Workbench bridge from claude_wb_bridge.py on disk (after the bridge file was updated). "
     "Variables kept by ansys_wb_execute are lost.",
     {"type": "object", "properties": {}}),
]
TOOL_FUNCS = {name: fn for name, fn, _, _ in TOOLS}


# --------------------------------------------------------------------------
# MCP stdio protocol (JSON-RPC 2.0, one message per line)
# --------------------------------------------------------------------------

def handle(msg):
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
                "instructions": "Tools for the open Ansys Workbench and its Mechanical models. "
                                "Start with ansys_ping."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d, "inputSchema": s} for n, _, d, s in TOOLS]}
    if method == "tools/call":
        fn = TOOL_FUNCS.get(params.get("name"))
        if fn is None:
            raise ValueError("unknown tool %r" % params.get("name"))
        try:
            out = fn(params.get("arguments") or {})
        except BridgeError as exc:
            return {"content": [_text(str(exc))], "isError": True}
        except Exception as exc:
            return {"content": [_text("%s: %s" % (type(exc).__name__, exc))], "isError": True}
        content, is_error = out if isinstance(out, tuple) else (out, False)
        return {"content": content, "isError": is_error}
    raise LookupError(method)


def main():
    stdin = open(sys.stdin.fileno(), "r", encoding="utf-8", newline="\n", closefd=False)
    stdout = open(sys.stdout.fileno(), "w", encoding="utf-8", newline="\n", closefd=False)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "id" not in msg:  # notification (e.g. notifications/initialized)
            continue
        try:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
        except LookupError as exc:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "method not found: %s" % exc}}
        except Exception as exc:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": str(exc)}}
        stdout.write(json.dumps(reply) + "\n")
        stdout.flush()


if __name__ == "__main__":
    main()
