"""A small OpenAI-style server (chat completions) for engines that are libraries without a server of their own.
Engine Hub starts it with the engine's own Python folder:  python lib_server.py --engine onnxruntime_genai --model <folder> --port 8080
Pages: GET /health, GET /v1/models, POST /v1/chat/completions (stream true sends the whole answer as one piece).
Reusable: add a backend by writing a function that loads the model and returns generate(messages, max_tokens, temperature) -> (text, prompt_tokens, completion_tokens)."""
import argparse, json, os, sys, time


def _simple_prompt(messages):
    out = []
    for m in messages:
        out.append("%s: %s" % (m.get("role", "user").capitalize(), m.get("content", "")))
    out.append("Assistant:")
    return "\n".join(out)


# ------------------------------------------------------------------ backends
def load_onnxruntime_genai(path, ctx):
    import onnxruntime_genai as og
    model = og.Model(path)
    tok = og.Tokenizer(model)

    def generate(messages, max_tokens, temperature):
        try:
            prompt = tok.apply_chat_template(json.dumps(messages), add_generation_prompt=True)
        except Exception:
            prompt = _simple_prompt(messages)
        ids = tok.encode(prompt)
        params = og.GeneratorParams(model)
        params.set_search_options(max_length=min(len(ids) + max_tokens, max(ctx, len(ids) + 8)),
                                  do_sample=temperature > 0, temperature=max(temperature, 0.01))
        g = og.Generator(model, params)
        g.append_tokens(ids)
        stream = tok.create_stream()
        out, n = [], 0
        while not g.is_done() and n < max_tokens:
            g.generate_next_token()
            t = g.get_next_tokens()[0]
            out.append(stream.decode(t))
            n += 1
        return "".join(out), len(ids), n
    return generate


def load_openvino_genai(path, ctx):
    import openvino_genai as ov
    pipe = ov.LLMPipeline(path, "CPU")
    tk = pipe.get_tokenizer()

    def generate(messages, max_tokens, temperature):
        try:
            prompt = tk.apply_chat_template(messages, add_generation_prompt=True)
        except Exception:
            prompt = _simple_prompt(messages)
        cfg = ov.GenerationConfig()
        cfg.max_new_tokens = max_tokens
        if temperature > 0:
            cfg.do_sample = True
            cfg.temperature = temperature
        res = pipe.generate(prompt, cfg)
        text = res if isinstance(res, str) else getattr(res, "texts", [str(res)])[0]
        try:
            n_p = len(tk.encode(prompt).input_ids.data[0])
            n_c = len(tk.encode(text).input_ids.data[0])
        except Exception:
            n_p, n_c = len(prompt.split()), len(text.split())
        return text, n_p, n_c
    return generate


def load_mnn(path, ctx):
    import MNN.llm as llm
    cfg = path if os.path.isfile(path) else os.path.join(path, "config.json")
    model = llm.create(cfg)
    model.load()

    def generate(messages, max_tokens, temperature):
        try:
            text = model.response(messages if hasattr(model, "apply_chat_template") else _simple_prompt(messages))
        except Exception:
            text = model.response(_simple_prompt(messages))
        text = text if isinstance(text, str) else str(text)
        return text, len(_simple_prompt(messages).split()), max(1, len(text.split()))
    return generate


def load_airllm(path, ctx):
    import torch
    from airllm import AutoModel
    model = AutoModel.from_pretrained(path)

    def generate(messages, max_tokens, temperature):
        try:
            prompt = model.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        except Exception:
            prompt = _simple_prompt(messages)
        ids = model.tokenizer([prompt], return_tensors="pt", truncation=True, max_length=ctx)
        out = model.generate(ids["input_ids"].cuda() if torch.cuda.is_available() else ids["input_ids"],
                             max_new_tokens=max_tokens, use_cache=True, return_dict_in_generate=True)
        seq = out.sequences[0]
        n_p = ids["input_ids"].shape[1]
        text = model.tokenizer.decode(seq[n_p:], skip_special_tokens=True)
        return text, n_p, int(seq.shape[0] - n_p)
    return generate


