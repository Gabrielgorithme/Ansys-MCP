# -*- coding: utf-8 -*-
"""
Installer for the Ansys Workbench MCP bridge (Windows). Run with the Python that Claude
should use for the MCP server:

    python install.py

1. Adds an "ansys" entry to Claude Desktop's claude_desktop_config.json
   (a timestamped backup is written first). Existing entries are untouched.
2. Creates a desktop shortcut "Ansys Workbench + Claude" that starts Workbench with the
   bridge already running (RunWB2 -I -R claude_wb_bridge.py).
"""

import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "ansys_mcp_server.py")
BRIDGE = os.path.join(HERE, "workbench_bridge", "claude_wb_bridge.py")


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


def register():
    entry = {"command": sys.executable, "args": [SERVER]}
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
        cfg.setdefault("mcpServers", {})["ansys"] = entry
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        print("Registered 'ansys' MCP server in", path)
    print("  command:", entry["command"])
    print("  args:   ", entry["args"][0])


def find_runwb2():
    """Newest Workbench: AWP_ROOTxxx env vars first, then the usual install folders."""
    roots = []
    for k, v in os.environ.items():
        if k.upper().startswith("AWP_ROOT") and k[8:].isdigit():
            roots.append((int(k[8:]), v))
    for base in (r"C:\Program Files\ANSYS Inc", r"C:\Program Files\ANSYS Inc\ANSYS Student"):
        for d in glob.glob(os.path.join(base, "v[0-9][0-9][0-9]")):
            roots.append((int(os.path.basename(d)[1:]), d))
    for _, root in sorted(roots, reverse=True):
        exe = os.path.join(root, "Framework", "bin", "Win64", "RunWB2.exe")
        if os.path.exists(exe):
            return exe
    return None


def shortcut():
    exe = find_runwb2()
    if not exe:
        print("RunWB2.exe not found; skipped the desktop shortcut. Start the bridge from "
              "File > Scripting > Run Script File instead.")
        return
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    try:  # OneDrive-redirected desktops
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command",
                                       "[Environment]::GetFolderPath('Desktop')"], text=True).strip()
        if out:
            desktop = out
    except Exception:
        pass
    lnk = os.path.join(desktop, "Ansys Workbench + Claude.lnk")
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
          "$s.TargetPath = '{exe}';"
          "$s.Arguments = '-I -R \"{bridge}\"';"
          "$s.WorkingDirectory = '{wd}';"
          "$s.IconLocation = '{icon},0';"
          "$s.Description = 'Ansys Workbench with the Claude MCP bridge';"
          "$s.Save()").format(lnk=lnk.replace("'", "''"), exe=exe, bridge=BRIDGE,
                              wd=os.path.expanduser("~"),
                              icon=os.path.join(os.path.dirname(exe), "AnsysFWW.exe"))
    subprocess.check_call(["powershell", "-NoProfile", "-Command", ps])
    print("Shortcut:", lnk)
    print("  ", exe, "-I -R", BRIDGE)


if __name__ == "__main__":
    if sys.version_info < (3, 8):
        sys.exit("Python 3.8+ required")
    register()
    shortcut()
    print("\nNext: fully quit Claude Desktop (tray icon > Quit) and reopen it. Then open Workbench with the "
          "'Ansys Workbench + Claude' shortcut, or in an open Workbench run "
          "File > Scripting > Run Script File > " + BRIDGE)
