"""Memory plan and speed estimate for Engine Hub. Pure logic, no window, reusable.

Everything here is a ROUGH ESTIMATE from rules of thumb and published memory-bandwidth figures.
The Hub always labels it that way and replaces it with your measured numbers when you have them."""
import re

# Memory bandwidth in GB/s from the card makers' published specifications.
GPU_BANDWIDTH = {
    "RTX 5090": 1792, "RTX 5080": 960, "RTX 5070 TI": 896, "RTX 5070": 672, "RTX 5060 TI": 448, "RTX 5060": 448,
    "RTX PRO 6000 BLACKWELL": 1792, "RTX PRO 5000 BLACKWELL": 1344, "RTX PRO 4500 BLACKWELL": 896,
    "RTX PRO 4000 BLACKWELL": 672,
    "RTX 4090": 1008, "RTX 4080 SUPER": 736, "RTX 4080": 717, "RTX 4070 TI SUPER": 672, "RTX 4070 TI": 504,
    "RTX 4070 SUPER": 504, "RTX 4070": 504, "RTX 4060 TI": 288, "RTX 4060": 272,
    "RTX 3090 TI": 1008, "RTX 3090": 936, "RTX 3080 TI": 912, "RTX 3080": 760, "RTX 3070 TI": 608, "RTX 3070": 448,
    "RTX 3060 TI": 448, "RTX 3060": 360, "RTX 3050": 168,
}

KV_MB_PER_TOKEN_FACTOR = 0.04     # KV cache per token (MB) ~ 0.04 x sqrt(model GB). Fits 7B to 70B class models.
RUNTIME_GB_PER_GPU = 0.6          # CUDA context, buffers, compute scratch space on each card that is used


def kv_cache_gb(ctx_k, model_gb):
    """Estimated KV cache (the memory that holds the conversation) for a context of ctx_k thousand tokens."""
    if not ctx_k or not model_gb:
        return 0.0
    return (ctx_k * 1024) * KV_MB_PER_TOKEN_FACTOR * (max(model_gb, 1.0) ** 0.5) / 1024.0


def gpu_bw(name):
    key = re.sub(r"^(NVIDIA|GEFORCE)\s+", "", (name or "").upper().strip())
    key = re.sub(r"^(NVIDIA|GEFORCE)\s+", "", key)
    best = None
    for k, v in GPU_BANDWIDTH.items():
        if key == k or key.startswith(k + " ") or key.endswith(k):
            if best is None or len(k) > len(best[0]):
                best = (k, v)
    return best[1] if best else None


def ram_bw(modules, speed=0):
    """Dual-channel style estimate: speed (MT/s) x 8 bytes x channels (counted from the sticks, at most 2)."""
    mods = modules or []
    sp = speed or max([m.get("speed", 0) for m in mods] or [0])
    if not sp:
        return None
    ch = len({m.get("channel") or m.get("slot") for m in mods}) if mods else 2
    ch = min(max(ch, 1), 2)
    return sp * 8 * ch / 1000.0


