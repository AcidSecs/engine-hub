"""Engine installer: gives the Hub's Install button something to run. Reusable module.
Each engine has a recipe: a short list of steps that put it in its own folder and leave a small ".ok" file
(B:\\B Drive\\AI_Engines\\installed\\<id>.ok) when it worked. Nothing is ever deleted; re-running only adds what is missing.
Recipe kinds:
  PIP_RECIPES   Windows Python packages, installed with uv into AI_Engines\\venvs\\<id>
  MSVC_PIP      a Python package that must be compiled here (runs inside the Visual Studio build environment)
  WSL_RECIPES   engines that run in WSL (Ubuntu); bash text run with the engine's venv created at ~/hub_engines/<id>/venv
  ready_engines.py   llama.cpp, Ollama, Strata and other programs that come ready-made for all three systems
  EXTRA         build recipes (cmake, cargo, npm, cl) registered below: id -> function(say) -> bool
Command line:  python installer.py <engine id> [<engine id> ...]"""
import os, sys, subprocess, shutil, time, tempfile
import plat

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serve_specs as S
import new_model_engines, ready_engines

from plat import NO_WINDOW
VS = r"C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat"
UV_FALLBACK = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
                           "astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe", "uv.exe")
# PyTorch built for CUDA 13 (needed for the RTX 50 / Blackwell cards). Installed without its dependencies, on top of the engine's own packages.
CU130 = ["--reinstall-package", "torch", "--no-deps", "torch", "--index-url", "https://download.pytorch.org/whl/cu130"]
FASTAPI = ["fastapi", "uvicorn"]
LLVM_VERSION = "23.1.7"

# Windows engines that are Python packages: venv id -> list of steps. A step is a list of uv pip arguments,
# or ["!uninstall", package ...] to remove packages.
PIP_RECIPES = {
    "onnxruntime_genai": [["onnxruntime-genai-cuda", "numpy"] + FASTAPI],
    "openvino_genai": [["openvino-genai"] + FASTAPI],
    "mnn": [["MNN", "numpy"] + FASTAPI],
    "litgpt": [["litgpt[all]", "litserve", "requests", "huggingface_hub<0.30"] + FASTAPI, CU130, ["!uninstall", "torchvision"]],
    "airllm": [["airllm"] + FASTAPI, CU130],
    "llama2_c": [FASTAPI],
    "candle": [FASTAPI],
    "fermion": [["fermion-research"]] + ([CU130] if plat.IS_WIN else []),   # downloaded from the official index, never bundled
}

MSVC_PIP = {   # packages that must be compiled on this PC
    "llama_cpp_python": ('uv pip install --python "{py}" "llama-cpp-python[server]" --no-binary llama-cpp-python --reinstall-package llama-cpp-python --no-cache-dir',
                         {"CMAKE_ARGS": "-DGGML_CUDA=off -DGGML_NATIVE=OFF -DGGML_AVX2=ON -DGGML_AVX512=OFF", "CMAKE_GENERATOR": "Ninja",
                          "CMAKE_BUILD_PARALLEL_LEVEL": "16"}),
}

_MPI_DEBS = ('D=~/hub_engines/tensorrt_llm/mpi; mkdir -p $D/debs; cd $D/debs; '
             'apt-get download libopenmpi3t64 openmpi-common libhwloc15 libevent-pthreads-2.1-7t64 libevent-core-2.1-7t64 libevent-2.1-7t64 '
             'libpmix2t64 libucx0 libfabric1 libibverbs1 libnl-3-200 libnl-route-3-200 libnuma1 libltdl7 libhwloc-plugins '
             'libevent-extra-2.1-7t64 libevent-openssl-2.1-7t64 openmpi-bin libopenmpi-dev libmunge2 libevent-dev; '
             'for f in *.deb; do dpkg -x "$f" $D/root; done; '
             'for l in libmpi.so.40 libmpi.so; do ln -sf $D/root/usr/lib/x86_64-linux-gnu/openmpi/lib/libmpi.so.40 ~/hub_engines/tensorrt_llm/venv/lib/$l; done; '
             'cd ~; ')

