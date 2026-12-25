"""MoE (mixture of experts) reader and placement estimate. Reusable: info(path) -> dict or None; analyse(...) -> dict.
Reads only the small header of a .gguf file or config.json of a model folder. All sizes are rough estimates."""
import os, re, json, struct

_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_FMT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
WANT = ("expert_count", "expert_used_count", "expert_shared_count", "block_count", "embedding_length",
        "expert_feed_forward_length", "leading_dense_block_count", "feed_forward_length", "vocab_size", "context_length")


def _str(f):
    n = struct.unpack("<Q", f.read(8))[0]
    return f.read(n).decode("utf-8", "replace")


def _skip_value(f, t):
    if t in _SIZES:
        f.seek(_SIZES[t], 1)
    elif t == 8:
        n = struct.unpack("<Q", f.read(8))[0]; f.seek(n, 1)
    elif t == 9:
        et = struct.unpack("<I", f.read(4))[0]; cnt = struct.unpack("<Q", f.read(8))[0]
        if et in _SIZES:
            f.seek(_SIZES[et] * cnt, 1)
        else:
            for _ in range(cnt):
                _skip_value(f, et)


def _gguf_meta(path):
    meta = {}
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            return None
        ver = struct.unpack("<I", f.read(4))[0]
        f.read(8)
        kv = struct.unpack("<Q", f.read(8))[0]
        arch = ""
        for _ in range(kv):
            key = _str(f); t = struct.unpack("<I", f.read(4))[0]
            tail = key.split(".")[-1]
            if t == 8:
                val = _str(f)
                if key == "general.architecture":
                    arch = val
                meta[key] = val
            elif t in _FMT and (key == "general.architecture" or tail in WANT):
                meta[key] = struct.unpack(_FMT[t], f.read(_SIZES[t]))[0]
            else:
                _skip_value(f, t)
            if arch and key.startswith("tokenizer."):
                break
    return arch, meta


_CTX = {}      # file, size and time -> tokens; the header is read once


def context_limit(path):
    """How many tokens the model was trained for, from the file header or config.json. 0 = not known."""
    try:
        path = (path or "").strip()
        f = os.path.join(path, "config.json") if os.path.isdir(path) else path
        st = os.stat(f); key = (f, st.st_size, st.st_mtime)
        if key not in _CTX:
            n = 0
            if f.lower().endswith(".gguf"):
                got = _gguf_meta(f)
                n = got[1].get(got[0] + ".context_length", 0) if got else 0
            elif f.endswith("config.json"):
                with open(f, "r", encoding="utf-8") as fh:
                    c = json.load(fh)
                n = c.get("text_config", c).get("max_position_embeddings") or 0
            _CTX[key] = int(n) if isinstance(n, (int, float)) and 0 < n < 1 << 31 else 0
        return _CTX[key]
    except Exception:
        return 0


def _from_gguf(path):
    got = _gguf_meta(path)
    if not got:
        return None
    arch, m = got
    g = lambda k, d=0: m.get(f"{arch}.{k}", d)
    e = int(g("expert_count"))
    return {"experts": e, "used": int(g("expert_used_count")), "shared": int(g("expert_shared_count")),
            "layers": int(g("block_count")), "dense_lead": int(g("leading_dense_block_count")),
            "d": int(g("embedding_length")), "ffe": int(g("expert_feed_forward_length")),
            "ff": int(g("feed_forward_length")), "arch": arch, "source": "the model file header"}


def _from_config(folder):
    p = os.path.join(folder, "config.json")
    if not os.path.isfile(p):
        return None
    with open(p, "r", encoding="utf-8") as fh:
        c = json.load(fh)
    c = c.get("text_config", c)
    pick = lambda *ks: next((c[k] for k in ks if isinstance(c.get(k), int)), 0)
    e = pick("num_local_experts", "n_routed_experts", "num_experts", "moe_num_experts")
    return {"experts": e, "used": pick("num_experts_per_tok", "moe_top_k", "top_k"),
            "shared": pick("n_shared_experts", "num_shared_experts", "moe_num_shared_experts"),
            "layers": pick("num_hidden_layers", "n_layer"), "dense_lead": pick("first_k_dense_replace"),
            "d": pick("hidden_size", "n_embd"), "ffe": pick("moe_intermediate_size", "expert_intermediate_size", "intermediate_size"),
            "ff": pick("intermediate_size"), "arch": str(c.get("model_type", "")), "source": "the model's config.json"}


