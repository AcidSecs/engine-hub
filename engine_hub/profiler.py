"""Profiler: understands the model and the machine. It only looks, it never decides or launches.
Reusable: profile(model_path, hw) returns a plain dict that the Optimizer reads."""
import os
import sysinfo


def profile(model_path, hw):
    path = (model_path or "").strip()
    exists = bool(path) and os.path.exists(path)
    name = os.path.basename(path.rstrip("\\/")) if path else ""
    gb = sysinfo.model_size_gb(path) if exists else 0.0
    fmt = "unknown"
    if exists:
        low = path.lower()
        if os.path.isfile(path):
            fmt = "onnx" if low.endswith(".onnx") else ("gguf" if low.endswith(".gguf") else ("basalt" if low.endswith(".basalt") else "hf"))
        else:
            try:
                names = [f.lower() for f in os.listdir(path)]
            except OSError:
                names = []
            fmt = "gguf" if any(f.endswith(".gguf") for f in names) else ("onnx" if any(f.endswith(".onnx") for f in names) else "hf")
    vt = (hw or {}).get("vram_total") or 0
    gpus = (hw or {}).get("gpus") or []
    if not hw:
        fit = "unknown"
    elif not gpus:
        fit = "none"
    elif not gb:
        fit = "unknown"
    elif gb <= vt * 0.9:
        fit = "fits"
    elif gb <= vt * 2.5:
        fit = "part"
    else:
        fit = "huge"
    return {"path": path, "name": name, "exists": exists, "size_gb": gb, "format": fmt, "fit": fit,
            "quant": sysinfo.guess_quant(name), "mtp_hint": sysinfo.auto_mtp(name),
            "vram_total": vt, "gpu_count": len(gpus)}
