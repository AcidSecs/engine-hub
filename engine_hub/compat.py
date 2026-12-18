"""Compatibility test for agent tools (no Qt, standard library only). Reusable module.

run(base, key, model, gateway_root=None) checks the running engine and model once, then verdicts() says, for every agent tool in
harness_catalog, whether it will work: 'works', 'fix' (works only through the Hub gateway), 'fail' or 'untested', each with a plain reason.
Checks (id: what it proves)
  reach     the engine answers at its address
  chat      a normal answer comes back
  stream    answers can arrive piece by piece
  system    a system message is accepted
  tools     the model calls a tool by itself (checked on the engine directly)
  tools_gw  the same, through the gateway (with tool-call repair)
  roundtrip the model can use a tool result to answer
  longctx   a fact hidden in about 3000 words is found
  anthropic the gateway answers the Anthropic style (needed by Claude Code)
Results are saved in compat_results.json so one test serves every agent tool."""
import os, json, time, urllib.request, urllib.error

import harness_catalog as HC

TOOL = {"type": "function", "function": {"name": "get_weather", "description": "Get the current weather for a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
CHECKS = [("reach", "Engine answers"), ("chat", "Normal answer"), ("stream", "Streaming"), ("system", "System message"),
          ("tools", "Tool call (engine alone)"), ("tools_gw", "Tool call (with Hub repair)"), ("roundtrip", "Uses a tool result"),
          ("longctx", "Long prompt (3000 words)"), ("anthropic", "Anthropic style (Claude Code)")]

REASONS = {
    "reach": "Nothing answers at the engine's address. Start an engine in Engine Hub and wait until it says running.",
    "chat": "The engine did not give a normal answer. The model may still be loading, or it is not a chat model.",
    "stream": "The engine does not send answers piece by piece. Agent screens will freeze until the whole answer is ready.",
    "system": "The engine refused a system message. Some model templates reject it.",
    "tools": "The model answered in words instead of calling the tool. Its chat template or the engine may have no tool support.",
    "tools_gw": "Even with the Hub's repair the model never produced a readable tool call. Try a model made for tool calling (Qwen, Hermes, Mistral, GLM styles).",
    "roundtrip": "After a tool result the model did not give a sensible answer. Agents will loop or stop.",
    "longctx": "The model missed a fact hidden in a long prompt. Raise the context size in the engine's settings, or use a model with longer memory.",
    "anthropic": "The gateway could not answer the Anthropic style. Claude Code cannot use this engine until that works.",
}


def _req(url, body=None, key="", timeout=300, method=None):
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = "Bearer " + key
    r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=h,
                               method=method or ("POST" if body is not None else "GET"))
    return urllib.request.urlopen(r, timeout=timeout)


def _chat(base, key, model, messages, **kw):
    b = {"model": model, "messages": messages, "max_tokens": kw.pop("max_tokens", 200), "temperature": 0}
    b.update(kw)
    with _req(base.rstrip("/") + "/chat/completions", b, key) as r:
        return json.loads(r.read().decode())


def _msg(resp):
    return ((resp.get("choices") or [{}])[0]).get("message") or {}


def _tool_ok(msg):
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        try:
            a = json.loads(fn.get("arguments") or "{}")
        except Exception:
            return False
        if fn.get("name") == "get_weather" and isinstance(a, dict) and a.get("city"):
            return True
    return False


ASK_TOOL = [{"role": "user", "content": "What is the weather in Paris right now? Use the get_weather tool."}]


def _timed(fn):
    t = time.time()
    try:
        ok, note = fn()
    except urllib.error.HTTPError as e:
        ok, note = False, "error %s from the engine" % e.code
    except Exception as e:
        ok, note = False, str(e)[:120]
    return ok, note, int((time.time() - t) * 1000)


def run(base, key, model, gateway_root=None, progress=None):
    """Runs every check. Returns {check_id: {'status': pass|fail|skip, 'reason': text, 'ms': n}}."""
    out = {}; base = base.rstrip("/")

    def rec(cid, ok, note, ms, skip=False):
        out[cid] = {"status": "skip" if skip else ("pass" if ok else "fail"), "reason": "" if ok else (REASONS[cid] + ((" (" + note + ")") if note else "")), "ms": ms}
        if progress:
            progress(cid, out[cid])

    def reach():
        with _req(base + "/models", None, key, 10) as r:
            return r.status == 200, ""
    ok, n, ms = _timed(reach); rec("reach", ok, n, ms)
    if not ok:
        for cid, _ in CHECKS[1:]:
            rec(cid, False, "", 0, skip=True)
        return out

    def chat():
        m = _msg(_chat(base, key, model, [{"role": "user", "content": "Reply with the single word: pong"}], max_tokens=24))
        return bool((m.get("content") or "").strip()), ""
    ok, n, ms = _timed(chat); rec("chat", ok, n, ms)

    def stream():
        k = 0
        with _req(base + "/chat/completions", {"model": model, "stream": True, "max_tokens": 40, "temperature": 0,
                                               "messages": [{"role": "user", "content": "Count from one to ten in words."}]}, key, 120) as r:
            for line in r:
                if line.startswith(b"data:") and b"[DONE]" not in line:
                    k += 1
        return k >= 2, "%d pieces" % k
    ok, n, ms = _timed(stream); rec("stream", ok, n, ms)

    def system():
        m = _msg(_chat(base, key, model, [{"role": "system", "content": "You are terse."}, {"role": "user", "content": "Say hi."}], max_tokens=24))
        return bool((m.get("content") or "").strip()), ""
    ok, n, ms = _timed(system); rec("system", ok, n, ms)

    def tools():
        return _tool_ok(_msg(_chat(base, key, model, ASK_TOOL, tools=[TOOL], tool_choice="auto"))), ""
    ok, n, ms = _timed(tools); rec("tools", ok, n, ms)

    gw = gateway_root.rstrip("/") + "/v1" if gateway_root else ""
    if gw:
        def tools_gw():
            return _tool_ok(_msg(_chat(gw, "", model, ASK_TOOL, tools=[TOOL], tool_choice="auto"))), ""
        ok, n, ms = _timed(tools_gw); rec("tools_gw", ok, n, ms)
    else:
        rec("tools_gw", False, "", 0, skip=True)
    good = gw if (gw and out["tools_gw"]["status"] == "pass") else base

    def roundtrip():
        msgs = ASK_TOOL + [{"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function",
                           "function": {"name": "get_weather", "arguments": json.dumps({"city": "Paris"})}}]},
                           {"role": "tool", "tool_call_id": "call_1", "content": "Sunny, 21 degrees."}]
        m = _msg(_chat(good, key if good == base else "", model, msgs, tools=[TOOL]))
        t = (m.get("content") or "").lower()
        return ("21" in t or "sun" in t), ""
    ok, n, ms = _timed(roundtrip); rec("roundtrip", ok, n, ms)

    def longctx():
        filler = ("The garden had many flowers and the weather was mild that week. " * 220)
        text = filler + " The secret code is 7421. " + filler
        m = _msg(_chat(base, key, model, [{"role": "user", "content": text + "\n\nWhat is the secret code? Answer with the number only."}], max_tokens=30))
        return "7421" in (m.get("content") or ""), ""
    ok, n, ms = _timed(longctx); rec("longctx", ok, n, ms)

    if gateway_root:
        def anth():
            with _req(gateway_root.rstrip("/") + "/v1/messages", {"model": "claude-test", "max_tokens": 30, "messages": [{"role": "user", "content": "Say pong."}]}, "", 120) as r:
                j = json.loads(r.read().decode())
            return bool(j.get("content")) and j.get("type") == "message", ""
        ok, n, ms = _timed(anth); rec("anthropic", ok, n, ms)
    else:
        rec("anthropic", False, "", 0, skip=True)
    return out