def plan(gpus, model_gb, ctx_k, tp=False, pp=False, ignore_others=False, cpu_only=False):
    """Split the model and its context over the NVIDIA cards. Returns a dict:
    rows (one per card: total, other, model, ctx, runtime, free), need, spill (GB that goes to system RAM)."""
    cards = [g for g in gpus if g.get("total_gb")]
    kv = kv_cache_gb(ctx_k, model_gb)
    need = model_gb + kv
    rows = []
    for i, g in enumerate(cards):
        other = 0.0 if ignore_others else (g.get("used_gb") or 0.0)
        rows.append({"n": g.get("n", i + 1), "name": g["name"], "total": g["total_gb"], "other": other,
                     "model": 0.0, "ctx": 0.0, "runtime": 0.0, "free": 0.0, "used_by_plan": False})
    if cpu_only and rows and need > 0:
        for r in rows:
            r["free"] = max(r["total"] - r["other"], 0.0)
        return {"rows": rows, "need": need, "kv": kv, "model_gb": model_gb, "spill": need, "mode": "cpu"}
    if not rows or need <= 0:
        for r in rows:
            r["free"] = max(r["total"] - r["other"], 0.0)
        return {"rows": rows, "need": need, "kv": kv, "model_gb": model_gb, "spill": 0.0, "mode": "none"}
    multi = len(rows) > 1 and (tp or pp)
    order = sorted(rows, key=lambda r: r["total"] - r["other"], reverse=True)
    use = order if multi else order[:1]
    remaining = need
    # spread in proportion to the room each card has, then top up any card that still has room
    for r in use:
        r["used_by_plan"] = True; r["runtime"] = RUNTIME_GB_PER_GPU
    room = {id(r): max(r["total"] - r["other"] - r["runtime"], 0.0) for r in use}
    total_room = sum(room.values()) or 1.0
    share = {id(r): min(need * room[id(r)] / total_room, room[id(r)]) for r in use}
    placed = sum(share.values())
    left = need - placed
    for r in use:
        if left <= 0:
            break
        add = min(left, room[id(r)] - share[id(r)])
        if add > 0:
            share[id(r)] += add; left -= add
    for r in use:
        s = share[id(r)]
        frac_model = model_gb / need if need else 1.0
        r["model"] = s * frac_model; r["ctx"] = s * (1 - frac_model)
    for r in rows:
        r["free"] = max(r["total"] - r["other"] - r["model"] - r["ctx"] - r["runtime"], 0.0)
    spill = max(need - sum(share.values()), 0.0)
    return {"rows": rows, "need": need, "kv": kv, "model_gb": model_gb, "spill": spill,
            "mode": "tensor" if (multi and tp) else ("pipeline" if multi else "single")}


def estimate_tok_s(p, ram_bandwidth, active_frac=1.0):
    """Upper-bound style estimate: each new word reads the whole model once, so
    time per token = sum of (GB read on a device / that device's bandwidth). Real speed is lower (x0.7 used).
    Returns (tok_per_s or None, note)."""
    if not p or not p.get("model_gb"):
        return None, "Pick a model to see an estimate."
    total_time = 0.0
    model_gb = p["model_gb"]; need = max(p["need"], 0.001)
    for r in p["rows"]:
        if r["model"] <= 0:
            continue
        bw = gpu_bw(r["name"])
        if not bw:
            return None, f"No published memory speed for {r['name']} in the Hub's table."
        total_time += r["model"] / bw
    if p["spill"] > 0:
        if not ram_bandwidth:
            return None, "System RAM speed unknown."
        total_time += (p["spill"] * model_gb / need) / ram_bandwidth
    if total_time <= 0:
        return None, "Nothing to estimate."
    total_time *= max(min(active_frac, 1.0), 0.01)
    return 0.7 / total_time, ("Rough guess: memory speed divided by model size, times 0.7. "
                              "Mixture-of-experts models read only part of the model per word, so they can be much faster.")


def explain_context(hw, model_gb, ctx_k_used=None):
    tot = hw.get("vram_total") or 0
    if tot <= 0:
        return "No graphics card with memory numbers was found, so the Hub starts from a small 8K window."
    spare = tot - min(model_gb or 0.0, tot * 0.8)
    est = max(spare, tot * 0.2) * 4
    s = (f"Total video memory is {tot:.1f} GB. The model takes {model_gb:.1f} GB of it" if model_gb
         else f"Total video memory is {tot:.1f} GB. No model is picked yet, so none of it is reserved")
    s += (f", leaving about {spare:.1f} GB spare (a model never counts for more than 80 percent of video memory). "
          f"The Hub allows about 4 thousand tokens per spare GB: {est:.0f}K. "
          "It rounds down to the nearest standard size (8K, 16K, 32K, 64K, 128K, 256K) and never goes past 256K.")
    if ctx_k_used:
        s += f" Result: {ctx_k_used}K."
    return s


def explain_quant(model_name, file_quant, chosen, auto_quant, fit):
    if chosen and chosen != "auto":
        return f"You picked {chosen} yourself, so Auto Mode leaves it alone."
    if file_quant:
        return (f"The model file name says {file_quant}, so that is what is used. The Hub does not re-compress a model; "
                "it only reads the format that is already in the file.")
    if fit == "huge":
        return "The model is larger than all video memory plus a lot of system RAM. A smaller quantization (Q4 or lower) would be the first thing to try."
    if fit == "part":
        return "The model is larger than the free video memory. Part of it will run from system RAM. A smaller quantization such as Q4_K_M would fit more on the cards."
    return "No quantization is shown in the file name, so the engine reads it from the file itself. A model that fits comfortably does not need changing."
