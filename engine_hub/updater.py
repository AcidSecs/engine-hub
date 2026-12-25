"""Engine updates for Engine Hub: check what is installed against the newest release, and update.
Works from the 'get' field of each catalog entry:
  winget:ID   winget list shows the installed and the available version, winget upgrade updates it
  pip:NAME    installed version from Python, newest from PyPI, pip install -U updates it
  git:URL     the engine folder is a git clone, git fetch shows how far behind, git pull --ff-only updates it
  github-release:OWNER/REPO   newest release from GitHub, downloaded next to the old one (the old folder is kept)
  npm:NAME    npm view / npm update -g
  hub:ID      a program that the Hub itself downloaded or brought along (ready_engines.py): the newest official release, next to the old one
  cargo:...   no automatic check (reported as manual)
Nothing here ever deletes anything. Old release folders stay where they are."""
import os, re, sys, json, subprocess, zipfile, urllib.request, time
import plat, ready_engines

from plat import NO_WINDOW
SPECIAL = {"ollama": "winget:Ollama.Ollama", "vllm": "wslpip:vllm"}   # vllm lives in a WSL venv, never in Windows Python
WSL_VENVS = {"vllm": "~/wsl_vllm_env"}
WSL_DISTRO = "Ubuntu"      # engines whose catalog entry says only "installed"
UA = {"User-Agent": "EngineHub-updater"}


def source(e):
    if ready_engines.managed(e["id"]) or (e["id"] == "strata" and ready_engines.strata_program()):
        return "hub:" + e["id"]
    return SPECIAL.get(e["id"]) or e.get("get", "") or ""


def kind(e):
    s = source(e)
    return s.split(":", 1)[0] if ":" in s else ""


def target(e):
    s = source(e)
    return s.split(":", 1)[1] if ":" in s else ""


def can_update(e):
    if e["id"] == "strata" and not ready_engines.strata_program():
        return False      # the Claude desktop app keeps its own copy up to date
    return kind(e) in ("hub", "pip", "wslpip", "git", "github-release", "npm") or (kind(e) == "winget" and plat.IS_WIN)


