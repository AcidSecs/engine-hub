// Small OpenAI-style server around Transformers.js (Node). Used by the Engine Hub.
// Usage: node tjs_server.mjs <engine folder with node_modules> <model folder> <port> [dtype]
import http from "node:http";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [engineDir, modelDir, portArg, dtypeArg] = process.argv.slice(2);
const port = parseInt(portArg || "8099", 10);
const dtype = dtypeArg || "q4";
const lib = await import(pathToFileURL(path.join(engineDir, "node_modules", "@huggingface", "transformers", "dist", "transformers.node.mjs")).href)
  .catch(() => import(pathToFileURL(path.join(engineDir, "node_modules", "@huggingface", "transformers", "src", "transformers.js")).href));
const { pipeline, env } = lib;
env.allowRemoteModels = false;
env.localModelPath = path.dirname(modelDir) + path.sep;
const name = path.basename(modelDir);
let gen = null;
let loadError = null;
pipeline("text-generation", name, { dtype, device: "cpu" }).then((p) => { gen = p; }).catch((e) => { loadError = String(e && e.message || e); console.error("load failed:", loadError); });

function send(res, code, obj) {
  const b = JSON.stringify(obj);
  res.writeHead(code, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(b) });
  res.end(b);
}

http.createServer(async (req, res) => {
  if (req.method === "GET" && (req.url === "/health" || req.url === "/v1/models")) {
    if (loadError) return send(res, 500, { error: loadError });
    if (!gen) return send(res, 503, { status: "loading" });
    return send(res, 200, req.url === "/health" ? { status: "ok" } : { data: [{ id: name, object: "model" }] });
  }
  if (req.method === "POST" && req.url === "/v1/chat/completions") {
    let body = "";
    for await (const c of req) body += c;
    try {
      if (!gen) return send(res, 503, { error: "model is still loading" });
      const j = JSON.parse(body || "{}");
      const msgs = j.messages || [];
      const maxNew = Math.max(1, Math.min(parseInt(j.max_tokens || 64, 10), 512));
      const t0 = Date.now();
      const out = await gen(msgs, { max_new_tokens: maxNew, do_sample: false });
      const last = out[0].generated_text;
      const text = Array.isArray(last) ? last[last.length - 1].content : String(last);
      const toks = gen.tokenizer.encode(text).length;
      return send(res, 200, { id: "tjs-" + t0, object: "chat.completion", model: name,
        choices: [{ index: 0, finish_reason: "stop", message: { role: "assistant", content: text } }],
        usage: { prompt_tokens: 0, completion_tokens: toks, total_tokens: toks } });
    } catch (e) {
      return send(res, 500, { error: String(e && e.message || e) });
    }
  }
  send(res, 404, { error: "not found" });
}).listen(port, "127.0.0.1", () => console.log("tjs server on", port));
