# -*- coding: utf-8 -*-
"""
Ansys Fluent MCP server (stdio).

Runs with the Python that ships with Ansys (commonfiles\\CPython\\3_10\\...\\python.exe) and the
PyFluent copy bundled next to it (Ansys\\PyFluentCore), so nothing has to be installed. It talks
to Fluent over Fluent's own gRPC server: either a Fluent it launched (fluent_launch) or one the
user started and opened to clients (TUI /server/write-or-reset-grpc-server-info, then fluent_connect).

All library output is sent to stderr: stdout carries only MCP JSON-RPC messages.
"""

import base64
import contextlib
import glob
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import traceback

PROTO_OUT = io.TextIOWrapper(open(sys.stdout.fileno(), "wb", closefd=False), encoding="utf-8",
                             newline="\n", write_through=True)
sys.stdout = sys.stderr   # PyFluent and friends may print; keep the protocol stream clean

SERVER_INFO = {"name": "fluent", "version": "0.1.0"}
TMP = tempfile.gettempdir()
SIFILE = os.environ.get("CLAUDE_FLUENT_SIFILE", os.path.join(TMP, "claude_fluent_server_info.txt"))
TRANSCRIPT = os.path.join(TMP, "claude_fluent_transcript.txt")
LOCK_WAIT = 5.0
USER_HINT_SHORT = ('type in the Fluent console: /server/start-grpc-server "%s" (if Fluent answers '
                   '"invalid command", a server is already running: use /server/write-or-reset-grpc-server-info '
                   '"%s" instead, which also resets its password)' % ((SIFILE.replace("\\", "/"),) * 2))
USER_HINT = "for a Fluent you started yourself, " + USER_HINT_SHORT + ", then call fluent_connect."


# --------------------------------------------------------------------------
# Locate Ansys / PyFluent
# --------------------------------------------------------------------------

def ansys_roots():
    roots = []
    for k, v in os.environ.items():
        if k.upper().startswith("AWP_ROOT") and k[8:].isdigit() and os.path.isdir(v):
            roots.append((int(k[8:]), v))
    for base in (r"C:\Program Files\ANSYS Inc", r"C:\Program Files\ANSYS Inc\ANSYS Student"):
        for d in glob.glob(os.path.join(base, "v[0-9][0-9][0-9]")):
            roots.append((int(os.path.basename(d)[1:]), d))
    seen, out = set(), []
    for ver, root in sorted(roots, reverse=True):
        if os.path.normcase(root) not in seen and os.path.exists(os.path.join(root, "fluent")):
            seen.add(os.path.normcase(root))
            out.append((ver, root))
    return out


def import_pyfluent():
    try:
        import ansys.fluent.core as pf  # already installed (pip) or on PYTHONPATH
        return pf
    except ImportError:
        pass
    cands = [os.environ.get("CLAUDE_PYFLUENT_PATH")]
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))          # ...\Release\python
    cands.append(os.path.join(os.path.dirname(exe_dir), "Ansys", "PyFluentCore"))
    for _, root in ansys_roots():
        cands.append(os.path.join(root, "commonfiles", "CPython", "3_10", "winx64", "Release",
                                  "Ansys", "PyFluentCore"))
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "ansys", "fluent", "core")):
            sys.path.insert(0, c)
            import ansys.fluent.core as pf
            return pf
    raise ImportError("PyFluent not found. Run this server with the Python shipped with Ansys "
                      "(commonfiles\\CPython\\3_10\\winx64\\Release\\python\\python.exe) or set "
                      "CLAUDE_PYFLUENT_PATH to its Ansys\\PyFluentCore folder.")


_pf = None


def pf():
    global _pf
    if _pf is None:
        _pf = import_pyfluent()
    return _pf


class ToolError(Exception):
    pass


# --------------------------------------------------------------------------
# Session state
# --------------------------------------------------------------------------

class State(object):
    session = None
    mode = None            # "solver" or "meshing"
    origin = None          # "launched" / "connected"
    lock = threading.Lock()
    ns = {}
    job = None             # background solve
    retired = []           # old session objects: kept alive so garbage collection never closes a channel


S = State()