def _run(cmd, timeout=120, cwd=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, creationflags=NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except FileNotFoundError:
        return 127, "program not found: " + str(cmd[0])
    except subprocess.TimeoutExpired:
        return 124, "timed out"


def _wsl(sh, timeout=120):
    return _run([*plat.wsl_prefix(WSL_DISTRO, None, "--exec"), "/bin/bash", "-lc", sh], timeout)


def _venv_of(eid):
    """The engine's own Python folder: the one the Hub made, or one that was set up by hand before."""
    own, old = "~/hub_engines/%s/venv" % eid, WSL_VENVS.get(eid)
    return "$([ -x %s/bin/python ] && echo %s || echo %s)" % (own, own, old) if old else own


def _wsl_pip_version(venv, pkg):
    rc, out = _wsl(f'{venv}/bin/python -c "import importlib.metadata as m; print(m.version(\'{pkg}\'))" 2>/dev/null', 90)
    return out.strip().splitlines()[-1].strip() if rc == 0 and out.strip() else ""


def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _vt(v):
    """Version text -> tuple of numbers, so 0.40.9 < 0.40.21."""
    parts = re.findall(r"\d+", str(v or ""))
    return tuple(int(p) for p in parts[:6])


def newer(latest, installed):
    a, b = _vt(latest), _vt(installed)
    return bool(a) and bool(b) and a > b


def parse_winget(text, wid):
    """Reads `winget list --id X` output. Returns (installed, available) or None."""
    lines = text.splitlines()
    hi = next((i for i, l in enumerate(lines) if re.search(r"\bId\b", l) and "Version" in l), None)
    if hi is None:
        return None
    h = lines[hi]
    cols = {n: h.find(n) for n in ("Name", "Id", "Version", "Available", "Source")}
    row = next((l for l in lines[hi + 1:] if wid.lower() in l.lower() and set(l.strip()) != {"-"}), None)
    if row is None:
        return None
    order = [n for n, p in sorted(cols.items(), key=lambda kv: kv[1]) if p >= 0]
    vals = {}
    for i, n in enumerate(order):
        a = cols[n]
        b = cols[order[i + 1]] if i + 1 < len(order) else len(row)
        vals[n] = row[a:b].strip()
    return vals.get("Version", ""), vals.get("Available", "")


def _pick_asset(assets):
    best, score = None, -1
    for a in assets:
        n = a["name"].lower()
        if not (n.endswith(".zip") or n.endswith(".exe")):
            continue
        s = 0
        if "win" in n:
            s += 4
        if re.search(r"x64|amd64|x86_64", n):
            s += 3
        if any(w in n for w in ("linux", "macos", "darwin", "arm64", "aarch64", "android", "cuda12", "rocm", "vulkan", "sycl", "hip")):
            s -= 6
        if n.endswith(".zip"):
            s += 1
        if s > score:
            best, score = a, s
    return best if score >= 3 else None


def _marker(root, eid):
    return os.path.join(root, eid, ".hub_version")


def _local_version(e, root):
    eid = e["id"]
    if eid == "basalt":
        try:
            import launcher
            exe = launcher.find_exe("basalt")
            if exe:
                rc, out = _run([exe, "--version"], 20)
                m = re.search(r"v?(\d+\.\d+(?:\.\d+)*)", out)
                if m:
                    return m.group(1)
        except Exception:
            pass
    try:
        with open(_marker(root, eid), "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def check(e, root):
    """{'state': 'up to date'|'update available'|'unknown'|'manual'|'cannot check', 'installed', 'latest', 'note'}"""
    k, t = kind(e), target(e)
    r = {"id": e["id"], "kind": k, "installed": "", "latest": "", "state": "manual", "note": ""}
    try:
        if k == "winget" and not plat.IS_WIN:
            r["state"] = "cannot check"; r["note"] = "winget exists only on Windows; update it with your system's package manager"; return r
        if k == "hub" and t == "strata":
            rc, out = _run([ready_engines.strata_program(), "--version"], 60)
            r["installed"] = next(iter(re.findall(r"\d+\.\d+\.\d+", out)), "")
            r["latest"] = str(_get_json("https://api.github.com/repos/Niko1221/Strata/releases/latest").get("tag_name", "")).lstrip("v")
            r["state"] = "update available" if newer(r["latest"], r["installed"]) else "up to date"
        elif k == "hub":
            r["installed"], r["latest"] = ready_engines.version_in_use(t), ready_engines.newest(t)[0]
            r["state"] = "up to date" if r["installed"] == r["latest"] else "update available"
        elif k == "winget":
            rc, out = _run(["winget", "list", "--id", t, "--exact", "--accept-source-agreements"], 90)
            p = parse_winget(out, t)
            if not p:
                r["state"] = "cannot check"; r["note"] = "winget does not list this package"; return r
            r["installed"], r["latest"] = p[0], p[1] or p[0]
            r["state"] = "update available" if p[1] else "up to date"
        elif k == "pip":
            import importlib.metadata as md
            name = t.split("[")[0].split("=")[0]
            r["installed"] = md.version(name)
            r["latest"] = _get_json(f"https://pypi.org/pypi/{name}/json")["info"]["version"]
            r["state"] = "update available" if newer(r["latest"], r["installed"]) else "up to date"
        elif k == "wslpip":
            venv = _venv_of(e["id"])
            r["installed"] = _wsl_pip_version(venv, t)
            if not r["installed"]:
                r["state"] = "cannot check"; r["note"] = "not found in the WSL environment"; return r
            r["latest"] = _get_json(f"https://pypi.org/pypi/{t}/json")["info"]["version"]
            r["state"] = "update available" if newer(r["latest"], r["installed"]) else "up to date"
        elif k == "github-release":
            d = _get_json(f"https://api.github.com/repos/{t}/releases/latest")
            r["latest"] = str(d.get("tag_name", "")).lstrip("v")
            r["installed"] = _local_version(e, root).lstrip("v")
            if not r["installed"]:
                r["state"] = "unknown"; r["note"] = "the Hub does not know which version is installed"
            else:
                r["state"] = "update available" if newer(r["latest"], r["installed"]) else "up to date"
        elif k == "git":
            folder = os.path.join(root, e["id"])
            if not os.path.isdir(os.path.join(folder, ".git")):
                r["state"] = "unknown"; r["note"] = "not a git folder"; return r
            _run(["git", "-C", folder, "fetch", "--quiet"], 90)
            rc, out = _run(["git", "-C", folder, "rev-list", "--count", "HEAD..@{u}"], 30)
            n = int(out.strip() or 0) if rc == 0 and out.strip().isdigit() else None
            if n is None:
                r["state"] = "unknown"; r["note"] = "git could not compare"
            else:
                r["state"] = "update available" if n else "up to date"; r["latest"] = f"{n} new changes" if n else ""
        elif k == "npm":
            rc, out = _run(["npm", "view", t, "version"], 60)
            r["latest"] = out.strip().splitlines()[-1] if rc == 0 and out.strip() else ""
            rc, out = _run(["npm", "ls", "-g", t, "--depth=0", "--json"], 60)
            try:
                r["installed"] = json.loads(out)["dependencies"][t]["version"]
            except Exception:
                r["installed"] = ""
            if r["installed"] and r["latest"]:
                r["state"] = "update available" if newer(r["latest"], r["installed"]) else "up to date"
            else:
                r["state"] = "unknown"
        else:
            r["note"] = "no automatic update for this engine"
    except Exception as ex:
        r["state"] = "cannot check"; r["note"] = str(ex)[:160]
    return r


def _download(url, dest, say):
    part = dest + ".part"
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0); got = 0; last = 0
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b); got += len(b)
            if total and time.time() - last > 2:
                say(f"downloading {got * 100 // total}%"); last = time.time()
    os.replace(part, dest)


