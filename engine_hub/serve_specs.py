"""Start commands for the engines Engine Hub can start besides llama.cpp, Basalt and Ollama. Reusable module.

Each engine has one small function that checks what it needs and returns a dict:
  args, cwd, env (extra variables), ready (health pages to poll), alias (model name for the speed test).
A function raises RuntimeError with a plain sentence when something is missing, and the window shows that sentence.
Nothing here deletes anything. Folders and files the Hub unpacks or copies are kept."""
import os, re, sys, shutil, zipfile, importlib.util, subprocess
import plat, ready_engines

OPENAI_READY = ["/health", "/v1/models"]


def engine_root():
    try:
        import core
        return core.ENGINE_ROOT
    except Exception:
        return plat.default_engine_root()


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


def venv_py(eid):
    """Python of the engine's own folder (B:\\B Drive\\AI_Engines\\venvs\\<id>), or None when that folder does not exist."""
    p = plat.venv_python_in(os.path.join(engine_root(), "venvs", eid))
    return p if os.path.isfile(p) else None


def py_for(eid):
    return venv_py(eid) or py()


def has_module_for(eid, module):
    """True when the module can be imported by the engine's own Python (or the Hub's Python when it has no folder of its own)."""
    exe = venv_py(eid)
    if not exe:
        return has_module(module)
    try:
        r = subprocess.run([exe, "-c", "import importlib.util,sys;sys.exit(0 if importlib.util.find_spec(%r) else 1)" % module],
                           capture_output=True, timeout=60, creationflags=plat.NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return False


def best_gpu():
    """Index of the NVIDIA card with the most free memory (same order as nvidia-smi), or None."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True,
                           timeout=20, creationflags=plat.NO_WINDOW)
        rows = [l.split(",") for l in r.stdout.strip().splitlines() if "," in l]
        return int(max(rows, key=lambda x: int(x[1]))[0]) if rows else None
    except Exception:
        return None


def wsl_path(p):
    """B:\\B Drive\\x  ->  /mnt/b/B Drive/x  (the same file as WSL sees it). On Linux and Mac there is no WSL: the path stays as it is."""
    p = os.path.abspath(p)
    if not plat.IS_WIN:
        return p
    return "/mnt/%s/%s" % (p[0].lower(), p[3:].replace("\\", "/"))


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
            n = plat.exe(n)
            if n in files:
                return os.path.join(root, n)
    return None


# ---------------------------------------------------------------- program finders (no installs, only unpack or copy)
def find_koboldcpp():
    p = ready_engines.hub_program("koboldcpp") or _find("koboldcpp", ["koboldcpp.exe", "koboldcpp_nocuda.exe"])
    return p or shutil.which("koboldcpp")


def find_llamafile():
    """llamafile ships as a file with no extension; Windows needs .exe, so the Hub keeps a copy named .exe next to it."""
    base = os.path.join(engine_root(), "llamafile")
    own = ready_engines.hub_program("llamafile")
    if own or not os.path.isdir(base):
        return own
    for f in sorted(os.listdir(base), reverse=True):
        p = os.path.join(base, f)
        if os.path.isfile(p) and f.startswith("llamafile-") and not f.endswith((".zip", ".exe", "-thin")) and os.path.getsize(p) > 50_000_000:
            if not plat.IS_WIN:
                return p
            exe = p + ".exe"
            if not os.path.isfile(exe):
                shutil.copy2(p, exe)
            return exe
        if os.path.isfile(p) and f.endswith(".exe") and os.path.getsize(p) > 50_000_000:
            return p
    return None


def find_llama_swap():
    base = os.path.join(engine_root(), "llama_swap")
    own = ready_engines.hub_program("llama_swap")
    if own or not os.path.isdir(base):
        return own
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
    own = os.path.join(engine_root(), "mistral_rs", "bin", "mistralrs.exe")
    if os.path.isfile(own):
        return own
    p = shutil.which("mistralrs")
    if p:
        return p
    c = os.path.join(os.path.expanduser("~"), ".cargo", "bin", "mistralrs.exe")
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
    card = [] if plat.IS_MAC else ["--usecuda"] if ready_engines.cuda() else ["--usevulkan"]      # Metal needs no switch on a Mac
    a += ["--usecpu"] if n == 0 else card + ["--gpulayers", str(n)]
    return {"args": a, "cwd": os.path.dirname(exe), "ready": ["/api/v1/model", "/v1/models"], "alias": os.path.basename(model)}


def _llamafile(cfg, hw, port):
    exe = find_llamafile()
    if not exe:
        raise RuntimeError("llamafile was not found. Download it in the Hub first.")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    a = ([] if plat.IS_WIN else ["/bin/sh"]) + [exe, "-m", model, "--server", "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx_tokens(cfg)), "-ngl", str(layers(cfg))]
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
    conf = "startPort: %d\nmodels:\n  \"%s\":\n    cmd: '%s'\n    ttl: 0\n" % (launcher._free_port(), alias.replace('"', ""), cmd.replace("'", "''"))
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


def _bitnet(cfg, hw, port):
    exe = _find("bitnet_cpp", ["llama-server.exe"])
    if not exe:
        raise RuntimeError("BitNet.cpp is not built yet. Press Install for it in the Hub first (it builds with the LLVM compiler).")
    model = need_model(cfg, (".gguf",), "a BitNet .gguf file (type i2_s)")
    return {"args": [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx_tokens(cfg)), "-t", str(max(2, (os.cpu_count() or 8) // 2))],
            "cwd": os.path.dirname(exe), "ready": OPENAI_READY, "alias": os.path.basename(model)}


def _llama2c(cfg, hw, port):
    exe = os.path.join(engine_root(), "llama2_c", "run.exe")
    if not os.path.isfile(exe):
        raise RuntimeError("llama2.c is not built yet. Press Install for it in the Hub first.")
    if not has_module_for("llama2_c", "fastapi"):
        raise RuntimeError("llama2.c needs its small Python folder. Press Install for it in the Hub first.")
    model = need_model(cfg, (".bin",), "a llama2.c .bin model file")
    return {"args": [py_for("llama2_c"), LIB_SERVER, "--engine", "llama2_c", "--model", model, "--port", str(port), "--ctx", str(ctx_tokens(cfg))],
            "cwd": None, "env": {"ENGINE_HUB_ROOT": engine_root()}, "ready": ["/health"], "alias": os.path.basename(model)}


def _candle(cfg, hw, port):
    import subprocess
    r = subprocess.run([*plat.wsl_prefix(WSL_DISTRO, None, "--exec"), "/bin/bash", "-c",
                        "test -x ~/hub_engines/candle/target/release/examples/quantized-qwen2-instruct && echo ok"],
                       capture_output=True, text=True, timeout=60, creationflags=plat.NO_WINDOW)
    if "ok" not in r.stdout:
        raise RuntimeError("Candle is not built in WSL yet. Press Install for it in the Hub first.")
    if not has_module_for("candle", "fastapi"):
        raise RuntimeError("Candle needs the Hub's small Python server pieces (fastapi, uvicorn). Press Install for it in the Hub first.")
    model = need_model(cfg, (".gguf",), "a Qwen2 or Qwen2.5 GGUF model file")
    return {"args": [py_for("candle"), LIB_SERVER, "--engine", "candle", "--model", model, "--port", str(port), "--ctx", str(ctx_tokens(cfg))],
            "cwd": None, "ready": ["/health"], "alias": os.path.basename(model)}


def _transformers_js(cfg, hw, port):
    import shutil
    node = shutil.which("node")
    base = os.path.join(engine_root(), "transformers_js")
    if not node:
        raise RuntimeError("Transformers.js needs Node.js. Install Node.js first.")
    if not os.path.isdir(os.path.join(base, "node_modules", "@huggingface", "transformers")):
        raise RuntimeError("Transformers.js is not installed. Press Install for it in the Hub first.")
    model = need_model(cfg, None, "a Transformers.js model folder (it holds an onnx folder)")
    if not os.path.isdir(os.path.join(model, "onnx")):
        raise RuntimeError("Transformers.js needs a model folder that holds an onnx folder.")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "servers", "tjs_server.mjs")
    return {"args": [node, script, base, model, str(port), "q4"], "cwd": base, "env": {}, "ready": ["/health"],
            "alias": os.path.basename(model)}


def _pip_check(eid, module, pretty):
    if not has_module_for(eid, module):
        raise RuntimeError(f"{pretty} is not installed. Press Install for it in the Hub first.")


def _gpu_env(cfg):
    """Use the NVIDIA card with the most free memory, unless the setting says processor only."""
    env = {"CUDA_DEVICE_ORDER": "PCI_BUS_ID"}
    if layers(cfg) != 0:
        g = best_gpu()
        if g is not None:
            env["CUDA_VISIBLE_DEVICES"] = str(g)
    return env


def _llama_cpp_python(cfg, hw, port):
    _pip_check("llama_cpp_python", "llama_cpp", "llama-cpp-python")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    return {"args": [py_for("llama_cpp_python"), "-m", "llama_cpp.server", "--model", model, "--host", "127.0.0.1", "--port", str(port),
                     "--n_ctx", str(ctx_tokens(cfg)), "--n_gpu_layers", str(-1 if layers(cfg) else 0)],
            "cwd": None, "env": _gpu_env(cfg), "ready": ["/v1/models"], "alias": model}


def _lmdeploy(cfg, hw, port):
    _pip_check("lmdeploy", "lmdeploy", "LMDeploy")
    model = need_model(cfg, None, "a Hugging Face model folder")
    return {"args": [py_for("lmdeploy"), "-m", "lmdeploy", "serve", "api_server", model, "--backend", "turbomind", "--server-name", "127.0.0.1",
                     "--server-port", str(port), "--model-name", os.path.basename(model.rstrip("\\/"))],
            "cwd": None, "env": _gpu_env(cfg), "ready": ["/v1/models"], "alias": os.path.basename(model.rstrip("\\/"))}


def _litgpt(cfg, hw, port):
    _pip_check("litgpt", "litgpt", "LitGPT")
    model = need_model(cfg, None, "a LitGPT checkpoint folder")
    extra = []
    try:   # the LitGPT folder may hold a processor-only torch; then it must be told to use the CPU
        r = subprocess.run([py_for("litgpt"), "-c", "import torch,sys;sys.exit(0 if torch.cuda.is_available() else 3)"],
                           capture_output=True, timeout=90, creationflags=plat.NO_WINDOW)
        if r.returncode == 3:
            extra = ["--accelerator", "cpu"]
    except Exception:
        pass
    return {"args": [py_for("litgpt"), "-m", "litgpt", "serve", model, "--port", str(port)] + extra, "cwd": None, "env": _gpu_env(cfg),
            "ready": ["/health", "/"], "alias": "", "openai": False}


def _modular_max(cfg, hw, port):
    exe = os.path.join(engine_root(), "venvs", "modular_max", "Scripts", "max.exe")
    if not os.path.isfile(exe):
        raise RuntimeError("Modular MAX is not installed. Press Install for it in the Hub first.")
    model = need_model(cfg, None, "a Hugging Face model folder or name")
    return {"args": [exe, "serve", "--model-path", model, "--port", str(port)],
            "cwd": None, "env": _gpu_env(cfg), "ready": ["/v1/models", "/health"], "alias": model}


def _tabby_python(prefer=None):
    for eid in ([prefer] if prefer else []) + ["exllamav3", "exllamav2", "tabbyapi"]:
        p = venv_py(eid)
        if p:
            return p, eid
    return None, None


def _tabby(cfg, hw, port, prefer=None):
    base = os.path.join(engine_root(), "tabbyapi")
    if not os.path.isfile(os.path.join(base, "main.py")):
        raise RuntimeError("TabbyAPI was not found. Press Install for TabbyAPI in the Hub first.")
    exe, venv = _tabby_python(prefer)
    if not exe or not (has_module_for(venv, "exllamav3") or has_module_for(venv, "exllamav2")):
        raise RuntimeError("TabbyAPI needs ExLlamaV2 or ExLlamaV3, and neither is installed. Press Install for ExLlamaV3 in the Hub first.")
    model = need_model(cfg, None, "an EXL2 or EXL3 model folder")
    return {"args": [exe, "main.py", "--host", "127.0.0.1", "--port", str(port), "--model-dir", os.path.dirname(model.rstrip("\\/")),
                     "--model-name", os.path.basename(model.rstrip("\\/")), "--disable-auth", "true"],
            "cwd": base, "env": _gpu_env(cfg), "ready": ["/health", "/v1/models"], "alias": os.path.basename(model.rstrip("\\/"))}


def _tabbyapi(cfg, hw, port):
    return _tabby(cfg, hw, port)


def _exllamav2(cfg, hw, port):
    return _tabby(cfg, hw, port, "exllamav2")


def _exllamav3(cfg, hw, port):
    return _tabby(cfg, hw, port, "exllamav3")


def _kinetic(cfg, hw, port):
    exe = ready_engines.hub_program("kinetic") or _find("kinetic", ["kinetic.exe"])
    if not exe:
        raise RuntimeError("Kinetic is not installed. Press Install for it in the Hub first.")
    model = need_model(cfg, (".gguf", ".ktc"), "a .gguf file")
    a = [exe, "serve", model, "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx_tokens(cfg)), "--alias", os.path.basename(model)]
    if layers(cfg) == 0 or (best_gpu() is None and not plat.IS_MAC):
        a += ["--device", "cpu"]
    else:
        g = best_gpu()
        if g is not None:
            a += ["--gpus", str(g)]
    return {"args": a, "cwd": os.path.dirname(exe), "env": {"CUDA_DEVICE_ORDER": "PCI_BUS_ID"}, "ready": ["/health", "/v1/models"],
            "alias": os.path.basename(model)}


def _rai(cfg, hw, port):
    exe = ready_engines.hub_program("rai") or _find("rai", ["rai.exe"])
    if not exe:
        raise RuntimeError("RAI is not installed. Press Install for it in the Hub first.")
    model = need_model(cfg, (".raimodel",), "a .raimodel file (made with: rai convert <model folder> -o name.raimodel)")
    return {"args": [exe, "serve", model, "--port", str(port), "--max-context", str(ctx_tokens(cfg))], "cwd": os.path.dirname(exe),
            "ready": ["/api/info"], "alias": os.path.basename(model), "openai": False, "speed": "rai"}


def _mistralrs(cfg, hw, port):
    exe = find_mistralrs()
    if not exe:
        raise RuntimeError("mistral.rs is not installed. Press Install for it in the Hub first (it needs the Rust tools).")
    model = need_model(cfg, (".gguf",), "a .gguf file")
    return {"args": [exe, "serve", "--host", "127.0.0.1", "-p", str(port), "-m", os.path.dirname(model), "--format", "gguf", "-f", os.path.basename(model)],
            "cwd": None, "env": _gpu_env(cfg), "ready": ["/v1/models", "/health"], "alias": "default"}


# ---------------------------------------------------------------- library engines served by the Hub's own small server
LIB_SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "servers", "lib_server.py")


def _lib(eid, module, pretty, what):
    def f(cfg, hw, port):
        _pip_check(eid, module, pretty)
        model = need_model(cfg, None, what)
        return {"args": [py_for(eid), LIB_SERVER, "--engine", eid, "--model", model, "--port", str(port), "--ctx", str(ctx_tokens(cfg))],
                "cwd": None, "env": _gpu_env(cfg), "ready": ["/health"], "alias": os.path.basename(model.rstrip("\\/"))}
    return f


# ---------------------------------------------------------------- Linux engines, run inside WSL
WSL_DISTRO = "Ubuntu"
WSL_HOME = "~/hub_engines"


def installed_dir():
    return os.path.join(engine_root(), "installed")


def is_installed(eid):
    """True when the Hub's installer finished for this engine (it leaves a small .ok file)."""
    return os.path.isfile(os.path.join(installed_dir(), eid + ".ok"))


def mark_installed(eid, note=""):
    os.makedirs(installed_dir(), exist_ok=True)
    with open(os.path.join(installed_dir(), eid + ".ok"), "w", encoding="utf-8") as f:
        f.write(note or "installed")


WSL_TABLE = {
    "vllm": dict(pretty="vLLM", venv=WSL_HOME + "/vllm/venv", old_venv="~/wsl_vllm_env", env={"VLLM_WSL2_ENABLE_PIN_MEMORY": "1"}, old_env="VLLM_USE_V2_MODEL_RUNNER=0", what="a Hugging Face model folder", ready=["/health", "/v1/models"],
                 cmd="vllm serve {model} --host 0.0.0.0 --port {port} --max-model-len {ctx} --gpu-memory-utilization 0.3 --served-model-name {alias} --enforce-eager"),
    "sglang": dict(pretty="SGLang", venv=WSL_HOME + "/sglang/venv", what="a Hugging Face model folder", ready=["/health", "/v1/models"],
                   cmd="python -m sglang.launch_server --model-path {model} --host 0.0.0.0 --port {port} --context-length {ctx} --served-model-name {alias} --mem-fraction-static 0.5"),
    "aphrodite": dict(pretty="Aphrodite", venv=WSL_HOME + "/aphrodite/venv", what="a Hugging Face model folder", ready=["/health", "/v1/models"],
                      cmd="sonar serve {model} --host 0.0.0.0 --port {port} --max-model-len {ctx} --served-model-name {alias} --gpu-memory-utilization 0.3 --enforce-eager"),
    "tensorrt_llm": dict(pretty="TensorRT-LLM", venv=WSL_HOME + "/tensorrt_llm/venv", what="a Hugging Face model folder", ready=["/health", "/v1/models"],
                         pre="export LD_LIBRARY_PATH=$HOME/hub_engines/tensorrt_llm/mpi/root/usr/lib/x86_64-linux-gnu:$HOME/hub_engines/tensorrt_llm/mpi/root/usr/lib/x86_64-linux-gnu/openmpi/lib:$LD_LIBRARY_PATH; export OPAL_PREFIX=$HOME/hub_engines/tensorrt_llm/mpi/root/usr; export PATH=$OPAL_PREFIX/bin:$PATH; export OPAL_LIBDIR=$OPAL_PREFIX/lib/x86_64-linux-gnu/openmpi/lib; export OPAL_DATADIR=$OPAL_PREFIX/share; export OMPI_MCA_btl=self,vader,tcp; export OMPI_MCA_btl_vader_single_copy_mechanism=none; export OMPI_MCA_btl_tcp_if_include=lo; export OMPI_MCA_oob_tcp_if_include=lo; export OMPI_MCA_orte_base_help_aggregate=0; ",
                         cmd="trtllm-serve {model} --host 0.0.0.0 --port {port}"),
    "deepspeed_mii": dict(pretty="DeepSpeed-MII", venv=WSL_HOME + "/deepspeed_mii/venv", alias_is_path=True, what="a Hugging Face model folder", ready=["/health", "/v1/models"],
                          cmd="python -m mii.entrypoints.openai_api_server --model {model} --port {port} --host 0.0.0.0"),
    "lmdeploy": dict(pretty="LMDeploy", venv=WSL_HOME + "/lmdeploy/venv", what="a Hugging Face model folder", ready=["/v1/models"],
                     cmd="lmdeploy serve api_server {model} --backend pytorch --server-name 0.0.0.0 --server-port {port} --model-name {alias}"),
    "modular_max": dict(pretty="Modular MAX", venv=WSL_HOME + "/modular_max/venv", what="a Hugging Face model folder", ready=["/v1/models", "/health"], alias_is_path=True,
                        cmd="max serve --model-path {model} --port {port} --host 0.0.0.0 --devices cpu"),
    "lightllm": dict(pretty="LightLLM", venv=WSL_HOME + "/lightllm/venv", what="a Hugging Face model folder", ready=["/health", "/v1/models", "/health_check"],
                     cmd="python -m lightllm.server.api_server --model_dir {model} --host 0.0.0.0 --port {port} --max_req_total_len {ctx} --tp 1 --max_total_token_num 65536 --batch_max_tokens 2048 --running_max_req_size 4"),
    "lorax": dict(pretty="LoRAX", venv=WSL_HOME + "/lorax/venv", what="a Hugging Face model folder", ready=["/health", "/v1/models"],
                  cmd="lorax-launcher --model-id {model} --hostname 0.0.0.0 --port {port}"),
    "ktransformers": dict(pretty="KTransformers", venv=WSL_HOME + "/ktransformers/venv", what="a Hugging Face model folder", ready=["/v1/models", "/health"],
                          cmd="kt run --model-path {model} --host 0.0.0.0 --port {port} --served-model-name {alias}"),
}


TGI_IMAGE = "hub-tgi-cpu:fixed"      # Hugging Face's intel-cpu image plus one pinned package; the Hub's installer builds it


def _docker_tgi(cfg, hw, port):
    """Text Generation Inference runs in Docker inside WSL (CPU). The container is named after the port so it can be stopped by name."""
    import shlex
    if not is_installed("tgi"):
        raise RuntimeError("Text Generation Inference is not set up yet. Press Install for it in the Hub first.")
    model = need_model(cfg, None, "a Hugging Face model folder")
    alias = os.path.basename(model.rstrip("\\/"))
    name = "hub_tgi_%d" % port
    ctx = min(ctx_tokens(cfg), 8192)
    script = ("docker rm -f %s >/dev/null 2>&1; exec docker run --rm --name %s -p 127.0.0.1:%d:80 -v %s:/model:ro --shm-size 2g %s "
              "--model-id /model --dtype bfloat16 --max-input-tokens %d --max-total-tokens %d"
              % (name, name, port, shlex.quote(wsl_path(model)), TGI_IMAGE, max(256, ctx - 512), ctx))
    stop = [*plat.wsl_prefix(WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", "docker rm -f %s >/dev/null 2>&1; true" % name]
    return {"args": [*plat.wsl_prefix(WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", script], "cwd": None, "ready": ["/health", "/v1/models"],
            "alias": alias, "stop_cmd": stop}


def wsl_run(script, timeout=60):
    return subprocess.run([*plat.wsl_prefix(WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", script], capture_output=True, text=True,
                          timeout=timeout, creationflags=plat.NO_WINDOW)


def _wsl_spec(eid):
    t = WSL_TABLE[eid]

    def f(cfg, hw, port):
        import shlex
        if not is_installed(eid):
            raise RuntimeError(f"{t['pretty']} is not set up yet. Press {'Set up in WSL or ' if plat.IS_WIN else ''}Download for it in the Hub first.")
        model = need_model(cfg, None, t["what"])
        alias = os.path.basename(model.rstrip("\\/"))
        if t.get("alias_is_path"):
            alias = wsl_path(model)   # this server only answers to the full model path
        env = dict(_gpu_env(cfg), **t.get("env", {}))
        pre = "[ -d /usr/local/cuda-13.3 ] && export CUDA_HOME=/usr/local/cuda-13.3 PATH=/usr/local/cuda-13.3/bin:$PATH; export CCACHE_DISABLE=1; " + "".join("export %s=%s; " % kv for kv in env.items())
        pre += t.get("pre", "")
        cmd = t["cmd"].format(model=shlex.quote(wsl_path(model)), port=port, ctx=ctx_tokens(cfg), alias=shlex.quote(alias))
        if not plat.IS_WIN:      # inside WSL the engine must listen for Windows; on a real Linux PC 0.0.0.0 would open it to the whole home network
            cmd = re.sub(r"(?<= )0\.0\.0\.0(?= |$)", "127.0.0.1", cmd)
        venv = t["venv"]
        if t.get("old_venv"):      # set up by hand before the Hub could install it
            venv = "$([ -x %s/bin/python ] && echo %s || echo %s)" % (t["venv"], t["venv"], t["old_venv"])
        old = "[ $V = %s ] && export %s; " % (t["old_venv"], t["old_env"]) if t.get("old_env") else ""      # newer versions stop when they see this setting
        script = pre + "V=%s; %ssource $V/bin/activate; cd ~; exec %s" % (venv, old, cmd)
        if not plat.IS_WIN:      # the whole group of programs is ended by plat.kill_tree, so nothing else on the PC can be hit
            return {"args": ["/bin/bash", "-lc", script], "cwd": None, "ready": t["ready"], "alias": alias}
        stop = [*plat.wsl_prefix(WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", "pkill -f -- '--port %d( |$)'; true" % port]
        return {"args": [*plat.wsl_prefix(WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", script], "cwd": None, "ready": t["ready"],
                "alias": alias, "stop_cmd": stop}
    return f


def _fermion(cfg, hw, port):
    _pip_check("fermion", "fermion", "Fermion")
    env = _gpu_env(cfg)
    model = cfg.get("model") or ""
    folder = model if os.path.isdir(model) else os.path.dirname(model)
    if folder and os.path.isfile(os.path.join(folder, "neutrino-2-server.weights")):
        env["FERMION_MODEL_DIR"] = folder
    args = [py_for("fermion"), "-c", "from fermion.cli import main; main()", "serve", "neutrino-2", "--host", "127.0.0.1", "--port", str(port)]
    if ctx_tokens(cfg) >= 1024:
        args += ["--ctx", str(ctx_tokens(cfg))]
    return {"args": args, "cwd": None, "env": env, "ready": ["/health"], "alias": "neutrino-2"}


SPECS = {
    "fermion": _fermion, "strata": ready_engines.strata_spec,
    "koboldcpp": _kobold, "llamafile": _llamafile, "llama_swap": _llama_swap, "ik_llama_cpp": _ik,
    "llama_cpp_python": _llama_cpp_python, "litgpt": _litgpt,
    "kinetic": _kinetic, "rai": _rai, "bitnet_cpp": _bitnet, "llama2_c": _llama2c, "candle": _candle,
    "tgi": _docker_tgi, "tabbyapi": _tabbyapi, "exllamav2": _exllamav2, "exllamav3": _exllamav3, "mistral_rs": _mistralrs, "transformers_js": _transformers_js,
    "onnxruntime_genai": _lib("onnxruntime_genai", "onnxruntime_genai", "ONNX Runtime GenAI", "a model folder made for ONNX Runtime GenAI (it holds genai_config.json)"),
    "openvino_genai": _lib("openvino_genai", "openvino_genai", "OpenVINO GenAI", "an OpenVINO model folder"),
    "mnn": _lib("mnn", "MNN", "MNN", "an MNN model folder (it holds config.json)"),
    "airllm": _lib("airllm", "airllm", "AirLLM", "a Hugging Face model folder"),
}
for _eid in WSL_TABLE:
    SPECS[_eid] = _wsl_spec(_eid)

import new_model_engines
for _eid in new_model_engines.BY_ID:      # ready-made llama.cpp builds for brand-new models
    SPECS[_eid] = new_model_engines.spec(_eid)

# Engines that have nothing to start. Each has the plain reason the window shows.
NO_SERVER = {
    "polystrata": "PolyStrata is source code that has to be built before it can serve. The Hub cannot build it yet.",
    "speedy": "Speedy is source code that has to be built before it can serve. The Hub cannot build it yet.",
    "reflex": "Reflex is source code (a research engine) that has to be built before it can serve. The Hub cannot build it yet.",
    "burn": "Burn is a library for programmers. It has no server of its own to start.",
    "webllm": "WebLLM runs inside a web page. It has no server of its own to start.",
}
WSL_ENGINES = {"polystrata_linux"}


def build(eid, cfg, hw, port):
    return SPECS[eid](cfg, hw, port)


def why_not(eid, runs=""):
    """The plain sentence for an engine the Hub cannot start, or None."""
    if eid in NO_SERVER:
        return NO_SERVER[eid]
    if (eid in WSL_ENGINES or runs == "wsl") and not plat.IS_WIN and eid not in SPECS:
        return "The Hub can download this engine, but it cannot start it yet. Its project page explains the start command."
    if (eid in WSL_ENGINES or runs == "wsl") and eid not in SPECS:
        return "This engine runs only on Linux. It has to be set up inside WSL first, and the Hub cannot start it from Windows yet."
    if runs == "info":
        return "This entry is information only. There is nothing to install or start."
    return None
