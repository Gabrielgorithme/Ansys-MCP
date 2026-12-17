# -*- coding: utf-8 -*-
"""
Claude bridge for Ansys Workbench (IronPython 2.7, runs inside Workbench).

Start it in the open Workbench:  File > Scripting > Run Script File... > this file
(or launch Workbench with the "Ansys Workbench + Claude" shortcut made by install.py).

It listens on 127.0.0.1:48240 (env CLAUDE_ANSYS_PORT) for one-line JSON requests from
ansys_mcp_server.py and answers with one JSON line. Methods:

  bridge_ping                      -> bridge state
  wb_execute   {code, args}        -> run IronPython in the Workbench journal namespace
  mech_execute {code, args, system, open_editor}
                                   -> run Python in Mechanical (Model.SendCommand), result via temp file
  bridge_stop                      -> stop listening

Running this file again stops the previous listener first, so it is safe to re-run.
"""

import base64
import json
import os
import sys
import tempfile
import time
import traceback

import clr
clr.AddReference("System")
import System
from System.Net import IPAddress
from System.Net.Sockets import TcpListener, SocketException
from System.Threading import Thread, ThreadStart, Monitor

try:
    from StringIO import StringIO
except ImportError:
    from io import StringIO

PORT = int(os.environ.get("CLAUDE_ANSYS_PORT", "48240"))
VERSION = "0.1.0"
LOG_PATH = os.path.join(tempfile.gettempdir(), "claude_ansys_bridge.log")
SLOT = "claude_ansys_bridge"          # AppDomain slot holding the running bridge
WB_GLOBALS = globals()                # journal namespace (GetAllSystems, Save, Parameters, ...)


def log(msg):
    try:
        with open(LOG_PATH, "a") as fh:
            fh.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def to_json(obj):
    return json.dumps(clean(obj))


def clean(o, depth=0):
    """Convert to plain JSON types (.NET Boolean/Double/collections confuse IronPython's json)."""
    if o is None:
        return None
    if depth > 12:
        return unicode(o)
    if isinstance(o, bool) or isinstance(o, System.Boolean):
        return True if o else False
    if isinstance(o, (int, long)):
        return int(o)
    if isinstance(o, float) or isinstance(o, System.Double) or isinstance(o, System.Single):
        f = float(o)
        return f if f == f and f not in (float("inf"), float("-inf")) else str(f)
    if isinstance(o, (str, unicode)):
        return o
    if isinstance(o, dict):
        return dict((unicode(k), clean(v, depth + 1)) for k, v in o.items())
    if isinstance(o, (list, tuple, set)):
        return [clean(v, depth + 1) for v in o]
    f = _fallback(o)
    return f if isinstance(f, (str, unicode)) else clean(f, depth + 1)


def _fallback(o):
    # .NET collections and other odd objects
    try:
        if isinstance(o, System.Collections.IEnumerable) and not isinstance(o, (str, unicode)):
            return [x for x in o]
    except Exception:
        pass
    try:
        return unicode(o)
    except Exception:
        return repr(o)


# --------------------------------------------------------------------------
# Workbench execution
# --------------------------------------------------------------------------

