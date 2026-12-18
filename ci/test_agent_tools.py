"""Test for the gateway, the compatibility test and the agent-tool catalog. Needs no screen and no real model: a small fake engine stands in.
Run: python ci/test_agent_tools.py   (exit code 0 = passed). Runs on Windows, Linux and macOS in the build."""
import os, sys, json, threading, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.join(HERE, "..", "engine_hub"), HERE):
    if os.path.isdir(p):
        sys.path.insert(0, p)
import gateway, compat, harness_catalog as HC


class Fake(BaseHTTPRequestHandler):
    """Pretends to be an engine that writes tool calls as text (the hard case)."""
    def log_message(self, *a): pass

    def do_GET(self):
        b = json.dumps({"data": [{"id": "fake-model"}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        msgs = req["messages"]; last = msgs[-1]; text = json.dumps(msgs)
        if req.get("stream"):
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            for w in ["one ", "two ", "three"]:
                self.wfile.write(("data: %s\n\n" % json.dumps({"choices": [{"delta": {"content": w}, "finish_reason": None}]})).encode())
            self.wfile.write(b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'); return
        if last["role"] == "tool":
            content = "It is " + last["content"]
        elif req.get("tools") and "weather" in last.get("content", "").lower():
            content = 'I will check.\n<tool_call>{"name":"get_weather","arguments":{"city":"Paris"}}</tool_call>'
        elif "7421" in text and "secret code" in last.get("content", ""):
            content = "7421"
        else:
            content = "pong"
        out = {"choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
               "usage": {"prompt_tokens": 5, "completion_tokens": 3}}
        b = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=fake.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d/v1" % fake.server_address[1]
port = gateway.start(0 if False else None, {"base": base, "key": "", "model": "fake-model", "engine": "fake", "state": "running"})
root = gateway.root_url()


def post(path, body, raw=False):
    r = urllib.request.Request(root + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=30) as x:
        d = x.read().decode()
    return d if raw else json.loads(d)


ok = 0
def check(name, cond):
    global ok
    assert cond, "FAILED: " + name
    ok += 1; print("ok  ", name)

TOOL = compat.TOOL
# 1 repair on OpenAI path
r = post("/v1/chat/completions", {"model": "gpt-x", "messages": compat.ASK_TOOL, "tools": [TOOL]})
tc = r["choices"][0]["message"]["tool_calls"][0]
check("openai tool call repaired", tc["function"]["name"] == "get_weather" and json.loads(tc["function"]["arguments"])["city"] == "Paris")
check("finish reason is tool_calls", r["choices"][0]["finish_reason"] == "tool_calls")
# 2 streamed tool call
s = post("/v1/chat/completions", {"model": "gpt-x", "stream": True, "messages": compat.ASK_TOOL, "tools": [TOOL]}, raw=True)
check("streamed tool call ends with DONE", "get_weather" in s and s.strip().endswith("[DONE]"))
# 3 plain streaming passes through
s = post("/v1/chat/completions", {"model": "gpt-x", "stream": True, "messages": [{"role": "user", "content": "hi"}]}, raw=True)
check("plain stream passes through", s.count("data:") >= 4)
# 4 Anthropic: tool use
a = post("/v1/messages", {"model": "claude-sonnet", "max_tokens": 100, "messages": [{"role": "user", "content": "What is the weather in Paris? tool please weather"}],
                          "tools": [{"name": "get_weather", "description": "w", "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}}}]})
tu = [b for b in a["content"] if b["type"] == "tool_use"]
check("anthropic tool_use", a["stop_reason"] == "tool_use" and tu and tu[0]["input"]["city"] == "Paris")
# 5 Anthropic: tool result round trip
a2 = post("/v1/messages", {"model": "claude-sonnet", "max_tokens": 100, "messages": [
    {"role": "user", "content": "weather in Paris?"},
    {"role": "assistant", "content": [{"type": "tool_use", "id": tu[0]["id"], "name": "get_weather", "input": {"city": "Paris"}}]},
    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tu[0]["id"], "content": "Sunny 21"}]}],
    "tools": [{"name": "get_weather", "description": "w", "input_schema": {"type": "object", "properties": {}}}]})
check("anthropic tool_result round trip", "Sunny 21" in a2["content"][0]["text"] and a2["stop_reason"] == "end_turn")
# 6 Anthropic streaming (live, no tools)
s = post("/v1/messages", {"model": "claude-sonnet", "max_tokens": 50, "stream": True, "messages": [{"role": "user", "content": "hi"}]}, raw=True)
check("anthropic live stream events", "message_start" in s and "text_delta" in s and "message_stop" in s)
# 7 Anthropic streaming with tools (simulated)
s = post("/v1/messages", {"model": "claude-sonnet", "max_tokens": 50, "stream": True, "messages": [{"role": "user", "content": "weather in Paris, use the tool"}],
                          "tools": [{"name": "get_weather", "description": "w", "input_schema": {"type": "object", "properties": {}}}]}, raw=True)
check("anthropic tool stream", "input_json_delta" in s and "tool_use" in s)
# 8 model name mapping, health, models, count tokens
check("models list", gateway.upstream_models(gateway._up()) == ["fake-model"])
check("count tokens", post("/v1/messages/count_tokens", {"messages": [{"role": "user", "content": "hello there"}]})["input_tokens"] > 0)
check("health", json.loads(urllib.request.urlopen(root + "/health", timeout=5).read().decode())["ok"])
# 9 compat run + verdicts
res = compat.run(base, "", "fake-model", root)
check("compat: engine alone fails tools, gateway repairs", res["tools"]["status"] == "fail" and res["tools_gw"]["status"] == "pass")
check("compat: other checks pass", all(res[c]["status"] == "pass" for c in ("reach", "chat", "stream", "system", "roundtrip", "longctx", "anthropic")))
v = {i["id"]: compat.verdict(i, res) for i in HC.ITEMS}
check("verdict opencode = fix", v["opencode"][0] == "fix")
check("verdict aider = works", v["aider"][0] == "works")
check("verdict claude_code = fix", v["claude_code"][0] == "fix")
check("verdict untested without results", compat.verdict(HC.BY_ID["opencode"], {})[0] == "untested")
dead = compat.run("http://127.0.0.1:9/v1", "", "x", None)
check("verdict fail when engine is off", compat.verdict(HC.BY_ID["opencode"], dead)[0] == "fail")
# 10 catalog
ids = [i["id"] for i in HC.ITEMS]
check("catalog ids unique", len(ids) == len(set(ids)))
ctx = {"root": root, "base": root + "/v1", "model": "fake-model", "key": "k"}
for i in HC.ITEMS:
    r = HC.recipe(i["id"], ctx)
    assert r.get("title") and (r.get("text") or r.get("env") or r.get("run")), i["id"]
    for f in ("name", "kind", "short", "how", "why", "best", "when", "link"):
        assert i.get(f), (i["id"], f)
    if r.get("file", "").endswith(".json") and r.get("text") and "<" not in r["text"]:
        json.loads(r["text"])
check("every catalog item has text and a recipe (%d items)" % len(ids), True)
gateway.stop(); fake.shutdown()
print("agent tools test passed: %d checks" % ok)
