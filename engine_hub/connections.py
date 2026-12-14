"""Connections: the two switches that tie Engine Hub to other programs. Reusable module (no Qt, no Engine Hub code).

1. Model Lab Recursive Learning: "Use with Engine Hub" / "Do not use with Engine Hub".
   On  = the lab's config.json says model_source "engine_hub" (the lab then uses the model Engine Hub is running).
   Off = model_source "own_ollama" (the lab starts and uses its own model server, as before).
   If the lab is open right now, its own web call is used too, so the change takes effect without a restart.
2. ComfyUI: "No ComfyUI" / "Automated ComfyUI" / "Regular ComfyUI".
   none = Engine Hub does not touch ComfyUI (and stops only what it started itself);
   regular = ComfyUI (port 8188) is started hidden if needed;
   automated = ComfyUI plus the Automated ComfyUI helper page (port 8790) are started hidden if needed.
Only programs started here are ever stopped here. Nothing is deleted. The choices are kept in %APPDATA%\\EngineHub\\connections.json."""
import json, os, re, socket, subprocess, sys, time, urllib.request, urllib.error

NO_WINDOW = 0x08000000
DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "EngineHub")
FILE = os.path.join(DATA, "connections.json")

LAB_DIR = r"S:\S Drive\ModelLab_Recursive"
LAB_CONFIG = os.path.join(LAB_DIR, "config.json")
LAB_PORT = 8787
AUTO_DIR = r"S:\S Drive\AutomatedComfyUI"
AUTO_PORT = 8790
COMFY_PORT = 8188
COMFY_DIR_WSL = "/mnt/b/B Drive/VHDX_Extras/ComfyUI"
COMFY_OUT_DIRS = [os.path.join(AUTO_DIR, "outputs"), r"B:\B Drive\VHDX_Extras\ComfyUI\output"]
PYW = r"C:\Users\soroo\AppData\Local\Programs\Python\Python312\pythonw.exe"
MODES = ("none", "automated", "regular")
MODE_WORDS = {"none": "No ComfyUI", "automated": "Automated ComfyUI", "regular": "Regular ComfyUI"}


# ---------------------------------------------------------------- small helpers
def _load():
    try:
        with open(FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    d.setdefault("comfy_mode", "none")
    d.setdefault("started", {})          # what this module started: {"comfy": pid, "auto": pid}
    return d


def _save(d):
    os.makedirs(DATA, exist_ok=True)
    tmp = FILE + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, FILE)


def port_open(port, host="127.0.0.1", timeout=0.4):
    s = socket.socket(); s.settimeout(timeout)
    try:
        s.connect((host, port)); return True
    except Exception:
        return False
    finally:
        s.close()


def _http_json(url, data=None, timeout=4):
    req = urllib.request.Request(url, data=(json.dumps(data).encode() if data is not None else None),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def _pid_alive(pid):
    if not pid:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % int(pid), "/NH"], capture_output=True, text=True, creationflags=NO_WINDOW, timeout=10).stdout
        return str(int(pid)) in out
    except Exception:
        return False


# ---------------------------------------------------------------- 1. Model Lab Recursive Learning
def lab_installed():
    return os.path.isfile(LAB_CONFIG)


def lab_source():
    """'engine_hub' or 'own_ollama'. Two-way: when the lab is open its own answer wins (so a change made inside the lab shows up here),
    otherwise the lab's config file is read."""
    if port_open(LAB_PORT):
        try:
            v = str(_http_json("http://127.0.0.1:%d/api/model_source" % LAB_PORT, timeout=3).get("source", "")).lower()
            if v in ("engine_hub", "own_ollama"):
                return v
        except Exception:
            pass
    try:
        with open(LAB_CONFIG, "r", encoding="utf-8") as f:
            v = str(json.load(f).get("model_source", "own_ollama")).lower()
    except Exception:
        v = "own_ollama"
    return "engine_hub" if v == "engine_hub" else "own_ollama"


def lab_state():
    return {"installed": lab_installed(), "use_hub": lab_source() == "engine_hub", "open_now": port_open(LAB_PORT)}


def set_lab_use_hub(on):
    """Switch the lab. Returns plain words describing what happened."""
    want = "engine_hub" if on else "own_ollama"
    if not lab_installed():
        return "Model Lab Recursive Learning was not found, so there is nothing to switch."
    notes = []
    if port_open(LAB_PORT):
        try:
            _http_json("http://127.0.0.1:%d/api/model_source" % LAB_PORT, {"source": want}, timeout=6)
            notes.append("The open lab was told.")
        except Exception as ex:
            notes.append("The open lab did not answer (%s); its settings file was changed instead." % ex)
    with open(LAB_CONFIG, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    if cfg.get("model_source") != want:
        cfg["model_source"] = want
        tmp = LAB_CONFIG + ".hubnew"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, LAB_CONFIG)
    if on:
        notes.append(lab_open_both())
    return ("Model Lab Recursive Learning now uses the model that Engine Hub is running." if on
            else "Model Lab Recursive Learning now uses its own model server again.") + (" " + " ".join(notes) if notes else "")


