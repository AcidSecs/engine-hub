"""Who is using the video memory right now (read only, no windows, no changes).
Reusable module: call snapshot(gpus) and use the list it returns.

Windows does not let nvidia-smi name the memory of each program (it prints N/A), so this reads the Windows
performance counters "GPU Process Memory" and "GPU Adapter Memory", matches each adapter to a card by its
used memory, and reads each program's command line to find the model, the context size and the engine.
"""
import os, re, json, subprocess

NO_WINDOW = 0x08000000

_SCRIPT = r"""
$ErrorActionPreference='SilentlyContinue'
$p=@(); $a=@()
foreach($s in (Get-Counter '\GPU Process Memory(*)\Dedicated Usage').CounterSamples){
  if($s.CookedValue -gt 20MB -and $s.InstanceName -match '^pid_(\d+)_luid_(0x[0-9a-f]+_0x[0-9a-f]+)_phys'){
    $p+=[pscustomobject]@{pid=[int]$matches[1];luid=$matches[2];mb=[math]::Round($s.CookedValue/1MB)}}}
foreach($s in (Get-Counter '\GPU Adapter Memory(*)\Dedicated Usage').CounterSamples){
  if($s.CookedValue -gt 20MB -and $s.InstanceName -match 'luid_(0x[0-9a-f]+_0x[0-9a-f]+)_phys'){
    $a+=[pscustomobject]@{luid=$matches[1];mb=[math]::Round($s.CookedValue/1MB)}}}
$ids=@($p|ForEach-Object{$_.pid}|Sort-Object -Unique)
$procs=@()
foreach($i in $ids){ $c=Get-CimInstance Win32_Process -Filter "ProcessId=$i"
  $w=(Get-Process -Id $i).WorkingSet64
  if($c){$procs+=[pscustomobject]@{pid=$i;name=$c.Name;path=$c.ExecutablePath;cmd=$c.CommandLine;ram_mb=[math]::Round($w/1MB)}}}
[pscustomobject]@{p=$p;a=$a;procs=$procs}|ConvertTo-Json -Depth 4 -Compress
"""

_CTX = re.compile(r"(?:--max-context|--ctx-size|--context-length|--max-model-len|--num-ctx|-c)(?:=|\s+)(\d+)", re.I)
_MODEL = re.compile(r"""(?:--pack|--model-path|--model|-m|--gguf)(?:=|\s+)("[^"]+"|\S+)""", re.I)
_SIZE_CACHE = {}


def _run_ps():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
                           capture_output=True, text=True, timeout=40,
                           creationflags=NO_WINDOW if os.name == "nt" else 0)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {}
    except Exception:
        return {}


def _size_gb(path):
    """Size on disk of a model file, or of a model folder (all files inside)."""
    if not path:
        return 0.0
    if path in _SIZE_CACHE:
        return _SIZE_CACHE[path]
    total = 0
    try:
        src = os.path.join(path, "pack-source.json")   # an engine pack that points at the real model files
        if os.path.isfile(src):
            with open(src, encoding="utf-8") as fh:
                total = sum(int(v[0]) for v in (json.load(fh).get("files") or {}).values())
        elif os.path.isfile(path):
            total = os.path.getsize(path)
        elif os.path.isdir(path):
            for root, _d, files in os.walk(path):
                for f in files:
                    try:
                        total += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
    except Exception:
        pass
    _SIZE_CACHE[path] = round(total / 1024 ** 3, 1)
    return _SIZE_CACHE[path]


def describe(cmd, exe):
    """(model path, model name, context tokens) read from a program's command line."""
    cmd = cmd or ""
    path = ""
    for m in _MODEL.finditer(cmd):   # "python -m vllm" is not a model: a bare -m value must look like a path
        v = m.group(1).strip('"')
        if m.group(0).lower().startswith("-m") and not m.group(0).lower().startswith("--") and not re.search(r"[\\/]|\.gguf", v, re.I):
            continue
        path = v; break
    if not path:
        g = re.search(r"""("[^"]+\.gguf"|\S+\.gguf)""", cmd, re.I)
        path = g.group(1).strip('"') if g else ""
    c = _CTX.search(cmd)
    ctx = int(c.group(1)) if c else 0
    name = os.path.basename(path.rstrip("\\/")) if path else ""
    return path, name, ctx


