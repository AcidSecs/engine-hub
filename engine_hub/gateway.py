"""Engine Hub gateway (no Qt, standard library only). Reusable module.

One local address (127.0.0.1 only) that agent tools talk to, whichever engine is running behind it.
  OpenAI style     /v1/models  /v1/chat/completions  /v1/completions  /v1/embeddings
  Anthropic style  /v1/messages  /v1/messages/count_tokens      (translated to the engine's OpenAI style)
Extras that make more engines work:
  * tool-call repair: if a model writes its tool call as text (<tool_call>{...}</tool_call>, [TOOL_CALLS], a JSON block)
    the gateway turns it into a real tool call;
  * model name mapping: tools send made-up model names, the gateway swaps in the model that is really loaded;
  * Stranger Shield (shield_messages.py): orders that a stranger hid in a page, a mail or a tool answer are taken out before the model
    reads them, and a tool call the person did not ask for becomes a question in the chat. Switch: Agent tools window, or set_shield();
  * streaming for tool calls: the gateway asks the engine for the whole answer, repairs it, then streams it out.
Where the engine is: read from publish.py (running_engine.json), or given directly (tests, other programs).
Run by hand:  python gateway.py --port 11500 --upstream http://127.0.0.1:8080/v1 [--model NAME] [--key KEY]"""
import os, sys, json, time, uuid, re, threading, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import local_door

DEFAULT_PORT = 11500
_state = {"server": None, "thread": None, "port": None, "upstream": None, "shield": True}
_shield = {"made": None, "lock": threading.Lock()}


# ------------------------------------------------------------------ Stranger Shield
def set_shield(on):
    _state["shield"] = bool(on)


def shield_on():
    return bool(_state["shield"])


def _guarded(body, up):
    """Cleans the tool answers in the chat. Returns the guard that checks the model's next step, or None when the shield is off."""
    if not _state["shield"]:
        return None
    with _shield["lock"]:
        if _shield["made"] is None:
            import shield_messages
            _shield["made"] = shield_messages.MessageShield()

    def ask(messages):      # the second opinion: the same model, without tools and without the stranger's text
        q = {"model": body.get("model"), "messages": messages, "temperature": 0, "max_tokens": 1500, "stream": False}
        with _open(up["base"], "/chat/completions", q, up["key"], timeout=300) as r:
            return ((json.loads(r.read().decode()).get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if body.get("tools"):
        body["tools"] = _shield["made"].tools(body["tools"])
    body["messages"], guard = _shield["made"].before(body.get("messages") or [], ask)
    return guard


def _checked(ch, guard):
    if guard and ch.get("message"):
        had = bool(ch["message"].get("tool_calls"))
        ch["message"], held = guard.after(ch["message"])
        if held and had:
            ch["finish_reason"] = "stop"


# ------------------------------------------------------------------ where the engine is
def upstream_from_hub():
    """The engine Engine Hub is running now: {'base','key','model','engine','state'} (base ends in /v1, empty if none)."""
    try:
        import publish
        d = publish.read()
    except Exception:
        d = {}
    if d.get("state") in ("running", "starting") and d.get("base_url"):
        return {"base": d["base_url"].rstrip("/"), "key": d.get("api_key") or "", "model": d.get("model_name") or "",
                "engine": d.get("engine") or "", "state": d.get("state")}
    return {"base": "", "key": "", "model": "", "engine": "", "state": "stopped"}


def _up():
    u = _state.get("upstream")
    return u() if callable(u) else (u or upstream_from_hub())


def _headers(key):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        h["Authorization"] = "Bearer " + key
    return h


def _open(base, path, body, key, timeout=900, method="POST"):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=_headers(key), method=method)
    return urllib.request.urlopen(req, timeout=timeout)


_mcache = {"t": 0, "base": "", "ids": []}


def upstream_models(up):
    if _mcache["base"] == up["base"] and time.time() - _mcache["t"] < 30:
        return _mcache["ids"]
    ids = []
    try:
        with _open(up["base"], "/models", None, up["key"], timeout=5, method="GET") as r:
            ids = [m.get("id") for m in json.loads(r.read().decode()).get("data", []) if m.get("id")]
    except Exception:
        pass
    _mcache.update(t=time.time(), base=up["base"], ids=ids)
    return ids


def pick_model(asked, up):
    """Use the asked model only when the engine really has it; otherwise the loaded one."""
    ids = upstream_models(up)
    if asked and asked in ids:
        return asked
    return up.get("model") or (ids[0] if ids else (asked or "model"))


# ------------------------------------------------------------------ tool-call repair
_TC_TAG = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)
_MISTRAL = re.compile(r"\[TOOL_CALLS\]\s*(\[.*\]|\{.*\})", re.S)
_FENCE = re.compile(r"```(?:json|tool_call)?\s*(\{.*?\}|\[.*?\])\s*```", re.S)


