"""Reads the hardware of this PC for Engine Hub (read only, no windows, no changes).
Reusable module: call detect() and use the dict it returns. Needs Windows PowerShell;
on other systems it returns an empty, safe answer. nvidia-smi is used for the graphics cards when present.
"""
import os, re, json, shutil, platform, subprocess

import plat
from plat import NO_WINDOW


def _run(args, timeout=20):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           creationflags=NO_WINDOW if os.name == "nt" else 0)
        return r.stdout if r.returncode == 0 else ""
    except Exception:
        return ""


def _powershell(script):
    return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], 30)


def detect_gpus():
    """List of {name, total_gb, used_gb, free_gb} from nvidia-smi (NVIDIA cards only)."""
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"])
    gpus = []
    for line in out.splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) < 3:
            continue
        try:
            tot = float(p[1]) / 1024.0; used = float(p[2]) / 1024.0
        except ValueError:
            continue
        name = re.sub(r"^NVIDIA\s+", "", p[0])
        name = re.sub(r"^GeForce\s+", "", name)
        gpus.append({"name": name, "total_gb": round(tot, 1), "used_gb": round(used, 1),
                     "free_gb": round(max(tot - used, 0), 1), "vendor": "nvidia"})
    return gpus


def is_blackwell(name):
    """True for NVIDIA Blackwell cards (compute capability 12.x): RTX 50 series, RTX PRO ... Blackwell, B-series, GB10, RTX Spark."""
    n = (name or "").lower()
    if "blackwell" in n or "rtx spark" in n or "gb10" in n or "dgx spark" in n:
        return True
    return bool(re.search(r"rtx\s*50[5-9]0|rtx\s*5090|\bb[123]00\b|\bgb[123]00\b", n))


def blackwell_cards(hw):
    """[(index, gpu dict)] of the Blackwell cards, in nvidia-smi order."""
    return [(i, g) for i, g in enumerate((hw or {}).get("gpus") or []) if is_blackwell(g.get("name"))]


def detect_other_gpus():
    """Names only for non-NVIDIA cards (AMD, Intel); Windows cannot report their video memory reliably here."""
    if plat.IS_LINUX:
        out = "\n".join(re.sub(r"^.*?(VGA compatible controller|3D controller|Display controller):\s*", "", l)
                        for l in _run(["lspci"]).splitlines() if re.search(r"VGA|3D controller|Display controller", l))
    elif plat.IS_MAC:
        out = "\n".join(l.split(":", 1)[1].strip() for l in _run(["system_profiler", "SPDisplaysDataType"]).splitlines() if l.strip().startswith("Chipset Model:"))
    else:
        out = _powershell("Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }")
    names = [n.strip() for n in out.splitlines() if n.strip()]
    return [n for n in names if not re.search(r"nvidia|microsoft basic|remote", n, re.I)]


