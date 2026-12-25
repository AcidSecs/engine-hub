"""The engines most people start with, ready on Windows, Linux and macOS. Reusable module (no Qt).

  llama.cpp   comes INSIDE Engine Hub (the official build: Vulkan on Windows and Linux, Metal on a Mac, the processor everywhere). One click gets the
              newest official build, on an NVIDIA card the faster CUDA build
  Ollama      one click: the official release, unpacked into the Hub's own engines folder. An Ollama that is already on the computer is used as it is
  vLLM        one click: the official Python package in a folder of its own (Linux, and Linux inside Windows). It needs an NVIDIA card
  Strata      one click: Strata's own installer, which checks its signed release itself
  KoboldCpp, llamafile, llama-swap, Kinetic, RAI   one click: the official program from the newest GitHub release

Every file from GitHub is checked against the SHA-256 that GitHub gives for it before anything is unpacked or started. Nothing is deleted: a newer version
goes into its own folder next to the old one. Licences of what ships with the Hub are in licenses/ and in Help > Credits."""
import os, re, glob, shutil, subprocess, sys, tarfile, time
import plat

HERE = os.path.dirname(os.path.abspath(__file__))
SYSTEM = "windows" if plat.IS_WIN else "macos" if plat.IS_MAC else "linux"
DONE = "READY.txt"          # written into a version's folder as the very last step, so a half-finished download is never used

# id -> (repository, {system: pattern of the file name, or (pattern with an NVIDIA card, pattern without)}). \Z ends every pattern, so ".sig" files never match.
FILES = {
    "llama_cpp": ("ggml-org/llama.cpp", {
        "windows": (r"llama-b\d+-bin-win-cuda-%s[.\d]*-x64\.zip\Z", r"llama-b\d+-bin-win-vulkan-x64\.zip\Z"),
        "linux": (r"llama-b\d+-bin-ubuntu-cuda-%s[.\d]*-x64\.tar\.gz\Z", r"llama-b\d+-bin-ubuntu-vulkan-x64\.tar\.gz\Z"),
        "macos": r"llama-b\d+-bin-macos-arm64\.tar\.gz\Z"}),
    "ollama": ("ollama/ollama", {
        "windows": r"ollama-windows-amd64\.zip\Z", "linux": r"ollama-linux-amd64\.tar\.zst\Z", "macos": r"ollama-darwin\.tgz\Z"}),
    "koboldcpp": ("LostRuins/koboldcpp", {
        "windows": (r"koboldcpp\.exe\Z", r"koboldcpp-nocuda\.exe\Z"), "linux": (r"koboldcpp-linux-x64\Z", r"koboldcpp-linux-x64-nocuda\Z"),
        "macos": r"koboldcpp-mac-arm64\Z"}),
    "llamafile": ("mozilla-ai/llamafile", dict.fromkeys(("windows", "linux", "macos"), r"llamafile-[\d.]+\Z")),
    "llama_swap": ("mostlygeek/llama-swap", {
        "windows": r"llama-swap_\d+_windows_amd64\.zip\Z", "linux": r"llama-swap_\d+_linux_amd64\.tar\.gz\Z", "macos": r"llama-swap_\d+_darwin_arm64\.tar\.gz\Z"}),
    "kinetic": ("Veloresearch/kinetic", {
        "windows": (r"kinetic-.*-windows-x86_64-cuda\.zip\Z", r"kinetic-.*-windows-x86_64-cpu\.zip\Z"),
        "linux": (r"kinetic-.*-linux-x86_64-cuda\.tar\.gz\Z", r"kinetic-.*-linux-x86_64-cpu\.tar\.gz\Z"), "macos": r"kinetic-.*-macos-arm64-metal\.tar\.gz\Z"}),
    "rai": ("Classevelabs/rai", {
        "windows": r"rai-.*-x86_64-pc-windows-msvc\.zip\Z", "linux": r"rai-.*-x86_64-unknown-linux-gnu\.tar\.gz\Z", "macos": r"rai-.*-aarch64-apple-darwin\.tar\.gz\Z"}),
}
# the NVIDIA files that llama.cpp puts in a second download
CUDA_FILES = {"windows": r"cudart-llama-bin-win-cuda-%s[.\d]*-x64\.zip\Z", "linux": r"cudart-llama-b\d+-bin-ubuntu-cuda-%s[.\d]*-x64\.tar\.gz\Z"}
PROGRAM = {"llama_cpp": "llama-server", "ollama": "ollama", "koboldcpp": "koboldcpp", "llamafile": "llamafile", "llama_swap": "llama-swap", "kinetic": "kinetic", "rai": "rai"}
SINGLE = {"koboldcpp", "llamafile"}         # one program file, nothing to unpack
FOUND_BY_US = {"llama_cpp", "ollama", "strata"}      # these are looked up here, not by "is there a file in the folder"
STRATA_FILES = "https://github.com/Niko1221/Strata/releases/latest"