# ------------------------------------------------------------------ verdicts
def verdict(item, checks):
    """item: catalog entry. checks: result of run() or {}. Returns (label, reason) with label works|fix|fail|untested|n/a."""
    needs = item.get("needs") or []
    if item["kind"] != "harness" and not needs:
        return "n/a", "Nothing to test. It does not talk to the model."
    if not checks:
        return "untested", "Run the test for the loaded engine and model first."
    if checks.get("reach", {}).get("status") != "pass":
        return "fail", REASONS["reach"]
    fixed = False; bad = []
    for n in needs:
        if n == "tools":
            a, b = checks.get("tools", {}).get("status"), checks.get("tools_gw", {}).get("status")
            if a == "pass":
                continue
            if b == "pass":
                fixed = True; continue
            bad.append(REASONS["tools_gw"])
        elif n == "anthropic":
            if checks.get("anthropic", {}).get("status") != "pass":
                bad.append(REASONS["anthropic"])
        else:
            c = checks.get(n, {})
            if c.get("status") == "fail":
                bad.append(c.get("reason") or REASONS.get(n, n))
    if bad:
        return "fail", " ".join(dict.fromkeys(bad))
    if fixed:
        return "fix", "Works only through the Hub gateway, which turns the model's written tool calls into real ones."
    if item.get("api") == "anthropic" or "anthropic" in needs:
        return "works", "Passed every check, using the gateway's Anthropic style."
    return "works", "Passed every check this tool needs."


def matrix(checks):
    return [(i, ) + verdict(i, checks) for i in HC.ITEMS]


# ------------------------------------------------------------------ saved results
def _file():
    try:
        import plat
        d = plat.data_dir()
    except Exception:
        d = os.path.join(os.path.expanduser("~"), ".enginehub")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "compat_results.json")


def load():
    try:
        with open(_file(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save(engine, model, checks):
    d = load(); d["%s|%s" % (engine, model)] = {"time": time.strftime("%Y-%m-%d %H:%M"), "checks": checks}
    tmp = _file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, _file())


def saved_for(engine, model):
    return (load().get("%s|%s" % (engine, model)) or {}).get("checks") or {}
