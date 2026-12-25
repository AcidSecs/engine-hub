"""Optimizer: decides the engine and the settings. Pure logic: no windows, no launching, no file writes.
Input: answers to the four questions, the model profile (profiler.py) and the hardware (sysinfo.py).
Output: a ranked engine list, resolved settings and a plain-English reason for the choice.
Reusable: call init(list_of_engine_dicts) once, then choose_engine(), resolve(), explain()."""
import moe, sysinfo

BY_ID = {}


def init(engines):
    BY_ID.clear(); BY_ID.update({e["id"]: e for e in engines})


QUESTIONS = [
    ("format", "What format is the model in?",
     [("gguf", "GGUF file (one file, llama.cpp style)"), ("hf", "Hugging Face folder (safetensors)"),
      ("exl", "EXL2 or EXL3 (ExLlama)"), ("onnx", "ONNX"), ("bit", "1-bit BitNet model"),
      ("moe_pack", "A Strata pack or other huge mixture of experts model"),
      ("basalt", "A Basalt model file (.basalt, NVIDIA Blackwell cards only)")]),
    ("fit", "How does the model fit in video memory?",
     [("fits", "Fits fully on the graphics card"), ("part", "A bit too big, some must go to system memory"),
      ("huge", "Far too big for the card"), ("none", "No usable graphics card")]),
    ("job", "What is the job?",
     [("chat", "Chat for one person"), ("many", "Serve many users or many agent calls"),
      ("long", "Very long context (huge documents or code)"), ("agent", "Coding agent or tool use"),
      ("quick", "Tiny quick decisions, start fast"), ("story", "Stories or role play"),
      ("web", "Run inside a web page"), ("train", "Fine-tune or experiment")]),
    ("gpu", "Which graphics hardware?",
     [("nvidia", "NVIDIA"), ("other", "AMD, Intel or unknown"), ("cpu", "Processor only")]),
]


def choose_engine(a, hw=None):
    """Returns list of (score, engine_id, reasons), best first. Only selectable engines."""
    sc = {}

    def add(i, pts, why):
        sc.setdefault(i, [0, []]); sc[i][0] += pts; sc[i][1].append(why)
    f, fit, job, gpu = a["format"], a["fit"], a["job"], a["gpu"]
    if f == "gguf":
        for i in ("llama_cpp", "ollama", "koboldcpp", "kinetic", "ik_llama_cpp", "mistral_rs", "llamafile", "llama_cpp_python"):
            add(i, 3, "reads GGUF files")
    if f == "hf":
        for i in ("vllm", "mistral_rs", "lmdeploy", "litgpt", "candle"):
            add(i, 3, "reads Hugging Face model folders")
    if f == "exl":
        for i in ("exllamav3", "exllamav2", "tabbyapi"):
            add(i, 6, "is the engine made for EXL files")
    if f == "onnx":
        for i in ("onnxruntime_genai", "openvino_genai", "transformers_js"):
            add(i, 6, "runs ONNX models")
    if f == "bit":
        add("bitnet_cpp", 10, "is made for 1-bit models")
    if f == "moe_pack":
        for i in ("strata", "polystrata", "speedy"):
            add(i, 8, "is built for huge mixture of experts models")
    if f == "basalt":
        add("basalt", 12, "reads .basalt model files")
    if f == "moe_pack" or fit == "huge":
        add("basalt", 2, "runs big mixture of experts models on a Blackwell card")
    if fit == "fits" and gpu == "nvidia":
        for i in ("exllamav3", "exllamav2", "vllm", "llama_cpp"):
            add(i, 2, "the whole model fits on an NVIDIA card, so a card-only engine is fast")
    if fit == "part":
        for i in ("llama_cpp", "ik_llama_cpp", "koboldcpp", "ollama"):
            add(i, 4, "can split layers between graphics card and system memory")
    if fit == "huge":
        for i in ("strata", "polystrata", "speedy", "ik_llama_cpp"):
            add(i, 5, "can run models much larger than video memory")
        add("airllm", 1, "can run any size, but slowly, one layer at a time")
    if fit == "none" or gpu == "cpu":
        for i in ("llama_cpp", "rai", "bitnet_cpp", "openvino_genai", "llamafile"):
            add(i, 4, "works well on the processor alone")
    if gpu == "other":
        for i in ("llama_cpp", "onnxruntime_genai", "koboldcpp", "openvino_genai"):
            add(i, 3, "does not need an NVIDIA card (Vulkan, DirectML or similar)")
    if gpu != "nvidia":
        for i in ("exllamav2", "exllamav3", "tabbyapi", "vllm", "lmdeploy"):
            add(i, -6, "needs an NVIDIA card")
    jobmap = {
        "chat": [("ollama", 3, "easiest everyday chat"), ("llama_cpp", 3, "dependable for one user")],
        "many": [("vllm", 8, "serves many requests in parallel"), ("lmdeploy", 4, "fast batched serving")],
        "long": [("speedy", 6, "tuned for very long context"), ("kinetic", 4, "very fast after long prompts"),
                 ("strata", 3, "handles big context packs")],
        "agent": [("strata", 4, "fits long coding sessions"), ("llama_swap", 3, "switches models automatically"),
                  ("llama_cpp", 2, "OpenAI style server for tools")],
        "quick": [("reflex", 8, "fastest start for one-shot decisions"), ("rai", 2, "tiny and starts at once")],
        "story": [("koboldcpp", 8, "built for stories and role play"), ("exllamav3", 2, "fast sampling")],
        "web": [("webllm", 8, "runs fully in the browser"), ("transformers_js", 6, "runs in JavaScript")],
        "train": [("litgpt", 8, "readable base for fine-tuning"), ("candle", 2, "Rust base to modify")],
    }
    for i, pts, why in jobmap[job]:
        add(i, pts, why)
    if "basalt" in sc and hw is not None and not sysinfo.blackwell_cards(hw):
        add("basalt", -30, "needs an NVIDIA Blackwell card and none was found")
    out = [(v[0], k, v[1]) for k, v in sc.items() if k in BY_ID and BY_ID[k]["runs"] != "info"]
    out.sort(key=lambda t: -t[0])
    return out


