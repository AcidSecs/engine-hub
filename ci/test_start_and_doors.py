"""Starts the llama.cpp that ships with the Hub with a real small model, asks it something and stops it, on this system. Then it knocks on the Hub's local doors.
Run: python ci/get_bundled_engines.py  and then  python ci/test_start_and_doors.py     (exit code 0 = passed). The model (105 MB) is downloaded once and checked."""
import hashlib, http.client, json, os, sys, tempfile, time, urllib.request
HOME = tempfile.mkdtemp()
os.environ.update(HOME=HOME, APPDATA=os.path.join(HOME, "appdata"), XDG_CONFIG_HOME=os.path.join(HOME, "config"), ENGINE_HUB_ROOT=os.path.join(HOME, "engines"), QT_QPA_PLATFORM="offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine_hub"))
import chatpage, gateway, launcher, local_door, plat, publish, ready_engines, security_log, serve_specs
bad = []


def check(what, good, extra=""):
    print(("ok    " if good else "WRONG ") + what + ("" if good else "  " + str(extra)[:600]), flush=True)
    if not good:
        bad.append(what)


# ---- 1. a real start
URL = "https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/main/SmolLM2-135M-Instruct-Q4_K_M.gguf"
SHA = "2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d"
model = os.environ.get("HUB_TEST_MODEL") or os.path.join(tempfile.gettempdir(), "SmolLM2-135M-Instruct-Q4_K_M.gguf")
for turn in range(4):
    if os.path.isfile(model):
        break
    try:
        urllib.request.urlretrieve(URL, model + ".part"); os.replace(model + ".part", model)
    except OSError as e:
        print("the model did not come, trying again:", e); time.sleep(15)
with open(model, "rb") as f:
    check("the test model is the right file", hashlib.sha256(f.read()).hexdigest() == SHA)
check("llama.cpp ships with the Hub", ready_engines.uses_bundled("llama_cpp") or ready_engines.find("llama_cpp"), ready_engines.bundled_folder())
launcher.init(plat.data_dir())
exe = ready_engines.bundled_llama()
ready_engines.find = lambda eid, old=ready_engines.find: exe if eid == "llama_cpp" else old(eid)      # not one that this computer may have as well
cfg = {"model": model, "context_k_tokens": 2, "threads": 2, "batch_size": 256, "gpu_layers": "cpu"}
st = launcher.start("llama_cpp", cfg, {}, 8123)
ok = launcher.wait_ready(st, 180)
log = os.path.join(plat.data_dir(), "logs", "llama_cpp_server.log")
check("llama.cpp starts with a real model", ok, open(log, errors="replace").read()[-1500:])
if ok:
    check("the Hub sees that it is running", launcher.status("llama_cpp")["running"] and publish.read()["state"] == "running", launcher.status())
    r = launcher.speed_test(st, 16); print("      %.1f words or parts of words each second" % r["tok_s"])
    check("it answers", r["tok_s"] > 0)

    def ask(port, path="/health", method="GET", body=None, **head):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
        c.putrequest(method, path, skip_host=True); head.setdefault("Host", "127.0.0.1:%d" % port)
        for k, v in head.items():
            c.putheader(k.replace("_", "-"), v)
        if body is not None:
            c.putheader("Content-Length", str(len(body)))
        c.endheaders(body)
        x = c.getresponse()
        return x.status, dict(x.getheaders()), x.read().decode("utf-8", "replace")

    s, h, _t = ask(8123, "/v1/models", Origin="https://evil.example")
    check("a foreign web page cannot read the engine's answers", h.get("Access-Control-Allow-Origin") in (None, "") or s == 403, (s, h))
    # ---- 2. the gateway's door
    p = gateway.start(); J = "application/json"
    chat = json.dumps({"model": "x", "max_tokens": 8, "messages": [{"role": "user", "content": "Say hello."}]}).encode()
    s, _h, t = ask(p, "/v1/chat/completions", "POST", chat, Content_Type=J)
    check("a program on this computer gets an answer through the gateway", s == 200 and "choices" in t, (s, t))
    check("an editor's own window may ask too", ask(p, Origin="vscode-webview://abc")[0] == 200)
    check("a foreign web page is refused", ask(p, "/v1/chat/completions", "POST", chat, Content_Type=J, Origin="https://evil.example")[0] == 403)
    check("a page in a closed-off frame is refused", ask(p, "/v1/chat/completions", "POST", chat, Content_Type=J, Origin="null")[0] == 403)
    check("a foreign name that points here is refused (DNS rebinding)", ask(p, Host="evil.example:%d" % p)[0] == 403)
    check("a form that hides its kind is refused", ask(p, "/v1/chat/completions", "POST", chat, Content_Type="text/plain")[0] == 403)
    check("the refusals are in the security log", sum(x["kind"] == "refused" and x["what"].startswith("Gateway") for x in security_log.read()) == 4, security_log.read())
    # ---- a start that fails says why
    log = os.path.join(plat.data_dir(), "logs", "vllm_server.log"); os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "w") as f: f.write("old: CUDA out of memory\n"); at = f.tell(); f.write("x/llama-server: error while loading shared libraries: libgomp.so.1: cannot open shared object file\n")
    check("a missing Linux file is named, with the way to get it", "apt install libgomp1" in launcher.why_failed({"engine": "vllm", "log_at": at}), launcher.why_failed({"engine": "vllm", "log_at": at}))
    # ---- 3. the chat page
    d = publish.read(); d["api_key"] = "SECRET-KEY-123"
    old, publish.read = publish.read, lambda: d
    c = chatpage.ensure_server(); s, h, t = ask(c, "/info")
    check("the chat page does not give away the engine's key", s == 200 and "SECRET" not in t and os.path.splitext(os.path.basename(model))[0] in t, t)
    check("the chat page has rules for scripts", "nonce-" in ask(c, "/")[1].get("Content-Security-Policy", ""))
    check("the chat page is closed to foreign names", ask(c, "/info", Host="evil.example")[0] == 403)
    check("a refused visit to the chat page is in the security log too", any(x["kind"] == "refused" and "Chat page" in str(x) for x in security_log.read()), security_log.read()[-2:])
    publish.read = old
    gateway.stop()
