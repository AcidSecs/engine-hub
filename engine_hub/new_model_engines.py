"""Engines for brand-new models: ready-made llama.cpp builds from https://github.com/AcidSecs/engine-hub-engines. Reusable module.
llama.cpp and the code for each model are other people's work (named in each entry, MIT licence). The list is engines.json of that page; only engines that ran
their model properly on at least one system are shown. new_model_list.py is the copy that comes with the Hub; refresh() fetches the newest one, which is used from
the next start, so a new engine does not need a new Hub version.
install() downloads the file for this system, checks its SHA-256 against the one GitHub gives, and unpacks it into the Hub's own folder. Nothing is deleted."""
import hashlib, json, os, re, shutil, tarfile, urllib.request, zipfile
import plat
from new_model_list import LIST

REPO = "AcidSecs/engine-hub-engines"
KEY = "windows" if plat.IS_WIN else "macos" if plat.IS_MAC else "linux"
FILE = {"windows": "-windows-x64-cuda13.zip", "macos": "-macos-arm64-metal.tar.gz", "linux": "-linux-x64-cuda13.tar.gz"}[KEY]
CUDA = {"windows": r"^cudart-llama-bin-win-cuda-13[.0-9]*-x64\.zip$", "linux": r"^cudart-llama-.*ubuntu-cuda-13[.0-9]*-x64\.tar\.gz$"}.get(KEY)
LIST_URL = "https://raw.githubusercontent.com/%s/main/engines.json" % REPO
CACHE = os.path.join(plat.data_dir(), "new_model_engines.json")
TEXTS = ("id", "name", "model", "source", "ref", "pull_request", "model_code_by", "our_changes", "release", "why")


def _good(x):
    """Is this entry complete and harmless? Everything else in the file is ignored."""
    try:
        return (all(isinstance(x[k], str) and len(x[k]) < 600 for k in TEXTS) and re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,40}", x["id"]) and re.fullmatch(r"[A-Za-z0-9._-]{1,60}", x["release"])
                and x["source"].startswith("https://github.com/") and (not x["pull_request"] or x["pull_request"].startswith("https://github.com/"))
                and set(x["status"]) == {"linux", "windows", "macos"} and all(isinstance(v, str) and len(v) < 300 for v in x["status"].values())
                and any(v.lower().startswith("tested") for v in x["status"].values()))
    except (KeyError, TypeError, AttributeError):
        return False


def _read():
    try:
        with open(CACHE, encoding="utf-8") as f:
            got = [x for x in json.load(f) if _good(x)]
    except (OSError, ValueError, TypeError):
        got = []
    have = {x["id"] for x in got}
    return got + [x for x in LIST if x["id"] not in have]


def refresh():
    """Fetches the newest list. Returns the names that are new; they show up at the next start. Never raises."""
    try:
        req = urllib.request.Request(LIST_URL, headers={"User-Agent": "enginehub"})
        got = [x for x in json.loads(urllib.request.urlopen(req, timeout=20).read(500000)) if _good(x)]
        if not got:
            return []
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE + ".new", "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(CACHE + ".new", CACHE)
        known = {x["id"] for x in BY_ID.values()}
        return [x["name"] for x in got if x["id"] not in known]
    except Exception:
        return []


BY_ID = {"llamacpp_" + re.sub(r"[^a-z0-9]+", "_", x["id"]): x for x in _read()}
_NAMES = {"linux": "Linux", "windows": "Windows", "macos": "Mac"}


def catalog():
    out = []
    for eid, x in BY_ID.items():
        tested = " ".join("%s: %s." % (_NAMES[k], v) for k, v in x["status"].items())
        out.append({"id": eid, "name": x["name"], "runs": "native", "get": "hub-engine", "link": x["pull_request"] or x["source"] + "/tree/" + x["ref"],
                    "short": "Runs %s. A special build of llama.cpp, ready to install." % x["model"],
                    "how": "%s This is llama.cpp with the extra code for that one model. Press Install: the Hub downloads the ready-made build from its own page (%s) and checks it. "
                           "Our changes: %s" % (x["why"], "github.com/" + REPO, x["our_changes"]),
                    "why": "Without it you would have to build the engine from source yourself. Tested with the real model? " + tested,
                    "best": "%s as a .gguf file, on an NVIDIA card (Windows, Linux) or an Apple Silicon Mac." % x["model"],
                    "when": "Only for this model. When the main llama.cpp opens it, use that instead. Credits: llama.cpp by Georgi Gerganov and the ggml authors; the code for this model by %s. MIT licence. "
                            "This is an unofficial build, so report problems at Engine Hub, not to them." % x["model_code_by"]})
    return out


