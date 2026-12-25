"""Engine Hub gateway (no Qt, standard library only). Reusable module.

One local address (127.0.0.1 only) that agent tools talk to, whichever engine is running behind it.
  OpenAI style     /v1/models  /v1/chat/completions  /v1/completions  /v1/embeddings
  Anthropic style  /v1/messages  /v1/messages/count_tokens      (translated to the engine's OpenAI style)
Extras that make more engines work:
  * tool-call repair: if a model writes its tool call as text (<tool_call>{...}</tool_call>, [TOOL_CALLS], a JSON block)
    the gateway turns it into a real tool call;
  * model name mapping: tools send made-up model names, the gateway swaps in the model that is really loaded;
  * pictures (picture_text.py): the writing in them is read on this computer, and orders are covered before the model sees the picture;
  * Stranger Shield (shield_messages.py): orders that a stranger hid in a page, a mail or a tool answer are taken out before the model
    reads them, and a tool call the person did not ask for becomes a question in the chat. Switch: Agent tools window, or set_shield();
  * streaming for tool calls: the gateway asks the engine for the whole answer, repairs it, then streams it out.
Where the engine is: read from publish.py (running_engine.json), or given directly (tests, other programs).
Run by hand:  python gateway.py --port 11500 --upstream http://127.0.0.1:8080/v1 [--model NAME] [--key KEY]"""
import os, sys, json, time, uuid, re, threading, urllib.request, urllib.error, urllib.parse, http.client, select, socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import local_door, talk_styles

DEFAULT_PORT = 11500
WAIT = 15      # seconds: so often a program that waits for a checked answer hears that it is still coming
_state = {"server": None, "thread": None, "port": None, "upstream": None, "shield": True}
_shield = {"made": None, "read": None, "lock": threading.Lock()}


# ------------------------------------------------------------------ Stranger Shield
def set_shield(on):
    _state["shield"] = bool(on)
    try:      # the front door of a running engine reads the same switch
        import front_door, launcher
        front_door.write_switch(launcher.DATA, on)
    except Exception:
        pass


def shield_on():
    return bool(_state["shield"])


def _made(read=False):
    """The shield. A second one is for chats whose pictures were all looked through: it tells the model so."""
    k = "read" if read else "made"
    with _shield["lock"]:
        if _shield[k] is None:
            import shield_messages
            _shield[k] = shield_messages.MessageShield(pictures_read=read)
        return _shield[k]


def _pictures(messages):
    """(messages, True if every picture could be looked through)"""
    if not any(isinstance(m, dict) and isinstance(m.get("content"), list) and any(isinstance(x, dict) and x.get("type") not in ("text", "input_text", "output_text", "refusal") for x in m["content"]) for m in messages):
        return messages, True
    try:
        import picture_text, web_picture
        messages, read = picture_text.look_through(messages, web_picture.fetch)
        return web_picture.no_far_files(messages), read
    except ImportError:
        return messages, False


