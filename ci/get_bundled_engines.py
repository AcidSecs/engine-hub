"""Downloads the official llama.cpp build for this system, checks its SHA-256 and puts the server into <folder>/llama_cpp. Standard library only.

    python ci/get_bundled_engines.py engines                       (from source: the Hub finds the folder "engines" next to the code)
    python ci/get_bundled_engines.py dist/EngineHub/engines        (when a download file is made)

Only the server and its libraries are taken, nothing is changed. Which build: engine_hub/bundled_engines.json."""
import glob, hashlib, io, json, os, shutil, sys, tarfile, tempfile, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYSTEM = "windows" if sys.platform == "win32" else "macos" if sys.platform == "darwin" else "linux"


def wanted(name):
    """The server, the libraries and the licences. The other command-line tools stay out."""
    n = os.path.basename(name)
    if n.startswith("LICENSE"):
        return True
    if "-impl" in n:      # each tool has its own library
        return n.startswith(("libllama-server-impl", "llama-server-impl"))
    if "rpc" in n:        # sharing a card over the network: not used by the Hub, but the Mac program does not start without the file
        return SYSTEM == "macos"
    return n in ("llama-server", "llama-server.exe") or n.endswith((".dll", ".dylib")) or ".so" in n


def main(target):
    with open(os.path.join(ROOT, "engine_hub", "bundled_engines.json"), encoding="utf-8") as f:
        e = json.load(f)["llama_cpp"]
    want = e[SYSTEM]
    url = "https://github.com/%s/releases/download/%s/%s" % (e["repo"], e["release"], want["file"])
    print("download", url)
    data = urllib.request.urlopen(url, timeout=300).read()
    got = hashlib.sha256(data).hexdigest()
    if got != want["sha256"]:
        sys.exit("The checksum is wrong: %s instead of %s. Nothing was unpacked." % (got, want["sha256"]))
    work = tempfile.mkdtemp()
    if want["file"].endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(work)
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(work, filter="data")
    server = next(p for p in glob.glob(os.path.join(work, "**", "llama-server*"), recursive=True) if os.path.basename(p) in ("llama-server", "llama-server.exe"))
    src, dest = os.path.dirname(server), os.path.join(target, "llama_cpp")
    os.makedirs(dest, exist_ok=True)
    for n in sorted(os.listdir(src)):
        p, q = os.path.join(src, n), os.path.join(dest, n)
        if not wanted(n) or os.path.lexists(q):
            continue
        if os.path.islink(p):
            os.symlink(os.readlink(p), q)
        else:
            shutil.copy2(p, q)
    if SYSTEM == "windows":      # Microsoft's C++ files, which llama.cpp needs and a fresh Windows does not have. They may be passed on next to a program
        import PySide6
        for n in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
            p = next((x for d in (os.path.dirname(PySide6.__file__), sys.base_prefix) for x in glob.glob(os.path.join(d, "*")) if os.path.basename(x).lower() == n), None)
            if not p:
                sys.exit(n + " was not found in PySide6 or Python")
            shutil.copy2(p, os.path.join(dest, n))
    with open(os.path.join(dest, "VERSION.txt"), "w", encoding="utf-8") as f:
        f.write("%s\nofficial build, unchanged: %s\nsha256 %s\n" % (e["release"], url, want["sha256"]))
    size = sum(os.path.getsize(os.path.join(dest, n)) for n in os.listdir(dest) if not os.path.islink(os.path.join(dest, n)))
    print("ready: %s (%d files, %d MB)" % (dest, len(os.listdir(dest)), size // 1000000))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "engines"))
