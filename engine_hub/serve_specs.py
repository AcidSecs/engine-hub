"""Start commands for the engines Engine Hub can start besides llama.cpp, Basalt and Ollama. Reusable module.

Each engine has one small function that checks what it needs and returns a dict:
  args, cwd, env (extra variables), ready (health pages to poll), alias (model name for the speed test).
A function raises RuntimeError with a plain sentence when something is missing, and the window shows that sentence.
Nothing here deletes anything. Folders and files the Hub unpacks or copies are kept."""
import os, sys, shutil, glob, zipfile, importlib.util

OPENAI_READY = ["/health", "/v1/models"]


def engine_root():
    try:
        import core
        return core.ENGINE_ROOT
    except Exception:
        return os.environ.get("ENGINE_HUB_ROOT") or r"B:\B Drive\AI_Engines"


def py():
    """The console Python that runs the Hub (so pip engines installed by the Hub are found)."""
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        c = exe[:-len("pythonw.exe")] + "python.exe"
        if os.path.isfile(c):
            return c
    return exe


def has_module(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def ctx_tokens(cfg):
    return int(float(cfg.get("context_k_tokens") or 8) * 1024)


def layers(cfg):
    """Number of layers for the graphics card: 999 = all, 0 = none (processor only)."""
    g = cfg.get("gpu_layers")
    if g == "cpu":
        return 0
    if isinstance(g, (int, float)) and not isinstance(g, bool) and g > 0:
        return int(g)
    return 999


def need_model(cfg, exts, what):
    model = cfg.get("model") or ""
    if not model or not os.path.exists(model):
        raise RuntimeError(f"Pick a model first ({what}).")
    if exts and os.path.isfile(model) and not model.lower().endswith(exts):
        raise RuntimeError(f"This engine needs {what}. The picked model is {os.path.basename(model)}.")
    return model


def _find(eid, names):
    base = os.path.join(engine_root(), eid)
    if not os.path.isdir(base):
        return None
    for root, _dirs, files in os.walk(base):
        for n in names:
            if n in files:
                return os.path.join(root, n)
    return None


# ---------------------------------------------------------------- program finders (no installs, only unpack or copy)
def find_koboldcpp():
    p = _find("koboldcpp", ["koboldcpp.exe", "koboldcpp_nocuda.exe"])
    return p or shutil.which("koboldcpp")


def find_llamafile():
    """llamafile ships as a file with no extension; Windows needs .exe, so the Hub keeps a copy named .exe next to it."""
    base = os.path.join(engine_root(), "llamafile")
    if not os.path.isdir(base):
        return None
    for f in sorted(os.listdir(base), reverse=True):
        p = os.path.join(base, f)
        if os.path.isfile(p) and f.startswith("llamafile-") and not f.endswith((".zip", ".exe", "-thin")) and os.path.getsize(p) > 50_000_000:
            exe = p + ".exe"
            if not os.path.isfile(exe):
                shutil.copy2(p, exe)
            return exe
        if os.path.isfile(p) and f.endswith(".exe") and os.path.getsize(p) > 50_000_000:
            return p
    return None


def find_llama_swap():
    base = os.path.join(engine_root(), "llama_swap")
    if not os.path.isdir(base):
        return None
    exe = _find("llama_swap", ["llama-swap.exe"])
    if exe:
        return exe
    for f in sorted(os.listdir(base), reverse=True):
        if f.lower().endswith(".zip") and f.lower().startswith("llama-swap"):
            dest = os.path.join(base, os.path.splitext(f)[0])
            os.makedirs(dest, exist_ok=True)
            with zipfile.ZipFile(os.path.join(base, f)) as z:
                z.extractall(dest)
            return _find("llama_swap", ["llama-swap.exe"])
    return None


def find_ik_server():
    return _find("ik_llama_cpp", ["llama-server.exe"])


def find_mistralrs():
    p = shutil.which("mistralrs-server")
    if p:
        return p
    c = os.path.join(os.path.expanduser("~"), ".cargo", "bin", "mistralrs-server.exe")
    return c if os.path.isfile(c) else None


# ---------------------------------------------------------------- the specs
def _kobold(cfg, hw, port):
    exe = find_koboldcpp()
    if not exe:
        raise RuntimeError("KoboldCpp was not found. Download it in the Hub first.")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    a = [exe, "--model", model, "--host", "127.0.0.1", "--port", str(port), "--contextsize", str(ctx_tokens(cfg)),
         "--skiplauncher", "--quiet"]
    n = layers(cfg)
    a += ["--usecpu"] if n == 0 else ["--usecuda", "--gpulayers", str(n)]
    return {"args": a, "cwd": os.path.dirname(exe), "ready": ["/api/v1/model", "/v1/models"], "alias": os.path.basename(model)}


def _llamafile(cfg, hw, port):
    exe = find_llamafile()
    if not exe:
        raise RuntimeError("llamafile was not found. Download it in the Hub first.")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    a = [exe, "-m", model, "--server", "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx_tokens(cfg)), "-ngl", str(layers(cfg))]
    return {"args": a, "cwd": os.path.dirname(exe), "ready": OPENAI_READY, "alias": os.path.basename(model)}


def _llama_swap(cfg, hw, port):
    import launcher
    exe = find_llama_swap()
    if not exe:
        raise RuntimeError("llama-swap was not found. Download it in the Hub first.")
    server = launcher.find_exe("llama_cpp")
    if not server:
        raise RuntimeError("llama-swap starts llama.cpp for you, and llama.cpp is not installed.")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    alias = os.path.splitext(os.path.basename(model))[0]
    cmd = f'"{server}" -m "{model}" --port ${{PORT}} -c {ctx_tokens(cfg)} -ngl {layers(cfg)}'
    conf = "models:\n  \"%s\":\n    cmd: '%s'\n    ttl: 0\n" % (alias.replace('"', ""), cmd.replace("'", "''"))
    os.makedirs(launcher.DATA, exist_ok=True)
    cpath = os.path.join(launcher.DATA, "llama_swap_config.yaml")
    with open(cpath, "w", encoding="utf-8") as f:
        f.write(conf)
    return {"args": [exe, "--config", cpath, "--listen", f"127.0.0.1:{port}"], "cwd": os.path.dirname(exe),
            "ready": ["/health", "/v1/models"], "alias": alias}


def _ik(cfg, hw, port):
    exe = find_ik_server()
    if not exe:
        raise RuntimeError("ik_llama.cpp is only source code on this PC. It has to be built first (needs CMake and Visual Studio build tools). "
                           "The Hub cannot build it yet.")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    return {"args": [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx_tokens(cfg)), "-ngl", str(layers(cfg))],
            "cwd": os.path.dirname(exe), "ready": OPENAI_READY, "alias": os.path.basename(model)}


def _pip_check(module, pipname):
    if not has_module(module):
        raise RuntimeError(f"{pipname} is not installed. Press Download for it in the Hub first.")


def _llama_cpp_python(cfg, hw, port):
    _pip_check("llama_cpp", "llama-cpp-python")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    return {"args": [py(), "-m", "llama_cpp.server", "--model", model, "--host", "127.0.0.1", "--port", str(port),
                     "--n_ctx", str(ctx_tokens(cfg)), "--n_gpu_layers", str(-1 if layers(cfg) else 0)],
            "cwd": None, "ready": ["/v1/models"], "alias": model}


def _lmdeploy(cfg, hw, port):
    _pip_check("lmdeploy", "LMDeploy")
    model = need_model(cfg, None, "a model folder")
    return {"args": [py(), "-m", "lmdeploy", "serve", "api_server", model, "--server-name", "127.0.0.1", "--server-port", str(port)],
            "cwd": None, "ready": ["/v1/models"], "alias": model}


def _litgpt(cfg, hw, port):
    _pip_check("litgpt", "LitGPT")
    model = need_model(cfg, None, "a LitGPT checkpoint folder")
    return {"args": [py(), "-m", "litgpt", "serve", model, "--port", str(port)], "cwd": None, "ready": ["/health", "/"], "alias": "", "openai": False}


def _modular_max(cfg, hw, port):
    if not shutil.which("max") and not has_module("max"):
        raise RuntimeError("Modular MAX is not installed. Press Download for it in the Hub first.")
    model = need_model(cfg, None, "a model folder or name")
    exe = shutil.which("max")
    return {"args": ([exe] if exe else [py(), "-m", "max"]) + ["serve", "--model", model, "--port", str(port)],
            "cwd": None, "ready": ["/v1/models", "/health"], "alias": model}


def _tabbyapi(cfg, hw, port):
    base = os.path.join(engine_root(), "tabbyapi")
    if not os.path.isfile(os.path.join(base, "main.py")):
        raise RuntimeError("TabbyAPI was not found. Download it in the Hub first.")
    if not (has_module("exllamav2") or has_module("exllamav3")):
        raise RuntimeError("TabbyAPI needs ExLlamaV2 or ExLlamaV3, and neither is installed. Press Download for one of them in the Hub first.")
    model = need_model(cfg, None, "an EXL2 or EXL3 model folder")
    return {"args": [py(), "main.py", "--host", "127.0.0.1", "--port", str(port), "--model-dir", os.path.dirname(model),
                     "--model-name", os.path.basename(model)], "cwd": base, "ready": ["/health", "/v1/models"], "alias": os.path.basename(model)}


def _mistralrs(cfg, hw, port):
    exe = find_mistralrs()
    if not exe:
        raise RuntimeError("mistral.rs is not installed. Press Download for it in the Hub first (it needs the Rust tools).")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    return {"args": [exe, "--port", str(port), "gguf", "-m", os.path.dirname(model), "-f", os.path.basename(model)],
            "cwd": None, "ready": ["/v1/models", "/health"], "alias": os.path.basename(model)}


SPECS = {
    "koboldcpp": _kobold, "llamafile": _llamafile, "llama_swap": _llama_swap, "ik_llama_cpp": _ik,
    "llama_cpp_python": _llama_cpp_python, "lmdeploy": _lmdeploy, "litgpt": _litgpt, "modular_max": _modular_max,
    "tabbyapi": _tabbyapi, "mistral_rs": _mistralrs,
}

# Engines that have nothing to start. Each has the plain reason the window shows.
NO_SERVER = {
    "llama2_c": "llama2.c is a teaching program. It runs one small model once from the command line and has no server.",
    "bitnet_cpp": "BitNet.cpp is source code that has to be built before it can serve. The Hub cannot build it yet.",
    "polystrata": "PolyStrata is source code that has to be built before it can serve. The Hub cannot build it yet.",
    "speedy": "Speedy is source code that has to be built before it can serve. The Hub cannot build it yet.",
    "kinetic": "Kinetic is source code that has to be built before it can serve. The Hub cannot build it yet.",
    "reflex": "Reflex is source code (a research engine) that has to be built before it can serve. The Hub cannot build it yet.",
    "rai": "RAI is a Rust program that has to be built before it can serve. The Hub cannot build it yet.",
    "candle": "Candle is a library for programmers. It has no server of its own to start.",
    "burn": "Burn is a library for programmers. It has no server of its own to start.",
    "exllamav2": "ExLlamaV2 is a library. To serve a model with it, start TabbyAPI.",
    "exllamav3": "ExLlamaV3 is a library. To serve a model with it, start TabbyAPI.",
    "onnxruntime_genai": "ONNX Runtime GenAI is a library for programmers. It has no server of its own to start.",
    "openvino_genai": "Intel OpenVINO GenAI is a library for programmers. It has no server of its own to start.",
    "mnn": "MNN is a library for programmers. It has no server of its own to start.",
    "transformers_js": "Transformers.js runs inside a web page or Node program. It has no server of its own to start.",
    "webllm": "WebLLM runs inside a web page. It has no server of its own to start.",
    "airllm": "AirLLM is a library for programmers. It has no server of its own to start.",
    "strata": "Strata is started by the Claude desktop app, not by the Hub. The Hub shows what Strata uses and never starts or stops it.",
}
WSL_ENGINES = {"vllm", "ktransformers", "polystrata_linux", "sglang", "tensorrt_llm", "tgi", "deepspeed_mii", "aphrodite", "lorax", "lightllm"}


def build(eid, cfg, hw, port):
    return SPECS[eid](cfg, hw, port)


def why_not(eid, runs=""):
    """The plain sentence for an engine the Hub cannot start, or None."""
    if eid in NO_SERVER:
        return NO_SERVER[eid]
    if eid in WSL_ENGINES or runs == "wsl":
        return "This engine runs only on Linux. It has to be set up inside WSL first, and the Hub cannot start it from Windows yet."
    if runs == "info":
        return "This entry is information only. There is nothing to install or start."
    return None