def snapshot(gpus):
    """gpus: list of {total_gb, used_gb} in nvidia-smi order (index 0 is the first card).
    Returns [{"card": i, "used_gb": x, "programs": [{pid, name, exe, gb, model, model_path, model_gb, ctx}]}]"""
    raw = _run_ps()
    if not raw:
        return []
    procs = {x["pid"]: x for x in (raw.get("procs") or []) if isinstance(x, dict)}
    adapters = [x for x in (raw.get("a") or []) if isinstance(x, dict)]
    per = [x for x in (raw.get("p") or []) if isinstance(x, dict)]
    # match each Windows adapter to the card whose used memory is closest
    luid_to_card = {}
    taken = set()
    for ad in sorted(adapters, key=lambda x: -x["mb"]):
        best, gap = None, 1e12
        for i, g in enumerate(gpus):
            if i in taken:
                continue
            d = abs((g.get("used_gb") or 0.0) * 1024 - ad["mb"])
            if d < gap:
                best, gap = i, d
        if best is not None and gap < 1536:
            luid_to_card[ad["luid"]] = best; taken.add(best)
    util = []
    try:
        u = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], capture_output=True,
                           text=True, timeout=15, creationflags=NO_WINDOW if os.name == "nt" else 0).stdout
        util = [int(x.strip()) for x in u.splitlines() if x.strip().isdigit()]
    except Exception:
        pass
    out = []
    for i, g in enumerate(gpus):
        progs = []
        for x in per:
            if luid_to_card.get(x["luid"]) != i:
                continue
            pr = procs.get(x["pid"], {})
            path, mname, ctx = describe(pr.get("cmd", ""), pr.get("path", ""))
            progs.append({"pid": x["pid"], "name": pr.get("name") or f"process {x['pid']}", "exe": pr.get("path") or "",
                          "gb": round(x["mb"] / 1024.0, 1), "model": mname, "model_path": path,
                          "model_gb": _size_gb(path) if path else 0.0, "ctx": ctx,
                          "ram_gb": round((pr.get("ram_mb") or 0) / 1024.0, 1)})
        progs.sort(key=lambda z: -z["gb"])
        out.append({"card": i, "used_gb": g.get("used_gb") or 0.0, "programs": progs, "busy": util[i] if i < len(util) else None})
    return out


def explain_html(snap, gpus, dim="#8aa0c0"):
    """Plain-words text for the page: per card, which program, which model, context and memory."""
    if not snap:
        return ""
    lines = []
    seen_models = {}
    for s in snap:
        g = gpus[s["card"]] if s["card"] < len(gpus) else {}
        used = s["used_gb"]
        head = f"<b>GPU {s['card'] + 1} {g.get('name', '')}</b>: {used:.1f} GB used of {g.get('total_gb', 0):.1f} GB"
        if not s["programs"]:
            lines.append(head + (f" <span style='color:{dim}'>(nothing named; Windows itself or a program Windows does not list)</span>" if used > 0.3 else " (free)"))
            continue
        b = s.get("busy")
        if b is not None:
            head += (f" · <span style='color:#ffb347'><b>idle right now (0% busy), memory still held</b></span>" if b == 0
                     else f" · busy {b}%")
        lines.append(head)
        named = 0.0
        for p in s["programs"]:
            named += p["gb"]
            bit = f"&nbsp;&nbsp;• <b>{p['name']}</b> (pid {p['pid']}) holds {p['gb']:.1f} GB"
            if p["model"]:
                bit += f" · model <b>{p['model']}</b>"
                seen_models.setdefault(p["pid"], p)
            if p["ctx"]:
                bit += f" · context {p['ctx']:,} tokens"
            lines.append(bit)
        rest = used - named
        if rest > 0.5:
            lines.append(f"&nbsp;&nbsp;• <span style='color:{dim}'>Windows and other small programs: about {rest:.1f} GB</span>")
    # one split per program that spans the cards: weights on disk versus the rest (context + engine overhead)
    for pid, p in seen_models.items():
        total = sum(q["gb"] for s in snap for q in s["programs"] if q["pid"] == pid)
        cards = sum(1 for s in snap for q in s["programs"] if q["pid"] == pid)
        ram = f" It also holds {p['ram_gb']:.1f} GB of system RAM." if p.get("ram_gb") else ""
        if p["model_gb"] > 0:
            if p["model_gb"] > total + 1:
                lines.append(f"<b>{p['name']}</b> in total: {total:.1f} GB measured on the {cards} card{'s' if cards != 1 else ''}. "
                             f"The whole model is {p['model_gb']:.1f} GB on disk, so only part of it sits on the cards; the rest is read from system RAM and disk.{ram} "
                             "The engine does not report how the card memory splits between weights, context and overhead.")
            else:
                rest = max(total - p["model_gb"], 0.0)
                lines.append(f"<b>{p['name']}</b> in total: {total:.1f} GB measured on {cards} card{'s' if cards != 1 else ''}. "
                             f"Model files on disk: {p['model_gb']:.1f} GB. The remaining ~{rest:.1f} GB is context memory and engine overhead (an estimate; the engine does not report it).{ram}")
        else:
            lines.append(f"<b>{p['name']}</b> in total: {total:.1f} GB measured on {cards} card{'s' if cards != 1 else ''}.{ram}")
    return "<br>".join(lines)