def _from_name(name):
    n = (name or "").lower()
    m = re.search(r"(\d+)x(\d+(?:\.\d+)?)b", n)
    a = re.search(r"[-_.]a(\d+(?:\.\d+)?)b", n)
    if not m and not a:
        return None
    d = {"experts": int(m.group(1)) if m else 0, "used": 2 if m else 0, "shared": 0, "layers": 0, "dense_lead": 0, "d": 0,
         "ffe": 0, "ff": 0, "arch": "", "source": "the file name (rough)"}
    if a:
        d["active_b"] = float(a.group(1))
    return d


def info(path):
    """Returns a dict when the model is a mixture of experts, else None."""
    path = (path or "").strip()
    if not path or not os.path.exists(path):
        return None
    d = None
    try:
        if os.path.isfile(path) and path.lower().endswith(".gguf"):
            d = _from_gguf(path)
        elif os.path.isdir(path):
            d = _from_config(path)
            if not d or d["experts"] < 2:
                for fn in sorted(os.listdir(path)):
                    if fn.lower().endswith(".gguf"):
                        d = _from_gguf(os.path.join(path, fn)); break
    except Exception:
        d = None
    if (not d or d["experts"] < 2):
        d = _from_name(os.path.basename(path.rstrip("\\/")))
    if not d or (d["experts"] < 2 and not d.get("active_b")):
        return None
    return d


def split_gb(d, size_gb):
    """Splits the model size into the always-used part and the routed experts. Rough."""
    e, k = d["experts"], max(d["used"], 1)
    if e < 2 or not size_gb:
        return {"routed": 0.0, "always": size_gb, "active": size_gb, "known": False}
    L = d["layers"]; dm = d["d"]; ffe = d["ffe"]
    if L and dm and ffe:
        moe_layers = max(L - d["dense_lead"], 1)
        routed = moe_layers * e * 3 * dm * ffe
        other = L * 3 * dm * dm + moe_layers * d["shared"] * 3 * dm * ffe + d["dense_lead"] * 3 * dm * max(d["ff"], ffe) + 2 * 130000 * dm
        frac = routed / float(routed + other)
        known = True
    else:
        frac = 0.9; known = False          # names only: most of a mixture model is its experts
    routed_gb = size_gb * frac
    always = size_gb - routed_gb
    active = always + routed_gb * k / e
    return {"routed": routed_gb, "always": always, "active": active, "known": known}


def place(d, size_gb, rows, ram_free_gb=0.0):
    """rows = memory plan rows (each has n, name, model = GB of model weights placed on that card).
    The always-used part goes onto the cards first, the routed experts fill what is left, the rest sits in system RAM."""
    s = split_gb(d, size_gb)
    left_always = s["always"]; out = []
    gpu_total = sum(r["model"] for r in rows)
    experts_gpu = max(gpu_total - s["always"], 0.0)
    experts_gpu = min(experts_gpu, s["routed"])
    left_experts = experts_gpu
    for r in sorted(rows, key=lambda x: -x["model"]):
        cap = r["model"]
        a = min(left_always, cap); left_always -= a
        x = min(left_experts, cap - a); left_experts -= x
        out.append({"n": r["n"], "name": r["name"], "always": a, "experts": x})
    ram_experts = max(s["routed"] - experts_gpu, 0.0)
    ram_always = max(left_always, 0.0)
    return {"split": s, "cards": sorted(out, key=lambda x: x["n"]), "ram_experts": ram_experts, "ram_always": ram_always,
            "ram_free": ram_free_gb}
