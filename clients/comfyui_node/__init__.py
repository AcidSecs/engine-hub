"""ComfyUI custom node: talk to whatever model Engine Hub is running.
Reads running_engine.json (published by Engine Hub) every time the node runs, so nothing needs to be typed in.
Copied into ComfyUI\\custom_nodes\\engine_hub_llm by Engine Hub ("Use it in another program" -> ComfyUI).
Works from Windows and from WSL (ComfyUI inside Ubuntu reads the file through /mnt/c and also tries the Windows host address)."""
import glob, json, os, urllib.request, urllib.error


def _find_file():
    cands = [os.environ.get("ENGINE_HUB_FILE", ""),
             os.path.join(os.environ.get("APPDATA", ""), "EngineHub", "running_engine.json")]
    cands += ["/mnt/b/B Drive/Engine_Hub/published/running_engine.json", r"B:\B Drive\Engine_Hub\published\running_engine.json"]
    cands += glob.glob("/mnt/c/Users/*/AppData/Roaming/EngineHub/running_engine.json")
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return ""


def _windows_host():
    """Inside WSL (NAT mode) the Windows side is the default gateway."""
    try:
        with open("/proc/net/route") as f:
            for line in f.read().splitlines()[1:]:
                p = line.split()
                if p[1] == "00000000":
                    h = p[2]
                    return ".".join(str(int(h[i:i + 2], 16)) for i in (6, 4, 2, 0))
    except Exception:
        pass
    return ""


def published():
    f = _find_file()
    if not f:
        return {"state": "unknown", "error": "Engine Hub's published file was not found. Start Engine Hub and load a model."}
    try:
        with open(f, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as e:
        return {"state": "unknown", "error": "Could not read %s (%s)" % (f, e)}


def _post(url, body, key):
    hdr = {"Content-Type": "application/json"}
    if key:
        hdr["Authorization"] = "Bearer " + key
    with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), headers=hdr), timeout=600) as r:
        return json.loads(r.read().decode())


def ask(prompt, system="", max_tokens=512, temperature=0.7):
    d = published()
    if d.get("state") != "running":
        return "[Engine Hub: no model is running. %s]" % (d.get("error") or "State is '%s'. Load a model in Engine Hub." % d.get("state"))
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = {"model": d.get("model_name") or "", "messages": msgs, "max_tokens": int(max_tokens), "temperature": float(temperature)}
    urls = [d["base_url"]]
    wh = _windows_host()
    if wh and "127.0.0.1" in d["base_url"]:
        urls.append(d["base_url"].replace("127.0.0.1", wh))
    last = ""
    for u in urls:
        try:
            j = _post(u + "/chat/completions", body, d.get("api_key"))
            return (j["choices"][0]["message"].get("content") or "").strip()
        except Exception as e:
            last = "%s -> %s" % (u, e)
    return "[Engine Hub: the model is running but this program could not reach it. %s. If ComfyUI runs inside WSL, Windows programs listening on 127.0.0.1 are hidden from it (WSL needs mirrored networking).]" % last


class EngineHubChat:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"prompt": ("STRING", {"multiline": True, "default": "Describe a quiet harbour at dawn in one sentence."}),
                             "system": ("STRING", {"multiline": True, "default": ""}),
                             "max_tokens": ("INT", {"default": 256, "min": 1, "max": 8192}),
                             "temperature": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 2.0, "step": 0.05})}}
    RETURN_TYPES = ("STRING",)
    FUNCTION = "run"
    CATEGORY = "Engine Hub"

    def run(self, prompt, system, max_tokens, temperature):
        return (ask(prompt, system, max_tokens, temperature),)


class EngineHubInfo:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}}
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("state", "base_url", "model_name")
    FUNCTION = "run"
    CATEGORY = "Engine Hub"

    @classmethod
    def IS_CHANGED(cls, **kw):
        return float("nan")   # always re-read the file

    def run(self):
        d = published()
        return (str(d.get("state", "unknown")), str(d.get("base_url", "")), str(d.get("model_name", "")))


NODE_CLASS_MAPPINGS = {"EngineHubChat": EngineHubChat, "EngineHubInfo": EngineHubInfo}
NODE_DISPLAY_NAME_MAPPINGS = {"EngineHubChat": "Engine Hub chat (running model)", "EngineHubInfo": "Engine Hub: what is running"}
