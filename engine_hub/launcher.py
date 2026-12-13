"""Starts and stops an engine for Engine Hub, with no typing for the user. Reusable module.

llama.cpp, Basalt and Ollama have their own code here; the other engines that can serve are described in serve_specs.py.
Engines with nothing to start get a plain reason from serve_specs.why_not(). The launcher only ever stops a process that IT started (it remembers the process id in
running.json); it never touches Strata or any other engine that was already running."""
import os, json, time, shutil, subprocess, urllib.request, urllib.error

NO_WINDOW = 0x08000000
DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "EngineHub")
import serve_specs
LAUNCHABLE = {"llama_cpp", "basalt", "ollama"} | set(serve_specs.SPECS)
OLLAMA_PORT = 11434
_LAST_ALIAS = {"v": ""}
_LAST_SPEC = {"v": {}}


def init(data_dir):
    global DATA
    DATA = data_dir
    os.makedirs(DATA, exist_ok=True)


def _state_file():
    return os.path.join(DATA, "running.json")


def can_launch(eid):
    return eid in LAUNCHABLE


def _basalt_dir():
    """Folder of the unpacked Basalt release (has bin\\basalt.exe and .venv), or None."""
    try:
        import core
        root = core.ENGINE_ROOT
    except Exception:
        root = os.environ.get("ENGINE_HUB_ROOT") or r"B:\B Drive\AI_Engines"
    base = os.path.join(root, "basalt")
    if not os.path.isdir(base):
        return None
    best = None
    for d in sorted(os.listdir(base)):
        p = os.path.join(base, d)
        if os.path.isfile(os.path.join(p, "bin", "basalt.exe")):
            best = p
    return best


def find_exe(eid):
    sp = {"koboldcpp": serve_specs.find_koboldcpp, "llamafile": serve_specs.find_llamafile, "llama_swap": serve_specs.find_llama_swap,
          "ik_llama_cpp": serve_specs.find_ik_server, "mistral_rs": serve_specs.find_mistralrs}.get(eid)
    if sp:
        return sp()
    if eid == "ollama":
        p = shutil.which("ollama")
        if p:
            return p
        cand = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        return cand if os.path.isfile(cand) else None
    if eid == "basalt":
        d = _basalt_dir()
        return os.path.join(d, "bin", "basalt.exe") if d else None
    if eid == "llama_cpp":
        p = shutil.which("llama-server")
        if p:
            return p
        base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
        if os.path.isdir(base):
            for d in os.listdir(base):
                if d.lower().startswith("ggml.llamacpp"):
                    cand = os.path.join(base, d, "llama-server.exe")
                    if os.path.isfile(cand):
                        return cand
    return None


def _basalt_command(cfg, hw, port):
    import sysinfo
    exe = find_exe("basalt")
    if not exe:
        raise RuntimeError("Basalt was not found. Download Basalt in the Hub first.")
    model = cfg.get("model") or ""
    if not model or not os.path.isfile(model) or not model.lower().endswith(".basalt"):
        raise RuntimeError("Pick a Basalt model file (a .basalt file) first.")
    bw = sysinfo.blackwell_cards(hw)
    if not bw:
        raise RuntimeError("Basalt needs an NVIDIA Blackwell card and none was found.")
    # the Blackwell card with the most free memory
    idx = max(bw, key=lambda t: t[1].get("free_gb") or 0)[0]
    root = os.path.dirname(os.path.dirname(exe))
    py = os.path.join(root, ".venv", "Scripts", "python.exe")
    if not os.path.isfile(py):
        raise RuntimeError("Basalt's Python environment is missing (folder .venv). Run: uv venv, then uv pip install -r requirements.txt")
    alias = os.path.splitext(os.path.basename(model))[0]
    _LAST_ALIAS["v"] = alias
    ctx = int(float(cfg.get("context_k_tokens") or 8) * 1024)
    conf = {"version": 2, "models": [{"model": model, "alias": alias, "gpu": idx, "kv": "int8", "max-context": ctx}],
            "server": {"host": "127.0.0.1", "port": int(port)}}
    os.makedirs(DATA, exist_ok=True)
    cpath = os.path.join(DATA, "basalt_config.json")
    with open(cpath, "w", encoding="utf-8") as f:
        json.dump(conf, f, indent=2)
    return [exe, "serve", "--config", cpath, "--python", py]


def _port_open(port):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
            return True
    except OSError:
        return False