def _json(url):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "enginehub"}), timeout=60))


def _download(asset, folder, say):
    if not re.fullmatch(r"[A-Za-z0-9._-]+", asset["name"]):
        raise RuntimeError("The file name in the release is not a plain name. Nothing was downloaded.")
    path = os.path.join(folder, asset["name"])
    want = (asset.get("digest") or "").replace("sha256:", "")

    def sha():
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while b := f.read(1 << 22):
                h.update(b)
        return h.hexdigest()
    if not (os.path.isfile(path) and os.path.getsize(path) == asset["size"]):
        say("download %s (%d MB)" % (asset["name"], asset["size"] // 1000000))
        req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "enginehub"})
        with urllib.request.urlopen(req, timeout=120) as r, open(path, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
    if not want:
        raise RuntimeError("GitHub gave no checksum for " + asset["name"] + ". Nothing was unpacked.")
    if sha() != want:
        raise RuntimeError("The download of %s is damaged (wrong checksum). Nothing was unpacked. Press Install again." % asset["name"])
    say("checksum is right")
    return path


def _unpack(path, dest, flat=False):
    if path.endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                if i.is_dir():
                    continue
                name = os.path.basename(i.filename) if flat else i.filename
                to = os.path.realpath(os.path.join(dest, name))
                if not to.startswith(os.path.realpath(dest) + os.sep):
                    raise RuntimeError("The file holds a path that leaves its folder. Nothing more was unpacked.")
                os.makedirs(os.path.dirname(to), exist_ok=True)
                with z.open(i) as a, open(to, "wb") as b:
                    shutil.copyfileobj(a, b, 1 << 20)
        return
    with tarfile.open(path) as t:
        for m in t.getmembers():
            if flat:
                if not (m.isfile() or m.issym()):
                    continue
                m.name = os.path.basename(m.name)
                if m.issym():
                    m.linkname = os.path.basename(m.linkname)
            t.extract(m, dest, filter="data")


def folder(eid):
    import serve_specs
    return os.path.join(serve_specs.engine_root(), eid)


def program(eid):
    p = os.path.join(folder(eid), "llama-server", plat.exe("llama-server.exe"))
    return p if os.path.isfile(p) else None


def install(eid, say):
    x, base = BY_ID[eid], folder(eid)
    if KEY == "macos" and plat.machine_is_intel():
        raise RuntimeError("There is no build for Intel Macs, only for Apple Silicon.")
    if not str(x["status"][KEY]).lower().startswith(("tested", "untested")):
        raise RuntimeError("There is no build for this system yet: " + str(x["status"][KEY]))
    os.makedirs(base, exist_ok=True)
    rel = _json("https://api.github.com/repos/%s/releases/tags/%s" % (REPO, x["release"]))
    a = next((a for a in rel["assets"] if a["name"].endswith(FILE)), None)
    if not a:
        raise RuntimeError("The release has no file for this system.")
    _unpack(_download(a, base, say), base)
    import serve_specs
    if CUDA and serve_specs.best_gpu() is not None:
        for r in _json("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15"):
            c = next((c for c in r["assets"] if re.match(CUDA, c["name"])), None)
            if c:
                say("the files for NVIDIA cards, from the official llama.cpp page")
                _unpack(_download(c, base, say), os.path.join(base, "llama-server"), flat=True)
                break
        else:
            say("the files for NVIDIA cards were not found, so it runs on the processor only")
    if not program(eid):
        raise RuntimeError("llama-server is missing after unpacking.")
    if not plat.IS_WIN:
        os.chmod(program(eid), 0o755)
    say("tested on this system: %s" % x["status"][KEY])
    return True


def spec(eid):
    def f(cfg, hw, port):
        import serve_specs as S
        exe = program(eid)
        if not exe:
            raise RuntimeError(BY_ID[eid]["name"] + " is not installed. Press Install for it in the Hub first.")
        model = S.need_model(cfg, (".gguf",), "a .gguf file of " + BY_ID[eid]["model"])
        args = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), "-c", str(S.ctx_tokens(cfg)), "--jinja"]
        if S.layers(cfg) == 0:
            args += ["-ngl", "0"]
        return {"args": args, "cwd": os.path.dirname(exe), "env": {"CUDA_DEVICE_ORDER": "PCI_BUS_ID"}, "ready": S.OPENAI_READY, "alias": os.path.basename(model)}
    return f