def engine_root():
    import serve_specs
    return serve_specs.engine_root()


# ------------------------------------------------------------------ the copy that comes with the Hub
def bundled_folder():
    """engines/ next to the program (Windows, Linux), in Contents/Resources (Mac), or next to the source code."""
    prog = os.path.dirname(os.path.abspath(sys.executable))
    for base in (prog, os.path.join(os.path.dirname(prog), "Resources"), HERE, os.path.dirname(HERE)):
        d = os.path.join(base, "engines")
        if os.path.isfile(os.path.join(d, "llama_cpp", plat.exe("llama-server"))):
            return d
    return None


def bundled_llama():
    d = bundled_folder()
    return os.path.join(d, "llama_cpp", plat.exe("llama-server")) if d else None


def bundled_version():
    d = bundled_folder()
    try:
        with open(os.path.join(d, "llama_cpp", "VERSION.txt"), encoding="utf-8") as f:
            return f.read().split()[0]
    except (OSError, TypeError, IndexError):
        return ""


# ------------------------------------------------------------------ what the Hub downloaded
def versions(eid):
    """[(version, folder)] of the finished downloads, newest first."""
    base = os.path.join(engine_root(), eid)
    out = []
    for f in glob.glob(os.path.join(glob.escape(base), "*", DONE)):
        try:
            out.append((os.path.getmtime(f), os.path.basename(os.path.dirname(f)), os.path.dirname(f)))
        except OSError:
            pass
    return [(v, d) for _t, v, d in sorted(out, reverse=True)]


def hub_program(eid):
    """The program the Hub downloaded, or None."""
    want = plat.exe(PROGRAM[eid])
    for _v, d in versions(eid):
        for root, _dirs, files in os.walk(d):
            if want in files:
                return os.path.join(root, want)
    return None


def find(eid):
    """The program to start: the Hub's own newest download, then one that is on the computer, then the one that comes with the Hub."""
    if eid == "strata":
        return strata_program()
    p = hub_program(eid) or shutil.which(PROGRAM[eid]) or _system_copy(eid)
    return p or (bundled_llama() if eid == "llama_cpp" else None)


def _system_copy(eid):
    if eid == "ollama":
        c = [os.path.join(plat.local_programs_dir(), "Ollama", "ollama.exe")] if plat.IS_WIN else ["/usr/local/bin/ollama", "/usr/bin/ollama", "/opt/homebrew/bin/ollama", "/Applications/Ollama.app/Contents/Resources/ollama"]
        return next((x for x in c if os.path.isfile(x)), None)
    if eid == "llama_cpp" and plat.IS_WIN:
        base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
        return next(iter(glob.glob(os.path.join(glob.escape(base), "ggml.llamacpp*", "llama-server.exe"))), None)
    if eid == "llama_cpp":
        return next((x for x in ("/usr/local/bin/llama-server", "/opt/homebrew/bin/llama-server") if os.path.isfile(x)), None)
    return None