def build_command(eid, cfg, hw, port=8080):
    """cfg is the resolved settings dict from optimizer.resolve. Returns the argument list, or None."""
    if eid == "basalt":
        return _basalt_command(cfg, hw, port)
    if eid in serve_specs.SPECS:
        spec = serve_specs.build(eid, cfg, hw, port)
        _LAST_SPEC["v"] = spec
        _LAST_ALIAS["v"] = spec.get("alias") or ""
        return spec["args"]
    if eid == "ollama":
        exe = find_exe("ollama")
        if not exe:
            raise RuntimeError("Ollama was not found. Install Ollama first.")
        if _port_open(OLLAMA_PORT):
            raise RuntimeError("Ollama is already running (not started by the Hub). Quit it from its tray icon, then press Start here.")
        return [exe, "serve"]
    if eid != "llama_cpp":
        return None
    exe = find_exe(eid)
    model = cfg.get("model") or ""
    if not exe:
        raise RuntimeError("llama-server was not found. Install llama.cpp first.")
    if not model or not os.path.isfile(model):
        raise RuntimeError("Pick a model file (a .gguf file) first.")
    args = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port),
            "-c", str(int(float(cfg.get("context_k_tokens") or 8) * 1024)),
            "-b", str(int(cfg.get("batch_size") or 512)), "-t", str(int(cfg.get("threads") or 8))]
    layers = cfg.get("gpu_layers")
    if layers == "all":
        args += ["-ngl", "999"]
    elif layers == "cpu":
        args += ["-ngl", "0"]
    if cfg.get("n_cpu_moe"):
        args += ["--n-cpu-moe", str(int(cfg["n_cpu_moe"]))]
    elif cfg.get("cpu_moe"):
        args += ["--cpu-moe"]
    if (hw or {}).get("gpus") and len(hw["gpus"]) > 1:
        if cfg.get("tensor_parallel"):
            args += ["--split-mode", "row"]
        elif cfg.get("pipeline_parallel"):
            args += ["--split-mode", "layer"]
    return args


def _read_state():
    try:
        with open(_state_file(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _alive(pid):
    try:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=10,
                           creationflags=NO_WINDOW)
        return str(pid) in r.stdout
    except Exception:
        return False


def status(eid=None):
    """{'running': bool, 'pid', 'engine', 'port', 'url'} for the engine this Hub started."""
    st = _read_state()
    if st.get("pid") and _alive(st["pid"]) and (eid is None or st.get("engine") == eid):
        return dict(st, running=True)
    try:
        import publish
        publish.mark_stopped_if_dead()
    except Exception:
        pass
    return {"running": False}


def start(eid, cfg, hw, port=8080):
    s = status()
    if s.get("running"):
        raise RuntimeError("An engine started by the Hub is already running. Stop it first.")
    if eid == "ollama":
        port = OLLAMA_PORT
    args = build_command(eid, cfg, hw, port)
    if args is None:
        raise RuntimeError("This engine has no one-click launcher yet.")
    logdir = os.path.join(DATA, "logs"); os.makedirs(logdir, exist_ok=True)
    logf = open(os.path.join(logdir, f"{eid}_server.log"), "ab")
    cwd = os.path.dirname(os.path.dirname(args[0])) if eid == "basalt" else None   # Basalt runs in its own folder
    env = dict(os.environ, OLLAMA_HOST=f"127.0.0.1:{port}") if eid == "ollama" else None
    spec = _LAST_SPEC["v"] if eid in serve_specs.SPECS else {}
    if spec:
        cwd = spec.get("cwd") or cwd
        env = dict(os.environ, **(spec.get("env") or {}))
    p = subprocess.Popen(args, stdout=logf, stderr=logf, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, cwd=cwd, env=env)
    st = {"pid": p.pid, "engine": eid, "port": port, "url": f"http://127.0.0.1:{port}", "started": time.time(),
          "alias": _LAST_ALIAS["v"] if (eid == "basalt" or spec) else ""}
    if spec:
        st["ready"] = spec.get("ready") or serve_specs.OPENAI_READY
        st["openai"] = spec.get("openai", True)
        if spec.get("stop_cmd"):
            st["stop_cmd"] = spec["stop_cmd"]   # engines inside WSL need this to end the program that runs there
    with open(_state_file(), "w", encoding="utf-8") as f:
        json.dump(st, f)
    try:
        import publish
        publish.write(st, cfg, hw, "starting")   # other programs read this file to find the running model
    except Exception:
        pass
    return st


def stop():
    """Stops only the process this Hub started. Returns True when something was stopped."""
    st = _read_state()
    pid = st.get("pid")
    if pid and _alive(pid):
        if st.get("stop_cmd"):
            try:
                subprocess.run(st["stop_cmd"], capture_output=True, timeout=30, creationflags=NO_WINDOW)
            except Exception:
                pass
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=20, creationflags=NO_WINDOW)
        with open(_state_file(), "w", encoding="utf-8") as f:
            json.dump({}, f)
        try:
            import publish
            publish.mark_stopped("stopped by the Hub")
        except Exception:
            pass
        return True
    try:
        import publish
        publish.mark_stopped_if_dead()
    except Exception:
        pass
    return False


def wait_ready(st, timeout=120):
    """Poll the server's health page until it answers, then publish it as running. Returns True/False."""
    ok = _wait_ready_inner(st, timeout)
    try:
        import publish
        publish.mark_ready() if ok else publish.mark_stopped_if_dead()
    except Exception:
        pass
    return ok


