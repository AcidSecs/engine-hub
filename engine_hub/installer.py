"""Engine installer: gives the Hub's Install button something to run. Reusable module.
Each engine has a recipe: a short list of steps that put it in its own folder and leave a small ".ok" file
(B:\\B Drive\\AI_Engines\\installed\\<id>.ok) when it worked. Nothing is ever deleted; re-running only adds what is missing.
Step kinds:
  ("pip", [pip arguments...])         install into the engine's own Python folder (AI_Engines\\venvs\\<id>) with uv
  ("msvc", "command line", {env})     run a command inside the Visual Studio build environment (compilers on the path)
  ("cmd", [args], cwd)                run a program
  ("wsl", "bash text")                run inside WSL (Ubuntu), after the engine folder ~/hub_engines/<id> exists
Command line:  python installer.py <engine id> [<engine id> ...]"""
import os, sys, subprocess, shutil, time, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serve_specs as S

NO_WINDOW = 0x08000000
VS = r"C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat"
UV_FALLBACK = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
                           "astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe", "uv.exe")
TORCH = ["--extra-index-url", "https://download.pytorch.org/whl/cu124"]
FASTAPI = ["fastapi", "uvicorn"]

# Windows engines that are Python packages: venv id -> list of pip argument lists
PIP_RECIPES = {
    "onnxruntime_genai": [["onnxruntime-genai-cuda", "numpy"] + FASTAPI],
    "openvino_genai": [["openvino-genai"] + FASTAPI],
    "mnn": [["MNN", "numpy"] + FASTAPI],
    "litgpt": [["torch", "torchvision"] + TORCH, ["litgpt[all]"] + FASTAPI],
    "airllm": [["torch"] + TORCH, ["airllm"] + FASTAPI],
    "lmdeploy": [["torch"] + TORCH, ["lmdeploy"]],
    "modular_max": [["modular", "--extra-index-url", "https://whl.modular.com/nightly/simple/", "--prerelease", "allow"]],
}

MSVC_PIP = {   # packages that must be compiled on this PC
    "llama_cpp_python": ('uv pip install --python "{py}" "llama-cpp-python[server]" --no-binary llama-cpp-python --reinstall-package llama-cpp-python --no-cache-dir',
                         {"CMAKE_ARGS": "-DGGML_CUDA=off -DGGML_NATIVE=OFF -DGGML_AVX2=ON -DGGML_AVX512=OFF", "CMAKE_GENERATOR": "Ninja",
                          "CMAKE_BUILD_PARALLEL_LEVEL": "16"}),
}

WSL_RECIPES = {   # id -> bash text run with the engine's venv created at ~/hub_engines/<id>/venv
    "sglang": 'uv pip install --python "$P" "sglang[all]"',
    "aphrodite": 'uv pip install --python "$P" aphrodite-engine',
    "deepspeed_mii": 'uv pip install --python "$P" torch deepspeed-mii fastapi uvicorn',
    "tensorrt_llm": 'uv pip install --python "$P" tensorrt_llm --extra-index-url https://pypi.nvidia.com',
    "lightllm": ('[ -d ~/hub_engines/lightllm/src ] || git clone https://github.com/ModelTC/lightllm ~/hub_engines/lightllm/src; '
                 'uv pip install --python "$P" torch && uv pip install --python "$P" -r ~/hub_engines/lightllm/src/requirements.txt '
                 '&& uv pip install --python "$P" -e ~/hub_engines/lightllm/src --no-deps'),
}


def _uv():
    return shutil.which("uv") or (UV_FALLBACK if os.path.isfile(UV_FALLBACK) else None)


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
    if not os.path.isfile(os.path.join(d, "Scripts", "python.exe")):
        uv = _uv()
        if not uv:
            raise RuntimeError("uv (the Python installer) was not found on this PC.")
        if _run([uv, "venv", "--python", "3.12", d], say) != 0:
            raise RuntimeError("Could not create the engine's Python folder.")
    return os.path.join(d, "Scripts", "python.exe")


def install_pip(eid, say):
    py = venv_for(eid, say)
    uv = _uv()
    for pk in PIP_RECIPES[eid]:
        if _run([uv, "pip", "install", "--python", py] + pk, say) != 0:
            return False
    return True