def load_llama2_c(path, ctx):
    """llama2.c is a tiny command-line program (run.exe). Each answer starts it once and reads what it prints."""
    import subprocess
    root = os.environ.get("ENGINE_HUB_ROOT") or r"B:\B Drive\AI_Engines"
    folder = os.path.join(root, "llama2_c")
    exe = os.path.join(folder, "run.exe")
    tok = os.path.join(folder, "tokenizer.bin")
    if not os.path.isfile(exe):
        raise FileNotFoundError("run.exe is not built yet: " + exe)
    if not os.path.isfile(path):
        raise FileNotFoundError("model file not found: " + path)

    def generate(messages, max_tokens, temperature):
        prompt = " ".join(str(m.get("content", "")) for m in messages if m.get("role") != "system")[-400:]
        cmd = [exe, path, "-z", tok, "-t", str(max(temperature, 0.0)), "-n", str(min(max_tokens, 256)), "-i", prompt]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, creationflags=0x08000000)
        out = r.stdout.replace("\r\n", "\n")
        speed = out.rfind("achieved tok/s")
        text = out[:speed].strip() if speed >= 0 else out.strip()
        n = max(1, int(len(text.split()) * 1.3))
        return text, len(prompt.split()), n
    return generate


BACKENDS = {"onnxruntime_genai": load_onnxruntime_genai, "openvino_genai": load_openvino_genai, "mnn": load_mnn, "airllm": load_airllm,
            "llama2_c": load_llama2_c}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True, choices=sorted(BACKENDS))
    ap.add_argument("--model", required=True)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--ctx", type=int, default=4096)
    a = ap.parse_args()
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse, StreamingResponse
    import uvicorn
    state = {"ready": False, "error": ""}
    app = FastAPI()
    name = os.path.basename(a.model.rstrip("\\/")) or a.engine

    @app.get("/health")
    def health():
        return JSONResponse({"status": "ok" if state["ready"] else "loading", "error": state["error"]}, status_code=200 if state["ready"] else 503)

    @app.get("/v1/models")
    def models():
        if not state["ready"]:
            return JSONResponse({"error": "loading"}, status_code=503)
        return {"object": "list", "data": [{"id": name, "object": "model", "owned_by": a.engine}]}

    @app.post("/v1/chat/completions")
    async def chat(req: Request):
        body = await req.json()
        msgs = body.get("messages") or [{"role": "user", "content": str(body.get("prompt", ""))}]
        mt = int(body.get("max_tokens") or body.get("max_completion_tokens") or 128)
        temp = float(body.get("temperature") if body.get("temperature") is not None else 0.7)
        text, n_p, n_c = state["gen"](msgs, mt, temp)
        now = int(time.time())
        if body.get("stream"):
            def sse():
                yield "data: " + json.dumps({"id": "c1", "object": "chat.completion.chunk", "created": now, "model": name,
                                             "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]}) + "\n\n"
                yield "data: " + json.dumps({"id": "c1", "object": "chat.completion.chunk", "created": now, "model": name,
                                             "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}) + "\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(sse(), media_type="text/event-stream")
        return {"id": "c1", "object": "chat.completion", "created": now, "model": name,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": n_p, "completion_tokens": n_c, "total_tokens": n_p + n_c}}

    import threading

    def load():
        try:
            state["gen"] = BACKENDS[a.engine](a.model, a.ctx)
            state["ready"] = True
        except Exception as e:   # the Hub shows the log; health keeps saying why
            state["error"] = "%s: %s" % (type(e).__name__, e)
            print("LOAD FAILED", state["error"], file=sys.stderr, flush=True)
    threading.Thread(target=load, daemon=True).start()
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
