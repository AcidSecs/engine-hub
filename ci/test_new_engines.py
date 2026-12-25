"""Test of new_model_engines.py with made-up downloads (no internet): install, wrong checksum, a file that tries to leave its folder, start command."""
import hashlib, io, os, sys, tarfile, tempfile, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine_hub"))
import plat, serve_specs
import new_model_engines as N
import new_model_list
N.BY_ID["llamacpp_try"] = {"id": "try", "name": "llama.cpp for Try", "model": "Try", "release": "try-r1", "status": {k: "Tested: made up" for k in ("linux", "windows", "macos")}, "why": "", "our_changes": "None.",
                           "model_code_by": "nobody", "source": "x", "ref": "y", "pull_request": ""}
root = tempfile.mkdtemp()
serve_specs.engine_root = lambda: root
serve_specs.best_gpu = lambda: None
plat.machine_is_intel = lambda: False
exe = plat.exe("llama-server.exe")


def pack(names):
    b = io.BytesIO()
    if N.FILE.endswith(".zip"):
        with zipfile.ZipFile(b, "w") as z:
            for n in names:
                z.writestr(n, b"harmless")
    else:
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            for n in names:
                i = tarfile.TarInfo(n)
                i.size = 8
                t.addfile(i, io.BytesIO(b"harmless"))
    return b.getvalue()


def serve(data, digest=None):
    f = os.path.join(root, "download.bin")
    with open(f, "wb") as h:
        h.write(data)
    name = "try%d%s" % (len(os.listdir(root)) + abs(hash(data)) % 10 ** 6, N.FILE)
    a = {"name": name, "size": len(data), "digest": "sha256:" + (digest or hashlib.sha256(data).hexdigest()), "browser_download_url": "file:///" + f.replace(os.sep, "/").lstrip("/")}
    N._json = lambda url: {"assets": [a]}


def ok(what, cond):
    print("ok  " if cond else "FAIL", what)
    assert cond


def refuses(what):
    try:
        N.install("llamacpp_try", lambda m: None)
    except Exception as e:
        return ok("%s: %s" % (what, str(e)[:70]), True)
    ok(what, False)


serve(pack(["llama-server/" + exe]), digest="0" * 64)
refuses("a damaged download is refused")
ok("and nothing was unpacked", N.program("llamacpp_try") is None)
serve(pack(["../../escaped.txt"]))
refuses("a file that wants to leave its folder is refused")
ok("and it is not there", not os.path.exists(os.path.join(root, "..", "escaped.txt")))
serve(pack(["llama-server/" + exe]))
ok("install works", N.install("llamacpp_try", lambda m: None) and N.program("llamacpp_try"))
m = os.path.join(root, "try.gguf")
open(m, "wb").close()
c = N.spec("llamacpp_try")({"model": m, "context_k_tokens": 8}, {}, 8099)
ok("the start command holds the model and the port", m in c["args"] and "8099" in c["args"] and c["args"][0] == N.program("llamacpp_try"))
for e in N.catalog():
    ok("text of " + e["name"], all(e[k] for k in ("id", "name", "short", "how", "why", "best", "when")))
ok("only tested engines are in the list", all(any(v.lower().startswith("tested") for v in x["status"].values()) for x in new_model_list.LIST))
# the list from the internet: a made-up one with a good entry, one that is not tested yet and two bad ones
import json
N.CACHE = os.path.join(root, "list.json")
good = {"id": "new-one", "name": "llama.cpp for New", "model": "New", "source": "https://github.com/a/b", "ref": "c", "pull_request": "", "model_code_by": "x", "our_changes": "None.", "release": "new-one-r1", "why": "w",
        "status": {"linux": "tested: made up", "windows": "untested", "macos": "untested"}}
rows = [good, dict(good, id="not-yet", status=dict(good["status"], linux="untested")), dict(good, id="../bad"), dict(good, id="bad-source", source="http://elsewhere"), {"id": 3}, "text"]
lf = os.path.join(root, "engines.json")
with open(lf, "w", encoding="utf-8") as f:
    json.dump(rows, f)
N.LIST_URL = "file:///" + lf.replace(os.sep, "/").lstrip("/")
ok("only the good, tested engine is taken from the internet list", N.refresh() == ["llama.cpp for New"] and [x["id"] for x in N._read() if x["id"] not in [y["id"] for y in N.LIST]] == ["new-one"])
with open(lf, "w") as f:
    f.write("broken")
ok("a broken list changes nothing", N.refresh() == [] and any(x["id"] == "new-one" for x in N._read()))
print("new engines test passed")