def install_msvc_pip(eid, say):
    py = venv_for(eid, say)
    cmdline, extra = MSVC_PIP[eid]
    uv = _uv()
    script = os.path.join(tempfile.gettempdir(), "enginehub_build_%s.cmd" % eid)
    lines = ["@echo off", 'call "%s"' % VS, 'set "PATH=%s;%%PATH%%"' % os.path.dirname(uv)]
    ninja = os.path.join(os.environ.get("APPDATA", ""), "Python", "Python314", "Scripts")
    if os.path.isdir(ninja):
        lines.append('set "PATH=%s;%%PATH%%"' % ninja)
    for k, v in extra.items():
        lines.append('set "%s=%s"' % (k, v))
    for k, v in _env().items():
        if k.startswith("UV_"):
            lines.append('set "%s=%s"' % (k, v))
    lines.append(cmdline.format(py=py))
    lines.append("exit /b %ERRORLEVEL%")
    with open(script, "w") as f:
        f.write("\r\n".join(lines) + "\r\n")
    return _run(["cmd.exe", "/c", script], say) == 0


def install_wsl(eid, say):
    body = WSL_RECIPES[eid]
    sh = ('export PATH="$HOME/.local/bin:$PATH"; command -v uv >/dev/null 2>&1 || (curl -LsSf https://astral.sh/uv/install.sh | sh); '
          'export PATH="$HOME/.local/bin:$PATH"; export CUDA_HOME=/usr/local/cuda-13.3; export PATH="$CUDA_HOME/bin:$PATH"; '
          'mkdir -p ~/hub_engines/%s; [ -x ~/hub_engines/%s/venv/bin/python ] || uv venv --python 3.12 ~/hub_engines/%s/venv; '
          'P=~/hub_engines/%s/venv/bin/python; %s') % (eid, eid, eid, eid, body)
    return _run(["wsl.exe", "-d", S.WSL_DISTRO, "--exec", "/bin/bash", "-lc", sh], say, env=dict(os.environ)) == 0


# programs that come as a ready-made Windows zip on GitHub: id -> (repo, pattern the file name must match)
GH_RELEASES = {
    "kinetic": ("Veloresearch/kinetic", r"windows-x86_64-cuda\.zip$"),
    "rai": ("Classevelabs/rai", r"x86_64-pc-windows-msvc\.zip$"),
}


def install_gh_release(eid, say):
    import json, re, urllib.request, zipfile
    repo, pat = GH_RELEASES[eid]
    req = urllib.request.Request("https://api.github.com/repos/%s/releases/latest" % repo, headers={"User-Agent": "enginehub"})
    rel = json.load(urllib.request.urlopen(req, timeout=60))
    asset = next((a for a in rel["assets"] if re.search(pat, a["name"])), None)
    if not asset:
        say("no matching file in the latest release of " + repo)
        return False
    dest = os.path.join(S.engine_root(), eid, "release")
    os.makedirs(dest, exist_ok=True)
    zpath = os.path.join(dest, asset["name"])
    if not os.path.isfile(zpath) or os.path.getsize(zpath) != asset["size"]:
        say("download %s (%d MB)" % (asset["name"], asset["size"] // 1000000))
        urllib.request.urlretrieve(asset["browser_download_url"], zpath)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(dest)
    say("unpacked into " + dest)
    return True


# build recipes added by other modules (cargo, cmake, npm ...) register here: id -> function(say) -> bool
EXTRA = {eid: (lambda say, _e=eid: install_gh_release(_e, say)) for eid in GH_RELEASES}


def can_install(eid):
    return eid in PIP_RECIPES or eid in MSVC_PIP or eid in WSL_RECIPES or eid in EXTRA


def install(eid, say=print):
    """Runs the recipe. Returns (ok, message). Leaves the .ok file only when it worked."""
    if not can_install(eid):
        return False, "This engine has no installer in the Hub."
    t0 = time.time()
    try:
        if eid in PIP_RECIPES:
            ok = install_pip(eid, say)
        elif eid in MSVC_PIP:
            ok = install_msvc_pip(eid, say)
        elif eid in WSL_RECIPES:
            ok = install_wsl(eid, say)
        else:
            ok = EXTRA[eid](say)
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