def _as_calls(obj, names):
    items = obj if isinstance(obj, list) else [obj]
    out = []
    for it in items:
        if not isinstance(it, dict):
            return []
        if isinstance(it.get("function"), dict):
            it = it["function"]
        name = it.get("name")
        args = it.get("arguments", it.get("parameters", it.get("input", {})))
        if name not in names:
            return []
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                return []
        out.append((name, args if isinstance(args, dict) else {}))
    return out


def extract_tool_calls(text, names):
    """Find tool calls a model wrote as text. Returns (list of (name, args), the text left over)."""
    if not text or not names:
        return [], text
    calls = []; rest = text
    tags = _TC_TAG.findall(text)
    if tags:
        for t in tags:
            try:
                calls += _as_calls(json.loads(t), names)
            except Exception:
                pass
        if calls:
            return calls, _TC_TAG.sub("", text).strip()
    m = _MISTRAL.search(text)
    if m:
        try:
            calls = _as_calls(json.loads(m.group(1)), names)
        except Exception:
            calls = []
        if calls:
            return calls, text[:m.start()].strip()
    s = text.strip()
    if s[:1] in "{[":
        try:
            calls = _as_calls(json.loads(s), names)
        except Exception:
            calls = []
        if calls:
            return calls, ""
    m = _FENCE.search(text)
    if m:
        try:
            calls = _as_calls(json.loads(m.group(1)), names)
        except Exception:
            calls = []
        if calls:
            return calls, (text[:m.start()] + text[m.end():]).strip()
    return [], text


def repair_message(msg, tools):
    """msg is an OpenAI assistant message. Returns (msg, repaired?). Only touches messages that have no tool_calls."""
    if not tools or msg.get("tool_calls"):
        return msg, False
    names = {(t.get("function") or {}).get("name") for t in tools if isinstance(t, dict)}
    calls, rest = extract_tool_calls(msg.get("content") or "", names)
    if not calls:
        return msg, False
    out = dict(msg)
    out["content"] = rest or None
    out["tool_calls"] = [{"id": "call_" + uuid.uuid4().hex[:12], "type": "function",
                          "function": {"name": n, "arguments": json.dumps(a)}} for n, a in calls]
    return out, True


# ------------------------------------------------------------------ Anthropic <-> OpenAI
def _text_of(c):
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return str(c or "")


def anth_to_openai(req, model):
    msgs = []
    sysv = req.get("system")
    sysv = _text_of(sysv) if isinstance(sysv, list) else sysv
    if sysv:
        msgs.append({"role": "system", "content": sysv})
    for m in req.get("messages", []):
        c = m.get("content")
        if isinstance(c, str):
            msgs.append({"role": m.get("role", "user"), "content": c}); continue
        text, calls, results = [], [], []
        for b in c or []:
            t = b.get("type")
            if t == "text":
                text.append(b.get("text", ""))
            elif t == "tool_use":
                calls.append({"id": b.get("id") or "call_" + uuid.uuid4().hex[:12], "type": "function",
                              "function": {"name": b.get("name", ""), "arguments": json.dumps(b.get("input", {}))}})
            elif t == "tool_result":
                cc = _text_of(b.get("content", ""))
                if b.get("is_error"):
                    cc = "ERROR: " + cc
                results.append({"role": "tool", "tool_call_id": b.get("tool_use_id", ""), "content": cc})
            elif t == "image":
                text.append("[an image was here; this engine path is text only]")
        if m.get("role") == "assistant":
            o = {"role": "assistant", "content": "\n".join(text) if text or not calls else None}
            if calls:
                o["tool_calls"] = calls
            msgs.append(o)
        else:
            msgs.extend(results)
            if text:
                msgs.append({"role": "user", "content": "\n".join(text)})
    out = {"model": model, "messages": msgs}
    for a, b in (("max_tokens", "max_tokens"), ("temperature", "temperature"), ("top_p", "top_p")):
        if req.get(a) is not None:
            out[b] = req[a]
    if req.get("stop_sequences"):
        out["stop"] = req["stop_sequences"]
    tools = req.get("tools") or []
    if tools:
        out["tools"] = [{"type": "function", "function": {"name": t.get("name", ""), "description": t.get("description", ""),
                         "parameters": t.get("input_schema") or {"type": "object", "properties": {}}}} for t in tools]
        tc = req.get("tool_choice") or {}
        k = tc.get("type")
        if k == "any":
            out["tool_choice"] = "required"
        elif k == "tool" and tc.get("name"):
            out["tool_choice"] = {"type": "function", "function": {"name": tc["name"]}}
        elif k == "none":
            out["tool_choice"] = "none"
    return out