# The Python installer uv, from its own release page, for a computer that does not have it. Kept in the engines folder.
UV_FILE = {"windows": "uv-x86_64-pc-windows-msvc.zip", "linux": "uv-x86_64-unknown-linux-gnu.tar.gz", "macos": "uv-aarch64-apple-darwin.tar.gz"}

WSL_RECIPES = {   # id -> bash text run with the engine's venv created at ~/hub_engines/<id>/venv ($P is its python)
    "vllm": 'uv pip install --python "$P" vllm --torch-backend=auto && "$P" -c "import vllm"',
    "sglang": 'uv pip install --python "$P" "sglang[all]"',
    # Aphrodite is now called Sonar. Its own installer needs Python 3.13 and a torch it does not bring, then its audio library must match its CUDA 13.2 torch.
    "aphrodite": ('uv pip install --python "$P" torch==2.11.0 torchaudio==2.11.0 torchvision --index-url https://download.pytorch.org/whl/cu130; '
                  'curl -sL https://sonar.dphn.ai/install.sh -o /tmp/sonar_install.sh && sh /tmp/sonar_install.sh --yes --backend cuda --venv ~/hub_engines/aphrodite/venv; '
                  'uv pip install --python "$P" --reinstall-package torchaudio --no-deps torchaudio --index-url https://download.pytorch.org/whl/cu132'),
    "deepspeed_mii": ('export CCACHE_DISABLE=1; uv pip install --python "$P" torch deepspeed-mii requests ujson grpcio grpcio-tools pyzmq accelerate '
                      'transformers safetensors pydantic psutil huggingface_hub fastapi uvicorn pydantic-settings openai'),
    "tensorrt_llm": 'uv pip install --python "$P" tensorrt_llm --extra-index-url https://pypi.nvidia.com; ' + _MPI_DEBS,
    "lightllm": ('export CCACHE_DISABLE=1; [ -d ~/hub_engines/lightllm/src ] || git clone https://github.com/ModelTC/lightllm ~/hub_engines/lightllm/src; '
                 'uv pip install --python "$P" torch && uv pip install --python "$P" -r ~/hub_engines/lightllm/src/requirements.txt '
                 '; uv pip install --python "$P" faust-cchardet numpy easydict rpyc xxhash atomics pillow orjson frozendict ujson websockets '
                 'partial-json-parser cupy-cuda13x xgrammar hypercorn psutil && uv pip install --python "$P" -e ~/hub_engines/lightllm/src --no-deps'),
    "lmdeploy": 'uv pip install --python "$P" lmdeploy',
    "modular_max": 'uv pip install --python "$P" modular --extra-index-url https://whl.modular.com/nightly/simple/ --prerelease allow',
    # PolyStrata's own Linux installer (setup.sh) picks the right engine for the card; the Hub gets the source ready and the scripts runnable.
    "polystrata_linux": ('[ -d ~/hub_engines/polystrata_linux/src/.git ] && git -C ~/hub_engines/polystrata_linux/src pull --ff-only || '
                         'git clone https://github.com/simplexai-labs/PolyStrata ~/hub_engines/polystrata_linux/src; '
                         'chmod +x ~/hub_engines/polystrata_linux/src/*.sh; test -f ~/hub_engines/polystrata_linux/src/setup.sh'),
    # LoRAX: source plus its Python client; the launcher is built with Rust when cargo is there (installed through rustup when missing).
    "lorax": ('[ -d ~/hub_engines/lorax/src/.git ] || git clone https://github.com/predibase/lorax ~/hub_engines/lorax/src; '
              'uv pip install --python "$P" lorax-client; '
              'command -v cargo >/dev/null 2>&1 || curl -sSf https://sh.rustup.rs | sh -s -- -y; . ~/.cargo/env; '
              'cd ~/hub_engines/lorax/src && cargo install --path launcher --root ~/hub_engines/lorax/venv && test -x ~/hub_engines/lorax/venv/bin/lorax-launcher'),
    "ktransformers": 'uv pip install --python "$P" torch==2.14.1 --index-url https://download.pytorch.org/whl/cu130; uv pip install --python "$P" ktransformers',
}
WSL_PYTHON = {"aphrodite": "3.13"}   # engines that need a different Python than 3.12


