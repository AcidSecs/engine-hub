"""The front door of a running engine. Reusable module (no Qt, standard library only, plus the shield).

A program that talks to an engine directly used to walk past Stranger Shield. So the engine now gets a random address on this computer (and, where it knows how, a secret key), and this
small program answers at the address that everybody knows, for example 127.0.0.1:8080, or 127.0.0.1:11434 for Ollama. It passes everything on, and
  * chats go through the shield, whichever way they are written (OpenAI chat and responses, Anthropic, Ollama, old completions); it goes by what stands in the request, not by its address;
  * pictures are looked through (picture_text.py), and the engine never loads files or web pages by itself;
  * web pages of other sites and other computers stay outside (local_door.py).
It is a program of its own, so it goes on when the Hub is closed, and it ends by itself when the engine has ended.
    door = front_door.open_door(port, inner_url, key, engine, data_dir)      # for the launcher; the door's process
    front_door.close_door(port, word)
Run by the Hub:  EngineHub --front-door FILE      FILE is a private JSON file with these values."""
import http.client, json, os, re, select, socket, subprocess, sys, threading, time, urllib.parse, urllib.request

import gateway, local_door, talk_styles
import plat

FILE = "front_door.json"
SWITCH = "shield.json"      # {"on": true}: written by the Hub, read here, so the switch in the window also works for a running door
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "content-length", "host", "expect"}
OURS = {"authorization", "x-api-key", "api-key", "origin", "referer", "cookie", "x-door-word", "x-forwarded-for", "forwarded"}
MODEL_WORK = re.compile(r"(?i)completion|chat|generat|respons|infill|invocation|predict")      # an address with such a word may start the model
ONLY_COUNT = ("apply-template", "count_tokens", "input_tokens", "tokenize", "detokenize", "render", "embeddings", "embedding", "embed", "rerank", "reranking", "score", "classify", "pooling")
_D = {"inner": "", "key": "", "engine": "", "word": "", "data": "", "switch": (0, True), "seen": False}


# ------------------------------------------------------------------ the switch of the shield
def write_switch(data_dir, on):
    os.makedirs(data_dir, exist_ok=True)
    tmp = os.path.join(data_dir, SWITCH + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"on": bool(on)}, f)
    os.replace(tmp, os.path.join(data_dir, SWITCH))


def _shield_on():
    """On, unless the file clearly says off."""
    p = os.path.join(_D["data"], SWITCH)
    try:
        t = os.stat(p).st_mtime_ns
        if t != _D["switch"][0]:
            with open(p, encoding="utf-8") as f:
                _D["switch"] = (t, json.load(f).get("on") is not False)
        return _D["switch"][1]
    except (OSError, ValueError, AttributeError):
        return True