_STOP = {"tool_calls": "tool_use", "length": "max_tokens", "stop": "end_turn", "content_filter": "end_turn"}


def openai_to_anth(resp, model):
    ch = (resp.get("choices") or [{}])[0]
    msg = ch.get("message") or {}
    blocks = []
    if msg.get("content"):
        blocks.append({"type": "text", "text": msg["content"]})
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        try:
            inp = json.loads(fn.get("arguments") or "{}")
        except Exception:
            inp = {}
        blocks.append({"type": "tool_use", "id": tc.get("id") or "toolu_" + uuid.uuid4().hex[:12],
                       "name": fn.get("name", ""), "input": inp if isinstance(inp, dict) else {}})
    if not blocks:
        blocks.append({"type": "text", "text": ""})
    u = resp.get("usage") or {}
    return {"id": "msg_" + uuid.uuid4().hex[:20], "type": "message", "role": "assistant", "model": model, "content": blocks,
            "stop_reason": _STOP.get(ch.get("finish_reason") or "stop", "end_turn"), "stop_sequence": None,
            "usage": {"input_tokens": int(u.get("prompt_tokens") or 0), "output_tokens": int(u.get("completion_tokens") or 0)}}


def _sse(event, data):
    return ("event: %s\ndata: %s\n\n" % (event, json.dumps(data))).encode()


def anth_stream_events(msg):
    """Events for a finished Anthropic message (used when the answer had to be repaired or has tool calls)."""
    m0 = dict(msg); m0["content"] = []; m0["stop_reason"] = None
    m0["usage"] = {"input_tokens": msg["usage"]["input_tokens"], "output_tokens": 0}
    yield _sse("message_start", {"type": "message_start", "message": m0})
    for i, b in enumerate(msg["content"]):
        if b["type"] == "text":
            yield _sse("content_block_start", {"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
            t = b["text"]
            for k in range(0, len(t), 48):
                yield _sse("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": t[k:k + 48]}})
        else:
            yield _sse("content_block_start", {"type": "content_block_start", "index": i,
                                               "content_block": {"type": "tool_use", "id": b["id"], "name": b["name"], "input": {}}})
            yield _sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                               "delta": {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}})
        yield _sse("content_block_stop", {"type": "content_block_stop", "index": i})
    yield _sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": msg["stop_reason"], "stop_sequence": None},
                                 "usage": {"output_tokens": msg["usage"]["output_tokens"]}})
    yield _sse("message_stop", {"type": "message_stop"})


