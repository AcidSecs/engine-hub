"""Who is using the video memory right now (read only, no windows, no changes).
Reusable module: call snapshot(gpus) and use the list it returns.

Windows does not let nvidia-smi name the memory of each program (it prints N/A), so this reads the Windows
performance counters "GPU Process Memory" and "GPU Adapter Memory", matches each adapter to a card by its
used memory, and reads each program's command line to find the model, the context size and the engine.
"""
import os, re, json, subprocess

import plat
from plat import NO_WINDOW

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
  $pp=$null; if($c){$pp=Get-CimInstance Win32_Process -Filter "ProcessId=$($c.ParentProcessId)"}
  if($c){$procs+=[pscustomobject]@{pid=$i;name=$c.Name;path=$c.ExecutablePath;cmd=$c.CommandLine;ram_mb=[math]::Round($w/1MB);
    ppid=[int]$c.ParentProcessId;pname=$pp.Name;pcmd=$pp.CommandLine}}}
[pscustomobject]@{p=$p;a=$a;procs=$procs}|ConvertTo-Json -Depth 4 -Compress
"""

_CTX = re.compile(r"(?:--max-context|--ctx-size|--context-length|--max-model-len|--num-ctx|-c)(?:=|\s+)(\d+)", re.I)
_MODEL = re.compile(r"""(?:--pack|--model-path|--model|-m|--gguf)(?:=|\s+)("[^"]+"|\S+)""", re.I)
_SIZE_CACHE = {}


