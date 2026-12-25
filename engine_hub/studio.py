"""Engine Hub Studio: backend (no Qt). A small local web server (127.0.0.1 only) behind the Studio window.
It gives: chat with the model Engine Hub is running (streaming), uploads (text, code, pdf, docx, xlsx, images), a coding area that saves
files, a folder permission list (read, or read and write), a 3D viewer feed, and the two switches (Model Lab, ComfyUI).

Safety: every call must carry the per-start token and come from 127.0.0.1. A folder is only usable after it was added through the
Hub's own folder picker (the web page cannot add one by itself). Writes need a read-and-write folder, keep the old file in the undo
folder, and never delete anything. Reusable: the only Engine Hub parts used are publish.py (what is running) and connections.py."""
import os, io, re, json, time, base64, secrets, mimetypes, threading, urllib.request, urllib.error, urllib.parse, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import local_door, publish, security_log, connections

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
import plat
DATA = plat.data_dir()
PERMS_FILE = os.path.join(DATA, "studio_perms.json")
UNDO_DIR = os.path.join(DATA, "studio_undo")
DEFAULT_SAVE = r"B:\B Drive\Engine_Hub_Studio_Files" if os.path.isdir("B:\\") else os.path.join(DATA, "Studio_Files")
MAX_READ = 2_000_000          # bytes read as text per file
MAX_UPLOAD = 40_000_000
TEXT_EXT = {".txt", ".md", ".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".json", ".html", ".htm", ".css", ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".kt",
            ".go", ".rs", ".sh", ".bat", ".ps1", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".xml", ".csv", ".tsv", ".log", ".sql", ".qml", ".gradle", ".cmake", ".rb", ".php", ".lua", ".swift", ".v", ".sv", ".vhd", ".tcl"}
