"""Starts and stops an engine for Engine Hub, with no typing for the user. Reusable module.

llama.cpp, Basalt and Ollama have their own code here; the other engines that can serve are described in serve_specs.py.
Engines with nothing to start get a plain reason from serve_specs.why_not(). The launcher only ever stops a process that IT started (it remembers the process id in
running.json); it never touches Strata or any other engine that was already running."""
import os, re, json, time, subprocess, urllib.request, urllib.error, threading, secrets, socket

from plat import NO_WINDOW
import plat
DATA = plat.data_dir()
import serve_specs, ready_engines, new_model_engines
LAUNCHABLE = {"llama_cpp", "basalt", "ollama"} | set(serve_specs.SPECS)
OLLAMA_PORT = 11434
DOOR = True      # engines run behind the front door (front_door.py), so that programs that talk to them directly are protected too. The Hub sets this from its settings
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
        root = plat.default_engine_root()
    base = os.path.join(root, "basalt")
    if not os.path.isdir(base):
        return None
    best = None
    for d in sorted(os.listdir(base)):
        p = os.path.join(base, d)
        if os.path.isfile(os.path.join(p, "bin", plat.exe("basalt"))):
            best = p
    return best


def find_exe(eid):
    sp = {"koboldcpp": serve_specs.find_koboldcpp, "llamafile": serve_specs.find_llamafile, "llama_swap": serve_specs.find_llama_swap,
          "ik_llama_cpp": serve_specs.find_ik_server, "mistral_rs": serve_specs.find_mistralrs}.get(eid)
    if sp:
        return sp()
    if eid in ("ollama", "llama_cpp", "strata"):
        return ready_engines.find(eid)
    if eid in ready_engines.FILES:
        return ready_engines.hub_program(eid) or serve_specs._find(eid, [plat.exe(ready_engines.PROGRAM[eid])])
    if eid == "basalt":
        d = _basalt_dir()
        return os.path.join(d, "bin", plat.exe("basalt")) if d else None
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
    py = plat.venv_python(root)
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


def _taken(port):
    """True when a program answers at this port, or holds it without answering."""
    if _port_open(port):
        return True
    with socket.socket() as s:
        if not plat.IS_WIN:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)      # a port that was closed a moment ago counts as free
        try:
            s.bind(("127.0.0.1", int(port)))
        except OSError:
            return True
    return False


