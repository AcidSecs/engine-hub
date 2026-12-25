"""Publishes what Engine Hub is running, so any program can read it. Reusable module (no Qt).

File: running_engine.json next to active_engine.json (folder %APPDATA%\\EngineHub).
It is written when an engine starts, marked "running" when the health check passes, and marked "stopped" when the engine
stops or dies. Local only: host is 127.0.0.1. Fields:
  state            starting | running | stopped
  engine, engine_name, model_name, model_path
  host, port, base_url (OpenAI style, ends with /v1), openai_compatible, api_key
  gpus             cards the engine is set to use (empty = CPU only); gpus_note says how sure that is
  started_at, ready_at, stopped_at (ISO local time), pid, updated_at
Other programs only need: read the file, check state == "running", use base_url, model_name, api_key."""
import os, json, time, datetime, urllib.request

NAME = "running_engine.json"
DEAD = "the engine process is no longer running"


def _data_dir():
    try:
        import launcher
        return launcher.DATA
    except Exception:
        import plat
        return plat.data_dir()


def _private(p):
    """The file can hold the engine's key, so only the person's own account may read it."""
    try:
        import plat
        plat.make_private(p)
    except Exception:
        pass


def path():
    return os.path.join(_data_dir(), NAME)


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def read():
    try:
        with open(path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write(d):
    os.makedirs(_data_dir(), exist_ok=True)
    d["updated_at"] = _now()
    tmp = path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, path())
    _private(path())
    # A second copy next to the Hub program, because programs inside WSL (ComfyUI) cannot always see the AppData folder.
    try:
        mdir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "published")
        os.makedirs(mdir, exist_ok=True)
        with open(os.path.join(mdir, NAME), "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
        _private(os.path.join(mdir, NAME))
    except Exception:
        pass
    return d


def _model_name(st, cfg):
    if st.get("alias"):
        return st["alias"]
    if st.get("engine") == "ollama":
        try:
            with urllib.request.urlopen(st["url"] + "/api/tags", timeout=3) as r:
                ms = [m["name"] for m in json.loads(r.read().decode()).get("models", [])]
            if ms:
                return ms[0]
        except Exception:
            pass
        return ""
    m = (cfg or {}).get("model") or ""
    return os.path.splitext(os.path.basename(m))[0] if m else ""


def _gpus(cfg, hw):
    gp = (hw or {}).get("gpus") or []
    names = []
    for i, g in enumerate(gp):
        names.append(("%s (card %s)" % (g.get("name", "GPU"), g.get("index", i))) if isinstance(g, dict) else str(g))
    if (cfg or {}).get("gpu_layers") == "cpu":
        return [], "CPU only (no layers on a graphics card)"
    return names, "all cards the engine can see; the Hub does not pin cards for this engine unless its start command says so"


def write(st, cfg=None, hw=None, state="starting"):
    """Called when an engine starts. st is the launcher's running.json content."""
    port = int(st.get("port") or 0)
    gpus, note = _gpus(cfg, hw)
    d = {"state": state, "engine": st.get("engine", ""), "engine_name": st.get("engine", ""),
         "model_name": _model_name(st, cfg), "model_path": (cfg or {}).get("model") or "",
         "host": "127.0.0.1", "port": port, "base_url": "http://127.0.0.1:%d/v1" % port,
         "openai_compatible": bool(st.get("openai", True)) and st.get("engine") not in ("rai", "litgpt"),
         "api_key": st.get("api_key") or "", "gpus": gpus, "gpus_note": note,
         "started_at": datetime.datetime.fromtimestamp(float(st.get("started") or time.time())).isoformat(timespec="seconds"),
         "ready_at": "", "stopped_at": "", "pid": st.get("pid"), "hub_page": st.get("url", "")}
    try:
        import core
        d["engine_name"] = core.BY_ID[st["engine"]]["name"]
    except Exception:
        pass
    return _write(d)


def mark_ready():
    d = read()
    wrong = d.get("stop_reason") == DEAD      # it answers, so it is not dead, whatever was written a moment ago
    if d and (d.get("state") != "stopped" or wrong):
        if wrong:
            d.pop("stop_reason", None); d["stopped_at"] = ""
        d["state"] = "running"; d["ready_at"] = _now()
        if not d.get("model_name"):
            d["model_name"] = _model_name({"engine": d.get("engine"), "url": d.get("hub_page", "")}, {"model": d.get("model_path")})
        _write(d)


def mark_stopped(reason="stopped by the Hub"):
    d = read()
    if d and d.get("state") != "stopped":
        d["state"] = "stopped"; d["stopped_at"] = _now(); d["stop_reason"] = reason
        _write(d)


def mark_stopped_if_dead():
    """Called when the launcher sees the process is gone: an engine that crashed must not stay 'running'."""
    d = read()
    if d and d.get("state") in ("starting", "running"):
        try:      # look once more: the engine may have been started between the caller's look and now
            import launcher
            st = launcher._read_state()
            if launcher._running(st) and st.get("pid") == d.get("pid") or d.get("pid") and launcher._alive(d["pid"], st.get("program", "")):
                return
        except Exception:
            pass
        mark_stopped(DEAD)