# ------------------------------------------------------------------ settings and explanation
LAYER_TEXT = {"all": "All on GPU", "part": "Partly on GPU", "cpu": "CPU only"}


def auto_values(prof, hw):
    """Automatic values (rule-of-thumb estimates) from the model profile and the hardware."""
    hw = hw or {}
    gb = prof.get("size_gb") or 0.0
    vt = hw.get("vram_total") or 0
    if not hw.get("gpus"):
        layers = "cpu"
    elif gb and gb > vt * 0.9:
        layers = "part"
    else:
        layers = "all"
    ctx = sysinfo.auto_context_k(hw, gb)
    limit = moe.context_limit(prof.get("path"))
    if limit >= 1024:      # more than the model was trained for only costs memory
        ctx = min(ctx, limit // 1024)
    return {"ctx": ctx, "batch": sysinfo.auto_batch(hw),
            "threads": sysinfo.auto_threads(hw), "quant": prof.get("quant", ""),
            "mtp": bool(prof.get("mtp_hint")), "layers": layers, "model_gb": gb}


def parallel_suggestion(hw):
    """(card count, all cards same size, suggest tensor, suggest pipeline)."""
    g = (hw or {}).get("gpus") or []
    n = len(g)
    same = n >= 2 and len({round(x["total_gb"]) for x in g}) == 1
    return n, same, (n >= 2 and same), (n >= 2 and not same)


def resolve(cfg, prof, hw):
    """Final numbers after every Auto is worked out. cfg holds the user's own choices ('auto' or a value)."""
    a = auto_values(prof, hw)
    n, same, s_tp, s_pp = parallel_suggestion(hw)

    def pick(key, auto):
        v = cfg.get(key, "auto")
        return auto if v == "auto" else v
    mtp = cfg.get("mtp", "auto")
    return {"model": cfg.get("model", ""),
            "quantization": pick("quant", a["quant"] or "from file"),
            "mtp": a["mtp"] if mtp == "auto" else (mtp == "on"),
            "context_k_tokens": pick("ctx", a["ctx"]),
            "gpu_layers": pick("layers", a["layers"]),
            "batch_size": pick("batch", a["batch"]),
            "threads": pick("threads", a["threads"]),
            "tensor_parallel": cfg["tp"] if cfg.get("tp") is not None else s_tp,
            "pipeline_parallel": cfg["pp"] if cfg.get("pp") is not None else s_pp}


def derive_answers(last, prof, hw):
    """The four answers, read from the PC and the model where possible, otherwise the last answers."""
    a = {"format": "gguf", "fit": "part", "job": "chat", "gpu": "nvidia"}
    a.update(last or {})
    hw = hw or {}
    if hw:
        a["gpu"] = "nvidia" if hw.get("gpus") else ("other" if hw.get("other_gpus") else "cpu")
        if not hw.get("gpus"):
            a["fit"] = "none"
    if prof.get("exists"):
        a["format"] = prof["format"] if prof["format"] in ("gguf", "onnx", "hf", "basalt") else a["format"]
        if prof["fit"] in ("fits", "part", "huge"):
            a["fit"] = prof["fit"]
    return a


def explain(best, ranked, answers, prof, hw):
    """One plain sentence plus the reasons, for the Auto Mode decision."""
    hw = hw or {}
    name = BY_ID[best]["name"]
    reasons = list(dict.fromkeys(ranked[0][2]))
    vt = hw.get("vram_total") or 0
    gb = prof.get("size_gb") or 0
    fit = prof.get("fit") if prof.get("fit") in ("fits", "part", "huge", "none") else answers.get("fit")
    if fit == "fits":
        clause = (f"your model ({gb:.0f} GB) fits in your {vt:.0f} GB of GPU memory" if gb and vt
                  else "your model fits in GPU memory")
    elif fit == "part":
        clause = (f"your model ({gb:.0f} GB) is a bit bigger than your {vt:.0f} GB of GPU memory, so part must sit in system memory"
                  if gb and vt else "your model is a bit bigger than GPU memory")
    elif fit == "huge":
        clause = (f"your model ({gb:.0f} GB) is far bigger than your {vt:.0f} GB of GPU memory" if gb and vt
                  else "your model is far bigger than GPU memory")
    else:
        clause = "no usable graphics card was found"
    extra = " and ".join(reasons[:2])
    summary = f"{name} was selected because {clause}, and it {extra}." if extra else f"{name} was selected because {clause}."
    summary += " This is a ranking from rules, not a measured speed."
    runners = [(BY_ID[i]["name"], "; ".join(dict.fromkeys(why))) for _, i, why in ranked[1:4]]
    return {"summary": summary, "reasons": reasons, "runners": runners, "score": ranked[0][0]}