def _uv(say=None):
    """The uv program: the one on this computer, or the Hub's own copy. With say, a missing one is downloaded (checked, about 17 MB)."""
    base = os.path.join(S.engine_root(), "tools", "uv")
    own = next((os.path.join(r, plat.exe("uv")) for r, _d, f in os.walk(base) if plat.exe("uv") in f), None)
    p = shutil.which("uv") or (UV_FALLBACK if os.path.isfile(UV_FALLBACK) else None) or own
    if p or not say or not ready_engines.right_processor():
        return p
    rel = new_model_engines._json("https://api.github.com/repos/astral-sh/uv/releases/latest")
    a = next(a for a in rel["assets"] if a["name"] == UV_FILE[ready_engines.SYSTEM])
    os.makedirs(base, exist_ok=True)
    new_model_engines._unpack(new_model_engines._download(a, base, say), base)
    return _uv()


def _env():
    e = dict(os.environ)
    e["UV_CACHE_DIR"] = os.path.join(S.engine_root(), "uv_cache")
    e["UV_LINK_MODE"] = "copy"
    return e


def _run(cmd, say, cwd=None, env=None, shell=False):
    say("RUN " + (cmd if isinstance(cmd, str) else " ".join(cmd)))
    p = subprocess.Popen(cmd, cwd=cwd, env=env or _env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                         creationflags=NO_WINDOW, shell=shell)
    last = ""
    for line in p.stdout:
        line = line.rstrip()
        if line.strip():
            last = line.strip()
            say("   " + last[:200])
    p.wait()
    return p.returncode


def venv_for(eid, say):
    d = os.path.join(S.engine_root(), "venvs", eid)
    if not os.path.isfile(plat.venv_python_in(d)):
        uv = _uv(say)
        if not uv:
            raise RuntimeError("uv (the Python installer) was not found on this computer and could not be downloaded.")
        if _run([uv, "venv", "--python", "3.12", d], say) != 0:
            raise RuntimeError("Could not create the engine's Python folder.")
    return plat.venv_python_in(d)


def install_pip(eid, say):
    py = venv_for(eid, say)
    uv = _uv(say)
    for pk in PIP_RECIPES[eid]:
        if pk and pk[0] == "!uninstall":
            _run([uv, "pip", "uninstall", "--python", py] + pk[1:], say)   # fine if it was not installed
            continue
        if _run([uv, "pip", "install", "--python", py] + pk, say) != 0:
            return False
    return True


def _msvc_script(eid, lines, say, extra_path=()):
    """Runs lines inside the Visual Studio build environment (compilers on the path). Returns True when the last command worked."""
    uv = _uv()
    script = os.path.join(tempfile.gettempdir(), "enginehub_build_%s.cmd" % eid)
    out = ["@echo off", 'call "%s"' % VS]
    if uv:
        out.append('set "PATH=%s;%%PATH%%"' % os.path.dirname(uv))
    ninja = os.path.join(os.environ.get("APPDATA", ""), "Python", "Python314", "Scripts")
    for d in [ninja] + list(extra_path):
        if os.path.isdir(d):
            out.append('set "PATH=%s;%%PATH%%"' % d)
    for k, v in _env().items():
        if k.startswith("UV_"):
            out.append('set "%s=%s"' % (k, v))
    out += lines
    out.append("exit /b %ERRORLEVEL%")
    with open(script, "w") as f:
        f.write("\r\n".join(out) + "\r\n")
    return _run(["cmd.exe", "/c", script], say) == 0


def install_msvc_pip(eid, say):
    py = venv_for(eid, say)
    cmdline, extra = MSVC_PIP[eid]
    lines = ['set "%s=%s"' % (k, v) for k, v in extra.items()] + [cmdline.format(py=py)]
    return _msvc_script(eid, lines, say)