def _cpu_ram_posix():
    """Linux (/proc, /etc/os-release) and macOS (sysctl) version of detect_cpu_ram."""
    name, cores, threads, ram, os_name = "", 0, os.cpu_count() or 4, 0.0, platform.system()
    if plat.IS_LINUX:
        try:
            txt = open("/proc/cpuinfo", encoding="utf-8", errors="ignore").read()
            m = re.search(r"model name\s*:\s*(.+)", txt)
            name = m.group(1).strip() if m else ""
            ids = set(re.findall(r"core id\s*:\s*(\d+)", txt)); pk = set(re.findall(r"physical id\s*:\s*(\d+)", txt))
            cores = len(ids) * max(len(pk), 1) if ids else 0
        except OSError:
            pass
        try:
            m = re.search(r"MemTotal:\s+(\d+) kB", open("/proc/meminfo").read())
            ram = int(m.group(1)) / (1024 ** 2) if m else 0.0
        except OSError:
            pass
        try:
            m = re.search(r'^PRETTY_NAME="?([^"\n]+)', open("/etc/os-release").read(), re.M)
            os_name = m.group(1) if m else os_name
        except OSError:
            pass
    else:
        name = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
        try:
            cores = int(_run(["sysctl", "-n", "hw.physicalcpu"]).strip() or 0)
            ram = int(_run(["sysctl", "-n", "hw.memsize"]).strip() or 0) / (1024 ** 3)
        except ValueError:
            pass
        os_name = "macOS " + platform.mac_ver()[0]
    name = re.sub(r"\s+", " ", re.sub(r"\(R\)|\(TM\)|CPU|Processor", "", name)).strip()
    return {"cpu": name or platform.processor() or platform.machine(), "cores": cores or max(threads // 2, 1), "threads": threads,
            "ram_gb": round(ram, 0), "ram_speed": 0, "ram_sticks": 0, "os": os_name}


def detect_cpu_ram():
    if not plat.IS_WIN:
        return _cpu_ram_posix()
    script = (
        "$c=Get-CimInstance Win32_Processor|Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors;"
        "$m=Get-CimInstance Win32_PhysicalMemory|Select-Object Capacity,Speed,ConfiguredClockSpeed;"
        "$o=Get-CimInstance Win32_OperatingSystem|Select-Object Caption,BuildNumber;"
        "[pscustomobject]@{cpu=$c;ram=@($m);os=$o}|ConvertTo-Json -Depth 4 -Compress")
    try:
        d = json.loads(_powershell(script) or "{}")
    except Exception:
        d = {}
    cpu = d.get("cpu") or {}
    ram = d.get("ram") or []
    if isinstance(ram, dict):
        ram = [ram]
    total = sum(int(x.get("Capacity") or 0) for x in ram) / (1024 ** 3)
    speeds = [int(x.get("ConfiguredClockSpeed") or x.get("Speed") or 0) for x in ram]
    osd = d.get("os") or {}
    name = re.sub(r"\s+", " ", re.sub(r"\(R\)|\(TM\)|CPU|Processor", "", cpu.get("Name") or "")).strip()
    caption = (osd.get("Caption") or platform.system()).replace("Microsoft ", "")
    return {"cpu": name or platform.processor(),
            "cores": int(cpu.get("NumberOfCores") or (os.cpu_count() or 4) // 2),
            "threads": int(cpu.get("NumberOfLogicalProcessors") or (os.cpu_count() or 4)),
            "ram_gb": round(total, 0), "ram_speed": max(speeds) if speeds else 0,
            "ram_sticks": len(ram), "os": caption}


def detect_wsl():
    """True when WSL has at least one distribution (wsl -l -q prints UTF-16). On Linux the engines that need a
    Linux shell run natively, so Linux counts as ready; macOS does not."""
    if not plat.IS_WIN:
        return plat.IS_LINUX
    try:
        r = subprocess.run(["wsl.exe", "-l", "-q"], capture_output=True, timeout=15,
                           creationflags=NO_WINDOW if os.name == "nt" else 0)
        txt = r.stdout.decode("utf-16-le", errors="ignore").replace("\x00", "").strip()
        return bool(txt)
    except Exception:
        return False


def detect_storage(path):
    try:
        folder = path
        while folder and not os.path.exists(folder):
            folder = os.path.dirname(folder)
        u = shutil.disk_usage(folder or os.path.expanduser("~"))
        return {"free_gb": round(u.free / (1024 ** 3), 0), "total_gb": round(u.total / (1024 ** 3), 0),
                "drive": os.path.splitdrive(folder)[0] or folder}
    except Exception:
        return {"free_gb": 0, "total_gb": 0, "drive": ""}


def detect(storage_path=""):
    gpus = detect_gpus()
    info = detect_cpu_ram()
    info["gpus"] = gpus
    info["other_gpus"] = detect_other_gpus() if not gpus else []
    info["vram_total"] = round(sum(g["total_gb"] for g in gpus), 1)
    info["vram_free"] = round(sum(g["free_gb"] for g in gpus), 1)
    info["wsl"] = detect_wsl()
    info["storage"] = detect_storage(storage_path)
    return info


def gpu_summary(info):
    """Short text such as '3 GPUs: RTX 4060, RTX PRO 4000 Blackwell, RTX 3050'."""
    g = info.get("gpus") or []
    if not g:
        o = info.get("other_gpus") or []
        return o[0] if o else "No graphics card found"
    names = [x["name"] for x in g]
    if len(set(names)) == 1:
        return f"{len(g)} x {names[0]} ({g[0]['total_gb']:.0f} GB each)" if len(g) > 1 else f"{names[0]} ({g[0]['total_gb']:.0f} GB)"
    return f"{len(g)} GPUs: " + ", ".join(names)


# ---------------------------------------------------------------- rule-of-thumb automatic values
CONTEXT_STEPS = [8, 16, 32, 64, 128, 256, 512, 1024]  # thousands of tokens
MTP_MODEL_HINT = re.compile(r"deepseek[-_ ]?(v3|v4|r1)|glm[-_ ]?(4\.[5-9]|[5-9])|qwen3[-_ ]?next|mimo|minimax", re.I)


def auto_context_k(info, model_gb=0.0):
    """Estimate from free video memory: about 4K tokens per spare GB, never past 256K.
    Rule of thumb only; the engine may adjust it. Returns thousands of tokens."""
    free = info.get("vram_total") or 0  # total, because a running engine can be stopped first
    spare = free - min(model_gb, free * 0.8)
    if free <= 0:
        return 8
    est = max(spare, free * 0.2) * 4
    pick = CONTEXT_STEPS[0]
    for s in CONTEXT_STEPS:
        if s <= est and s <= 256:
            pick = s
    return pick


def auto_batch(info):
    v = info.get("vram_total") or 0
    return 512 if v < 12 else (1024 if v < 48 else 2048)


def auto_threads(info):
    return max(int(info.get("cores") or 4), 2)


def guess_quant(name):
    m = re.search(r"(IQ\d_[A-Z0-9_]+|Q\d_K_[SML]|Q\d_[01]|Q\d_K|BF16|FP16|F16|FP8|FP4|NVFP4|MXFP4|INT[48]|AWQ|GPTQ|EXL[23])", name or "", re.I)
    return m.group(1).upper() if m else ""


def auto_mtp(model_name):
    return bool(MTP_MODEL_HINT.search(model_name or ""))


def model_size_gb(path):
    """Size of a model file, or of all files in a model folder. 0 if unknown."""
    try:
        if os.path.isfile(path):
            return os.path.getsize(path) / (1024 ** 3)
        if os.path.isdir(path):
            tot = 0
            for root, _, files in os.walk(path):
                for f in files:
                    try:
                        tot += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
            return tot / (1024 ** 3)
    except Exception:
        pass
    return 0.0


if __name__ == "__main__":
    print(json.dumps(detect(r"B:\B Drive\AI_Engines"), indent=2))