def _run_linux():
    """Same answer as the Windows script, built from nvidia-smi and /proc: {'p': programs on cards, 'a': cards, 'procs': program details}.
    A card's 'luid' here is its nvidia-smi UUID."""
    def smi(q):
        try:
            r = subprocess.run(["nvidia-smi", q, "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
            return [[c.strip() for c in ln.split(",")] for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else []
        except Exception:
            return []
    cards = [{"luid": r[0], "mb": int(float(r[1]))} for r in smi("--query-gpu=uuid,memory.used") if len(r) >= 2]
    progs, procs = [], {}
    for r in smi("--query-compute-apps=gpu_uuid,pid,used_memory"):
        try:
            u, pid, mb = r[0], int(r[1]), int(float(r[2]))
        except (ValueError, IndexError):
            continue
        if mb < 20:
            continue
        progs.append({"pid": pid, "luid": u, "mb": mb})
        try:
            cmd = open("/proc/%d/cmdline" % pid, "rb").read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
            ppid = int([l for l in open("/proc/%d/status" % pid) if l.startswith("PPid:")][0].split()[1])
            rss = int([l for l in open("/proc/%d/status" % pid) if l.startswith("VmRSS:")][0].split()[1]) // 1024
            try:
                path = os.readlink("/proc/%d/exe" % pid)
            except OSError:
                path = ""
            try:
                pname = open("/proc/%d/comm" % ppid).read().strip()
            except OSError:
                pname = ""
            procs[pid] = {"pid": pid, "name": os.path.basename(path) or cmd.split(" ")[0], "path": path, "cmd": cmd, "ram_mb": rss, "ppid": ppid, "pname": pname}
        except Exception:
            pass
    return {"p": progs, "a": cards, "procs": list(procs.values())}


def _run_ps():
    if not plat.IS_WIN:
        return _run_linux() if plat.IS_LINUX else {}      # macOS has no NVIDIA cards to list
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


_CUDA_LINE = re.compile(r"CUDA(\d+) layers \[(\d+), (\d+)\](?: \+ head)?: weights ([\d.]+) GB, experts ([\d.]+) GB "
                        r"\((\d+) of (\d+) in VRAM\), caches ([\d.]+) GB(?:, (\d+) MiB free)?")


def _http_json(url, timeout=3):
    try:
        import urllib.request
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def real_path(p, hint="", exists=None):
    """The Claude desktop app keeps Strata's files inside its own package folder. Programs started from the Claude
    app see them as C:\\Users\\<me>\\AppData\\Local\\Strata\\..., but a normal program (like Engine Hub) only sees the
    real place: ...\\AppData\\Local\\Packages\\<package>\\LocalCache\\Local\\Strata\\.... Try both."""
    exists = exists or os.path.exists
    if not p or exists(p):
        return p
    m = re.search(r"(?i)^(.*?\\AppData\\)(Local|Roaming)(\\.*)$", p)
    pk = re.search(r"(?i)\\AppData\\Local\\Packages\\([^\\]+)\\LocalCache", hint or "")
    if m and pk:
        q = f"{m.group(1)}Local\\Packages\\{pk.group(1)}\\LocalCache\\{m.group(2)}{m.group(3)}"
        if exists(q):
            return q
    return p


def strata_info(pr):
    """What a Strata engine reports about itself: per card weights / experts / caches (its own log), and its activity
    (its local web address). Returns {} for any other program. Reads only; nothing is changed."""
    pcmd = pr.get("pcmd") or ""
    if "serve.server" not in pcmd and "strata" not in (pr.get("name") or "").lower():
        return {}
    info = {"owner": f"{pr.get('pname') or 'parent'} (pid {pr.get('ppid')})"}
    mp = re.search(r"--port\s+(\d+)", pcmd); host = re.search(r"--host\s+(\S+)", pcmd)
    cfgp = re.search(r"--config\s+(\"[^\"]+\"|\S+)", pcmd)
    cfg = {}
    try:
        if cfgp:
            with open(cfgp.group(1).strip('"'), encoding="utf-8") as fh:
                cfg = json.load(fh)
    except Exception:
        cfg = {}
    port = mp.group(1) if mp else str(cfg.get("port") or "")
    base = f"http://{(host.group(1) if host else '127.0.0.1')}:{port}" if port else ""
    if base:
        st = _http_json(base + "/status"); met = _http_json(base + "/metrics"); v1 = _http_json(base + "/v1/status")
        if st is not None:
            info["busy"] = bool(st.get("busy")); info["queued"] = st.get("queued", 0)
        if v1:
            info["uptime_s"] = v1.get("uptime_s"); info["model"] = v1.get("model")
            info["serving"] = (v1.get("concurrency") or {}).get("serving")
        if met:
            reqs = met.get("requests") or []
            tot = met.get("totals") or {}
            info["requests_total"] = tot.get("requests"); info["last_request"] = reqs[0].get("time") if reqs else None
            eng = met.get("engine") or {}
            info["kv"] = eng.get("kv"); info["context"] = eng.get("context")
    # per-card split from the engine's own log (the last start only)
    order = cfg.get("gpu") or []
    logp = real_path(cfg.get("log") or "", (cfgp.group(1).strip(chr(34)) if cfgp else ""))
    split = {}
    try:
        if logp and os.path.isfile(logp):
            with open(logp, "rb") as fh:
                fh.seek(0, 2); size = fh.tell(); fh.seek(max(0, size - 400000))
                txt = fh.read().decode("utf-8", "replace")
            start = txt.rfind("engine started")
            for m in _CUDA_LINE.finditer(txt[start if start >= 0 else 0:]):
                cuda = int(m.group(1))
                card = order[cuda] if cuda < len(order) else cuda
                split[card] = {"weights": float(m.group(4)), "experts": float(m.group(5)), "experts_on": int(m.group(6)),
                               "experts_all": int(m.group(7)), "caches": float(m.group(8)),
                               "layers": f"{m.group(2)}-{m.group(3)}"}
    except Exception:
        split = {}
    info["split"] = split
    return info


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
    info_by_pid = {}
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
                          "ram_gb": round((pr.get("ram_mb") or 0) / 1024.0, 1),
                          "parent": f"{pr.get('pname') or '?'} (pid {pr.get('ppid')})",
                          "info": info_by_pid.setdefault(x["pid"], strata_info(pr))})
        progs.sort(key=lambda z: -z["gb"])
        out.append({"card": i, "used_gb": g.get("used_gb") or 0.0, "programs": progs, "busy": util[i] if i < len(util) else None})
    return out


def _ago(sec):
    sec = max(int(sec), 0)
    if sec < 90: return f"{sec} s"
    if sec < 5400: return f"{sec // 60} min"
    if sec < 172800: return f"{sec / 3600:.0f} h"
    return f"{sec / 86400:.0f} days"


def _split_for(p, card, share):
    """(weights, context, overhead, source) in GB for one program on one card. Measured when the engine reports it,
    otherwise an estimate from the model size and the context."""
    sp = (p.get("info") or {}).get("split", {}).get(card)
    if sp:
        model = sp["weights"] + sp["experts"]
        ctx = sp["caches"]
        over = max(p["gb"] - model - ctx, 0.0)
        return model, ctx, over, "measured: the engine's own log", sp
    if p.get("model_gb", 0) > 0 and p["model_gb"] <= (p.get("total_gb") or p["gb"]) + 0.5:
        model = p["model_gb"] * share
        ctx = 0.0
        if p.get("ctx"):
            try:
                import perf
                ctx = perf.kv_cache_gb(p["ctx"] / 1024.0, p["model_gb"]) * share
            except Exception:
                ctx = 0.0
        over = max(p["gb"] - model - ctx, 0.0)
        return model, ctx, over, "estimate: the engine does not report it", None
    return None


def explain_html(snap, gpus, dim="#8aa0c0"):
    """Plain-words text for the page: per card, which program, which model, context, and how its memory splits
    into model weights, context and engine overhead; plus whether anything is using the program right now."""
    import time
    if not snap:
        return ""
    totals = {}
    for s in snap:
        for q in s["programs"]:
            totals[q["pid"]] = totals.get(q["pid"], 0.0) + q["gb"]
    lines, seen = [], {}
    for s in snap:
        g = gpus[s["card"]] if s["card"] < len(gpus) else {}
        used = s["used_gb"]
        head = f"<b>GPU {s['card'] + 1} {g.get('name', '')}</b>: {used:.1f} GB used of {g.get('total_gb', 0):.1f} GB"
        b = s.get("busy")
        if b is not None:
            head += (" · <span style='color:#ffb347'><b>idle right now (0% busy), memory still held</b></span>" if b == 0
                     else f" · busy {b}%")
        if not s["programs"]:
            lines.append(head + (f" <span style='color:{dim}'>(nothing named; Windows itself or a program Windows does not list)</span>" if used > 0.3 else " (free)"))
            continue
        lines.append(head)
        named = 0.0
        for p in s["programs"]:
            named += p["gb"]
            p["total_gb"] = totals.get(p["pid"], p["gb"])
            bit = f"&nbsp;&nbsp;• <b>{p['name']}</b> (pid {p['pid']}) holds {p['gb']:.1f} GB"
            if p["model"]:
                bit += f" · model <b>{p['model']}</b>"
                seen.setdefault(p["pid"], p)
            if p["ctx"]:
                bit += f" · context {p['ctx']:,} tokens"
            lines.append(bit)
            share = p["gb"] / p["total_gb"] if p["total_gb"] else 1.0
            r = _split_for(p, s["card"], share)
            if r:
                model, ctx, over, src, sp = r
                tail = (f" ({sp['experts_on']:,} of {sp['experts_all']:,} experts here, layers {sp['layers']})" if sp else "")
                lines.append(f"&nbsp;&nbsp;&nbsp;&nbsp;→ model weights <b>{model:.1f} GB</b>{tail} · context memory <b>{ctx:.2f} GB</b> · "
                             f"engine overhead <b>{over:.1f} GB</b> <span style='color:{dim}'>({src})</span>")
            else:
                lines.append(f"&nbsp;&nbsp;&nbsp;&nbsp;→ <span style='color:{dim}'>this engine does not report its split and the model "
                             "is larger than the cards, so no honest split can be given</span>")
        rest = used - named
        if rest > 0.5:
            lines.append(f"&nbsp;&nbsp;• <span style='color:{dim}'>Windows and other small programs: about {rest:.1f} GB</span>")
    for pid, p in seen.items():
        total = totals.get(pid, 0.0)
        cards = sum(1 for s in snap for q in s["programs"] if q["pid"] == pid)
        ram = f" It also holds {p['ram_gb']:.1f} GB of system RAM." if p.get("ram_gb") else ""
        info = p.get("info") or {}
        if p["model_gb"] > 0 and p["model_gb"] > total + 1:
            lines.append(f"<b>{p['name']}</b> in total: {total:.1f} GB on the {cards} card{'s' if cards != 1 else ''}. "
                         f"The whole model is {p['model_gb']:.1f} GB on disk, so only part of it sits on the cards; the rest is read from system RAM and disk.{ram}")
        elif p["model_gb"] > 0:
            lines.append(f"<b>{p['name']}</b> in total: {total:.1f} GB on {cards} card{'s' if cards != 1 else ''}; model files on disk {p['model_gb']:.1f} GB.{ram}")
        # who is using it
        who = [f"<b>Is anything using {p['name']}?</b>"]
        if "busy" in info:
            if info["busy"] or info.get("queued"):
                who.append(f"Yes: it is answering a request right now ({info.get('queued', 0)} waiting).")
            else:
                who.append("No request is running and none is waiting.")
            lr = info.get("last_request"); up = info.get("uptime_s")
            bits = []
            if info.get("requests_total") is not None:
                bits.append(f"{info['requests_total']} request{'s' if info['requests_total'] != 1 else ''} since it was loaded" + (f" {_ago(up)} ago" if up else ""))
            if lr:
                bits.append(f"the last one was {_ago(time.time() - lr)} ago")
            if bits:
                who.append("It has had " + "; ".join(bits) + ".")
        who.append(f"Started by {p.get('parent')}" + (f" ({info['owner']})" if info.get("owner") and info["owner"] != p.get("parent") else "") +
                   ". The engine does not record which chat or session sent each request.")
        lines.append(" ".join(who))
    return "<br>".join(lines)


def _totals(snap):
    t = {}
    for s in snap:
        for q in s["programs"]:
            t[q["pid"]] = t.get(q["pid"], 0.0) + q["gb"]
    return t


def card_split(snap, card):
    """For the bars: what the programs on one card hold, split into weights / context / overhead.
    Returns dict(model, ctx, runtime, other, label, measured) in GB, or None when nothing runs there."""
    sn = next((s for s in snap if s["card"] == card), None)
    if not sn or not sn["programs"]:
        return None
    totals = _totals(snap)
    model = ctx = over = other = 0.0
    names, measured, models = [], True, []
    for p in sn["programs"]:
        p["total_gb"] = totals.get(p["pid"], p["gb"])
        share = p["gb"] / p["total_gb"] if p["total_gb"] else 1.0
        r = _split_for(p, card, share)
        if p.get("model"):
            models.append(re.sub(r"\.gguf$", "", p["model"], flags=re.I))
        if r:
            model += r[0]; ctx += r[1]; over += r[2]
            measured = measured and r[3].startswith("measured")
            names.append(p["name"])
        else:
            other += p["gb"]
            names.append(p["name"])
    return {"model": model, "ctx": ctx, "runtime": over, "other": other,
            "label": ", ".join(sorted(set(names))), "measured": measured,
            "models": sorted(set(models))}


def compact_html(snap, gpus, dim="#8aa0c0"):
    """Short text for the top of the page: one line per card and one line on whether anything uses the engine.
    The long version (explain_html) goes in the tooltip."""
    import time
    if not snap:
        return ""
    lines, who = [], []
    for s in snap:
        g = gpus[s["card"]] if s["card"] < len(gpus) else {}
        b = s.get("busy")
        state = "" if b is None else (" · <span style='color:#ffb347'>idle</span>" if b == 0 else f" · busy {b}%")
        progs = ", ".join(sorted({q["name"] for q in s["programs"]})) or "no program"
        mdl = ", ".join(sorted({q["model"] for q in s["programs"] if q["model"]}))
        lines.append(f"<b>GPU {s['card'] + 1}</b> {g.get('name', '')}: {s['used_gb']:.1f} of {g.get('total_gb', 0):.1f} GB · {progs}"
                     + (f" · {mdl}" if mdl else "") + state)
        for q in s["programs"]:
            info = q.get("info") or {}
            if "busy" in info and q["pid"] not in [w[0] for w in who]:
                if info["busy"] or info.get("queued"):
                    t = "in use right now"
                else:
                    lr = info.get("last_request")
                    t = "nothing is using it" + (f" (last request {_ago(time.time() - lr)} ago)" if lr else "")
                who.append((q["pid"], f"<b>{q['name']}</b>: {t}"))
    if who:
        lines.append(" · ".join(w[1] for w in who))
    return "<br>".join(lines)


def idle_notes(snap):
    """{card: ' · idle · nothing is using it (last request 29 h ago)'} for the bar titles."""
    import time
    out = {}
    for s in snap:
        b = s.get("busy")
        note = ""
        if b is not None:
            note = " · idle" if b == 0 else f" · busy {b}%"
        for q in s["programs"]:
            info = q.get("info") or {}
            if "busy" in info:
                if info["busy"] or info.get("queued"):
                    note += " · in use right now"
                else:
                    lr = info.get("last_request")
                    note += " · nothing is using it" + (f" (last request {_ago(time.time() - lr)} ago)" if lr else "")
                break
        out[s["card"]] = note
    return out