t = time.time()
check("it stops, and its port is free again", launcher.stop() and not launcher.status()["running"] and not launcher._port_open(8123))
print("      stopped in %.1f seconds" % (time.time() - t))

import socket
with socket.socket() as other:
    other.bind(("127.0.0.1", 0)); other.listen(1); port = other.getsockname()[1]
    try:
        launcher.start("llama_cpp", cfg, {}, port); said = "it started"
    except RuntimeError as e:
        said = str(e)
    check("another program on the port is not taken for the engine", "already using port" in said, said)
launcher.stop()

# ---- 4. small rules
for o, good in (("", 1), ("http://localhost:3000", 1), ("http://127.0.0.1", 1), ("http://[::1]:80", 1), ("app://obsidian.md", 1), ("https://127.0.0.1.evil.example", 0), ("http://evil.example", 0), ("null", 0), ("http://localhost.evil.example", 0)):
    check("origin %r is %s" % (o, "fine" if good else "foreign"), local_door.local_origin(o) == bool(good))
check("a program that has ended is not alive", not plat.pid_alive(2 ** 22 + 12345))
check("a number that belongs to another program now does not count", plat.pid_alive(os.getpid()) and not plat.pid_alive(os.getpid(), "llama-server-that-is-not-me"))
if not plat.IS_WIN:
    check("model paths stay as they are without WSL", serve_specs.wsl_path("/data/my model") == "/data/my model")
    serve_specs.is_installed = lambda eid: True
    for eid in serve_specs.WSL_TABLE:
        if not serve_specs.WSL_TABLE[eid]["cmd"].count("devices cpu"):
            check("%s listens only for this computer" % eid, "0.0.0.0" not in " ".join(serve_specs._wsl_spec(eid)({"model": model}, {}, 9000)["args"]))
    check("files with keys are private", os.stat(publish.path()).st_mode & 0o077 == 0 and os.path.isfile(security_log.FILE) and os.stat(security_log.FILE).st_mode & 0o077 == 0 and os.stat(launcher._state_file()).st_mode & 0o077 == 0)
security_log.add("held", {"what": "password: hunter2hunter2", "why": "test"})
check("secrets are blacked out in the log", "hunter2" not in json.dumps(security_log.read()), security_log.read()[:1])
import core
check("Strata is only installed when it is there", core.engine_state(core.BY_ID["strata"]) == ("installed" if ready_engines.is_here("strata") else "not downloaded yet"))
check("the three best-known engines have a button or are there", all(core.engine_state(core.BY_ID[e]) == "installed" or __import__("installer").can_install(e) for e in ("llama_cpp", "ollama") + (() if plat.IS_MAC else ("vllm",))))
import moe, optimizer
sizes = {"vram_total": 38, "gpus": [{"total_gb": 24}]}
limit = moe.context_limit(model)
check("the context is never longer than the model was made for", limit >= 1024 and optimizer.auto_values({"path": model, "size_gb": 0.1}, sizes)["ctx"] <= limit // 1024, limit)
import studio, urllib.error
from urllib.parse import urlsplit
seen = []
for i in range(20):
    try:
        urllib.request.urlopen(urllib.request.Request("http://" + urlsplit(studio.url()).netloc + "/api/chat", b'{"messages": ["' + b"x" * 50000 + b'"]}', {"Content-Type": "application/json"}), timeout=10)
        seen.append("let in")
    except urllib.error.HTTPError as e:
        seen.append(e.code)
    except OSError as e:
        seen.append(type(e).__name__)
check("the Studio says why it refuses a request without its token, 20 of 20 times", seen == [403] * 20, seen)
import safety_windows
check("credits and licences are there", safety_windows.text_file("CREDITS.md") and all(safety_windows.text_file("licenses/%s.txt" % n) for n in ("llama.cpp", "ollama", "vllm", "strata", "LGPL-3.0", "Python")))
print("all fine" if not bad else "%d wrong: %s" % (len(bad), "; ".join(bad)))
sys.stdout.flush()
os._exit(1 if bad else 0)
