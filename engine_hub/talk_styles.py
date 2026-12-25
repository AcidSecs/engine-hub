"""The other ways in which programs talk to engines, turned into the common chat way and back, so that one shield covers all of them. Reusable module (no Qt, standard library only).

  OpenAI "responses"   /v1/responses       (Codex and newer programs)
  Ollama               /api/chat           (one line of JSON for each piece)
Each has: messages_in(body) -> (messages, tools)   put_back(body, messages, tools) -> body for the engine   answer(reply) / with_answer(reply, message)   stream(reply)"""
import json, time, uuid


def _dump(x):
    return x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)


# ------------------------------------------------------------------ OpenAI responses
class Responses:
    """The engine gets the request in its own way back; only the words in it have been cleaned."""

    @staticmethod
    def messages_in(body):
        inp, out = body.get("input"), []
        if body.get("instructions"):
            out.append({"role": "system", "content": str(body["instructions"]), "_at": "instructions"})
        if isinstance(inp, str):
            return out + [{"role": "user", "content": inp, "_at": "text"}], Responses._tools(body)
        for n, x in enumerate(inp or []):
            if not isinstance(x, dict):
                continue
            t = x.get("type") or "message"
            if t == "message":
                c = x.get("content")
                if isinstance(c, list):
                    c = [Responses._part(p) for p in c if isinstance(p, dict)]
                out.append({"role": x.get("role") or "user", "content": c if c is not None else "", "_at": n})
            elif t in ("function_call", "custom_tool_call"):
                out.append({"role": "assistant", "content": "", "_at": n, "tool_calls": [{"id": x.get("call_id") or x.get("id"), "type": "function",
                            "function": {"name": str(x.get("name") or ""), "arguments": _dump(x.get("arguments") if t == "function_call" else {"input": x.get("input")})}}]})
            elif t.endswith("_output"):
                o = x.get("output")
                if isinstance(o, list):
                    o = [Responses._part(p) for p in o if isinstance(p, dict)]
                    o = o if any(p.get("type") == "image_url" for p in o) else "\n".join(str(p.get("text") or "") for p in o)
                out.append({"role": "tool", "tool_call_id": x.get("call_id"), "content": o if isinstance(o, (str, list)) else _dump(o or ""), "_at": n})
        return out, Responses._tools(body)

    @staticmethod
    def _part(p):
        if p.get("type") in ("input_text", "output_text", "text"):
            return {"type": "text", "text": str(p.get("text") or ""), "_was": p.get("type")}
        if p.get("type") == "input_image":
            return {"type": "image_url", "image_url": {"url": p.get("image_url") if isinstance(p.get("image_url"), str) else str((p.get("image_url") or {}).get("url") or "file-id://" + str(p.get("file_id")))}, "_was": "input_image", "_detail": p.get("detail")}
        return p

    @staticmethod
    def _tools(body):
        return [{"type": "function", "function": {k: v for k, v in t.items() if k != "type"}, "_n": n} for n, t in enumerate(body.get("tools") or []) if isinstance(t, dict) and t.get("name")]

    @staticmethod
    def _part_back(p, role):
        t = p.get("type")
        if t == "text":
            return {"type": "output_text" if role == "assistant" else "input_text", "text": p.get("text") or "", **({"annotations": []} if role == "assistant" else {})}
        if t == "image_url":
            u = p.get("image_url")
            return {"type": "input_image", "image_url": u.get("url") if isinstance(u, dict) else u, **({"detail": p["_detail"]} if p.get("_detail") else {})}
        return p

    @staticmethod
    def put_back(body, messages, tools):
        body, inp = dict(body), body.get("input")
        new = [dict(x) if isinstance(x, dict) else x for x in inp] if isinstance(inp, list) else []
        first, extra = None, []
        for m in messages:
            at, c = m.get("_at"), m.get("content")
            if at is None or at == "instructions":      # the advice of the shield, alone or behind the instructions
                (extra if at is None else extra).append(c if isinstance(c, str) else "\n".join(p.get("text") or "" for p in c))
            elif at == "text":
                first = c if isinstance(c, str) else [{"role": "user", "content": [Responses._part_back(p, "user") for p in c]}]
            elif m.get("role") == "tool":
                new[at]["output"] = c if isinstance(c, str) else [Responses._part_back(p, "user") for p in c]
            elif not m.get("tool_calls"):
                new[at]["content"] = [Responses._part_back(p, m.get("role")) for p in c] if isinstance(c, list) else c
        body["input"] = first if first is not None else new
        if extra:
            body["instructions"] = "\n\n".join(extra)
        if tools:
            t = list(body.get("tools") or [])
            for x in tools:
                t[x["_n"]] = dict({"type": t[x["_n"]].get("type", "function")}, **x["function"])
            body["tools"] = t
        return body

    @staticmethod
    def answer(reply):
        text, calls, think = [], [], []
        for x in reply.get("output") or []:
            if x.get("type") == "message":
                text += [str(p.get("text") or "") for p in x.get("content") or [] if isinstance(p, dict)]
            elif x.get("type") in ("function_call", "custom_tool_call"):
                calls.append({"id": x.get("call_id") or x.get("id"), "type": "function", "function": {"name": x.get("name"), "arguments": _dump(x.get("arguments") if x["type"] == "function_call" else {"input": x.get("input")})}})
            elif x.get("type") == "reasoning":
                think += [str(p.get("text") or "") for k in ("summary", "content") for p in x.get(k) or [] if isinstance(p, dict)]
        return {"role": "assistant", "content": "\n".join(text), **({"tool_calls": calls} if calls else {}), **({"reasoning_content": "\n".join(think)} if think else {})}

    @staticmethod
    def with_answer(reply, old, new):
        if new.get("content") == old.get("content") and bool(new.get("tool_calls")) == bool(old.get("tool_calls")):
            return reply
        out = [x for x in reply.get("output") or [] if x.get("type") == "reasoning" or new.get("tool_calls") and x.get("type") != "message"]
        if new.get("content"):
            out.insert(sum(x.get("type") == "reasoning" for x in out), {"id": "msg_" + uuid.uuid4().hex[:20], "type": "message", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": new["content"], "annotations": []}]})
        r = dict(reply, output=out, status="completed")
        if "output_text" in r:
            r["output_text"] = new.get("content") or ""
        return r

    @staticmethod
    def stream(reply):
        n = [0]

        def ev(kind, **d):
            d = dict({"type": kind, "sequence_number": n[0]}, **d); n[0] += 1
            return ("event: %s\ndata: %s\n\n" % (kind, json.dumps(d))).encode()
        empty = dict(reply, output=[], status="in_progress")
        yield ev("response.created", response=empty)
        yield ev("response.in_progress", response=empty)
        for i, x in enumerate(reply.get("output") or []):
            x = dict(x); x.setdefault("id", "item_" + uuid.uuid4().hex[:16]); k = x["id"]
            if x.get("type") == "message":
                yield ev("response.output_item.added", output_index=i, item=dict(x, content=[], status="in_progress"))
                for j, p in enumerate(x.get("content") or []):
                    t = str(p.get("text") or "")
                    yield ev("response.content_part.added", item_id=k, output_index=i, content_index=j, part=dict(p, text=""))
                    for a in range(0, len(t), 48):
                        yield ev("response.output_text.delta", item_id=k, output_index=i, content_index=j, delta=t[a:a + 48], logprobs=[])
                    yield ev("response.output_text.done", item_id=k, output_index=i, content_index=j, text=t, logprobs=[])
                    yield ev("response.content_part.done", item_id=k, output_index=i, content_index=j, part=p)
            elif x.get("type") == "function_call":
                a = _dump(x.get("arguments") or "")
                yield ev("response.output_item.added", output_index=i, item=dict(x, arguments="", status="in_progress"))
                yield ev("response.function_call_arguments.delta", item_id=k, output_index=i, delta=a)
                yield ev("response.function_call_arguments.done", item_id=k, output_index=i, arguments=a)
            else:
                yield ev("response.output_item.added", output_index=i, item=x)
            yield ev("response.output_item.done", output_index=i, item=x)
        yield ev("response.completed", response=dict(reply, status="completed"))


# ------------------------------------------------------------------ Ollama
class Ollama:
    @staticmethod
    def messages_in(body):
        out, names = [], []
        for m in body.get("messages") or []:
            if not isinstance(m, dict):
                continue
            x = {"role": m.get("role") or "user", "content": str(m.get("content") or "")}
            if m.get("images"):
                x["content"] = [{"type": "text", "text": x["content"]}] + [{"type": "image_url", "image_url": {"url": "data:;base64," + i if isinstance(i, str) and i[:5] != "data:" else str(i)}} for i in m["images"]]
            if m.get("thinking"):
                x["reasoning_content"] = str(m["thinking"])
            if m.get("tool_calls"):
                names = []
                x["tool_calls"] = []
                for c in m["tool_calls"]:
                    f = (c.get("function") if isinstance(c, dict) else None) or {}
                    k = str(c.get("id") or "call_%d_%d" % (len(out), len(names))) if isinstance(c, dict) else ""
                    names.append((k, f.get("name")))
                    x["tool_calls"].append({"id": k, "type": "function", "function": {"name": str(f.get("name") or ""), "arguments": f.get("arguments") if isinstance(f.get("arguments"), dict) else _dump(f.get("arguments") or {})}})
            if x["role"] == "tool":
                name = m.get("tool_name") or m.get("name")
                k = m.get("tool_call_id") or next((i for i, n in names if n == name or not name), None)
                names = [(i, n) for i, n in names if i != k]
                x.update(tool_call_id=k, name=name or "")
            x["_m"] = m
            out.append(x)
        return out, [t for t in body.get("tools") or [] if isinstance(t, dict)]

    @staticmethod
    def put_back(body, messages, tools):
        new = []
        for x in messages:
            m = dict(x.get("_m") or {"role": x["role"]}); c = x.get("content")
            if isinstance(c, list):
                m["content"] = "\n".join(p.get("text") or "" for p in c if p.get("type") == "text")
                pics = [(p["image_url"].get("url") if isinstance(p.get("image_url"), dict) else str(p.get("image_url"))).partition("base64,")[2] for p in c if p.get("type") == "image_url"]
                m.pop("images", None)
                if pics:
                    m["images"] = pics
            else:
                m["content"] = c
                m.pop("images", None)
            new.append(m)
        body = dict(body, messages=new)
        if tools:
            body["tools"] = tools
        return body

    @staticmethod
    def answer(reply):
        m = reply.get("message") or {}
        return {"role": "assistant", "content": m.get("content") or "", **({"reasoning_content": m["thinking"]} if m.get("thinking") else {}), **({"tool_calls": [{"id": c.get("id") or "call_%d" % n, "type": "function", "function": c.get("function") or {}} for n, c in enumerate(m["tool_calls"])]} if m.get("tool_calls") else {})}

    @staticmethod
    def with_answer(reply, old, new):
        m = dict(reply.get("message") or {}, content=new.get("content") or "")
        if old.get("tool_calls") and not new.get("tool_calls"):
            m.pop("tool_calls", None)
        return dict(reply, message=m, done_reason="stop" if old.get("tool_calls") and not new.get("tool_calls") else reply.get("done_reason", "stop"))

    @staticmethod
    def stream(reply):
        m, when = reply.get("message") or {}, reply.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        def line(**d):
            return (json.dumps(dict({"model": reply.get("model"), "created_at": when}, **d)) + "\n").encode()
        for k in ("thinking", "content"):
            t = str(m.get(k) or "")
            for a in range(0, len(t), 48):
                yield line(message={"role": "assistant", "content": t[a:a + 48] if k == "content" else "", **({"thinking": t[a:a + 48]} if k == "thinking" else {})}, done=False)
        if m.get("tool_calls"):
            yield line(message={"role": "assistant", "content": "", "tool_calls": m["tool_calls"]}, done=False)
        yield (json.dumps(dict(reply, message={"role": "assistant", "content": ""}, done=True)) + "\n").encode()