def _wait_ready_inner(st, timeout=120):
    """Poll the server's health page until it answers. Returns True/False."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            for path in (st.get("ready") or []):
                try:
                    with urllib.request.urlopen(st["url"] + path, timeout=3) as r:
                        if r.status == 200:
                            return True
                except Exception:
                    continue
            with urllib.request.urlopen(st["url"] + ("/api/version" if st.get("engine") == "ollama" else "/health"), timeout=3) as r:
                if r.status == 200:
                    if st.get("engine") == "basalt":   # Basalt answers early; "loaded" says the weights are ready
                        if json.loads(r.read().decode() or "{}").get("loaded"):
                            return True
                    else:
                        return True
        except Exception:
            pass
        if not _alive(st["pid"]):
            return False
        time.sleep(1.5)
    return False


def why_not(eid, runs=""):
    """Plain reason an engine cannot be started from the Hub, or None."""
    return serve_specs.why_not(eid, runs)


def speed_test(st, n_predict=64):
    """Ask the running server for a short answer and read its own timings.
    Returns {'tok_s', 'latency_ms'} or raises."""
    if st.get("engine") == "ollama":
        with urllib.request.urlopen(st["url"] + "/api/tags", timeout=10) as r:
            models = [m["name"] for m in json.loads(r.read().decode()).get("models", [])]
        if not models:
            raise RuntimeError("Ollama has no model yet. Pull one first (ollama pull <name>).")
        body = json.dumps({"model": models[0], "prompt": "Write a short paragraph about the sea, the waves and the wind.",
                           "stream": False, "options": {"num_predict": n_predict, "temperature": 0.2}}).encode()
        req = urllib.request.Request(st["url"] + "/api/generate", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            d = json.loads(r.read().decode())
        n, ns = int(d.get("eval_count") or 0), int(d.get("eval_duration") or 0)
        if n <= 0 or ns <= 0:
            raise RuntimeError("The server did not report a speed.")
        return {"tok_s": n / (ns / 1e9), "latency_ms": float(d.get("prompt_eval_duration") or 0) / 1e6}
    if st.get("engine") == "rai":   # RAI has its own small API and reports its own speed
        body = json.dumps({"messages": [{"role": "user", "content": "Write a short paragraph about the sea, the waves and the wind."}],
                           "max_tokens": n_predict}).encode()
        req = urllib.request.Request(st["url"] + "/api/chat", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.loads(r.read().decode())
        if float(d.get("tok_per_sec") or 0) <= 0:
            raise RuntimeError("The server did not report a speed.")
        return {"tok_s": float(d["tok_per_sec"]), "latency_ms": float(d.get("prefill_ms") or 0)}
    if st.get("engine") == "litgpt":   # LitGPT serves /predict and returns plain text, so tokens are estimated from the words
        body = json.dumps({"prompt": "Write a short paragraph about the sea, the waves and the wind.", "max_new_tokens": n_predict}).encode()
        req = urllib.request.Request(st["url"] + "/predict", data=body, headers={"Content-Type": "application/json"})
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.loads(r.read().decode())
        dt = max(time.time() - t0, 1e-3)
        words = len(str(d.get("output", "")).split())
        if words <= 0:
            raise RuntimeError("The server did not answer.")
        return {"tok_s": words * 1.3 / dt, "latency_ms": 0.0}
    if st.get("engine") == "basalt" or (st.get("openai") and st.get("engine") in serve_specs.SPECS):
        url = st["url"] + "/v1/chat/completions"
        if st.get("openai"):   # warm-up so engines that load the model on the first request (llama-swap) are not timed while loading
            warm = json.dumps({"model": st.get("alias") or "", "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 1}).encode()
            urllib.request.urlopen(urllib.request.Request(url, data=warm, headers={"Content-Type": "application/json"}), timeout=600).read()
        body = json.dumps({"model": st.get("alias") or "", "messages": [{"role": "user", "content": "Write a short paragraph about the sea, the waves and the wind."}],
                           "max_tokens": n_predict, "temperature": 0.2, **({} if st.get("engine") == "lmdeploy" else {"reasoning_effort": "none"})}).encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.loads(r.read().decode())
        dt = max(time.time() - t0, 1e-3)
        n = int((d.get("usage") or {}).get("completion_tokens") or 0)
        if n <= 0:
            raise RuntimeError("The server did not report a speed.")
        return {"tok_s": n / dt, "latency_ms": 0.0}
    body = json.dumps({"prompt": "Write a short paragraph about the sea, the waves and the wind.", "n_predict": n_predict,
                       "temperature": 0.2, "ignore_eos": True}).encode()
    req = urllib.request.Request(st["url"] + "/completion", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read().decode())
    t = d.get("timings") or {}
    tok_s = float(t.get("predicted_per_second") or 0)
    if tok_s <= 0:
        raise RuntimeError("The server did not report a speed.")
    return {"tok_s": tok_s, "latency_ms": float(t.get("prompt_ms") or 0)}