def lab_open_both():
    """'Use with Engine Hub' opens both programs: Engine Hub is the window you are in; the lab is started if it is not open (only this lab,
    never the old Model Lab) and its page is opened in the browser."""
    exe = os.path.join(LAB_DIR, "ModelLabRecursive.exe")
    started = False
    if not port_open(LAB_PORT):
        if not os.path.isfile(exe):
            return "The lab program was not found, so it could not be opened."
        subprocess.Popen([exe], cwd=LAB_DIR, creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        started = True
        for _ in range(40):
            if port_open(LAB_PORT):
                break
            time.sleep(0.5)
    if not port_open(LAB_PORT):
        return "The lab is starting; open it from its own icon if its page does not appear."
    try:
        os.startfile("http://127.0.0.1:%d" % LAB_PORT)
    except Exception:
        pass
    return "The lab was started and its page opened." if started else "The lab's page was opened."


# ---------------------------------------------------------------- 2. ComfyUI
def comfy_mode():
    m = _load().get("comfy_mode", "none")
    return m if m in MODES else "none"


def comfy_gpu_index():
    """The card the user's own Start_ComfyUI_Pinned.bat pins ComfyUI to (default 1)."""
    try:
        with open(os.path.join(AUTO_DIR, "Start_ComfyUI_Pinned.bat"), "r", encoding="utf-8", errors="replace") as f:
            m = re.search(r"CUDA_VISIBLE_DEVICES=(\d+)", f.read())
            if m:
                return int(m.group(1))
    except Exception:
        pass
    return 1


def comfy_state():
    d = _load()
    return {"mode": comfy_mode(), "mode_words": MODE_WORDS[comfy_mode()], "comfy_up": port_open(COMFY_PORT), "auto_up": port_open(AUTO_PORT),
            "comfy_installed": os.path.isdir(r"B:\B Drive\VHDX_Extras\ComfyUI"), "auto_installed": os.path.isfile(os.path.join(AUTO_DIR, "app.py")),
            "started_here": {k: _pid_alive(v) for k, v in d.get("started", {}).items()}, "gpu": comfy_gpu_index()}


def _start_comfy(d):
    if port_open(COMFY_PORT):
        return "ComfyUI is already running."
    cmd = ["wsl.exe", "-d", "Ubuntu", "-u", "soroosh82", "--", "bash", "-lc",
           "export CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=%d; cd '%s' && ./venv/bin/python main.py --listen 127.0.0.1" % (comfy_gpu_index(), COMFY_DIR_WSL)]
    p = subprocess.Popen(cmd, creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    d.setdefault("started", {})["comfy"] = p.pid
    return "ComfyUI is starting (it can take a few minutes on this PC)."


def _start_auto(d):
    if port_open(AUTO_PORT):
        return "Automated ComfyUI is already running."
    if not os.path.isfile(os.path.join(AUTO_DIR, "app.py")):
        return "Automated ComfyUI was not found."
    py = PYW if os.path.isfile(PYW) else sys.executable.replace("python.exe", "pythonw.exe")
    p = subprocess.Popen([py, "app.py"], cwd=AUTO_DIR, creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    d.setdefault("started", {})["auto"] = p.pid
    return "Automated ComfyUI is starting."


def _stop_started(d, key):
    pid = d.get("started", {}).get(key)
    if pid and _pid_alive(pid):
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW, timeout=20)
        if key == "comfy":      # the ComfyUI python inside WSL, only because we started it
            subprocess.run(["wsl.exe", "-d", "Ubuntu", "--exec", "/bin/bash", "-c", "pkill -f 'main.py --listen 127.0.0.1' || true"],
                           capture_output=True, creationflags=NO_WINDOW, timeout=30)
        d["started"].pop(key, None)
        return True
    d.get("started", {}).pop(key, None)
    return False


def set_comfy_mode(mode, start=True):
    """Remember the mode and (by default) start or stop what it needs. Returns plain words."""
    if mode not in MODES:
        raise ValueError("mode must be one of %s" % ", ".join(MODES))
    d = _load(); d["comfy_mode"] = mode; notes = []
    if start:
        if mode == "none":
            for key, name in (("auto", "Automated ComfyUI"), ("comfy", "ComfyUI")):
                if _stop_started(d, key):
                    notes.append("Stopped %s (Engine Hub had started it)." % name)
            time.sleep(2)
            if port_open(COMFY_PORT) or port_open(AUTO_PORT):
                notes.append("A ComfyUI that you started yourself was left running.")
        elif mode == "regular":
            notes.append(_start_comfy(d))
            if _stop_started(d, "auto"):
                notes.append("Stopped the Automated ComfyUI helper.")
        else:
            notes.append(_start_comfy(d)); notes.append(_start_auto(d))
    _save(d)
    return ("%s selected. " % MODE_WORDS[mode]) + " ".join(notes)


def comfy_url():
    """Web page of the chosen mode, or '' for none."""
    m = comfy_mode()
    return {"automated": "http://127.0.0.1:%d" % AUTO_PORT, "regular": "http://127.0.0.1:%d" % COMFY_PORT}.get(m, "")


if __name__ == "__main__":
    print(json.dumps({"lab": lab_state(), "comfy": comfy_state()}, indent=2))