def session_kind(sess):
    name = type(sess).__name__.lower()
    return "meshing" if "meshing" in name else "solver"


def write_sifile(sess):
    cp = sess.connection_properties
    with open(SIFILE, "w") as fh:
        fh.write("%s:%s\n%s" % (cp.ip, cp.port, cp.password or ""))


def start_transcript(sess):
    try:
        sess.transcript.start(file_name=TRANSCRIPT, write_to_stdout=False)
    except Exception as exc:
        print("transcript not started: %s" % exc, file=sys.stderr)


def adopt(sess, origin):
    if S.session is not None and S.session is not sess:
        S.retired.append(S.session)
    S.session, S.mode, S.origin = sess, session_kind(sess), origin
    S.ns = {}
    start_transcript(sess)
    try:
        write_sifile(sess)
    except Exception as exc:
        print("could not write %s: %s" % (SIFILE, exc), file=sys.stderr)


def connect(server_info_file=None, ip=None, port=None, password=None):
    kw = dict(cleanup_on_exit=False, start_transcript=False)
    if ip or port:
        kw.update(ip=ip or "127.0.0.1", port=int(port), password=password)
    else:
        path = server_info_file or SIFILE
        if not os.path.exists(path):
            raise ToolError("server info file %s not found. Start Fluent with fluent_launch, or %s" % (path, USER_HINT))
        kw.update(server_info_file_name=path)
    sess = pf().connect_to_fluent(**kw)
    adopt(sess, "connected")
    return sess