# ------------------------------------------------------------------ the door
class Door(gateway.Handler):
    server_version = "EngineHubFrontDoor/1"
    PLACE = "Front door"
    rename = False

    def _up(self):
        return {"base": _D["inner"] + "/v1", "key": _D["key"], "model": "", "engine": _D["engine"], "state": "running"}

    def _more_headers(self):
        o = self.headers.get("Origin") if self.headers else None
        if o and local_door.local_origin(o):      # a page on this computer, for example a chat page on another port
            self.send_header("Access-Control-Allow-Origin", o); self.send_header("Vary", "Origin")

    def _refused(self, anth=False):
        """Programs may write JSON without saying so (curl does). A web page cannot hide where it comes from, so its place is what counts."""
        why = local_door.refused(self, body=False)
        if not why and (self.headers.get("Upgrade") or "").lower() == "websocket":
            why = "A lasting connection (websocket) cannot be looked through, so it is not passed on."
        odd = r"%2e" if self.command in ("GET", "HEAD") else r"%2[ef]"      # a model's name may hold a %2F when a program only asks about it
        if not why and re.search(r"[#\\\x00-\x20]|" + odd + r"|%5c|%23|%00|(?:^|/)\.\.?(?:/|$)", self.path.split("?")[0], re.I):      # an engine may read such an address differently than this door
            why = "This address is not written in the usual way, so it is not passed on."; local_door.drain(self)
        if why:
            self._log_refused(why); self._err(403, why, anth)
        return bool(why)

    def do_OPTIONS(self):
        if self._refused():
            return
        self.send_response(204); self._more_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", re.sub(r"[^\w, -]", "", self.headers.get("Access-Control-Request-Headers") or "content-type, authorization"))
        self.send_header("Content-Length", "0"); self.end_headers()

    def do_GET(self):
        if self._refused():
            return
        n = self.headers.get("Content-Length") or ""
        body = self.rfile.read(int(n)) if n.isdigit() and 0 < int(n) <= 1_000_000 else None      # Ollama names the model to take away in a body
        self._safely(lambda: self._pass_on(body, n if body is not None else None))

    do_HEAD = do_DELETE = do_GET

    def do_POST(self):
        p = self._norm(); anth = p.endswith("/messages")
        if self._refused(anth):
            return
        if p == "/hub/close":
            return self._close()
        n, chunked = self.headers.get("Content-Length") or "", "chunked" in (self.headers.get("Transfer-Encoding") or "").lower()
        if not chunked and not n.isdigit():
            return self._err(411, "The request does not say how long it is.", anth)
        kind = (self.headers.get("Content-Type") or "").lower()
        if "json" not in kind and re.match(r"/(?:api/blobs|audio|upload|uploads|files)(?:/|$)", p) and not MODEL_WORK.search(p):      # a model file or a recording on its way to the engine
            return self._safely(lambda: self._pass_on(self._pieces() if chunked else self._measured(int(n)), None if chunked else n), anth)
        if kind.startswith("multipart/"):
            local_door.drain(self); return self._err(415, "This request cannot be looked through.", anth)
        if not chunked and int(n) > local_door.MAX_BODY:
            return self._err(413, "The request is too big (limit %d MB)." % (local_door.MAX_BODY // 1000000), anth)
        try:
            raw = self._whole() if chunked else self._exactly(int(n))
        except ValueError as e:
            return self._err(413, str(e), anth)
        self._safely(lambda: self._sort(p, raw), anth)

    do_PUT = do_PATCH = do_POST

    def _exactly(self, n):
        b = self.rfile.read(n)
        if len(b) != n:
            raise ValueError("The request stopped in the middle.")
        return b

    def _measured(self, left):
        while left > 0:
            b = self.rfile.read(min(left, 262144))
            if not b:
                raise ConnectionResetError
            left -= len(b)
            yield b

    def _pieces(self):
        """The parts of a request that comes in pieces."""
        while True:
            size = self.rfile.readline(200).split(b";")[0].strip()
            if not re.fullmatch(rb"[0-9a-fA-F]{1,8}", size):
                raise ConnectionResetError
            n = int(size, 16)
            if not n:
                while self.rfile.readline(8000).strip():
                    pass
                return
            left = n
            for b in self._measured(left):
                yield b
            self.rfile.readline(10)

    def _whole(self):
        out, size = [], 0
        for b in self._pieces():
            size += len(b)
            if size > local_door.MAX_BODY:
                raise ValueError("The request is too big (limit %d MB)." % (local_door.MAX_BODY // 1000000))
            out.append(b)
        return b"".join(out)

    # ---- which way does this program talk?
    def _sort(self, p, raw):
        gateway._state["shield"] = on = _shield_on()
        if not on or not raw.strip():
            return self._pass_on(raw, str(len(raw)))
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):      # an engine might read it differently than this door
            return self._err(400, "The request was not valid JSON.")
        last, up, engine = p.rsplit("/", 1)[-1], self._up(), _D["engine"]
        if last in ONLY_COUNT and (not MODEL_WORK.search(p) or re.fullmatch(r"(?:/v1)?/(?:chat/completions|responses)/input_tokens", p)):
            return self._pass_on(raw, str(len(raw)))
        if not isinstance(body, dict):
            return self._pass_on_json(self._words(body)[0]) if isinstance(body, list) else self._err(400, "The request is not a JSON object.")
        if last == "responses":
            return self._styled(talk_styles.Responses, "/responses", body, up)
        if isinstance(body.get("messages"), list) and all(isinstance(m, dict) for m in body["messages"]):
            if last == "messages":
                return self._messages(body, up)
            if p == "/api/chat" and engine in ("ollama", "koboldcpp"):
                return self._ollama(body)
            if p.endswith("/chat/completions") or p == "/api/chat" and engine in ("llama_cpp", "llamafile", "ik_llama_cpp"):
                return self._chat(body, up)
        body, guard = self._words(body)
        if engine == "rai" and isinstance(body.get("messages"), list):
            body["messages"] = gateway.without_system(body["messages"])
        if not guard.on:
            return self._pass_on_json(body)
        lines = p.startswith("/api/") and engine == "ollama"
        self._one_text(gateway.Call(up["base"] if self.path.startswith("/v1/") else _D["inner"], re.sub(r"^/v1(?=/)", "", self.path), dict(body, stream=False), up["key"]), guard, bool(body.get("stream", lines)), lines)

    def _ollama(self, body):
        up = self._up(); up["base"] = _D["inner"]
        line = (json.dumps({"model": body.get("model"), "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "message": {"role": "assistant", "content": ""}, "done": False}) + "\n").encode()
        self._styled(talk_styles.Ollama, "/api/chat", body, up, stream_default=True, kind="application/x-ndjson", beat=line)

    def _words(self, body):
        """Every other request: one text instead of a chat, or a chat inside something else. Each text and each chat in it is cleaned, however deep it stands."""
        import shield_messages
        notes, self.guards = [], []
        self.beside = gateway.beside_the_chat(body) if isinstance(body, dict) else ""
        if isinstance(body, dict) and "prompt" in body:
            body = dict(body, prompt=self._from_numbers(body["prompt"], body.get("model")))
        body = self._deep(body, notes)
        if notes and isinstance(body, dict) and isinstance(body.get("prompt"), str):
            body["prompt"] = body["prompt"] + "\n\n" + "\n".join(notes)
        return body, shield_messages.Guards(self.guards)

    def _from_numbers(self, x, model):
        """A program may send its text already cut into numbers (tokens). Only the engine can turn them back into words, so it is asked to. When it cannot, the numbers go on as they are and the log says so."""
        if isinstance(x, dict) and isinstance(x.get("prompt_string"), list):
            return dict(x, prompt_string=self._from_numbers(x["prompt_string"], model))
        if not isinstance(x, list) or not any(isinstance(t, int) for t in x):
            return [self._from_numbers(t, model) for t in x] if isinstance(x, list) and any(isinstance(t, list) for t in x) else x
        out, some = [], []
        try:
            for t in x + [""]:
                if isinstance(t, int):
                    some.append(t); continue
                if some:
                    q = urllib.request.Request(_D["inner"] + "/detokenize", json.dumps({"tokens": some, "model": model} if model else {"tokens": some}).encode(), dict({"Content-Type": "application/json"}, **({"Authorization": "Bearer " + _D["key"]} if _D["key"] else {})))
                    with urllib.request.urlopen(q, timeout=20) as a:
                        r = json.loads(a.read())
                    out.append(r.get("content") if isinstance(r.get("content"), str) else r["prompt"]); some = []
                out.append(t if isinstance(t, str) else "")
            words = "".join(out)
        except Exception:
            security_log.add("allowed", {"what": "A text that was sent as numbers (tokens)", "why": "This engine cannot turn them back into words, so nobody could read them here."})
            return x
        import shield_messages
        return words if gateway._made().plain(words) != words or shield_messages.turns(words) else x

    NO_TEXT = ("model", "grammar", "template", "chat_template", "json_schema", "schema", "format", "stop", "stop_sequences", "stop_sequence", "options", "type", "role", "id", "name", "url", "data", "image", "keep_alive", "slot", "lora", "path", "filename", "samplers")

    def _deep(self, v, notes, level=0):
        M = gateway._made()
        if level > 12:
            raise ValueError("The request is nested too deeply.")
        if isinstance(v, list):
            return [self._deep(x, notes, level + 1) if isinstance(x, (dict, list)) else x for x in v]
        if not isinstance(v, dict):
            return v
        out = {}
        for k, x in v.items():
            if k == "messages" and isinstance(x, list):
                chats = x if x and all(isinstance(c, list) for c in x) else [x]
                if v.get("tools") or v.get("functions"):
                    raise ValueError("Tools are only possible at /v1/chat/completions, where every step can be checked.")
                done = [gateway.guard_messages(c, None, self._up(), v.get("model"), None, self.beside or gateway.beside_the_chat(v)) for c in chats]
                self.guards += [g for _m, _t, _f, g in done if g]
                done = [d[0] for d in done]
                out[k] = done if chats is x else done[0]
            elif k in ("documents", "context", "search_results", "rag_context", "chat_template_kwargs") and level == 0:      # looked through already
                out[k] = x
            elif k == "prompt" and isinstance(x, (str, list, dict)) or k not in self.NO_TEXT and (isinstance(x, str) and len(x) > 20 or isinstance(x, list) and any(isinstance(t, str) for t in x) and k not in ("images", "image_data", "multimodal_data")):
                out[k], g = M.prompt(x, outside=self.beside)
                self.guards.append(g)
            elif k in ("images", "image_data", "multimodal_data") and isinstance(x, list):
                out[k], n = self._loose(x, keep=k == "multimodal_data"); notes += n
            else:
                out[k] = self._deep(x, notes, level + 1) if isinstance(x, (dict, list)) else x
        return out

    def _loose(self, pics, keep=False):
        """Pictures that stand beside the text. keep: their number must stay the same, because the text counts on them; one that has to go becomes an empty picture."""
        try:
            import picture_text, web_picture
        except ImportError:
            return pics, []
        out, notes = [], []
        for x in pics:
            data = x.get("data") if isinstance(x, dict) else x
            url, note, _read = picture_text.one(data, web_picture.fetch)
            if note:
                notes.append(note)
            if url or keep:
                b = url.partition("base64,")[2] if url else "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR42mP4//8/AAX+Av4N70a4AAAAAElFTkSuQmCC"
                out.append(dict(x, data=b) if isinstance(x, dict) else b)
        return out, notes

    # ---- passing on
    def _pass_on_json(self, body):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self._pass_on(raw, str(len(raw)))

    def _pass_on(self, body, length=None):
        u = urllib.parse.urlsplit(_D["inner"])
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=1800)
        try:
            c.putrequest(self.command, self.path if self.path.startswith("/") else "/", skip_host=True, skip_accept_encoding=True)
            c.putheader("Host", u.netloc)
            for k, v in self.headers.items():
                if k.lower() not in HOP | OURS:
                    c.putheader(k, v)
            if _D["key"]:
                c.putheader("Authorization", "Bearer " + _D["key"])
            if length is not None:
                c.putheader("Content-Length", length)
            elif body is not None:
                c.putheader("Transfer-Encoding", "chunked")
            c.endheaders()
            for b in ([body] if isinstance(body, bytes) else body or []):
                c.send(b if length is not None else b"%x\r\n%s\r\n" % (len(b), b))
            if body is not None and length is None:
                c.send(b"0\r\n\r\n")
            gone = threading.Event()
            threading.Thread(target=self._watch, args=(c, gone), daemon=True).start()
            r = c.getresponse()
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() not in HOP and not k.lower().startswith("access-control-") and k.lower() not in ("server", "date"):
                    self.send_header(k, v)
            if r.getheader("Content-Length"):
                self.send_header("Content-Length", r.getheader("Content-Length"))
            self._more_headers(); self.end_headers()
            while self.command != "HEAD":
                b = r.read1(65536)
                if not b:
                    break
                self.wfile.write(b); self.wfile.flush()
        finally:
            try:
                gone.set()
            except NameError:
                pass
            c.close()

    def _watch(self, c, over):
        """When the program goes away, the engine is told, so that it does not go on working for nobody."""
        try:
            while not over.wait(0.5):
                if select.select([self.connection], [], [], 0)[0] and self.connection.recv(1, socket.MSG_PEEK) == b"":
                    if c.sock:
                        c.sock.shutdown(socket.SHUT_RDWR)
                    return
        except (OSError, ValueError, AttributeError):
            pass

    def _engine_error(self, e, anth):
        if isinstance(e, gateway.EngineSaid) and not self.begun and not anth:
            return self._send(e.code, e.body)      # the engine's own words
        self._err(400 if type(e) is ValueError else 502, str(e) if type(e) is ValueError else _why(e), anth)

    def _close(self):
        import hmac
        local_door.drain(self)      # or Windows cuts the line and the answer is lost
        if not hmac.compare_digest(self.headers.get("X-Door-Word") or "", _D["word"]):
            return self._err(403, "Only the Hub closes this door.")
        self._send(200, {"closed": True})
        threading.Thread(target=lambda: (time.sleep(0.2), os._exit(0)), daemon=True).start()


def _why(e):
    if isinstance(e, gateway.EngineSaid):
        return gateway._friendly(e)
    if isinstance(e, ConnectionRefusedError):
        return "The engine is still starting. Try again in a moment." if not _D["seen"] else "The engine has stopped."
    return "The front door of the engine could not do this: %s" % (str(e)[:160] or type(e).__name__)


def _reachable():
    u = urllib.parse.urlsplit(_D["inner"])
    try:
        socket.create_connection((u.hostname, u.port), 2).close()
        return True
    except OSError:
        return False


def _engine_gone():
    """True when the program that this door was made for has ended, or when the Hub has started another one since. The launcher writes its number down."""
    try:
        import launcher
        with open(os.path.join(_D["data"], "running.json"), encoding="utf-8") as f:
            st = json.load(f)
        return st.get("door_word") != _D["word"] or not st.get("service") and not launcher._alive(st["pid"], st.get("program", ""))
    except Exception:
        return False


def _keep_watch():
    """Ends the door a few seconds after the engine has ended. A model may take long to load, so before its first sign of life there is a lot of time."""
    begin, missed = time.time(), 0
    while True:
        time.sleep(3)
        if _reachable():
            _D["seen"], missed = True, 0
        elif _D["seen"]:
            missed += 1
            if missed >= 4:
                os._exit(0)
        elif time.time() - begin > 20 and _engine_gone():
            missed += 1
            if missed >= 3:
                os._exit(0)
        elif time.time() - begin > 4 * 3600:
            os._exit(0)


class _Server(gateway.Server):
    daemon_threads = True
    request_queue_size = 64


def serve(d, watch=True):
    """d: port, inner, key, engine, word, data. Returns the server; the caller lets it run."""
    _D.update({k: d.get(k) or "" for k in ("inner", "key", "engine", "word", "data")}, seen=False, switch=(0, True))
    srv = _Server(("127.0.0.1", int(d["port"])), Door)
    try:
        import security_log
        security_log.connect()
    except Exception:
        pass
    if watch:
        threading.Thread(target=_keep_watch, daemon=True).start()
    return srv


def main(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    os.environ.pop("ENGINE_HUB_DOOR", None)
    serve(d).serve_forever()


# ------------------------------------------------------------------ for the launcher
def open_door(port, inner_url, key, engine, data_dir, log=None):
    """Starts the door as a program of its own and waits until it answers. Returns {"pid", "word"}; raises RuntimeError with the reason."""
    import secrets
    word = secrets.token_urlsafe(32); p = os.path.join(data_dir, FILE); tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        plat.make_private(tmp)
        json.dump({"port": port, "inner": inner_url, "key": key, "engine": engine, "word": word, "data": data_dir}, f)
    os.replace(tmp, p); plat.make_private(p)
    here = os.path.dirname(os.path.abspath(__file__))
    args = [sys.executable, "--front-door", p] if getattr(sys, "frozen", False) else [plat.gui_python(), os.path.join(here, "app.py"), "--front-door", p]
    pr = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log or subprocess.DEVNULL, stderr=log or subprocess.DEVNULL, **plat.popen_new_group_kwargs())
    end = time.time() + 40
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", int(port)), 1).close()
            if pr.poll() is None:
                return {"pid": pr.pid, "word": word}
        except OSError:
            pass
        if pr.poll() is not None:
            break
        time.sleep(0.1)
    if pr.poll() is None:
        pr.kill()
    raise RuntimeError("The front door of the engine did not start, so the engine was not started either. The log folder has the reason.")


def close_door(port, word):
    """True when the door has closed."""
    try:
        c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=5)
        c.request("POST", "/hub/close", b"{}", {"X-Door-Word": word, "Content-Type": "application/json"}); ok = c.getresponse().status == 200; c.close()
        return ok
    except (OSError, http.client.HTTPException):
        return False