class Bridge(object):
    def __init__(self, port):
        self.port = port
        self.listener = None
        self.thread = None
        self.running = False
        self.started = time.time()
        self.requests = 0
        self.wb_lock = System.Object()     # one Workbench script at a time
        self.mech_lock = System.Object()   # one Mechanical call (or background job) at a time
        self.inflight = {}                 # request id -> (method, start time)
        self.ns = dict(WB_GLOBALS)         # persistent namespace for wb_execute
        self.jobs = {}
        self.job_seq = 0
        self.mech_opened = set()           # systems whose Mechanical editor this bridge has seen working

    # ---- lifecycle -------------------------------------------------------
    def start(self):
        self.listener = TcpListener(IPAddress.Loopback, self.port)
        self.listener.Start()
        self.running = True
        self.thread = Thread(ThreadStart(self._serve))
        self.thread.IsBackground = True
        self.thread.Name = "claude-ansys-bridge"
        self.thread.Start()
        log("listening on 127.0.0.1:%d (bridge object %x)" % (self.port, id(self)))

    def stop(self):
        self.running = False
        try:
            self.listener.Stop()
        except Exception as exc:
            log("listener.Stop failed: %s" % exc)
        log("stopped (bridge object %x)" % id(self))

    # ---- socket loop: one thread per connection --------------------------
    def _serve(self):
        while self.running:
            try:
                client = self.listener.AcceptTcpClient()
            except SocketException:
                break
            except Exception as exc:
                log("accept error: %s" % exc)
                continue
            t = Thread(ThreadStart(lambda c=client: self._client_thread(c)))
            t.IsBackground = True
            t.Start()

    def _client_thread(self, client):
        try:
            self._handle_client(client)
        except Exception:
            log("client error:\n" + traceback.format_exc())
        finally:
            try:
                client.Close()
            except Exception:
                pass

    def _handle_client(self, client):
        stream = client.GetStream()
        buf = bytearray()
        chunk = System.Array.CreateInstance(System.Byte, 65536)
        while True:
            n = stream.Read(chunk, 0, chunk.Length)
            if n <= 0:
                break
            for i in range(n):
                buf.append(chunk[i])
            if 10 in buf[-n:]:
                break
        line = bytes(buf).split(b"\n", 1)[0]
        if not line.strip():
            return
        req = json.loads(line.decode("utf-8"))
        reply = self.dispatch(req)
        data = System.Text.Encoding.UTF8.GetBytes(to_json(reply) + "\n")
        stream.Write(data, 0, data.Length)
        stream.Flush()

    def _locked(self, lock, what, timeout_s, fn):
        """Run fn() holding lock; if it stays taken for timeout_s, answer 'busy' instead of hanging."""
        if not Monitor.TryEnter(lock, int(max(1.0, timeout_s) * 1000)):
            return {"ok": False, "error": "%s is busy (%s); try again later or check ansys_ping"
                    % (what, self.describe_inflight())}
        try:
            return fn()
        finally:
            Monitor.Exit(lock)

    def describe_inflight(self):
        now = time.time()
        items = ["%s for %.0f s" % (m, now - t0) for m, t0 in self.inflight.values()]
        job = self.running_job()
        if job:
            items.append("job %d '%s' for %.0f s" % (job["id"], job["label"], now - job["started"]))
        return ", ".join(items) or "nothing in flight"

    def dispatch(self, req):
        method = req.get("method")
        self.requests += 1
        rid = self.requests
        t0 = time.time()
        wait = float(req.get("lock_timeout") or 20)
        self.inflight[rid] = (method, t0)
        try:
            if method == "bridge_ping":
                reply = {"ok": True, "result": self.info()}
            elif method == "wb_execute":
                reply = self._locked(self.wb_lock, "Workbench", wait,
                                     lambda: self.wb_execute(req.get("code", ""), req.get("args")))
            elif method == "mech_execute":
                reply = self._locked(self.mech_lock, "Mechanical", wait, lambda: self.mech_execute(req))
            elif method == "mech_start":
                reply = self.start_job(req)
            elif method == "job_status":
                reply = self.job_status(req.get("id"))
            elif method == "bridge_reload":
                # re-run the bridge file from disk; the new instance replaces this one
                self.stop()
                ns = dict(WB_GLOBALS)
                ns["__name__"] = "__main__"
                execfile(req["path"], ns)
                reply = {"ok": True, "result": "bridge reloaded from %s" % req["path"]}
            elif method == "bridge_stop":
                self.stop()
                reply = {"ok": True, "result": "bridge stopped"}
            else:
                reply = {"ok": False, "error": "unknown method %r" % method}
        except Exception as exc:
            reply = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc),
                     "traceback": traceback.format_exc()}
        finally:
            self.inflight.pop(rid, None)
        reply["elapsed_s"] = round(time.time() - t0, 3)
        log("%s %s %.2fs" % (method, "ok" if reply.get("ok") else "FAIL", reply["elapsed_s"]))
        return reply

    def info(self):
        return {"bridge_version": VERSION, "port": self.port,
                "uptime_s": round(time.time() - self.started),
                "requests": self.requests, "ironpython": sys.version.split("\n")[0],
                "log": LOG_PATH, "in_flight": self.describe_inflight(),
                "running_job": dict((k, v) for k, v in (self.running_job() or {}).items() if k != "reply") or None}

    # ---- wb_execute ------------------------------------------------------
    def wb_execute(self, code, args):
        ns = self.ns
        ns["ARGS"] = args or {}
        ns.pop("result", None)
        out = StringIO()
        old = sys.stdout
        sys.stdout = out
        try:
            exec(compile(code, "<claude>", "exec"), ns)
            ok, err, tb = True, None, None
        except Exception as exc:
            ok, err, tb = False, "%s: %s" % (type(exc).__name__, exc), traceback.format_exc()
        finally:
            sys.stdout = old
        reply = {"ok": ok, "result": ns.get("result"), "stdout": out.getvalue()}
        if not ok:
            reply.update(error=err, traceback=tb)
        try:
            reply["result"] = clean(reply["result"])
        except Exception:
            reply["result"] = repr(reply["result"])
        return reply

    # ---- background jobs (long Mechanical work such as solves) -------------
    def running_job(self):
        for j in self.jobs.values():
            if j["state"] == "running":
                return j
        return None

    def start_job(self, req):
        busy = self.running_job()
        if busy:
            return {"ok": False, "error": "background job %d (%s) still running" % (busy["id"], busy["label"])}
        self.job_seq += 1
        job = {"id": self.job_seq, "label": req.get("label") or "mech", "state": "running",
               "started": time.time(), "finished": None, "info": req.get("info"), "reply": None}
        self.jobs[job["id"]] = job

        def run():
            try:
                rep = self._locked(self.mech_lock, "Mechanical", 20, lambda: self.mech_execute(req))
            except Exception as exc:
                rep = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc),
                       "traceback": traceback.format_exc()}
            job["reply"] = rep
            job["finished"] = time.time()
            job["state"] = "done"
            log("job %d %s done ok=%s" % (job["id"], job["label"], rep.get("ok")))

        t = Thread(ThreadStart(run))
        t.IsBackground = True
        t.Start()
        return {"ok": True, "result": {"job": job["id"], "label": job["label"]}}

    def job_status(self, jid=None):
        if not self.jobs:
            return {"ok": False, "error": "no background job has been started"}
        job = self.jobs.get(int(jid)) if jid is not None else self.jobs[max(self.jobs)]
        if job is None:
            return {"ok": False, "error": "no job %r" % jid}
        out = dict(job)
        out["elapsed_s"] = round((job["finished"] or time.time()) - job["started"], 1)
        return {"ok": True, "result": out}

    # ---- mech_execute ----------------------------------------------------
    def find_model(self, system=None):
        """Return (system, Model container) for the named system, or the first one with a Model."""
        g = WB_GLOBALS
        found = []
        for s in g["GetAllSystems"]():
            names = (s.Name, s.DisplayText)
            if system and system not in names:
                continue
            try:
                found.append((s, s.GetContainer(ComponentName="Model")))
            except Exception:
                continue
        if not found:
            raise ValueError("no system with a Model cell%s" % (" named %r" % system if system else ""))
        return found[0]

    def mech_execute(self, req):
        sysobj, model = self.find_model(req.get("system"))
        key = sysobj.Name
        # Edit() opens Mechanical. Only call it when this bridge has not yet seen Mechanical working
        # for this system: calling it on every request is slow and can stall the Workbench handoff.
        if req.get("open_editor", True) and key not in self.mech_opened:
            model.Edit()
        try:
            reply = self._send(model, req)
        except Exception as exc:
            if key not in self.mech_opened or not req.get("open_editor", True):
                raise
            # Mechanical was probably closed by the user: reopen once and retry
            log("SendCommand failed (%s); reopening Mechanical for %s" % (exc, key))
            self.mech_opened.discard(key)
            model.Edit()
            reply = self._send(model, req)
        self.mech_opened.add(key)
        reply["system"] = key
        return reply

    def _send(self, model, req):
        outpath = os.path.join(tempfile.gettempdir(),
                               "claude_mech_%d_%d.json" % (os.getpid(), int(time.time() * 1000)))
        script = MECH_WRAPPER % {
            "code": base64.b64encode(req.get("code", "").encode("utf-8")).decode("ascii"),
            "args": base64.b64encode(to_json(req.get("args") or {}).encode("utf-8")).decode("ascii"),
            "out": outpath.replace("\\", "/"),
        }
        returned = model.SendCommand(Language="Python", Command=script)
        if not os.path.exists(outpath):
            return {"ok": False, "error": "Mechanical did not write a result (script may not have run)",
                    "send_command_returned": _fallback(returned)}
        with open(outpath, "rb") as fh:
            reply = json.loads(fh.read().decode("utf-8"))
        try:
            os.remove(outpath)
        except Exception:
            pass
        return reply