def health(sess, timeout=5.0):
    """'ok', 'dead' (channel gone / refused) or 'busy' (no answer within timeout)."""
    box = {}

    def probe():
        try:
            box["ok"] = bool(sess.is_server_healthy())
        except Exception as exc:
            box["err"] = exc
    th = threading.Thread(target=probe, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        return "busy"
    return "ok" if box.get("ok") else "dead"


def solving():
    job = S.job
    return job if job and job["state"] == "running" else None


def require_idle():
    job = solving()
    if job:
        raise ToolError("a solve has been running for %.0f s; use fluent_solve_status or fluent_interrupt "
                        "until it is done" % (time.time() - job["started"]))


def session():
    """Current session; reconnects from the server info file only when the old one is really gone."""
    if S.session is not None:
        if solving():
            return S.session          # never probe or replace the session under a running solve
        h = health(S.session)
        if h == "ok":
            return S.session
        if h == "busy":
            raise ToolError("Fluent is not answering (busy with something, or a dialog is open in Fluent). "
                            "Try again shortly.")
    if os.path.exists(SIFILE):
        try:
            return connect(SIFILE)
        except Exception as exc:
            raise ToolError("no live Fluent session (reconnect via %s failed: %s). Use fluent_launch or "
                            "fluent_connect." % (SIFILE, exc))
    raise ToolError("no Fluent session. Use fluent_launch, or fluent_connect for a Fluent you started.")


def solver_settings():
    require_idle()
    sess = session()
    if S.mode != "solver":
        raise ToolError("Fluent is in meshing mode; switch with fluent_execute: "
                        "session = session.switch_to_solver() (or finish meshing first)")
    return sess.settings


@contextlib.contextmanager
def fluent_call(what="Fluent"):
    require_idle()
    if not S.lock.acquire(timeout=LOCK_WAIT):
        raise ToolError("%s is busy with another call" % what)
    try:
        yield
    finally:
        S.lock.release()


# --------------------------------------------------------------------------
# Transcript helpers
# --------------------------------------------------------------------------

def transcript_size():
    try:
        return os.path.getsize(TRANSCRIPT)
    except OSError:
        return 0


def transcript_since(offset, settle=0.4, max_wait=3.0, limit=12000):
    """Text appended to the transcript after offset, waiting briefly for it to stop growing."""
    t0, last = time.time(), -1
    while time.time() - t0 < max_wait:
        size = transcript_size()
        if size == last and size > offset:
            break
        last = size
        time.sleep(settle)
    try:
        with open(TRANSCRIPT, "rb") as fh:
            fh.seek(offset)
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return ""
    return text if len(text) <= limit else "...[%d chars cut]...\n" % (len(text) - limit) + text[-limit:]


def transcript_tail(n=30):
    try:
        with open(TRANSCRIPT, "rb") as fh:
            fh.seek(max(0, transcript_size() - 200000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    return [l for l in lines if l.strip()][-n:]


# --------------------------------------------------------------------------
# JSON helpers
# --------------------------------------------------------------------------

def plain(o, depth=0):
    if o is None or isinstance(o, (bool, int, str)):
        return o
    if isinstance(o, float):
        return o if o == o and abs(o) != float("inf") else str(o)
    if depth > 10:
        return str(o)
    if isinstance(o, dict):
        return {str(k): plain(v, depth + 1) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [plain(v, depth + 1) for v in o]
    try:
        import numpy as np
        if isinstance(o, np.ndarray):
            return plain(o.tolist() if o.size <= 2000 else
                         {"shape": list(o.shape), "min": float(o.min()), "max": float(o.max()),
                          "mean": float(o.mean())}, depth + 1)
        if isinstance(o, np.generic):
            return o.item()
    except Exception:
        pass
    return str(o)


def _text(obj):
    return {"type": "text", "text": obj if isinstance(obj, str) else json.dumps(plain(obj), indent=1)}


def _s(f, default=None):
    try:
        return plain(f())
    except Exception as e:
        return default if default is not None else "n/a (%s)" % type(e).__name__


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------

def t_launch(a):
    if S.session is not None:
        require_idle()                      # never probe (or replace) a session while it solves
        state = health(S.session)
        if state != "dead":
            raise ToolError("already connected to a Fluent session (%s, %s, %s). Close it in Fluent first, or "
                            "use fluent_status." % (S.mode, S.origin, "not answering" if state == "busy" else "alive"))
    roots = ansys_roots()
    if not roots:
        raise ToolError("no Ansys install with Fluent found")
    ver, root = roots[0]
    kw = dict(
        product_version="%d.%d.0" % (ver // 10, ver % 10),
        fluent_path=os.path.join(root, "fluent", "ntbin", "win64", "fluent.exe"),
        mode=a.get("mode", "solver"),
        ui_mode="gui" if a.get("gui", True) else "no_gui",
        processor_count=int(a.get("processors") or 2),
        precision=a.get("precision", "double"),
        cleanup_on_exit=False,
        start_transcript=False,
        start_timeout=int(a.get("start_timeout") or 240),
    )
    if kw["mode"] == "solver":
        kw["dimension"] = int(a.get("dimension") or 3)
    if a.get("cwd"):
        kw["cwd"] = a["cwd"]
    if a.get("case_file"):
        kw["case_file_name"] = a["case_file"]
    if a.get("case_data_file"):
        kw["case_data_file_name"] = a["case_data_file"]
    t0 = time.time()
    sess = pf().launch_fluent(**kw)
    adopt(sess, "launched")
    return [_text({"launched": True, "mode": S.mode, "version": _s(lambda: str(sess.get_fluent_version())),
                   "fluent": kw["fluent_path"], "processors": kw["processor_count"],
                   "startup_s": round(time.time() - t0, 1), "server_info_file": SIFILE,
                   "transcript": TRANSCRIPT})]


def t_connect(a):
    sess = connect(a.get("server_info_file"), a.get("ip"), a.get("port"), a.get("password"))
    return [_text({"connected": True, "mode": S.mode, "version": _s(lambda: str(sess.get_fluent_version())),
                   "cortex_pwd": _s(lambda: sess.connection_properties.cortex_pwd),
                   "server_info_file": SIFILE})]


def t_status(a):
    out = {"server_info_file": SIFILE if os.path.exists(SIFILE) else None}
    job = S.job
    if job:
        out["solve_job"] = {k: job[k] for k in ("id", "kind", "count", "state", "ok", "error")}
        out["solve_job"]["elapsed_s"] = round((job["finished"] or time.time()) - job["started"], 1)
    if solving():
        out.update(connected=True, mode=S.mode, origin=S.origin,
                   note="solving: only fluent_solve_status and fluent_interrupt are available until it ends")
    else:
        try:
            sess = session()
        except ToolError as exc:
            out["connected"] = False
            out["error"] = str(exc)
            return [_text(out)]
        out.update(connected=True, mode=S.mode, origin=S.origin,
                   version=_s(lambda: str(sess.get_fluent_version())),
                   working_dir=_s(lambda: sess.connection_properties.cortex_pwd),
                   fluent_pid=_s(lambda: sess.connection_properties.fluent_host_pid))
    out["transcript_tail"] = transcript_tail(int(a.get("tail_lines") or 8))
    return [_text(out)]


def t_execute(a):
    require_idle()
    sess = session()
    with fluent_call():
        ns = S.ns
        ns.update(session=sess, pyfluent=pf(), ARGS=a.get("args") or {})
        if S.mode == "solver":
            ns["solver"] = sess.settings
        else:
            ns["meshing"] = sess
            ns["workflow"] = _s(lambda: sess.workflow, None) and sess.workflow
        ns.pop("result", None)
        out = io.StringIO()
        off = transcript_size()
        ok, err, tb = True, None, None
        try:
            with contextlib.redirect_stdout(out):
                exec(compile(a["code"], "<claude>", "exec"), ns)
        except Exception as exc:
            ok, err, tb = False, "%s: %s" % (type(exc).__name__, exc), traceback.format_exc(limit=6)
        reply = {"ok": ok, "result": plain(ns.get("result"))}
        if out.getvalue():
            reply["stdout"] = out.getvalue()[-12000:]
        tr = transcript_since(off, max_wait=1.5)
        if tr.strip():
            reply["fluent_transcript"] = tr
        if not ok:
            reply.update(error=err, traceback=tb)
        if ns.get("session") is not sess and ns.get("session") is not None:  # e.g. switch_to_solver()
            adopt(ns["session"], S.origin)
            reply["note"] = "session switched to %s mode" % S.mode
    return [_text(reply)], not ok


def t_tui(a):
    require_idle()
    sess = session()
    cmds = a["commands"] if isinstance(a.get("commands"), list) else [a["commands"]]
    with fluent_call():
        off = transcript_size()
        for c in cmds:
            sess.execute_tui(c)
        text = transcript_since(off, max_wait=float(a.get("wait") or 3))
    out = {"commands": cmds, "output": text}
    if "Error" in text:
        out["warning"] = ("Fluent reported an error. In GUI mode it may also show a modal error dialog that "
                          "blocks further calls until someone clicks OK in Fluent.")
    return [_text(out)]


def _named_children(obj):
    try:
        return list(obj.get_object_names())
    except Exception:
        try:
            return list(obj.keys())
        except Exception:
            return []


def t_summary(a):
    s = solver_settings()
    sess = session()
    with fluent_call():
        off = transcript_size()
        sess.execute_tui("/mesh/size-info")
        size_txt = transcript_since(off, max_wait=2)
        mesh = {}
        lines = [l.split() for l in size_txt.splitlines()]
        for i, cols in enumerate(lines[:-1]):
            if cols[:1] == ["Level"]:      # header row, values on the next row
                mesh = {k.lower(): int(v) for k, v in zip(cols, lines[i + 1]) if v.isdigit()}
                break
        setup = s.setup
        bcs = {}
        for t in _s(lambda: list(setup.boundary_conditions.child_names), []):
            names = _named_children(getattr(setup.boundary_conditions, t))
            if names:
                bcs[t] = names
        zones = {}
        for t in ("fluid", "solid"):
            names = _named_children(getattr(setup.cell_zone_conditions, t, None))
            if names:
                zones[t] = names
        out = {
            "mesh": mesh or size_txt.strip()[-500:],
            "solver": {"type": _s(lambda: setup.general.solver.type()),
                       "time": _s(lambda: setup.general.solver.time()),
                       "two_dim_space": _s(lambda: setup.general.solver.two_dim_space())},
            "gravity": _s(lambda: setup.general.operating_conditions.gravity()),
            "models": {"viscous": _s(lambda: setup.models.viscous.model()),
                       "energy": _s(lambda: setup.models.energy.enabled()),
                       "multiphase": _s(lambda: setup.models.multiphase.models())},
            "materials": {"fluid": _named_children(setup.materials.fluid),
                          "solid": _named_children(setup.materials.solid)},
            "cell_zones": zones,
            "boundary_conditions": bcs,
            "report_definitions": _s(lambda: {t: _named_children(getattr(s.solution.report_definitions, t))
                                              for t in s.solution.report_definitions.child_names
                                              if _named_children(getattr(s.solution.report_definitions, t))}),
            "methods": {"p_v_coupling": _s(lambda: s.solution.methods.p_v_coupling.flow_scheme())},
        }
    return [_text(out)]


def _run_job(job, fn):
    try:
        with S.lock:
            fn()
        job["ok"] = True
    except Exception as exc:
        if job.get("interrupt_requested"):
            job["ok"] = True          # iterate() raises when interrupted; that is the expected outcome
        else:
            job["ok"] = False
            job["error"] = "%s: %s" % (type(exc).__name__, exc)
    job["finished"] = time.time()
    job["state"] = "interrupted" if job.get("interrupt_requested") else "done"


def t_solve(a):
    s = solver_settings()      # raises if a solve is already running
    if not S.lock.acquire(timeout=LOCK_WAIT):
        raise ToolError("Fluent is busy with another call")
    S.lock.release()
    rc = s.solution.run_calculation
    if a.get("initialize"):
        with fluent_call():
            init = s.solution.initialization
            if a["initialize"] == "hybrid":
                init.hybrid_initialize()
            else:
                init.standard_initialize()
    if a.get("time_steps"):
        kind, count = "time_steps", int(a["time_steps"])
        kw = {"time_step_count": count}
        if a.get("max_iter_per_step"):
            kw["max_iter_per_step"] = int(a["max_iter_per_step"])
        fn = lambda: rc.dual_time_iterate(**kw)
    else:
        kind, count = "iterations", int(a.get("iterations") or 100)
        fn = lambda: rc.iterate(iter_count=count)
    job = {"id": (S.job["id"] + 1) if S.job else 1, "kind": kind, "count": count, "state": "running",
           "started": time.time(), "finished": None, "ok": None, "error": None,
           "transcript_offset": transcript_size()}
    S.job = job
    th = threading.Thread(target=_run_job, args=(job, fn), daemon=True)
    th.start()
    return [_text({"job": job["id"], "running": "%d %s" % (count, kind),
                   "initialized": a.get("initialize") or None,
                   "next": "poll fluent_solve_status every 10-30 s; fluent_interrupt stops it"})]


RESID_RE = re.compile(r"^\s*\d+\s+[-+0-9.eE]+\s")


def t_solve_status(a):
    job = S.job
    if not job:
        raise ToolError("no solve has been started in this MCP session")
    n = int(a.get("tail_lines") or 15)
    out = {k: job[k] for k in ("id", "kind", "count", "state", "ok", "error")}
    out["elapsed_s"] = round((job["finished"] or time.time()) - job["started"], 1)
    try:
        with open(TRANSCRIPT, "rb") as fh:
            fh.seek(job["transcript_offset"])
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        text = ""
    lines = [l for l in text.splitlines() if l.strip()]
    header = next((l for l in lines if l.strip().startswith("iter") and "continuity" in l), None)
    resid = [l for l in lines if RESID_RE.match(l)]
    out["residual_header"] = header
    out["residuals_last"] = resid[-n:]
    out["iterations_this_run"] = len(resid)
    keys = ("converged", "Error", "error", "Warning", "diverg", "reversed flow", "limited")
    out["notable_messages"] = [l for l in lines if any(k in l for k in keys)][-10:]
    if job["state"] != "running":
        out["transcript_tail"] = lines[-8:]
    return [_text(out)]


def t_interrupt(a):
    job = S.job
    if not (job and job["state"] == "running"):
        return [_text("no solve running")]
    job["interrupt_requested"] = True
    try:
        S.session.settings.solution.run_calculation.interrupt()   # gRPC call made while iterate() runs
    except Exception as exc:
        if "inactive" in str(exc).lower():
            return [_text("Fluent reports no calculation in progress (it may have just finished); "
                          "check fluent_solve_status")]
        raise
    return [_text({"interrupt_sent": True, "job": job["id"],
                   "next": "fluent_solve_status shows when Fluent has stopped (end of current iteration)"})]


def t_screenshot(a):
    s = solver_settings()
    path = a.get("path") or os.path.join(TMP, "claude_fluent_view.png")
    with fluent_call():
        g = s.results.graphics
        shown = None
        if a.get("field"):
            name = "claude-contour"
            if name not in _named_children(g.contour):
                g.contour.create(name)
            c = g.contour[name]
            c.field = a["field"]
            surfs = a.get("surfaces")
            if not surfs:
                space = _s(lambda: s.setup.general.solver.two_dim_space(), "")
                two_d = bool(space) and not space.startswith("n/a")
                # 2D: an empty list makes Fluent use the cell zones (filled field); 3D: all boundaries
                surfs = [] if two_d else [x for x in c.surfaces_list.allowed_values() if "interior" not in x]
            c.surfaces_list = surfs
            surfs = list(c.surfaces_list() or [])
            for k, v in (("filled", True), ("node_values", True)):
                try:
                    setattr(c, k, v)
                except Exception:
                    pass
            c.display()
            shown = {"contour": a["field"], "surfaces": surfs or "cell zones (2D)"}
        elif a.get("object"):
            kind, name = a["object"].split("/", 1) if "/" in a["object"] else ("contour", a["object"])
            getattr(g, kind)[name].display()
            shown = a["object"]
        if a.get("view"):
            try:
                s.results.graphics.views.restore_view(view_name=a["view"])
            except Exception:
                pass
        try:
            s.results.graphics.views.auto_scale()
        except Exception:
            pass
        pic = g.picture
        for attr, val in (("use_window_resolution", False), ("x_resolution", 1400), ("y_resolution", 900)):
            try:
                setattr(pic, attr, val)
            except Exception:
                pass
        try:
            pic.driver_options.hardcopy_format = "png"
        except Exception:
            pass
        if os.path.exists(path):
            os.remove(path)
        pic.save_picture(file_name=path)
    for _ in range(20):
        if os.path.exists(path) and os.path.getsize(path) > 0:
            break
        time.sleep(0.25)
    if not os.path.exists(path):
        raise ToolError("Fluent did not write %s" % path)
    with open(path, "rb") as fh:
        data = base64.b64encode(fh.read()).decode("ascii")
    return [{"type": "image", "data": data, "mimeType": "image/png"}, _text({"saved_to": path, "shown": shown})]


TOOLS = [
    ("fluent_status", t_status,
     "Call first. Whether a Fluent session is connected (reconnects automatically from the saved server info "
     "file after a restart), mode (solver/meshing), version, working dir, the running solve and "
     "the last transcript lines. If nothing is connected, use fluent_launch, or fluent_connect for a Fluent "
     "the user started.",
     {"type": "object", "properties": {"tail_lines": {"type": "integer"}}}),
    ("fluent_launch", t_launch,
     "Start Fluent (GUI by default, so the user sees it) and connect to it. Takes 30-120 s. Student "
     "licence: keep processors at 4 or fewer.",
     {"type": "object", "properties": {
         "mode": {"type": "string", "enum": ["solver", "meshing"], "description": "default solver"},
         "dimension": {"type": "integer", "enum": [2, 3], "description": "solver only, default 3"},
         "precision": {"type": "string", "enum": ["double", "single"], "description": "default double"},
         "processors": {"type": "integer", "description": "default 2"},
         "gui": {"type": "boolean", "description": "default true"},
         "case_file": {"type": "string"}, "case_data_file": {"type": "string"},
         "cwd": {"type": "string", "description": "Fluent working directory"},
         "start_timeout": {"type": "integer"}}}),
    ("fluent_connect", t_connect,
     "Connect to a Fluent the user started themselves: ask them to " + USER_HINT_SHORT + ", then call this "
     "without arguments (or pass another server info file, or ip/port/password). Without arguments it uses "
     "the default server info file. Student licence: only one Fluent can run at a time.",
     {"type": "object", "properties": {
         "server_info_file": {"type": "string"}, "ip": {"type": "string"}, "port": {"type": "integer"},
         "password": {"type": "string"}}}),
    ("fluent_execute", t_execute,
     "Run PyFluent Python against the session. Namespace: session, solver (= session.settings: setup, "
     "solution, results, file, mesh), pyfluent, ARGS; in meshing mode: meshing, workflow. Assign to `result` "
     "to return data; print() comes back as stdout and Fluent console output as fluent_transcript. Variables "
     "persist. Examples: solver.file.read_case(file_name=...); solver.setup.models.viscous.model = 'k-omega'; "
     "solver.setup.boundary_conditions.velocity_inlet['inlet'].momentum.velocity_magnitude.value = 2; "
     "solver.setup.models.energy.enabled = True; obj() returns a settings object's state; "
     "obj.allowed_values() and obj.child_names explore the tree. Use fluent_solve for iterating.",
     {"type": "object", "properties": {"code": {"type": "string"}, "args": {"type": "object"}},
      "required": ["code"]}),
    ("fluent_tui", t_tui,
     "Run one or more Fluent TUI commands (e.g. '/mesh/check', '/report/surface-integrals/area-weighted-avg "
     "outlet () pressure no') and return the console output they produced.",
     {"type": "object", "properties": {
         "commands": {"type": ["string", "array"], "items": {"type": "string"}},
         "wait": {"type": "number", "description": "max seconds to wait for output to settle, default 3"}},
      "required": ["commands"]}),
    ("fluent_case_summary", t_summary,
     "Summarise the solver case: mesh size, solver type, gravity, models, materials, cell zones, "
     "boundary conditions by type, report definitions, pressure-velocity scheme.",
     {"type": "object", "properties": {}}),
    ("fluent_solve", t_solve,
     "Run iterations (steady) or time steps (transient) in the background and return at once. Optionally "
     "initialize first ('hybrid' or 'standard'). Other calls answer 'busy' until it ends: poll "
     "fluent_solve_status, stop with fluent_interrupt.",
     {"type": "object", "properties": {
         "iterations": {"type": "integer"}, "time_steps": {"type": "integer"},
         "max_iter_per_step": {"type": "integer"},
         "initialize": {"type": "string", "enum": ["hybrid", "standard"]}}}),
    ("fluent_solve_status", t_solve_status,
     "Progress of the last solve: running/done, elapsed time, latest residual lines, convergence and "
     "error/warning messages from the Fluent console.",
     {"type": "object", "properties": {"tail_lines": {"type": "integer"}}}),
    ("fluent_interrupt", t_interrupt,
     "Stop the running solve at the end of the current iteration.",
     {"type": "object", "properties": {}}),
    ("fluent_screenshot", t_screenshot,
     "Save the Fluent graphics window as PNG and return it. Optionally first display a contour of `field` "
     "(e.g. 'pressure', 'velocity-magnitude', 'temperature') on `surfaces` (default all), or an existing "
     "graphics object ('contour/name', 'vector/name', 'mesh/name'). Needs a GUI session.",
     {"type": "object", "properties": {
         "field": {"type": "string"}, "surfaces": {"type": "array", "items": {"type": "string"}},
         "object": {"type": "string"}, "view": {"type": "string", "description": "e.g. front, top, isometric"},
         "path": {"type": "string"}}}),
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
                "instructions": "Tools for Ansys Fluent over its gRPC server. Start with fluent_status."}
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
        except ToolError as exc:
            return {"content": [_text(str(exc))], "isError": True}
        except Exception as exc:
            return {"content": [_text("%s: %s\n%s" % (type(exc).__name__, exc,
                                                       traceback.format_exc(limit=5)))], "isError": True}
        content, is_error = out if isinstance(out, tuple) else (out, False)
        return {"content": content, "isError": is_error}
    raise LookupError(method)


def main():
    stdin = io.TextIOWrapper(open(sys.stdin.fileno(), "rb", closefd=False), encoding="utf-8")
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "id" not in msg:
            continue
        try:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
        except LookupError as exc:
            reply = {"jsonrpc": "2.0", "id": msg["id"],
                     "error": {"code": -32601, "message": "method not found: %s" % exc}}
        except Exception as exc:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": str(exc)}}
        PROTO_OUT.write(json.dumps(reply) + "\n")
        PROTO_OUT.flush()


if __name__ == "__main__":
    main()