def update(e, root, say=lambda s: None):
    """Updates one engine. Returns (ok, message). Stop the engine first if the Hub started it."""
    k, t = kind(e), target(e)
    try:
        if k == "winget" and not plat.IS_WIN:
            return False, "winget exists only on Windows; update it with your system's package manager"
        if k == "hub":
            ready_engines.install(t, say)
            return True, "updated"
        if k == "winget":
            rc, out = _run(["winget", "upgrade", "--id", t, "--exact", "--silent", "--accept-package-agreements",
                            "--accept-source-agreements"], 900)
            ok = rc == 0 or "No available upgrade" in out or "No newer package" in out
            return ok, ("updated" if rc == 0 else out.strip().splitlines()[-1] if out.strip() else f"winget exit {rc}")
        if k == "pip":
            rc, out = _run([sys.executable, "-m", "pip", "install", "-U", t], 900)
            return rc == 0, ("updated" if rc == 0 else out.strip().splitlines()[-1])
        if k == "wslpip":
            venv = _venv_of(e["id"])
            say("updating")
            rc, out = _wsl(f'(command -v uv >/dev/null && uv pip install --python {venv}/bin/python -U {t}) || {venv}/bin/python -m pip install -U {t}', 1800)
            return rc == 0, ("updated" if rc == 0 else (out.strip().splitlines() or ["WSL update failed"])[-1])
        if k == "git":
            folder = os.path.join(root, e["id"])
            rc, out = _run(["git", "-C", folder, "pull", "--ff-only"], 300)
            return rc == 0, ("updated" if rc == 0 else out.strip().splitlines()[-1])
        if k == "npm":
            rc, out = _run(["npm", "update", "-g", t], 600)
            return rc == 0, ("updated" if rc == 0 else out.strip().splitlines()[-1])
        if k == "github-release":
            d = _get_json(f"https://api.github.com/repos/{t}/releases/latest")
            a = _pick_asset(d.get("assets") or [])
            if not a:
                return False, "no Windows download found in the newest release"
            tag = str(d.get("tag_name", ""))
            base = os.path.join(root, e["id"]); os.makedirs(base, exist_ok=True)
            fn = os.path.join(base, a["name"])
            say(f"downloading {a['name']}")
            _download(a["browser_download_url"], fn, say)
            if a.get("size") and os.path.getsize(fn) != a["size"]:
                return False, "the download is incomplete (size does not match)"
            import hashlib
            with open(fn, "rb") as f:
                got = "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()
            if got != a.get("digest"):
                return False, "the download does not match the checksum that GitHub gives, so it was not unpacked"
            if fn.lower().endswith(".zip"):
                dest = os.path.join(base, os.path.splitext(a["name"])[0])
                if os.path.isdir(dest) and os.listdir(dest):
                    dest = dest + "_" + time.strftime("%Y%m%d%H%M%S")      # never write over an older folder
                say("unpacking")
                with zipfile.ZipFile(fn) as z:
                    z.extractall(dest)
                if e["id"] == "basalt":
                    ok, msg = _basalt_env(dest, say)
                    if not ok:
                        return False, msg
            with open(_marker(root, e["id"]), "w", encoding="utf-8") as f:
                f.write(tag)
            return True, f"updated to {tag}"
        return False, "no automatic update for this engine"
    except Exception as ex:
        return False, str(ex)[:200]


def _basalt_env(folder, say):
    """Basalt needs its own Python environment next to the program."""
    req = os.path.join(folder, "requirements.txt")
    if not os.path.isfile(req):
        return True, ""
    say("setting up Basalt's Python environment")
    rc, out = _run(["uv", "venv", ".venv", "--python", "3.12"], 300, cwd=folder)
    if rc != 0:
        return False, "uv venv failed: " + out.strip()[-120:]
    rc, out = _run(["uv", "pip", "install", "-r", "requirements.txt", "--python", plat.venv_python(folder)], 900, cwd=folder)
    return rc == 0, ("" if rc == 0 else "uv pip failed: " + out.strip()[-120:])


def candidates(engines, state_of):
    """Engines the Hub can update that are on this PC."""
    return [e for e in engines if can_update(e) and state_of(e) in ("installed", "downloaded")]