def _free_port():
    """A port on this computer that nobody uses, picked by the system."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _lock(eid, key, args):
    """(more arguments, more environment) that make this engine ask for the key. The key goes through the environment, not the command line, because every program can read command lines.
    An engine that knows no key is only hidden behind a random port."""
    if eid in ("llama_cpp", "llamafile", "ik_llama_cpp", "bitnet_cpp", "llama_swap") or eid in new_model_engines.BY_ID:      # llama-swap hands it on to the llama.cpp that it starts
        return [], {"LLAMA_API_KEY": key}
    if eid == "vllm":      # in WSL: WSLENV hands the variable over
        old = os.environ.get("WSLENV", "")
        return [], dict({"VLLM_API_KEY": key}, **({"WSLENV": (old + ":" if old else "") + "VLLM_API_KEY/u"} if plat.IS_WIN else {}))
    if eid == "strata" and "--no-api-key" in args:
        args[args.index("--no-api-key"):args.index("--no-api-key") + 1] = ["--api-key-env", "ENGINE_HUB_KEY"]
        return [], {"ENGINE_HUB_KEY": key}
    return [], {}


def _ask(st, path, data=None, timeout=5):
    """A request to the engine itself, behind the door."""
    h = {"Content-Type": "application/json"} if data is not None else {}
    if st.get("inner_key"):
        h["Authorization"] = "Bearer " + st["inner_key"]
    return urllib.request.urlopen(urllib.request.Request((st.get("inner_url") or st["url"]) + path, data=data, headers=h), timeout=timeout)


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
            raise RuntimeError("Ollama was not found. Press Download for Ollama in the Hub first.")
        if _port_open(OLLAMA_PORT):
            raise RuntimeError("Ollama is already running (not started by the Hub). Quit it from its tray icon, then press Start here.")
        return [exe, "serve"]
    if eid != "llama_cpp":
        return None
    exe = find_exe(eid)
    model = cfg.get("model") or ""
    if not exe:
        raise RuntimeError("llama-server was not found. Press Download for llama.cpp in the Hub first.")
    if not model or not os.path.isfile(model):
        raise RuntimeError("Pick a model file (a .gguf file) first.")
    args = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port),
            "-c", str(int(float(cfg.get("context_k_tokens") or 8) * 1024)),
            "-b", str(int(cfg.get("batch_size") or 512)), "-t", str(int(cfg.get("threads") or 8))]
    if _knows(exe, "--cors-origins"):      # its default lets any web page that is open in a browser read the answers
        args += ["--cors-origins", "http://127.0.0.1:%s,http://localhost:%s" % (port, port)]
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


_HELP = {}


def _knows(exe, option):
    """Does this version of the program have that option?"""
    if exe not in _HELP:
        try:
            r = subprocess.run([exe, "--help"], capture_output=True, text=True, errors="replace", timeout=30, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
            _HELP[exe] = r.stdout + r.stderr
        except (OSError, subprocess.SubprocessError):
            _HELP[exe] = ""
    return option in _HELP[exe]


def _read_state():
    """What the Hub started. A file that is being written in this very moment is read again: taking it for "nothing runs" would tell every program that the engine has stopped."""
    for i in range(20):
        try:
            with open(_state_file(), "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            time.sleep(0.02)
    return {}


def _write_state(st):
    """Written beside it and then swapped in, so nobody ever sees half a file."""
    tmp = "%s.%d.tmp" % (_state_file(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    plat.make_private(tmp)
    for i in range(50):
        try:
            os.replace(tmp, _state_file())
            return
        except PermissionError:      # Windows: somebody is reading it right now
            time.sleep(0.02)
    os.replace(tmp, _state_file())


_PROC = {"p": None}      # the engine this copy of the Hub started


def _alive(pid, name=""):
    """Is that program still running? Asked in the way of each system (plat.pid_alive). name: after a restart of the computer another program can have the same number."""
    p = _PROC["p"]
    if p is not None and p.pid == pid:
        return p.poll() is None      # also clears up a program that has ended; on Linux and Mac it would look alive otherwise
    return plat.pid_alive(pid, name)


def _running(st):
    """Engines such as Strata start in the background and their start command ends: for them the open port counts."""
    return bool(st.get("pid")) and (_alive(st["pid"], st.get("program", "")) or bool(st.get("service")) and _port_open(st.get("inner_port") or st.get("port") or 0))


def status(eid=None):
    """{'running': bool, 'pid', 'engine', 'port', 'url'} for the engine this Hub started."""
    st = _read_state()
    if _running(st) and (eid is None or st.get("engine") == eid):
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
    old = _read_state()
    if old.get("door_word") and _port_open(old.get("port") or 0):      # an engine that ended by itself a moment ago: its door is still there
        _shut_door(old)
    if _taken(port) and eid == "ollama":
        raise RuntimeError("Ollama is already running on this computer, outside the Hub. Quit it from its icon near the clock (on Linux: sudo systemctl stop ollama), then press Start again.")
    if _taken(port):          # otherwise the Hub would take another program for its engine
        raise RuntimeError("Something is already using port %d. Stop it first, or choose another port in Settings." % int(port))
    inner = _free_port() if DOOR else port
    args = build_command(eid, cfg, hw, inner)
    if args is None:
        raise RuntimeError("This engine has no one-click launcher yet.")
    logdir = os.path.join(DATA, "logs"); os.makedirs(logdir, exist_ok=True)
    logf = open(os.path.join(logdir, f"{eid}_server.log"), "ab"); log_at = logf.tell()
    cwd = os.path.dirname(os.path.dirname(args[0])) if eid == "basalt" else None   # Basalt runs in its own folder
    env = dict(os.environ, OLLAMA_HOST=f"127.0.0.1:{inner}") if eid == "ollama" else None
    spec = _LAST_SPEC["v"] if eid in serve_specs.SPECS else {}
    if spec:
        cwd = spec.get("cwd") or cwd
        env = dict(os.environ, **(spec.get("env") or {}))
    key, door = "", {}
    if DOOR:
        import front_door
        key = secrets.token_urlsafe(32); more, extra = _lock(eid, key, args)
        args = args + more; env = dict(env or os.environ, **extra)
        if not extra:
            key = ""
        with open(os.path.join(logdir, "front_door.log"), "wb") as dlog:
            door = front_door.open_door(port, "http://127.0.0.1:%d" % inner, key, eid, DATA, dlog)
    try:
        p = _PROC["p"] = subprocess.Popen(args, stdout=logf, stderr=logf, stdin=subprocess.DEVNULL, cwd=cwd, env=env, **plat.popen_new_group_kwargs())
    except OSError:
        if door:
            front_door.close_door(port, door["word"])
        raise
    st = {"pid": p.pid, "engine": eid, "port": port, "url": f"http://127.0.0.1:{port}", "started": time.time(), "log_at": log_at,
          "program": "" if os.path.basename(args[0]) in ("bash", "sh", "wsl.exe") else os.path.basename(args[0]),
          "alias": _LAST_ALIAS["v"] if (eid == "basalt" or spec) else ""}
    if door:
        st.update(inner_port=inner, inner_url="http://127.0.0.1:%d" % inner, inner_key=key, door_pid=door["pid"], door_word=door["word"])
    if spec:
        st["ready"] = spec.get("ready") or serve_specs.OPENAI_READY
        st["openai"] = spec.get("openai", True)
        st["service"] = bool(spec.get("service"))
        if spec.get("stop_cmd"):
            st["stop_cmd"] = spec["stop_cmd"]   # engines inside WSL need this to end the program that runs there
    _write_state(st)
    try:
        import publish
        publish.write(st, cfg, hw, "starting")   # other programs read this file to find the running model
    except Exception:
        pass
    return st


def _end(pid, st):
    """Ends the engine and waits until it is really gone. One that does not listen is ended by force after 10 seconds."""
    p = _PROC["p"] if _PROC["p"] is not None and _PROC["p"].pid == pid else None
    plat.kill_tree(pid)
    end = time.time() + 10
    while time.time() < end and (_alive(pid, st.get("program", "")) or _port_open(st.get("inner_port") or st.get("port") or 0)):
        time.sleep(0.2)
    if not plat.IS_WIN and _alive(pid, st.get("program", "")):
        plat.kill_tree(pid, force=True)
    if p:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            pass


def _shut_door(st):
    """Closes the front door that belongs to the engine, and waits until the address is free."""
    if not st.get("door_word"):
        return
    import front_door
    front_door.close_door(st["port"], st["door_word"])
    end = time.time() + 6
    while time.time() < end and _port_open(st["port"]):
        time.sleep(0.1)


def stop():
    """Stops only the process this Hub started. Returns True when something was stopped."""
    st = _read_state()
    pid = st.get("pid")
    if _running(st):
        if st.get("stop_cmd"):
            try:
                subprocess.run(st["stop_cmd"], capture_output=True, timeout=90 if st.get("service") else 30, creationflags=NO_WINDOW)
            except Exception:
                pass
        if _alive(pid, st.get("program", "")):
            _end(pid, st)
        _shut_door(st)
        _write_state({})
        try:
            import publish
            publish.mark_stopped("stopped by the Hub")
        except Exception:
            pass
        return True
    if st.get("door_word"):      # the engine has ended by itself; its door would close a little later
        _shut_door(st); _write_state({})
    try:
        import publish
        publish.mark_stopped_if_dead()
    except Exception:
        pass
    return False


def last_line(st):
    """(how much the engine has written, its newest line without colours and progress signs)"""
    try:
        with open(os.path.join(DATA, "logs", "%s_server.log" % st["engine"]), "rb") as f:
            size = f.seek(0, 2); f.seek(max(int(st.get("log_at") or 0), size - 3000)); t = f.read().decode("utf-8", "replace")
    except (OSError, KeyError, ValueError):
        return 0, ""
    lines = [x.strip() for x in re.split(r"[\r\n]+", re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t)) if x.strip()]
    return size, lines[-1][:200] if lines else ""


def wait_ready(st, timeout=120, longest=0, say=None):
    """Poll the server's health page until it answers, then publish it as running. Returns True/False.
    longest: as long as the engine keeps writing to its log it is given more time, up to this many seconds. Strata fetches its engine and prepares a model at the first start, which can take an hour."""
    begin = quiet = time.time(); size = 0
    while True:
        ok = _wait_ready_inner(st, min(timeout, 4) if longest else timeout)
        if ok or not longest or not _running(st):
            break
        n, line = last_line(st)
        if n != size:
            size, quiet = n, time.time()
            if say and line:
                say(line)
        if time.time() - quiet > timeout or time.time() - begin > longest:
            break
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
                    with _ask(st, path, timeout=3) as r:
                        if r.status == 200:
                            return True
                except Exception:
                    continue
            with _ask(st, "/api/version" if st.get("engine") == "ollama" else "/health", timeout=3) as r:
                if r.status == 200:
                    if st.get("engine") == "basalt":   # Basalt answers early; "loaded" says the weights are ready
                        if json.loads(r.read().decode() or "{}").get("loaded"):
                            return True
                    else:
                        return True
        except Exception:
            pass
        if not _alive(st["pid"]) and not (st.get("service") and _PROC["p"] is not None and _PROC["p"].returncode == 0):
            return False
        time.sleep(1.5)
    return False


PACKAGES = {"libgomp.so.1": "libgomp1", "libnuma.so.1": "libnuma1", "libcurl.so.4": "libcurl4", "libvulkan.so.1": "libvulkan1", "libstdc++.so.6": "libstdc++6", "libatomic.so.1": "libatomic1"}


def why_failed(st):
    """In plain words why the engine did not come up, read from what it wrote since this start. "" when it wrote nothing."""
    try:
        with open(os.path.join(DATA, "logs", "%s_server.log" % st["engine"]), "rb") as f:
            f.seek(int(st.get("log_at") or 0)); t = f.read()[-20000:].decode("utf-8", "replace")
    except (OSError, KeyError, ValueError):
        return ""
    m = re.search(r"error while loading shared libraries: (\S+?):", t)
    if m:
        p = PACKAGES.get(m.group(1))
        return "Your Linux does not have the file %s, which this engine needs.%s" % (m.group(1), " On Ubuntu or Debian, this installs it:  sudo apt install " + p if p else "")
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", l).strip() for l in t.splitlines() if l.strip()]
    said = "The last lines it wrote:\n" + "\n".join(l[:240] for l in lines[-5:]) if lines else ""
    if re.search(r"out of memory|failed to allocate|OutOfMemory", t, re.I):
        return "There is not enough free memory on the graphics card for this model with these settings. Try a smaller model, a smaller context, or fewer layers on the card.\n\n" + said
    return said


def why_not(eid, runs=""):
    """Plain reason an engine cannot be started from the Hub, or None."""
    return serve_specs.why_not(eid, runs)


def speed_test(st, n_predict=64):
    """Ask the running server for a short answer and read its own timings.
    Returns {'tok_s', 'latency_ms'} or raises."""
    if st.get("engine") == "ollama":
        with _ask(st, "/api/tags", timeout=10) as r:
            models = [m["name"] for m in json.loads(r.read().decode()).get("models", [])]
        if not models:
            raise RuntimeError("Ollama has no model yet. Pull one first (ollama pull <name>).")
        body = json.dumps({"model": models[0], "prompt": "Write a short paragraph about the sea, the waves and the wind.",
                           "stream": False, "options": {"num_predict": n_predict, "temperature": 0.2}}).encode()
        with _ask(st, "/api/generate", body, 600) as r:
            d = json.loads(r.read().decode())
        n, ns = int(d.get("eval_count") or 0), int(d.get("eval_duration") or 0)
        if n <= 0 or ns <= 0:
            raise RuntimeError("The server did not report a speed.")
        return {"tok_s": n / (ns / 1e9), "latency_ms": float(d.get("prompt_eval_duration") or 0) / 1e6}
    if st.get("engine") == "rai":   # RAI has its own small API and reports its own speed
        body = json.dumps({"messages": [{"role": "user", "content": "Write a short paragraph about the sea, the waves and the wind."}],
                           "max_tokens": n_predict}).encode()
        with _ask(st, "/api/chat", body, 300) as r:
            d = json.loads(r.read().decode())
        if float(d.get("tok_per_sec") or 0) <= 0:
            raise RuntimeError("The server did not report a speed.")
        return {"tok_s": float(d["tok_per_sec"]), "latency_ms": float(d.get("prefill_ms") or 0)}
    if st.get("engine") == "litgpt":   # LitGPT serves /predict and returns plain text, so tokens are estimated from the words
        body = json.dumps({"prompt": "Write a short paragraph about the sea, the waves and the wind.", "max_new_tokens": n_predict}).encode()
        t0 = time.time()
        with _ask(st, "/predict", body, 300) as r:
            d = json.loads(r.read().decode())
        dt = max(time.time() - t0, 1e-3)
        words = len(str(d.get("output", "")).split())
        if words <= 0:
            raise RuntimeError("The server did not answer.")
        return {"tok_s": words * 1.3 / dt, "latency_ms": 0.0}
    if st.get("engine") == "basalt" or (st.get("openai") and st.get("engine") in serve_specs.SPECS):
        if st.get("openai"):   # warm-up so engines that load the model on the first request (llama-swap) are not timed while loading
            warm = json.dumps({"model": st.get("alias") or "", "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 1}).encode()
            _ask(st, "/v1/chat/completions", warm, 600).read()
        body = json.dumps({"model": st.get("alias") or "", "messages": [{"role": "user", "content": "Write a short paragraph about the sea, the waves and the wind."}],
                           "max_tokens": n_predict, "temperature": 0.2, **({} if st.get("engine") == "lmdeploy" else {"reasoning_effort": "none"})}).encode()
        t0 = time.time()
        with _ask(st, "/v1/chat/completions", body, 300) as r:
            d = json.loads(r.read().decode())
        dt = max(time.time() - t0, 1e-3)
        n = int((d.get("usage") or {}).get("completion_tokens") or 0)
        if n <= 0:
            raise RuntimeError("The server did not report a speed.")
        return {"tok_s": n / dt, "latency_ms": 0.0}
    body = json.dumps({"prompt": "Write a short paragraph about the sea, the waves and the wind.", "n_predict": n_predict,
                       "temperature": 0.2, "ignore_eos": True}).encode()
    with _ask(st, "/completion", body, 300) as r:
        d = json.loads(r.read().decode())
    t = d.get("timings") or {}
    tok_s = float(t.get("predicted_per_second") or 0)
    if tok_s <= 0:
        raise RuntimeError("The server did not report a speed.")
    return {"tok_s": tok_s, "latency_ms": float(t.get("prompt_ms") or 0)}