def strata_program():
    """Strata's own start program, or None. Its installer puts it into the user's folder, without administrator rights."""
    p = shutil.which("strata")
    if p:
        return p
    if plat.IS_WIN:
        b = os.path.join(os.environ.get("STRATA_DATA_DIR") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Strata"), "terminal", "current", "bin")
        c = [os.path.join(b, n) for n in ("strata.exe", "strata.cmd", "strata.bat")]
    else:
        c = [os.path.join(os.path.expanduser("~"), ".local", "bin", "strata")]
    return next((x for x in c if os.path.isfile(x)), None)


def strata_in_claude():
    """True when the Claude desktop app set Strata up for itself. That copy lives inside the app's own folder and the app starts it."""
    if not plat.IS_WIN:
        return False
    return bool(glob.glob(os.path.join(glob.escape(os.environ.get("LOCALAPPDATA", "")), "Packages", "Claude_*", "LocalCache", "Local", "Strata", "terminal", "current")))


def is_here(eid):
    """Is the engine on this computer? Only for the engines in FOUND_BY_US."""
    return bool(find(eid)) or (eid == "strata" and strata_in_claude())


def uses_bundled(eid="llama_cpp"):
    p = find(eid)
    return bool(p) and p == bundled_llama()


# ------------------------------------------------------------------ this computer
def _cards():
    """[(name, driver version)] of the NVIDIA cards."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"], capture_output=True, text=True, timeout=20, creationflags=plat.NO_WINDOW)
        return [tuple(x.strip() for x in l.rsplit(",", 1)) for l in r.stdout.splitlines() if "," in l] if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        return []


_CARDS = {"seen": None}


def cuda():
    """'13' or '12' for the NVIDIA build that fits the driver, '' without an NVIDIA card. CUDA 13 needs driver 580 or newer."""
    if plat.IS_MAC:
        return ""
    if _CARDS["seen"] is None:
        _CARDS["seen"] = _cards()
    try:
        return ("13" if min(int(d.split(".")[0]) for _n, d in _CARDS["seen"]) >= 580 else "12") if _CARDS["seen"] else ""
    except ValueError:
        return ""


def right_processor():
    """The ready-made files are for 64-bit Intel and AMD processors (Windows, Linux) and for Apple Silicon (Mac)."""
    return plat.machine_is_intel() != plat.IS_MAC


def can_install(eid):
    if eid == "strata":
        return True
    return eid in FILES and right_processor()


def nvidia_better():
    """True when the llama.cpp in use is the one that came with the Hub, and an NVIDIA card is here that the CUDA build would use better."""
    return uses_bundled("llama_cpp") and bool(cuda())


# ------------------------------------------------------------------ download
def pattern(eid):
    p = FILES[eid][1][SYSTEM]
    if isinstance(p, tuple):
        c = cuda()
        p = (p[0] % c if "%s" in p[0] else p[0]) if c else p[1]
    return re.compile(p)


def newest(eid):
    """(version, [files]) of the newest official release that has a file for this computer."""
    import new_model_engines as N
    want, c = pattern(eid), cuda()
    extra = re.compile(CUDA_FILES[SYSTEM] % c) if eid == "llama_cpp" and c else None
    # llama.cpp publishes a build several times a day, and a brand-new one can still be missing files
    for rel in N._json("https://api.github.com/repos/%s/releases?per_page=15" % FILES[eid][0]):
        if rel.get("draft") or (rel.get("prerelease") and eid != "llama_cpp"):
            continue
        a = next((a for a in rel["assets"] if want.match(a["name"])), None)
        b = next((a for a in rel["assets"] if extra.match(a["name"])), None) if extra else None
        if a and (b or not extra) and re.fullmatch(r"[A-Za-z0-9._-]{1,60}", rel["tag_name"]):
            return rel["tag_name"], [a] + ([b] if b else [])
    raise RuntimeError("The newest releases of %s have no file for this computer." % FILES[eid][0])


def _unpack_zst(path, dest):
    try:
        from compression import zstd            # Python 3.14 and newer
        f = zstd.open(path, "rb")
    except ImportError:
        import zstandard
        f = zstandard.open(path, "rb")
    with f, tarfile.open(fileobj=f, mode="r|") as t:
        t.extractall(dest, filter="data")       # "data" refuses names and links that leave the folder


def install(eid, say=print):
    if eid == "strata":
        return _install_strata(say)
    import new_model_engines as N
    if not right_processor():
        raise RuntimeError("There is no ready-made file for this processor. The project page explains how to build it.")
    ver, assets = newest(eid)
    dest = os.path.join(engine_root(), eid, ver + ("-cuda" + cuda() if len(assets) > 1 else ""))
    keep = os.path.join(engine_root(), eid, "downloads")
    os.makedirs(dest, exist_ok=True); os.makedirs(keep, exist_ok=True)
    say("%s %s from github.com/%s (%d MB)" % (eid, ver, FILES[eid][0], sum(a["size"] for a in assets) // 1000000))
    target = dest
    for n, a in enumerate(assets):
        path = N._download(a, keep, say)
        if eid in SINGLE:
            shutil.copy2(path, os.path.join(dest, plat.exe(PROGRAM[eid])))
            continue
        say("unpacking " + a["name"])
        if path.endswith(".tar.zst"):
            _unpack_zst(path, dest)
        else:
            N._unpack(path, target, flat=n > 0)
        if n == 0:                              # the NVIDIA files belong next to the program
            target = next((r for r, _d, f in os.walk(dest) if plat.exe(PROGRAM[eid]) in f), dest)
    prog = next((os.path.join(r, plat.exe(PROGRAM[eid])) for r, _d, f in os.walk(dest) if plat.exe(PROGRAM[eid]) in f), None)
    if not prog:
        raise RuntimeError("%s is missing after unpacking." % PROGRAM[eid])
    if not plat.IS_WIN:
        os.chmod(prog, 0o755)
    with open(os.path.join(dest, DONE), "w", encoding="utf-8") as f:
        f.write("%s %s, checked and unpacked by Engine Hub %s\n%s\n" % (PROGRAM[eid], ver, time.strftime("%Y-%m-%d %H:%M"), "\n".join("%s %s" % (a.get("digest"), a["name"]) for a in assets)))
    say("ready: " + prog)
    return True


def _install_strata(say):
    """Runs the installer from Strata's own release page. It checks the checksum and the signature of what it installs. No administrator rights."""
    import new_model_engines as N
    name = "install.ps1" if plat.IS_WIN else "install.sh"
    if plat.IS_MAC and plat.machine_is_intel():
        raise RuntimeError("Strata for Mac needs Apple Silicon (M1 or newer).")
    rel = N._json("https://api.github.com/repos/Niko1221/Strata/releases/latest")
    a = next((a for a in rel["assets"] if a["name"] == name), None)
    if not a:
        raise RuntimeError("Strata's newest release has no installer for this system.")
    keep = os.path.join(engine_root(), "strata", rel["tag_name"] if re.fullmatch(r"[A-Za-z0-9._-]{1,60}", rel["tag_name"]) else "installer")
    os.makedirs(keep, exist_ok=True)
    path = N._download(a, keep, say)
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", path] if plat.IS_WIN else ["/bin/sh", path]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=plat.NO_WINDOW)
    last = ""
    for line in p.stdout:
        if line.strip():
            last = line.strip(); say("   " + last[:200])
    if p.wait() != 0:
        raise RuntimeError("Strata's installer stopped: " + last[:300])
    if not strata_program():
        raise RuntimeError("Strata's installer finished, but its program was not found.")
    return True


# ------------------------------------------------------------------ versions, for the Update button
def managed(eid):
    """True when the copy in use is the Hub's own (downloaded or built in), so that the Hub updates it, and not winget or the system."""
    return eid in FILES and (bool(hub_program(eid)) or uses_bundled(eid))


def version_in_use(eid):
    if hub_program(eid):
        return re.sub(r"-cuda\d+$", "", versions(eid)[0][0])
    return bundled_version() if eid == "llama_cpp" and uses_bundled() else ""


# ------------------------------------------------------------------ Strata as an engine of the Hub
def strata_spec(cfg, hw, port):
    """Strata starts in the background and its start command returns, so the launcher watches the port instead of the process."""
    import serve_specs as S
    exe = strata_program()
    if not exe:
        raise RuntimeError("The Strata on this PC belongs to the Claude desktop app, which starts it itself. Press Install to get one that the Hub can start."
                           if strata_in_claude() else "Strata is not installed yet. Press Download for it in the Hub first.")
    model = S.need_model(cfg, (".gguf", ".strata"), "a .gguf or .strata file, or the folder of a model that Strata supports")
    args = [exe, "launch", "--model-path", model, "--context", str(S.ctx_tokens(cfg)), "--port", str(port), "--access", "local", "--no-api-key", "--yes", "--no-tui"]
    return {"args": args, "cwd": None, "ready": ["/health"], "alias": "", "service": True, "stop_cmd": [exe, "launch", "--stop"]}