def guard_messages(messages, tools, up, model, functions=None, outside=""):
    """The one place where a chat goes through the shield, whichever way the program talks: (messages for the model, tools, old functions, the guard for its answer or None)."""
    if not _state["shield"]:
        return messages, tools, functions, None
    messages, read = _pictures(messages or [])
    M = _made(read)

    def ask(question):      # the second opinion: the same model, without tools and without the stranger's text
        q = {"model": model, "messages": question, "temperature": 0, "max_tokens": 1500, "stream": False}
        with _open(up["base"], "/chat/completions", q, up["key"], timeout=300) as r:
            return ((json.loads(r.read().decode()).get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if tools:
        tools = M.tools(tools)
    if functions:
        functions = M.tools(functions)
    messages, guard = M.before(messages, ask, tools=bool(tools or functions), outside=outside)
    return messages, tools, functions, guard


def _guarded(body, up):
    """Cleans the chat in the body. Returns the guard that checks the model's next step, or None when the shield is off."""
    m, t, f, guard = guard_messages(body.get("messages") or [], body.get("tools"), up, body.get("model"), body.get("functions"), beside_the_chat(body))
    body["messages"] = m
    if t:
        body["tools"] = t
    if f:
        body["functions"] = f
    return guard


def beside_the_chat(body):
    """Pages and documents that a program sends next to the chat: cleaned in place. Returns their words."""
    if not _state["shield"]:
        return ""
    words, more = [], body.get("chat_template_kwargs")
    if isinstance(more, dict):
        body["chat_template_kwargs"] = more = dict(more)
    for d in (body, more):
        for k in ("documents", "context", "search_results", "rag_context") if isinstance(d, dict) else ():
            if isinstance(d.get(k), (str, list, dict)) and d[k]:
                d[k], w = _made().beside(d[k])
                words += [w] if w else []
    return "\n".join(words)


ANSWERS = ("text", "content", "response", "generated_text", "completion", "output", "results", "choices", "data", "outputs")


def check_texts(v, guard, level=0):
    """The answer to a request that was one long text, whichever engine wrote it: every text in it goes through the guard."""
    if isinstance(v, list):
        return [guard.after({"role": "assistant", "content": x})[0].get("content") if isinstance(x, str) and level else check_texts(x, guard, level + 1) for x in v]
    if not isinstance(v, dict) or level > 6:
        return v
    out = dict(v)
    for k in ANSWERS:
        if isinstance(v.get(k), str):
            out[k] = guard.after({"role": "assistant", "content": v[k]})[0].get("content") or ""
        elif isinstance(v.get(k), (list, dict)):
            out[k] = check_texts(v[k], guard, level + 1)
    return out


def _checked(ch, guard):
    if guard and isinstance(ch.get("message"), dict):
        ch["message"], held = guard.after(dict(ch["message"]))
        if held:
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
        try:      # with the front door (front_door.py) in use, go to the engine itself: the door has a shield of its own, and one is enough
            import launcher
            st = launcher._read_state()
            if st.get("inner_url") and st.get("port") == d.get("port"):
                return {"base": st["inner_url"] + "/v1", "key": st.get("inner_key") or "", "model": d.get("model_name") or "", "engine": d.get("engine") or "", "state": d.get("state")}
        except Exception:
            pass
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
    if asked and ":" not in asked and asked + ":latest" in ids:      # the way Ollama counts
        return asked + ":latest"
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


def _anth_parts(blocks, text_type="text"):
    """Words and pictures of an Anthropic message in the OpenAI way. What this path cannot carry is named, so that nobody thinks the model saw it."""
    out = []
    for b in blocks if isinstance(blocks, list) else [{"type": "text", "text": str(blocks or "")}]:
        if not isinstance(b, dict):
            continue
        t, s = b.get("type"), b.get("source") if isinstance(b.get("source"), dict) else {}
        if t == "text":
            out.append({"type": "text", "text": str(b.get("text") or "")})
        elif t == "image" and s.get("type") == "base64":
            out.append({"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (s.get("media_type") or "image/png", s.get("data") or "")}})
        elif t == "image" and s.get("type") == "url":
            out.append({"type": "image_url", "image_url": {"url": str(s.get("url") or "")}})
        elif t == "document" and s.get("type") in ("text", "content"):
            d = s.get("data") if s["type"] == "text" else _text_of(s.get("content"))
            out.append({"type": "text", "text": "<document title=%s>\n%s\n</document>" % (json.dumps(str(b.get("title") or "document")), re.sub(r"(?i)</document>", "", str(d or "")))})
        elif t == "search_result":
            out.append({"type": "text", "text": "<search_result source=%s>\n%s\n</search_result>" % (json.dumps(str(b.get("source") or "")), re.sub(r"(?i)</search_result>", "", _text_of(b.get("content"))))})
        elif t in ("image", "document", "container_upload"):
            out.append({"type": "text", "text": "[%s was here that this engine cannot open]" % ("a picture" if t == "image" else "a file")})
    return out


def _together(parts):
    """Only words: one text. With pictures: the list."""
    return parts if any(p["type"] != "text" for p in parts) else "\n".join(p["text"] for p in parts)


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
        text, calls, results, parts = [], [], [], []
        for b in c or []:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text":
                text.append(str(b.get("text") or ""))
            if t == "tool_use":
                calls.append({"id": b.get("id") or "call_" + uuid.uuid4().hex[:12], "type": "function",
                              "function": {"name": b.get("name", ""), "arguments": json.dumps(b.get("input", {}))}})
            elif t == "tool_result":
                cc = _together(_anth_parts(b.get("content", "")))
                if b.get("is_error"):
                    cc = "ERROR: " + cc if isinstance(cc, str) else [{"type": "text", "text": "ERROR:"}] + cc
                results.append({"role": "tool", "tool_call_id": b.get("tool_use_id", ""), "content": cc})
            else:
                parts += _anth_parts([b])
        if m.get("role") == "assistant":
            o = {"role": "assistant", "content": "\n".join(text) if text or not calls else None}
            if calls:
                o["tool_calls"] = calls
            msgs.append(o)
        else:
            msgs.extend(results)
            if parts:
                msgs.append({"role": m.get("role") if m.get("role") in ("system", "developer") else "user", "content": _together(parts)})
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


def openai_stream_chunks(resp, model, usage=False):
    """Server-sent chunks for a finished OpenAI answer: every choice, with its thoughts, words and calls."""
    cid = resp.get("id") or "chatcmpl-" + uuid.uuid4().hex[:16]; now = int(resp.get("created") or time.time())

    def chunk(n, delta, fin=None, **more):
        return ("data: %s\n\n" % json.dumps(dict({"id": cid, "object": "chat.completion.chunk", "created": now, "model": model,
                                                  "choices": [{"index": n, "delta": delta, "finish_reason": fin}]}, **more))).encode()
    for n, ch in enumerate(resp.get("choices") or [{}]):
        msg, n = ch.get("message") or {}, ch.get("index", n)
        yield chunk(n, {"role": "assistant", "content": ""})
        for k in ("reasoning_content", "reasoning", "refusal", "content"):
            t = _text_of(msg.get(k)) if msg.get(k) else ""
            for a in range(0, len(t), 48):
                yield chunk(n, {k: t[a:a + 48]})
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            yield chunk(n, {"tool_calls": [{"index": i, "id": tc.get("id"), "type": "function", "function": {"name": fn.get("name"), "arguments": fn.get("arguments", "")}}]})
        if isinstance(msg.get("function_call"), dict):
            yield chunk(n, {"function_call": msg["function_call"]})
        yield chunk(n, {}, ch.get("finish_reason") or ("tool_calls" if msg.get("tool_calls") else "stop"), **({"timings": resp["timings"]} if resp.get("timings") else {}))
    if usage and resp.get("usage"):
        yield ("data: %s\n\n" % json.dumps({"id": cid, "object": "chat.completion.chunk", "created": now, "model": model, "choices": [], "usage": resp["usage"]})).encode()
    yield b"data: [DONE]\n\n"


# ------------------------------------------------------------------ the server
class EngineSaid(Exception):
    """The engine answered with an error."""
    def __init__(self, code, body):
        super().__init__("error %s" % code); self.code, self.body = code, body


class Gone(Exception):
    """The program that asked has gone away."""


def _friendly(e):
    if isinstance(e, EngineSaid):
        return "The engine answered with error %s. %s" % (e.code, e.body[:400].decode("utf-8", "replace"))
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            body = ""
        return "The engine answered with error %s. %s" % (e.code, body)
    return "Nothing answered at the engine's address. Start an engine in Engine Hub first (%s)." % (str(e)[:120])


def without_system(messages):
    """Some engines and models (RAI, Gemma 2) know no system role. Its words then stand in front of the first message of the person."""
    words = [_text_of(m.get("content") or "") for m in messages if isinstance(m, dict) and m.get("role") in ("system", "developer")]
    rest = [dict(m) if isinstance(m, dict) else m for m in messages if not (isinstance(m, dict) and m.get("role") in ("system", "developer"))]
    i = next((i for i, m in enumerate(rest) if isinstance(m, dict) and m.get("role") == "user"), None)
    head = "\n\n".join(w for w in words if w)
    if i is None:
        return [{"role": "user", "content": head}] + rest if head else rest
    c = rest[i].get("content")
    if head:
        rest[i]["content"] = [{"type": "text", "text": head}] + c if isinstance(c, list) else head + "\n\n" + (c or "")
    return rest


class Call:
    """One request to the engine that can be broken off, so that the engine stops working for a program that has gone away."""
    def __init__(self, base, path, body, key, method="POST", headers=None, timeout=1800):
        u = urllib.parse.urlsplit(base)
        self.c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
        h = dict(headers or {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        if key:
            h["Authorization"] = "Bearer " + key
        self.again = None      # the same request for a model that knows no system role
        if isinstance(body, dict):
            m = body.get("messages")
            if isinstance(m, list) and any(isinstance(x, dict) and x.get("role") in ("system", "developer") for x in m):
                self.again = dict(body, messages=without_system(m))
            body = json.dumps(body).encode()
        self.args = (method, u.path.rstrip("/") + path, body, h)

    def open(self):
        """The engine's answer. An error of the engine is raised as EngineSaid."""
        self.c.request(*self.args)
        r = self.c.getresponse()
        if r.status < 400:
            return r
        b = r.read()
        if self.again and re.search(rb"(?i)system[ _]?(?:role|message|prompt)|role[^{}]{0,80}system", b):
            method, path, _body, h = self.args; self.c.close()
            self.c.request(method, path, json.dumps(self.again).encode(), h)
            r = self.c.getresponse()
            if r.status < 400:
                return r
            b = r.read()
        raise EngineSaid(r.status, b)

    def json(self):
        b = self.open().read()
        return json.loads(b.decode("utf-8", "replace"))

    def stop(self):
        try:
            if self.c.sock:
                self.c.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.c.close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"      # one answer per connection: simple and safe for streaming
    server_version = "EngineHubGateway/1"
    sys_version = ""
    timeout = 120                      # a visitor that says nothing for two minutes is sent away
    PLACE = "Gateway"
    rename = True                      # made-up model names are swapped for the loaded one
    begun = False                      # True once the first line of an answer has gone out

    def log_message(self, *a):
        pass

    def send_response(self, *a, **k):
        self.begun = True
        super().send_response(*a, **k)

    def _send(self, code, obj):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self._more_headers(); self.end_headers(); self.wfile.write(b)

    def _more_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")

    def _err(self, code, msg, anth=False):
        e = {"type": "error", "error": {"type": "api_error", "message": msg}} if anth else {"error": {"message": msg, "type": "engine_hub_gateway_error"}}
        if not self.begun:
            return self._send(code, e)
        self.wfile.write((_sse("error", e) if anth else b"data: " + json.dumps(e).encode() + b"\n\n")); self.wfile.flush()      # the answer has begun already: the error comes as its last part

    def _begin_sse(self, kind="text/event-stream"):
        if self.begun:
            return
        self.send_response(200); self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-cache"); self._more_headers(); self.end_headers()

    def _wait(self, call, beat=None, kind="text/event-stream"):
        """The whole answer of the engine. A program that streams hears a sign of life in between; when it goes away, the engine stops too."""
        box = {}

        def run():
            try:
                box["r"] = call.json()
            except BaseException as e:
                box["e"] = e
        t = threading.Thread(target=run, daemon=True); t.start(); last = time.time()
        while True:
            t.join(0.5)
            if not t.is_alive():
                break
            try:
                if select.select([self.connection], [], [], 0)[0] and self.connection.recv(1, socket.MSG_PEEK) == b"":
                    raise ConnectionResetError
                if beat and time.time() - last > WAIT:
                    self._begin_sse(kind); self.wfile.write(beat); self.wfile.flush(); last = time.time()
            except (OSError, ValueError):
                call.stop()
                raise Gone()
        call.c.close()
        if "e" in box:
            raise box["e"]
        return box["r"]

    def _live(self, call):
        """Passes the answer on while it is being made."""
        r = call.open()
        try:
            self._begin_sse(r.getheader("Content-Type") or "text/event-stream")
            while True:
                c = r.read1(16384)
                if not c:
                    break
                self.wfile.write(c); self.wfile.flush()
        finally:
            call.stop()

    def _norm(self):
        p = re.sub(r"/{2,}", "/", urllib.parse.unquote(self.path.split("?")[0])).rstrip("/")
        return p[3:] if p.startswith("/v1/") else p

    def _refused(self, anth=False):
        """The door: only programs and pages of this computer come in (local_door.py)."""
        why = local_door.refused(self)
        if why:
            self._log_refused(why)
            self._err(403, why, anth)
        return bool(why)

    def _log_refused(self, why):
        try:
            import security_log
            security_log.refused(self, self.PLACE, why)
        except Exception:
            pass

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
            b = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            return b if isinstance(b, dict) else None
        except (ValueError, OSError, RecursionError):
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
        self._safely(lambda: self._post(p, body, up), anth)

    def _safely(self, job, anth=False):
        try:
            job()
        except (Gone, BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as e:
            if isinstance(e, Gone) or self.begun:
                return
            self._err(502, _friendly(e), anth)
        except Exception as e:
            self._engine_error(e, anth)

    def _engine_error(self, e, anth):
        self._err(502, _friendly(e), anth)

    def _post(self, p, body, up):
        if p == "/chat/completions":
            return self._chat(body, up)
        if p == "/messages":
            return self._messages(body, up)
        if p == "/responses":
            return self._styled(talk_styles.Responses, p, body, up)
        if p == "/messages/count_tokens":
            est = len(json.dumps([body.get("system"), body.get("messages"), body.get("tools")])) // 4
            return self._send(200, {"input_tokens": est})
        if p in ("/completions", "/embeddings"):
            if self.rename:
                body["model"] = pick_model(body.get("model"), up)
            guard = None
            if p == "/completions" and _state["shield"] and body.get("prompt"):
                body["prompt"], guard = _made().prompt(body["prompt"])
            if not (guard and guard.on):
                return self._live(Call(up["base"], p, body, up["key"]))
            return self._one_text(Call(up["base"], p, dict(body, stream=False), up["key"]), guard, bool(body.get("stream")))
        self._err(404, "Unknown address " + p)

    # ---- OpenAI chat
    def _chat(self, body, up):
        if self.rename:
            body["model"] = pick_model(body.get("model"), up)
        model = body.get("model") or up.get("model") or "model"
        tools = body.get("tools") or [{"function": f} for f in body.get("functions") or []]; want_stream = bool(body.get("stream"))
        guard = _guarded(body, up)
        if want_stream and not tools and not (guard and guard.on):
            return self._live(Call(up["base"], "/chat/completions", body, up["key"]))
        usage = bool((body.get("stream_options") or {}).get("include_usage"))
        body["stream"] = False; body.pop("stream_options", None)
        resp = self._wait(Call(up["base"], "/chat/completions", body, up["key"]), b": still working\n\n" if want_stream else None)
        self._look(resp, tools, guard)
        if want_stream:
            self._begin_sse()
            for b in openai_stream_chunks(resp, resp.get("model") or model, usage):
                self.wfile.write(b)
            self.wfile.flush()
        else:
            self._send(200, resp)

    def _look(self, resp, tools, guard):
        """Every answer of the engine (there can be several) goes through the guard."""
        for ch in resp.get("choices") or []:
            if isinstance(ch, dict) and isinstance(ch.get("message"), dict):
                ch["message"], fixed = repair_message(ch["message"], tools)
                if fixed:
                    ch["finish_reason"] = "tool_calls"
                _checked(ch, guard)

    def _one_text(self, call, guard, want_stream, lines=False):
        """The answer to one long text. It is looked at as a whole, so a program that streams gets it in one piece."""
        kind = "application/x-ndjson" if lines else "text/event-stream"
        r = check_texts(self._wait(call, b": still working\n\n" if want_stream and not lines else None, kind), guard)
        if not want_stream:
            return self._send(200, r)
        self._begin_sse(kind)
        self.wfile.write(json.dumps(r).encode() + b"\n" if lines else b"data: " + json.dumps(r).encode() + b"\n\ndata: [DONE]\n\n"); self.wfile.flush()

    # ---- the ways of talk_styles.py: the engine gets the request in its own way, only cleaned
    def _styled(self, style, path, body, up, stream_default=False, kind="text/event-stream", beat=b": still working\n\n"):
        if self.rename and style is talk_styles.Responses:
            body["model"] = pick_model(body.get("model"), up)
        want_stream, guard = bool(body.get("stream", stream_default)), None
        if _state["shield"]:
            if body.get("previous_response_id") or body.get("conversation"):
                return self._err(400, "Please send the whole chat with every request (store: false). Stranger Shield can only check a chat that it sees.")
            msgs, tools = style.messages_in(body)
            msgs, tools, _f, guard = guard_messages(msgs, tools, up, body.get("model"))
            body = style.put_back(body, msgs, tools)
        if not (guard and guard.on):
            return self._live(Call(up["base"], path, body, up["key"]))
        r = self._wait(Call(up["base"], path, dict(body, stream=False), up["key"]), beat if want_stream else None, kind)
        old = style.answer(r); new, _held = guard.after(dict(old)); r = style.with_answer(r, old, new)
        if not want_stream:
            return self._send(200, r)
        self._begin_sse(kind)
        for b in style.stream(r):
            self.wfile.write(b)
        self.wfile.flush()

    # ---- Anthropic messages
    def _messages(self, body, up):
        asked = body.get("model"); model = pick_model(asked, up) if self.rename else asked
        o = anth_to_openai(body, model); tools = o.get("tools") or []
        guard = _guarded(o, up)
        if body.get("stream") and not tools and not (guard and guard.on):
            return self._anth_live(o, up, asked or model)
        o["stream"] = False
        resp = self._wait(Call(up["base"], "/chat/completions", o, up["key"]), _sse("ping", {"type": "ping"}) if body.get("stream") else None)
        self._look(resp, tools, guard)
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
        call = Call(up["base"], "/chat/completions", o, up["key"]); r = call.open()
        with r:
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