def openai_stream_chunks(resp, model):
    """Server-sent chunks for a finished OpenAI answer."""
    cid = "chatcmpl-" + uuid.uuid4().hex[:16]; now = int(time.time())
    ch = (resp.get("choices") or [{}])[0]; msg = ch.get("message") or {}

    def chunk(delta, fin=None):
        return ("data: %s\n\n" % json.dumps({"id": cid, "object": "chat.completion.chunk", "created": now, "model": model,
                                              "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]})).encode()
    yield chunk({"role": "assistant", "content": ""})
    t = msg.get("content") or ""
    for k in range(0, len(t), 48):
        yield chunk({"content": t[k:k + 48]})
    for i, tc in enumerate(msg.get("tool_calls") or []):
        fn = tc.get("function") or {}
        yield chunk({"tool_calls": [{"index": i, "id": tc.get("id"), "type": "function",
                                     "function": {"name": fn.get("name"), "arguments": fn.get("arguments", "")}}]})
    yield chunk({}, ch.get("finish_reason") or ("tool_calls" if msg.get("tool_calls") else "stop"))
    yield b"data: [DONE]\n\n"


# ------------------------------------------------------------------ the server
def _friendly(e):
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            body = ""
        return "The engine answered with error %s. %s" % (e.code, body)
    return "Nothing answered at the engine's address. Start an engine in Engine Hub first (%s)." % (str(e)[:120])


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"      # one answer per connection: simple and safe for streaming
    server_version = "EngineHubGateway/1"

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _err(self, code, msg, anth=False):
        if anth:
            self._send(code, {"type": "error", "error": {"type": "api_error", "message": msg}})
        else:
            self._send(code, {"error": {"message": msg, "type": "engine_hub_gateway_error"}})

    def _begin_sse(self):
        self.send_response(200); self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache"); self.end_headers()

    def _norm(self):
        p = self.path.split("?")[0].rstrip("/")
        return p[3:] if p.startswith("/v1/") else p

    def _refused(self, anth=False):
        """The door: only programs and pages of this computer come in (local_door.py)."""
        why = local_door.refused(self)
        if why:
            try:
                import security_log
                security_log.add("refused", {"what": "%s %s" % (self.command, self.path[:80]), "why": "%s Origin: %s, Host: %s" % (why, self.headers.get("Origin") or "none", self.headers.get("Host") or "none")})
            except Exception:
                pass
            self._err(403, why, anth)
        return bool(why)

    def do_OPTIONS(self):
        self.send_response(204); self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1")
        self.send_header("Access-Control-Allow-Headers", "*"); self.end_headers()

    def do_GET(self):
        if self._refused():
            return
        p = self._norm(); up = _up()
        if p in ("/health", ""):
            return self._send(200, {"ok": True, "engine": up.get("engine"), "model": up.get("model"), "upstream": up.get("base"), "state": up.get("state")})
        if not up["base"]:
            return self._err(503, _friendly(Exception("no engine is running")))
        if p == "/models":
            ids = upstream_models(up) or ([up["model"]] if up["model"] else [])
            return self._send(200, {"object": "list", "data": [{"id": i, "object": "model", "owned_by": "engine-hub"} for i in ids]})
        self._err(404, "Unknown address " + p)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return None

    def do_POST(self):
        p = self._norm(); anth = (p in ("/messages", "/messages/count_tokens"))
        if self._refused(anth):
            return
        body = self._body()
        if body is None:
            return self._err(400, "The request was not valid JSON.", anth)
        up = _up()
        if not up["base"]:
            return self._err(503, _friendly(Exception("no engine is running")), anth)
        try:
            if p == "/chat/completions":
                return self._chat(body, up)
            if p == "/messages":
                return self._messages(body, up)
            if p == "/messages/count_tokens":
                est = len(json.dumps([body.get("system"), body.get("messages"), body.get("tools")])) // 4
                return self._send(200, {"input_tokens": est})
            if p in ("/completions", "/embeddings"):
                body["model"] = pick_model(body.get("model"), up)
                with _open(up["base"], p, body, up["key"]) as r:
                    return self._send(r.status, json.loads(r.read().decode()))
            self._err(404, "Unknown address " + p)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            self._err(502, _friendly(e), anth)

    # ---- OpenAI chat
    def _chat(self, body, up):
        model = pick_model(body.get("model"), up); body["model"] = model
        tools = body.get("tools") or []; want_stream = bool(body.get("stream"))
        guard = _guarded(body, up)
        if want_stream and not tools and not (guard and guard.on):
            with _open(up["base"], "/chat/completions", body, up["key"]) as r:
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                while True:
                    c = r.read(2048)
                    if not c:
                        break
                    self.wfile.write(c); self.wfile.flush()
            return
        body["stream"] = False; body.pop("stream_options", None)
        with _open(up["base"], "/chat/completions", body, up["key"]) as r:
            resp = json.loads(r.read().decode())
        ch = (resp.get("choices") or [{}])[0]
        if ch.get("message"):
            ch["message"], fixed = repair_message(ch["message"], tools)
            if fixed:
                ch["finish_reason"] = "tool_calls"
            _checked(ch, guard)
        if want_stream:
            self._begin_sse()
            for b in openai_stream_chunks(resp, model):
                self.wfile.write(b); self.wfile.flush()
        else:
            self._send(200, resp)

    # ---- Anthropic messages
    def _messages(self, body, up):
        asked = body.get("model"); model = pick_model(asked, up)
        o = anth_to_openai(body, model); tools = o.get("tools") or []
        guard = _guarded(o, up)
        if body.get("stream") and not tools and not (guard and guard.on):
            return self._anth_live(o, up, asked or model)
        o["stream"] = False
        with _open(up["base"], "/chat/completions", o, up["key"]) as r:
            resp = json.loads(r.read().decode())
        ch = (resp.get("choices") or [{}])[0]
        if ch.get("message"):
            ch["message"], fixed = repair_message(ch["message"], tools)
            if fixed:
                ch["finish_reason"] = "tool_calls"
            _checked(ch, guard)
        msg = openai_to_anth(resp, asked or model)
        if body.get("stream"):
            self._begin_sse()
            for b in anth_stream_events(msg):
                self.wfile.write(b); self.wfile.flush()
        else:
            self._send(200, msg)

    def _anth_live(self, o, up, shown_model):
        """Real streaming for plain chat (no tools): engine chunks become Anthropic events as they arrive."""
        o["stream"] = True
        with _open(up["base"], "/chat/completions", o, up["key"]) as r:
            self._begin_sse(); w = self.wfile
            mid = "msg_" + uuid.uuid4().hex[:20]
            w.write(_sse("message_start", {"type": "message_start", "message": {
                "id": mid, "type": "message", "role": "assistant", "model": shown_model, "content": [], "stop_reason": None,
                "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}}}))
            w.write(_sse("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}))
            w.flush(); fin = "end_turn"; out_tok = 0
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                d = line[5:].strip()
                if d == "[DONE]":
                    break
                try:
                    j = json.loads(d)
                except Exception:
                    continue
                if j.get("usage"):
                    out_tok = int(j["usage"].get("completion_tokens") or out_tok)
                c = (j.get("choices") or [{}])[0]
                t = (c.get("delta") or {}).get("content")
                if t:
                    w.write(_sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": t}})); w.flush()
                if c.get("finish_reason"):
                    fin = _STOP.get(c["finish_reason"], "end_turn")
            w.write(_sse("content_block_stop", {"type": "content_block_stop", "index": 0}))
            w.write(_sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": fin, "stop_sequence": None}, "usage": {"output_tokens": out_tok}}))
            w.write(_sse("message_stop", {"type": "message_stop"})); w.flush()


# ------------------------------------------------------------------ start and stop
class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"      # on Windows it would let two programs share one port, and either could get the request


def start(port=None, upstream=None):
    """Start the gateway in a background thread. upstream: dict or function returning {'base','key','model'}; default = the Hub's engine."""
    if _state["server"]:
        return _state["port"]
    _state["upstream"] = upstream
    last = None
    for p in ([port] if port else range(DEFAULT_PORT, DEFAULT_PORT + 20)):
        try:
            srv = Server(("127.0.0.1", p), Handler); break
        except OSError as e:
            last = e; srv = None
    if not srv:
        raise OSError("No free port for the gateway: %s" % last)
    srv.daemon_threads = True
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    _state.update(server=srv, thread=th, port=srv.server_address[1])
    return _state["port"]


def stop():
    s = _state.get("server")
    if s:
        s.shutdown(); s.server_close()
    _state.update(server=None, thread=None, port=None)


def port():
    return _state["port"]


def running():
    return bool(_state["server"])


def root_url():
    return "http://127.0.0.1:%d" % _state["port"] if _state["port"] else ""


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Engine Hub gateway")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--upstream", default="", help="engine address ending in /v1; default = the engine Engine Hub is running")
    ap.add_argument("--model", default=""); ap.add_argument("--key", default="")
    ap.add_argument("--no-shield", action="store_true", help="switch Stranger Shield off")
    a = ap.parse_args()
    set_shield(not a.no_shield)
    up = {"base": a.upstream.rstrip("/"), "key": a.key, "model": a.model, "engine": "manual", "state": "running"} if a.upstream else None
    pt = start(a.port, up)
    print("Engine Hub gateway on", root_url(), "-> engine:", (up or upstream_from_hub())["base"] or "(none running yet)")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        stop()
