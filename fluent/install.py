# -*- coding: utf-8 -*-
"""
Installer for the Fluent MCP server (Windows). Run with any Python 3.8+:

    python install.py

Adds a "fluent" entry to Claude Desktop's claude_desktop_config.json (a timestamped backup is
written first; other entries are untouched). The entry runs fluent_mcp_server.py with the Python
that ships with the newest Ansys install found, because that Python already has PyFluent, grpc
and numpy next to it: nothing is downloaded.
"""

import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "fluent_mcp_server.py")


def ansys_python():
    roots = []
    for k, v in os.environ.items():
        if k.upper().startswith("AWP_ROOT") and k[8:].isdigit():
            roots.append((int(k[8:]), v))
    for base in (r"C:\Program Files\ANSYS Inc", r"C:\Program Files\ANSYS Inc\ANSYS Student"):
        for d in glob.glob(os.path.join(base, "v[0-9][0-9][0-9]")):
            roots.append((int(os.path.basename(d)[1:]), d))
    for _, root in sorted(roots, reverse=True):
        rel = os.path.join(root, "commonfiles", "CPython", "3_10", "winx64", "Release")
        exe = os.path.join(rel, "python", "python.exe")
        if os.path.exists(exe) and os.path.isdir(os.path.join(rel, "Ansys", "PyFluentCore")):
            return exe
    return None


def config_paths():
    appdata = os.environ.get("APPDATA", "")
    local = os.environ.get("LOCALAPPDATA", "")
    # Current Claude Desktop keeps its live config in %LOCALAPPDATA%\Claude-Data\<id>\; older builds
    # (and the Store build) used the Roaming / Packages paths. Write every one that exists.
    candidates = glob.glob(os.path.join(local, "Claude-Data", "*", "claude_desktop_config.json"))
    candidates += [os.path.join(appdata, "Claude", "claude_desktop_config.json")]
    candidates += glob.glob(os.path.join(local, "Packages", "Claude_*", "LocalCache", "Roaming",
                                         "Claude", "claude_desktop_config.json"))
    return [p for p in candidates if os.path.exists(p)] or [os.path.join(appdata, "Claude", "claude_desktop_config.json")]


def register(python):
    entry = {"command": python, "args": [SERVER]}
    for path in config_paths():
        cfg = {}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
            cfg = json.loads(text) if text.strip() else {}
            backup = path + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
            with open(backup, "w", encoding="utf-8") as fh:
                fh.write(text)
            print("Backup:", backup)
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        cfg.setdefault("mcpServers", {})["fluent"] = entry
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        print("Registered 'fluent' MCP server in", path)
    print("  command:", entry["command"])
    print("  args:   ", entry["args"][0])


if __name__ == "__main__":
    py = ansys_python()
    if not py:
        sys.exit("No Ansys install with commonfiles\\CPython\\3_10 and PyFluentCore found.")
    register(py)
    print("\nNext: fully quit Claude Desktop (tray icon > Quit) and reopen it, then ask Claude for fluent_status.")