def install_wsl(eid, say):
    body = WSL_RECIPES[eid]
    py = WSL_PYTHON.get(eid, "3.12")
    sh = ('export PATH="$HOME/.local/bin:$PATH"; command -v uv >/dev/null 2>&1 || (curl -LsSf https://astral.sh/uv/install.sh | sh); '
          'export PATH="$HOME/.local/bin:$PATH"; [ -d /usr/local/cuda-13.3 ] && export CUDA_HOME=/usr/local/cuda-13.3 PATH="/usr/local/cuda-13.3/bin:$PATH"; '
          'mkdir -p ~/hub_engines/%s; [ -x ~/hub_engines/%s/venv/bin/python ] || uv venv --python %s ~/hub_engines/%s/venv; '
          'P=~/hub_engines/%s/venv/bin/python; %s') % (eid, eid, py, eid, eid, body)
    if not plat.IS_WIN and _uv(say):      # the checked copy of uv, so that no installer script from the web has to run
        sh = 'export PATH="%s:$PATH"; ' % os.path.dirname(_uv()).replace('"', "") + sh
    return _run([*plat.wsl_prefix(S.WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", sh], say, env=dict(os.environ)) == 0


# ---------- programs built here with a compiler (cmake, cargo, cl) and the Node engine ----------
def _clone(url, folder, say, recursive=False):
    if os.path.isdir(os.path.join(folder, ".git")) or os.path.isdir(folder) and os.listdir(folder):
        return True
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    return _run(["git", "clone"] + (["--recursive"] if recursive else []) + [url, folder], say) == 0


def _llvm_bin(say):
    """The clang compiler BitNet needs. Downloaded once into AI_Engines\\llvm (about 1 GB) and unpacked."""
    root = os.path.join(S.engine_root(), "llvm")
    name = "clang+llvm-%s-x86_64-pc-windows-msvc" % LLVM_VERSION
    binp = os.path.join(root, name, "bin")
    if os.path.isfile(os.path.join(binp, "clang.exe")):
        return binp
    import urllib.request
    os.makedirs(root, exist_ok=True)
    arc = os.path.join(root, name + ".tar.xz")
    if not os.path.isfile(arc) or os.path.getsize(arc) < 900_000_000:
        say("download the clang compiler (about 1 GB)")
        urllib.request.urlretrieve("https://github.com/llvm/llvm-project/releases/download/llvmorg-%s/%s.tar.xz" % (LLVM_VERSION, name.replace("+", "%2B")), arc)
    _run(["tar", "-xf", arc, "-C", root], say)
    return binp if os.path.isfile(os.path.join(binp, "clang.exe")) else None


def _cmake_server(eid, repo, extra_flags, say, recursive=False, clang=False, jobs=12):
    folder = os.path.join(S.engine_root(), eid)
    if not _clone(repo, folder, say, recursive):
        return False
    if recursive:
        _run(["git", "-C", folder, "submodule", "update", "--init", "--recursive"], say)
    path = []
    flags = "-DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF " + extra_flags
    if clang:
        lb = _llvm_bin(say)
        if not lb:
            say("the clang compiler could not be set up")
            return False
        path.append(lb)
        flags += " -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++"
    lines = ['cd /d "%s"' % folder,
             "cmake -S . -B build -G Ninja " + flags,
             "if errorlevel 1 exit /b 1",
             "cmake --build build --target llama-server -j %d" % jobs]
    return _msvc_script(eid, lines, say, extra_path=path)


def install_ik_llama(say):
    return _cmake_server("ik_llama_cpp", "https://github.com/ikawrakow/ik_llama.cpp",
                         "-DGGML_CUDA=OFF -DGGML_NATIVE=ON -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=ON -DLLAMA_BUILD_SERVER=ON", say, jobs=16)


def install_bitnet(say):
    # static libraries: the shared build leaves the i2_s kernels undefined
    return _cmake_server("bitnet_cpp", "https://github.com/microsoft/BitNet",
                         "-DBUILD_SHARED_LIBS=OFF -DLLAMA_BUILD_TOOLS=ON -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_COMMON=ON -DLLAMA_BUILD_TESTS=OFF "
                         "-DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_OPENSSL=OFF", say, recursive=True, clang=True)


def install_llama2_c(say):
    folder = os.path.join(S.engine_root(), "llama2_c")
    if not _clone("https://github.com/karpathy/llama2.c", folder, say):
        return False
    ok = _msvc_script("llama2_c", ['cd /d "%s"' % folder, "cl.exe /nologo /fp:fast /Ox /openmp /I. run.c win.c /Fe:run.exe"], say)
    return ok and install_pip("llama2_c", say)


def install_candle(say):
    """Candle: clone the source, build the Qwen2 chat example inside WSL (CPU), then make the small Python folder for the Hub's server."""
    root = os.path.join(S.engine_root(), "candle")
    if not os.path.isfile(os.path.join(root, "Cargo.toml")) and not _clone("https://github.com/huggingface/candle", root, say):
        return False
    script = ('export PATH="$HOME/.cargo/bin:$PATH"; export CARGO_TARGET_DIR="$HOME/hub_engines/candle/target"; '
              'command -v cargo >/dev/null || { curl -sSf https://sh.rustup.rs | sh -s -- -y; export PATH="$HOME/.cargo/bin:$PATH"; }; '
              'mkdir -p "$HOME/hub_engines/candle"; cd "$CANDLE_SRC" && cargo build --release --example quantized-qwen2-instruct')
    env = dict(os.environ, CANDLE_SRC="/mnt/" + root[0].lower() + root[2:].replace("\\", "/"), WSLENV="CANDLE_SRC")
    if _run([*plat.wsl_prefix("Ubuntu", None, "--exec"), "/bin/bash", "-c", script], say, env=env) != 0:
        return False
    return install_pip("candle", say)


def install_mistral_rs(say):
    root = os.path.join(S.engine_root(), "mistral_rs")
    cargo = os.path.join(os.path.expanduser("~"), ".cargo", "bin")
    lines = ['set "CARGO_TARGET_DIR=%s"' % os.path.join(root, "target"),
             'cargo install mistralrs-cli --root "%s" --locked' % root]
    return _msvc_script("mistral_rs", lines, say, extra_path=[cargo])


def install_transformers_js(say):
    folder = os.path.join(S.engine_root(), "transformers_js")
    os.makedirs(folder, exist_ok=True)
    npm = shutil.which("npm")
    if not npm:
        say("Node.js (npm) was not found on this PC.")
        return False
    if not os.path.isfile(os.path.join(folder, "package.json")):
        _run([npm, "init", "-y"], say, cwd=folder)
    return _run([npm, "install", "@huggingface/transformers"], say, cwd=folder) == 0


def install_tgi(say):
    """Text Generation Inference: Hugging Face's intel-cpu Docker image (in WSL) plus a pinned compressed-tensors so it starts."""
    sh = ("set -e; cd /tmp; mkdir -p hub_tgi_build; cd hub_tgi_build; "
          "docker pull ghcr.io/huggingface/text-generation-inference:latest-intel-cpu; "
          "printf 'FROM ghcr.io/huggingface/text-generation-inference:latest-intel-cpu\\nRUN pip install --no-cache-dir compressed-tensors==0.10.2\\n' > Dockerfile; "
          "docker build -t hub-tgi-cpu:fixed .")
    return _run([*plat.wsl_prefix(S.WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", sh], say, env=dict(os.environ)) == 0


def install_exllamav3(say):
    """TabbyAPI + ExLlamaV3 in their own Windows venv (venvs\\exllamav3): torch (CUDA 13.2) and the matching ready-made ExLlamaV3 wheel."""
    import json as _json, urllib.request, tomllib
    uv = shutil.which("uv")
    if not uv:
        say("uv was not found on this PC."); return False
    base = os.path.join(S.engine_root(), "venvs", "exllamav3")
    py = plat.venv_python_in(base)
    if not os.path.isfile(py) and _run([uv, "venv", "--python", "3.12", base], say) != 0:
        return False
    if _run([uv, "pip", "install", "--python", py, "torch==2.13.0", "--index-url", "https://download.pytorch.org/whl/cu132"], say) != 0:
        return False
    req = urllib.request.Request("https://api.github.com/repos/turboderp-org/exllamav3/releases/latest", headers={"User-Agent": "EngineHub"})
    rel = _json.load(urllib.request.urlopen(req, timeout=30))
    wheel = next((a["browser_download_url"] for a in rel["assets"] if "cu132.torch2.13.0-cp312-cp312-win_amd64" in a["name"]), None)
    if not wheel:
        say("No ready-made ExLlamaV3 wheel for torch 2.13 / CUDA 13.2 / Python 3.12 / Windows in release %s." % rel.get("tag_name")); return False
    if _run([uv, "pip", "install", "--python", py, wheel], say) != 0:
        return False
    tabby = os.path.join(S.engine_root(), "tabbyapi")
    if not os.path.isfile(os.path.join(tabby, "main.py")) and not _clone("https://github.com/theroyallab/tabbyAPI", tabby, say):
        return False
    with open(os.path.join(tabby, "pyproject.toml"), "rb") as f:
        deps = tomllib.load(f)["project"]["dependencies"]
    keep = [d for d in deps if not d.lower().startswith(("torch", "exllamav", "flash", "xformers"))]
    keep = [d for d in keep if not ("platform_system" in d and "Windows" not in d.split(";", 1)[1])]
    keep = [d.split(";")[0].strip() for d in keep]
    keep = [d for d in keep if not d.lower().startswith("uvloop")]
    if _run([uv, "pip", "install", "--python", py] + keep, say) != 0:
        return False
    return _run([py, "-c", "import exllamav3, torch; print(exllamav3.__file__, torch.__version__)"], say) == 0


# build recipes: id -> function(say) -> bool
EXTRA = {"ik_llama_cpp": install_ik_llama, "bitnet_cpp": install_bitnet, "llama2_c": install_llama2_c, "candle": install_candle,
              "mistral_rs": install_mistral_rs, "transformers_js": install_transformers_js, "tgi": install_tgi,
              "exllamav3": install_exllamav3, "tabbyapi": install_exllamav3, "exllamav2": install_exllamav3}


for _eid in new_model_engines.BY_ID:
    EXTRA[_eid] = (lambda say, _e=_eid: new_model_engines.install(_e, say))


for _eid in list(ready_engines.FILES) + ["strata"]:
    EXTRA[_eid] = (lambda say, _e=_eid: ready_engines.install(_e, say))


def can_install(eid):
    if eid in new_model_engines.BY_ID:
        return True      # ready-made for Windows, Linux and macOS
    if ready_engines.can_install(eid):
        return True
    if plat.IS_MAC and eid in WSL_RECIPES:
        return False      # these need Linux and an NVIDIA card
    if not plat.IS_WIN:
        # Windows-only recipes (Visual Studio builds, Windows release zips, winget) are not offered on Linux and macOS yet.
        # The Linux recipes (WSL_RECIPES) run natively in bash there; plain pip recipes run as they are.
        return eid in WSL_RECIPES or (eid in PIP_RECIPES and (plat.IS_LINUX or eid == "fermion"))
    return eid in PIP_RECIPES or eid in MSVC_PIP or eid in WSL_RECIPES or eid in EXTRA


def install(eid, say=print):
    """Runs the recipe. Returns (ok, message). Leaves the .ok file only when it worked."""
    if not can_install(eid):
        return False, "This engine has no installer in the Hub."
    t0 = time.time()
    try:
        if not plat.IS_WIN and eid in WSL_RECIPES:
            ok = install_wsl(eid, say)
        elif eid in EXTRA:
            ok = EXTRA[eid](say)
        elif eid in PIP_RECIPES:
            ok = install_pip(eid, say)
        elif eid in MSVC_PIP:
            ok = install_msvc_pip(eid, say)
        else:
            ok = install_wsl(eid, say)
    except Exception as ex:
        say("ERROR %s" % ex)
        return False, str(ex)
    if ok:
        S.mark_installed(eid, "installed by the Hub %s" % time.strftime("%Y-%m-%d %H:%M"))
        return True, "Installed in %d minutes." % max(1, round((time.time() - t0) / 60))
    return False, "The install did not finish. See the log."


if __name__ == "__main__":
    log = os.path.join(S.engine_root(), "venvs", "installer.log")
    os.makedirs(os.path.dirname(log), exist_ok=True)

    def say(m):
        with open(log, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), m))
    for e in sys.argv[1:]:
        say("=== %s" % e)
        ok, msg = install(e, say)
        say("RESULT %s %s %s" % (e, "OK" if ok else "FAILED", msg))
    say("ALL DONE")
