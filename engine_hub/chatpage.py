"""Built-in chat page for engines that have no web page of their own. Reusable module (no Qt).
A tiny local web server (127.0.0.1 only, runs in a background thread, no window) serves one chat page and passes the
questions to the running engine named in running_engine.json (see publish.py). Open it with open_chat()."""
import json, secrets, threading, urllib.request, urllib.error, webbrowser, socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import local_door, publish, security_log

OWN_PAGE = {"llama_cpp": "/", "koboldcpp": "/", "llamafile": "/", "ik_llama_cpp": "/"}   # engines that serve their own chat page
_SRV = {"srv": None, "port": 0}

PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Engine Hub chat</title>
<style>body{font-family:Segoe UI,Arial,sans-serif;background:#0d1b2a;color:#e6f0ff;margin:0;display:flex;flex-direction:column;height:100vh}
header{padding:10px 16px;background:#13294b;font-size:15px}#log{flex:1;overflow:auto;padding:16px}.m{max-width:900px;margin:8px 0;padding:10px 14px;border-radius:10px;white-space:pre-wrap}
.u{background:#1d4e89;margin-left:auto}.a{background:#1b2d45}.e{background:#5a1f1f}form{display:flex;gap:8px;padding:12px;background:#13294b}
textarea{flex:1;height:56px;border-radius:8px;border:0;padding:8px;font-size:15px}button{border:0;border-radius:8px;padding:0 16px;background:#27b6ff;color:#06121f;font-size:15px;cursor:pointer}
button:disabled{opacity:.4}small{opacity:.7}</style></head><body>
<header id="hd" title="Which engine and model this page is talking to. It reads Engine Hub's published file.">Engine Hub chat</header>
<div id="log"></div>
<form id="f"><textarea id="t" title="Type your question. Enter sends it, Shift+Enter makes a new line." placeholder="Type here"></textarea>
<button id="s" title="Send your question to the model.">Send</button>
<button type="button" id="ra" title="Read the last answer out loud. Click again to stop." disabled>Read aloud</button>
<button type="button" id="cl" title="Start a new conversation.">New chat</button></form>
<script nonce="__NONCE__">
var hist=[],last='';
function add(c,t){var d=document.createElement('div');d.className='m '+c;d.textContent=t;log.appendChild(d);log.scrollTop=log.scrollHeight;return d}
async function info(){try{var r=await (await fetch('/info')).json();hd.textContent=(r.state=='running'?'Talking to ':'Not running: ')+(r.model_name||'?')+'  via '+(r.engine_name||r.engine||'?')+'  ('+(r.base_url||'')+')'}catch(e){hd.textContent='Engine Hub chat'}}
f.onsubmit=async function(e){e.preventDefault();var q=t.value.trim();if(!q)return;t.value='';add('u',q);hist.push({role:'user',content:q});s.disabled=true;var w=add('a','...');
 try{var r=await (await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages:hist})})).json();
  if(r.error){w.className='m e';w.textContent=r.error}else{w.textContent=r.reply;hist.push({role:'assistant',content:r.reply});last=r.reply;ra.disabled=false}}
 catch(x){w.className='m e';w.textContent='Could not reach the Hub chat helper.'}s.disabled=false;t.focus()};
t.onkeydown=function(e){if(e.key=='Enter'&&!e.shiftKey){e.preventDefault();f.requestSubmit()}};
ra.onclick=function(){if(speechSynthesis.speaking){speechSynthesis.cancel();return}var u=new SpeechSynthesisUtterance(last);speechSynthesis.speak(u)};
cl.onclick=function(){hist=[];log.innerHTML='';last='';ra.disabled=true;speechSynthesis.cancel()};
info();setInterval(info,5000);
</script></body></html>"""


def _chat(messages):
    d = publish.read()
    if d.get("state") != "running":
        return {"error": "No engine is running right now. Start a model in Engine Hub first."}
    if not d.get("openai_compatible"):
        return {"error": "This engine does not speak the common chat format, so the built-in page cannot talk to it."}
    body = json.dumps({"model": d.get("model_name") or "", "messages": messages, "temperature": 0.7, "max_tokens": 1024}).encode()
    hdr = {"Content-Type": "application/json"}
    if d.get("api_key"):
        hdr["Authorization"] = "Bearer " + d["api_key"]
    try:
        req = urllib.request.Request(d["base_url"] + "/chat/completions", data=body, headers=hdr)
        with urllib.request.urlopen(req, timeout=600) as r:
            j = json.loads(r.read().decode())
        return {"reply": (j["choices"][0]["message"].get("content") or "").strip()}
    except urllib.error.HTTPError as e:
        return {"error": "The engine answered with an error (%s). %s" % (e.code, e.read().decode("utf-8", "ignore")[:200])}
    except Exception as e:
        return {"error": "Could not reach the engine at %s. Is it still running? (%s)" % (d.get("base_url"), e)}


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, ctype, data, rules=""):
        b = data if isinstance(data, bytes) else data.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if rules:
            self.send_header("Content-Security-Policy", rules)
        self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        why = local_door.refused(self)
        if why:
            security_log.refused(self, "Chat page", why)
            return self._send(403, "text/plain; charset=utf-8", why)
        if self.path == "/info":      # only what the page shows; the engine's key stays inside the Hub
            d = publish.read()
            self._send(200, "application/json", json.dumps({k: d.get(k) for k in ("state", "model_name", "engine_name", "engine", "base_url")}))
        else:
            n = secrets.token_urlsafe(16)
            self._send(200, "text/html; charset=utf-8", PAGE.replace("__NONCE__", n), local_door.page_rules(n))

    def do_POST(self):
        why = local_door.refused(self)
        if why:
            security_log.refused(self, "Chat page", why)
            return self._send(403, "application/json", json.dumps({"error": why}))
        try:
            n = int(self.headers.get("Content-Length") or 0)
            msgs = json.loads(self.rfile.read(n).decode("utf-8") or "{}").get("messages") or []
        except Exception:
            msgs = []
        self._send(200, "application/json", json.dumps(_chat(msgs)))


def _free_port(start=8765):
    for p in range(start, start + 30):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise RuntimeError("No free port for the chat page")


def ensure_server():
    if _SRV["srv"]:
        return _SRV["port"]
    port = _free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _SRV["srv"], _SRV["port"] = srv, port
    return port


def page_url(d=None):
    """The address of the page to open: the engine's own page when it has one, else the built-in chat page."""
    d = d or publish.read()
    own = OWN_PAGE.get(d.get("engine"))
    if own and d.get("hub_page"):
        return d["hub_page"].rstrip("/") + own, True
    return "http://127.0.0.1:%d/" % ensure_server(), False


def open_chat():
    url, own = page_url()
    webbrowser.open(url)
    return url, own
