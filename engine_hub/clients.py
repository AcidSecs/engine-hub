"""Registry of programs that can use the model Engine Hub is running. Reusable module (no Qt).

Saved in %APPDATA%\\EngineHub\\clients.json. Each program: id, name, launch (command list, or empty), url (its page, or empty),
handover (how to give it the address) and note. Hand-over types:
  json_config   set keys in a JSON file. "set" maps key -> text; {base_url} {model} {api_key} {host} {port} {state} are filled in.
  custom_node   copy a folder into another program's plugin folder (ComfyUI custom_nodes). Never deletes anything.
  text_file     write a small text file from a template
  none          nothing to write; the address is copied for the user
Files are written to a temporary name and then swapped in, so a crash never leaves a half-written file."""
import os, json, shutil, subprocess, socket, urllib.parse

import publish

import plat
from plat import NO_WINDOW
HERE = os.path.dirname(os.path.abspath(__file__))
PYW = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python", "Python312", "pythonw.exe")
if not os.path.isfile(PYW):
    PYW = plat.gui_python()      # another PC, Linux or macOS: use the Python that runs the Hub

DEFAULTS = [
    {"id": "modellab_recursive", "name": "Model Lab Recursive Learning", "builtin": True,
     "launch": [PYW, r"S:\S Drive\ModelLab_Recursive\ModelLab_Recursive.pyw"], "cwd": r"S:\S Drive\ModelLab_Recursive",
     "url": "http://127.0.0.1:8787",
     "handover": {"type": "json_config", "path": r"S:\S Drive\ModelLab_Recursive\config.json", "set": {"model_source": "engine_hub"}},
     "note": "The lab reads Engine Hub's published file by itself. This switches its Model source to Engine Hub and opens the lab."},
    {"id": "comfyui", "name": "ComfyUI", "builtin": True,
     "launch": [*plat.wsl_prefix("Ubuntu", None, "--"), "bash", "-lc",
                "export CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=1; cd '/mnt/b/B Drive/VHDX_Extras/ComfyUI' && ./venv/bin/python main.py --listen 127.0.0.1"],
     "url": "http://127.0.0.1:8188",
     "handover": {"type": "custom_node", "src": os.path.join(os.path.dirname(HERE), "clients", "comfyui_node"),
                  "dest": r"B:\B Drive\VHDX_Extras\ComfyUI\custom_nodes\engine_hub_llm"},
     "note": "Installs two ComfyUI nodes (Engine Hub chat, Engine Hub: what is running) that read the published file. Restart ComfyUI once to load them."},
]


def _file():
    import launcher
    return os.path.join(launcher.DATA, "clients.json")


def load():
    saved = []
    try:
        with open(_file(), "r", encoding="utf-8") as f:
            saved = json.load(f)
    except Exception:
        pass
    ids = {c["id"] for c in saved}
    return [dict(c) for c in DEFAULTS if c["id"] not in ids] + saved


def save_custom(c):
    """Add or replace a user program. Required: name. Optional: launch (list or text), url, handover."""
    try:
        with open(_file(), "r", encoding="utf-8") as f:
            saved = json.load(f)
    except Exception:
        saved = []
    c = dict(c)
    c.setdefault("id", "user_" + "".join(ch for ch in c["name"].lower() if ch.isalnum())[:24])
    if isinstance(c.get("launch"), str):
        c["launch"] = [c["launch"]] if c["launch"].strip() else []
    c.setdefault("handover", {"type": "none"})
    saved = [s for s in saved if s["id"] != c["id"]] + [c]
    os.makedirs(os.path.dirname(_file()), exist_ok=True)
    tmp = _file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(saved, f, indent=2)
    os.replace(tmp, _file())
    return c


def _fill(text, d):
    vals = {"base_url": d.get("base_url", ""), "model": d.get("model_name", ""), "api_key": d.get("api_key", ""),
            "host": d.get("host", ""), "port": str(d.get("port", "")), "state": d.get("state", "")}
    out = str(text)
    for k, v in vals.items():
        out = out.replace("{" + k + "}", v)
    return out


def handover(c, d=None):
    """Give program c the address. Returns (ok, plain message)."""
    d = d or publish.read()
    if d.get("state") != "running":
        return False, "No model is running right now, so there is nothing to hand over."
    h = c.get("handover") or {"type": "none"}
    t = h.get("type", "none")
    try:
        if t == "json_config":
            p = h["path"]
            with open(p, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            for k, v in (h.get("set") or {}).items():
                cfg[k] = _fill(v, d) if isinstance(v, str) else v
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
            os.replace(tmp, p)
            return True, "Wrote %s into %s." % (", ".join((h.get("set") or {}).keys()), p)
        if t == "custom_node":
            dest = h["dest"]
            if not os.path.isdir(os.path.dirname(dest)):
                return False, "The plugin folder %s was not found, so nothing was installed." % os.path.dirname(dest)
            shutil.copytree(h["src"], dest, dirs_exist_ok=True)
            return True, "Installed the Engine Hub nodes into %s. Restart %s once so it loads them." % (dest, c["name"])
        if t == "text_file":
            p = h["path"]
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(_fill(h.get("template", "{base_url}\n"), d))
            os.replace(tmp, p)
            return True, "Wrote %s." % p
        return True, "Nothing to write for %s. Use this address: %s (model %s)." % (c["name"], d.get("base_url"), d.get("model_name"))
    except Exception as e:
        return False, "Could not hand the address to %s: %s" % (c["name"], e)


def _port_open(url):
    try:
        u = urllib.parse.urlparse(url)
        with socket.create_connection((u.hostname, u.port or 80), timeout=1):
            return True
    except Exception:
        return False


def launch(c):
    """Start the program hidden if its page is not already answering. Returns (ok, message)."""
    if c.get("url") and _port_open(c["url"]):
        return True, "%s is already running." % c["name"]
    cmd = c.get("launch") or []
    if not cmd:
        return False, "No launch command is saved for %s. Open it yourself." % c["name"]
    try:
        subprocess.Popen(cmd, cwd=c.get("cwd") or None, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return True, "Started %s." % c["name"]
    except Exception as e:
        return False, "Could not start %s: %s" % (c["name"], e)


def use(c):
    """Hand over, then launch. Returns (ok, message)."""
    ok, m1 = handover(c)
    if not ok:
        return False, m1
    ok2, m2 = launch(c)
    return ok2, m1 + " " + m2