MODEL3D_EXT = {".glb", ".gltf", ".obj", ".stl", ".ply"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


# ------------------------------------------------------------------ permissions
def _norm(p):
    return os.path.normcase(os.path.realpath(os.path.abspath(os.path.expanduser(p))))


def load_perms():
    try:
        with open(PERMS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    folders = [x for x in d.get("folders", []) if isinstance(x, dict) and x.get("path")]
    if not any(_norm(x["path"]) == _norm(DEFAULT_SAVE) for x in folders):
        folders.insert(0, {"path": DEFAULT_SAVE, "mode": "write", "builtin": True})
    return {"folders": folders}


def save_perms(d):
    os.makedirs(DATA, exist_ok=True)
    tmp = PERMS_FILE + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, PERMS_FILE)


def add_folder(path, mode):
    """Called only by the Hub's own folder picker."""
    if mode not in ("read", "write"):
        raise ValueError("mode must be read or write")
    if not os.path.isdir(path):
        raise ValueError("That folder does not exist.")
    d = load_perms(); n = _norm(path)
    for x in d["folders"]:
        if _norm(x["path"]) == n:
            x["mode"] = mode; save_perms(d); return d
    d["folders"].append({"path": os.path.abspath(path), "mode": mode}); save_perms(d); return d


def remove_folder(path):
    d = load_perms(); n = _norm(path)
    d["folders"] = [x for x in d["folders"] if _norm(x["path"]) != n or x.get("builtin")]
    save_perms(d); return d


def _inside(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def check(path, need="read", extra_read_roots=()):
    """Return the real path if allowed, else raise PermissionError with a plain reason."""
    if not path:
        raise PermissionError("No file or folder was given.")
    rp = _norm(path)
    best = None
    for x in load_perms()["folders"]:
        r = _norm(x["path"])
        if _inside(rp, r):
            if need == "write" and x["mode"] != "write":
                best = best or "read-only"
                continue
            return rp
    for r in extra_read_roots:
        if need == "read" and _inside(rp, _norm(r)):
            return rp
    if best:
        raise PermissionError("That folder is read-only. Add it again as 'read and write' (Studio > Folders) to save here.")
    raise PermissionError("Studio has no permission for that place. Add its folder first (Studio > Folders > Add a folder).")


def write_file(path, text):
    rp = check(path, "write")
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    undo = None
    if os.path.isfile(rp):
        os.makedirs(UNDO_DIR, exist_ok=True)
        undo = os.path.join(UNDO_DIR, datetime.datetime.now().strftime("%Y%m%d_%H%M%S_") + os.path.basename(rp))
        with open(rp, "rb") as a, open(undo, "wb") as b:
            b.write(a.read())
    tmp = rp + ".studionew"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, rp)
    return {"path": rp, "bytes": len(text.encode("utf-8")), "old_copy": undo}


def read_text(path):
    rp = check(path, "read", connections.COMFY_OUT_DIRS)
    if not os.path.isfile(rp):
        raise FileNotFoundError("Not a file: " + rp)
    ext = os.path.splitext(rp)[1].lower()
    with open(rp, "rb") as f:
        raw = f.read(MAX_UPLOAD)
    return extract(os.path.basename(rp), raw, ext)


def list_dir(path):
    rp = check(path, "read", connections.COMFY_OUT_DIRS)
    out = []
    with os.scandir(rp) as it:
        for e in it:
            try:
                st = e.stat()
                out.append({"name": e.name, "dir": e.is_dir(), "size": 0 if e.is_dir() else st.st_size})
            except OSError:
                pass
    out.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    return {"path": rp, "entries": out[:1000]}


def make_dir(path):
    rp = check(path, "write")
    os.makedirs(rp, exist_ok=True)
    return {"path": rp}


# ------------------------------------------------------------------ extracting uploads
def extract(name, raw, ext=None):
    """Returns {"kind": "text"|"image"|"binary", "name", "text"|"data_url", "note"}."""
    ext = (ext or os.path.splitext(name)[1]).lower()
    if ext in IMAGE_EXT:
        mime = mimetypes.guess_type(name)[0] or "image/png"
        return {"kind": "image", "name": name, "data_url": "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode())}
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            r = PdfReader(io.BytesIO(raw)); txt = "\n\n".join((p.extract_text() or "") for p in r.pages[:200])
            return {"kind": "text", "name": name, "text": txt[:MAX_READ], "note": "%d pages" % len(r.pages)}
        except Exception as ex:
            return {"kind": "binary", "name": name, "note": "Could not read this PDF (%s)." % ex}
    if ext == ".docx":
        try:
            import docx
            d = docx.Document(io.BytesIO(raw)); txt = "\n".join(p.text for p in d.paragraphs)
            for t in d.tables:
                for row in t.rows:
                    txt += "\n" + " | ".join(c.text for c in row.cells)
            return {"kind": "text", "name": name, "text": txt[:MAX_READ]}
        except Exception as ex:
            return {"kind": "binary", "name": name, "note": "Could not read this Word file (%s)." % ex}
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True); parts = []
            for ws in wb.worksheets[:10]:
                parts.append("## Sheet: " + ws.title)
                for i, row in enumerate(ws.iter_rows(values_only=True)):
                    if i >= 500: parts.append("..."); break
                    parts.append(" | ".join("" if v is None else str(v) for v in row))
            return {"kind": "text", "name": name, "text": "\n".join(parts)[:MAX_READ]}
        except Exception as ex:
            return {"kind": "binary", "name": name, "note": "Could not read this spreadsheet (%s)." % ex}
    if ext in TEXT_EXT or ext == "" or b"\x00" not in raw[:4096]:
        for enc in ("utf-8-sig", "utf-16", "cp1252"):
            try:
                t = raw.decode(enc)
                return {"kind": "text", "name": name, "text": t[:MAX_READ], "note": "cut at %d characters" % MAX_READ if len(t) > MAX_READ else ""}
            except Exception:
                continue
    return {"kind": "binary", "name": name, "note": "This kind of file cannot be read as text (%d bytes)." % len(raw)}


def for_model(r):
    """A file on its way to the model: Stranger Shield takes out orders that somebody hid in it. The editor gets the file as it is."""
    if r.get("kind") != "text":
        return r
    try:
        import core
        if not core.S.get("stranger_shield", True):
            return r
    except Exception:
        pass
    try:
        import shield_messages
        clean = getattr(shield_messages, "clean_file", None)
    except Exception:
        clean = None
    if clean:
        text, notes = clean(r.get("name") or "file", r.get("text") or "")
        r = dict(r, text=text, shield=[str(n) for n in notes or []][:20])
        if r["shield"]:
            r["note"] = "; ".join(x for x in (r.get("note"), "Stranger Shield: " + " ".join(r["shield"])[:300]) if x)
    return r


# ------------------------------------------------------------------ 3D files
def list_models3d():
    out = []; roots = [(x["path"], "folder") for x in load_perms()["folders"]] + [(p, "comfy") for p in connections.COMFY_OUT_DIRS]
    seen = set()
    for root, src in roots:
        if not os.path.isdir(root):
            continue
        base = root.count(os.sep)
        for dp, dn, fn in os.walk(root):
            if dp.count(os.sep) - base > 5:
                dn[:] = []; continue
            for f in fn:
                if os.path.splitext(f)[1].lower() in MODEL3D_EXT:
                    p = os.path.join(dp, f)
                    k = _norm(p)
                    if k in seen: continue
                    seen.add(k)
                    try:
                        out.append({"path": p, "name": f, "size": os.path.getsize(p), "mtime": os.path.getmtime(p), "src": src})
                    except OSError:
                        pass
            if len(out) > 400:
                break
    out.sort(key=lambda x: -x["mtime"])
    return out[:300]


# ------------------------------------------------------------------ the web server
SYSTEM_PROMPT = (
    "You are the model running inside Engine Hub Studio. Be clear and short.\n"
    "Code: put each file in its own fenced block, and put the file name on the first line of the block as a comment like // file: name.ext (or # file: name.ext). "
    "The user can save a block with one click.\n"
    "Reading files: if you need a file or folder that Studio may have been given, write a line [[read: full path]] or [[list: full path]] and nothing else, and Studio will send it to you.\n"
    "3D: to show a 3D scene, write a fenced block named scene containing JSON like "
    '{"objects":[{"type":"box|sphere|cylinder|cone|torus|plane","position":[0,0,0],"size":[1,1,1],"rotation":[0,0,0],"color":"#44aaff"}]}.')

_STATE = {"srv": None, "port": 0, "token": "", "picker": None, "lock": threading.Lock()}


def set_picker(fn):
    """fn(mode) -> chosen folder path or '' ; supplied by the Qt window (native picker). Called from a server thread."""
    _STATE["picker"] = fn


def _chat_stream(handler, body):
    d = publish.read()
    if d.get("state") != "running":
        return handler._json(200, {"error": "No engine is running right now. Start a model in Engine Hub first."})
    if not d.get("openai_compatible"):
        return handler._json(200, {"error": "This engine does not speak the common chat format, so Studio cannot talk to it."})
    msgs = body.get("messages") or []
    if body.get("system", True):
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + msgs
    req_body = {"model": d.get("model_name") or "", "messages": msgs, "temperature": float(body.get("temperature", 0.6)),
                "max_tokens": int(body.get("max_tokens", 2048)), "stream": True}
    hdr = {"Content-Type": "application/json"}
    if d.get("api_key"):
        hdr["Authorization"] = "Bearer " + d["api_key"]
    try:
        req = urllib.request.Request(d["base_url"] + "/chat/completions", data=json.dumps(req_body).encode(), headers=hdr)
        r = urllib.request.urlopen(req, timeout=600)
    except urllib.error.HTTPError as e:
        return handler._json(200, {"error": "The engine answered with an error (%s). %s" % (e.code, e.read().decode("utf-8", "ignore")[:300])})
    except Exception as e:
        return handler._json(200, {"error": "Could not reach the engine at %s (%s)." % (d.get("base_url"), e)})
    handler.send_response(200); handler.send_header("Content-Type", "text/event-stream; charset=utf-8"); handler.send_header("Cache-Control", "no-store"); handler.end_headers()
    try:
        for line in r:
            handler.wfile.write(line); handler.wfile.flush()
    except Exception:
        pass
    finally:
        r.close()


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers(); self.wfile.write(b)

    def _bytes(self, code, ctype, b, rules=""):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Referrer-Policy", "no-referrer")
        if rules:
            self.send_header("Content-Security-Policy", rules)
        self.end_headers(); self.wfile.write(b)

    def _host_ok(self):
        h = (self.headers.get("Host") or "")
        return h in ("127.0.0.1:%d" % _STATE["port"], "localhost:%d" % _STATE["port"])

    def _authed(self, q):
        tok = self.headers.get("X-Studio-Token") or (q.get("t") or [""])[0]
        return secrets.compare_digest(tok.encode("utf-8", "replace"), _STATE["token"].encode())

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        why = local_door.refused(self, body=False) or ("" if self._host_ok() else "This address only answers programs on this computer.")
        if why:
            security_log.refused(self, "Studio", why)
            return self._bytes(403, "text/plain", b"Not allowed")
        p = u.path
        if p in ("/", "/index.html"):
            with open(os.path.join(WEB, "studio.html"), "r", encoding="utf-8") as f:
                html = f.read().replace("__TOKEN__", _STATE["token"])
            n = secrets.token_urlsafe(16)      # only the page's own scripts run, and nothing goes to another site, whatever a model writes
            html = html.replace("<script ", '<script nonce="%s" ' % n)
            return self._bytes(200, "text/html; charset=utf-8", html.encode("utf-8"), local_door.page_rules(n, frames=True))
        if p.startswith("/vendor/"):
            fp = os.path.normpath(os.path.join(WEB, p.lstrip("/").replace("/", os.sep)))
            if _inside(os.path.normcase(fp), os.path.normcase(os.path.join(WEB, "vendor"))) and os.path.isfile(fp):
                with open(fp, "rb") as f:
                    return self._bytes(200, "text/javascript; charset=utf-8" if fp.endswith(".js") else "application/octet-stream", f.read())
            return self._bytes(404, "text/plain", b"missing")
        if not self._authed(q):
            return self._json(403, {"error": "Missing token."})
        try:
            if p == "/api/state":
                return self._json(200, {"engine": publish.read(), "lab": connections.lab_state(), "comfy": connections.comfy_state(),
                                        "comfy_url": connections.comfy_url(), "perms": load_perms(), "default_save": DEFAULT_SAVE})
            if p == "/api/perms":
                return self._json(200, load_perms())
            if p == "/api/fs/list":
                return self._json(200, list_dir((q.get("path") or [""])[0]))
            if p == "/api/fs/read":
                r = read_text((q.get("path") or [""])[0])
                return self._json(200, for_model(r) if (q.get("for") or [""])[0] == "model" else r)
            if p == "/api/models3d":
                return self._json(200, {"files": list_models3d()})
            if p == "/api/file3d":
                rp = check((q.get("path") or [""])[0], "read", connections.COMFY_OUT_DIRS)
                if os.path.splitext(rp)[1].lower() not in MODEL3D_EXT | IMAGE_EXT or not os.path.isfile(rp):
                    return self._json(400, {"error": "Not a 3D or image file."})
                with open(rp, "rb") as f:
                    return self._bytes(200, mimetypes.guess_type(rp)[0] or "application/octet-stream", f.read())
            return self._json(404, {"error": "Unknown call."})
        except (PermissionError, FileNotFoundError, ValueError, NotADirectoryError) as ex:
            return self._json(200, {"error": str(ex)})
        except Exception as ex:
            return self._json(500, {"error": "Something went wrong: %s" % ex})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path); q = urllib.parse.parse_qs(u.query)
        if not self._host_ok() or not self._authed(q):
            local_door.drain(self)
            return self._json(403, {"error": "Not allowed."})
        org = self.headers.get("Origin")
        if org and org not in ("http://127.0.0.1:%d" % _STATE["port"], "http://localhost:%d" % _STATE["port"]):
            local_door.drain(self)
            return self._json(403, {"error": "Not allowed."})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_UPLOAD:
                return self._json(200, {"error": "That is too big (limit %d MB)." % (MAX_UPLOAD // 1000000)})
            raw = self.rfile.read(n)
            p = u.path
            if p == "/api/extract":
                return self._json(200, for_model(extract((q.get("name") or ["file"])[0], raw)))
            body = json.loads(raw.decode("utf-8") or "{}")
            if p == "/api/chat":
                return _chat_stream(self, body)
            if p == "/api/fs/write":
                return self._json(200, write_file(body.get("path"), body.get("text", "")))
            if p == "/api/fs/mkdir":
                return self._json(200, make_dir(body.get("path")))
            if p == "/api/perms/add":
                fn = _STATE["picker"]
                if not fn:
                    return self._json(200, {"error": "The folder picker is only available inside the Hub window."})
                chosen = fn(body.get("mode", "read"))
                if not chosen:
                    return self._json(200, {"cancelled": True, "perms": load_perms()})
                return self._json(200, {"perms": add_folder(chosen, body.get("mode", "read"))})
            if p == "/api/perms/remove":
                return self._json(200, {"perms": remove_folder(body.get("path", ""))})
            if p == "/api/lab":
                return self._json(200, {"message": connections.set_lab_use_hub(bool(body.get("use_hub"))), "lab": connections.lab_state()})
            if p == "/api/comfy":
                msg = connections.set_comfy_mode(body.get("mode", "none"))
                return self._json(200, {"message": msg, "comfy": connections.comfy_state(), "comfy_url": connections.comfy_url()})
            return self._json(404, {"error": "Unknown call."})
        except (PermissionError, FileNotFoundError, ValueError, NotADirectoryError) as ex:
            return self._json(200, {"error": str(ex)})
        except Exception as ex:
            return self._json(500, {"error": "Something went wrong: %s" % ex})


def ensure_server():
    with _STATE["lock"]:
        if _STATE["srv"]:
            return _STATE["port"]
        import socket
        port = 8860
        while port < 8960:
            s = socket.socket()
            try:
                s.bind(("127.0.0.1", port)); s.close(); break
            except OSError:
                s.close(); port += 1
        else:
            raise RuntimeError("No free port for Studio")
        _STATE["token"] = secrets.token_urlsafe(24); _STATE["port"] = port
        srv = ThreadingHTTPServer(("127.0.0.1", port), _H); srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        _STATE["srv"] = srv
        os.makedirs(DEFAULT_SAVE, exist_ok=True)
        return port


def url():
    return "http://127.0.0.1:%d/" % ensure_server()


def token():
    ensure_server(); return _STATE["token"]