# Runs inside Mechanical (IronPython 2.7 or CPython 3). Keeps a namespace across calls on sys.
MECH_WRAPPER = r'''
import base64 as _cb, json as _cj, sys as _cs, traceback as _ct
try:
    from StringIO import StringIO as _CSIO
except ImportError:
    from io import StringIO as _CSIO
def _cfb(o):
    try:
        if hasattr(o, "__iter__") and not isinstance(o, (str, bytes)):
            return [x for x in o]
    except Exception:
        pass
    try:
        return str(o)
    except Exception:
        return repr(o)
def _ccl(o, d=0):
    if o is None or d > 12:
        return None if o is None else str(o)
    t = type(o).__name__
    if isinstance(o, bool) or t == "Boolean":
        return True if o else False
    if isinstance(o, int) or t in ("Int32", "Int64", "UInt32", "long"):
        return int(o)
    if isinstance(o, float) or t in ("Double", "Single"):
        f = float(o)
        return f if f == f and abs(f) != float("inf") else str(f)
    if isinstance(o, str) or t == "unicode":
        return o
    if isinstance(o, dict):
        return dict((str(k), _ccl(v, d + 1)) for k, v in o.items())
    if isinstance(o, (list, tuple, set)):
        return [_ccl(v, d + 1) for v in o]
    f = _cfb(o)
    return f if isinstance(f, str) else _ccl(f, d + 1)
_cns = getattr(_cs, "_claude_ns", None)
if _cns is None:
    _cns = {}
    _cs._claude_ns = _cns
for _ck, _cv in list(globals().items()):
    if not _ck.startswith("_c"):
        _cns[_ck] = _cv
_cns["ARGS"] = _cj.loads(_cb.b64decode("%(args)s").decode("utf-8"))
_cns.pop("result", None)
_cout = _CSIO()
_cold = _cs.stdout
_cs.stdout = _cout
try:
    exec(compile(_cb.b64decode("%(code)s").decode("utf-8"), "<claude-mechanical>", "exec"), _cns)
    _crep = {"ok": True}
except Exception as _ce:
    _crep = {"ok": False, "error": "%%s: %%s" %% (type(_ce).__name__, _ce),
             "traceback": "\n".join(l for l in _ct.format_exc().splitlines() if len(l) < 400)}
finally:
    _cs.stdout = _cold
_crep["stdout"] = _cout.getvalue()
_crep["result"] = _cns.get("result")
try:
    _ctext = _cj.dumps(_ccl(_crep))
except Exception as _ce:
    _crep["result"] = repr(_crep["result"])
    _ctext = _cj.dumps(_crep, default=_cfb)
with open("%(out)s", "wb") as _cf:
    _cf.write(_ctext.encode("utf-8"))
'''


# --------------------------------------------------------------------------
# start (stopping any previous instance first)
# --------------------------------------------------------------------------

def _start():
    domain = System.AppDomain.CurrentDomain
    old = domain.GetData(SLOT)
    if old is not None:
        try:
            old.stop()
        except Exception:
            pass
        domain.SetData(SLOT, None)
        time.sleep(0.3)
    b = Bridge(PORT)
    for attempt in range(20):
        try:
            b.start()
            break
        except Exception as exc:
            if attempt == 19:
                log("could not bind port %d: %s" % (PORT, exc))
                raise
            time.sleep(0.25)
    domain.SetData(SLOT, b)
    log("bridge object %x registered" % id(b))
    print("Claude bridge listening on 127.0.0.1:%d  (log: %s)" % (PORT, LOG_PATH))
    return b


_start()
