"""Extra hardware detail for Engine Hub: each memory stick, free RAM now, P-cores and E-cores,
every graphics card (NVIDIA, AMD, Intel, Moore Threads, Huawei) and which compute back ends they allow.
Read only, no windows, no changes. Reusable: call collect() and use the dict. Safe on non-Windows (returns empty parts)."""
import os, re, json, ctypes, subprocess

import plat
from plat import NO_WINDOW

MAKERS = {"04CD": "G.Skill", "859B": "Crucial", "802C": "Micron", "80AD": "SK Hynix", "80CE": "Samsung",
          "CE00": "Samsung", "9801": "Kingston", "029E": "Corsair", "0198": "Kingston", "04F1": "Patriot",
          "8551": "Crucial", "7F98": "Kingston", "AD00": "SK Hynix", "2C00": "Micron", "9E02": "Corsair",
          "0426": "Team Group", "0B26": "Team Group", "CB00": "ADATA", "85B2": "Silicon Power"}
MEM_TYPES = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 34: "DDR5", 27: "LPDDR", 28: "LPDDR2",
             29: "LPDDR3", 30: "LPDDR4", 35: "LPDDR5", 36: "LPDDR5", 0: ""}


def _ps(script, timeout=30):
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                           text=True, timeout=timeout, creationflags=NO_WINDOW if os.name == "nt" else 0)
        return r.stdout if r.returncode == 0 else ""
    except Exception:
        return ""


def _list(x):
    return x if isinstance(x, list) else ([x] if x else [])


def _maker(raw):
    raw = (raw or "").strip()
    if not raw or raw.lower() in ("unknown", "undefined"):
        return "Unknown maker"
    code = raw.upper()
    if re.fullmatch(r"[0-9A-F]{4}", code):
        return MAKERS.get(code, "Maker " + code)
    return raw.title() if raw.isupper() and len(raw) > 4 else raw


def ram_modules():
    """One entry per memory stick: slot, channel, size, type, speed, maker, kind (DIMM, UDIMM, SODIMM...).
    Only Windows reports this without administrator rights, so Linux and macOS return an empty list."""
    if not plat.IS_WIN:
        return []
    script = ("Get-CimInstance Win32_PhysicalMemory | Select-Object Manufacturer,PartNumber,Capacity,Speed,"
              "ConfiguredClockSpeed,SMBIOSMemoryType,FormFactor,TypeDetail,DeviceLocator,BankLabel | "
              "ConvertTo-Json -Compress")
    try:
        rows = _list(json.loads(_ps(script) or "[]"))
    except Exception:
        rows = []
    out = []
    for r in rows:
        loc = str(r.get("DeviceLocator") or ""); bank = str(r.get("BankLabel") or "")
        m = re.search(r"channel\s*([A-Za-z0-9]+)", loc + " " + bank, re.I)
        chan = m.group(1).upper() if m else ""
        if not chan:
            mc = re.search(r"controller\s*(\d)", loc, re.I)       # Controller0 / Controller1 = channel A / B
            chan = chr(65 + int(mc.group(1))) if mc else ""
        if not chan:
            m2 = re.search(r"\b([A-D])[-_ ]?(?:DIMM|SLOT)?\s*\d?\b", loc, re.I)
            chan = m2.group(1).upper() if m2 else ""
        ff = int(r.get("FormFactor") or 0); td = int(r.get("TypeDetail") or 0)
        if td & 256:
            kind = "RDIMM"
        elif ff == 12:
            kind = "SODIMM"
        elif td & 128:
            kind = "UDIMM"
        else:
            kind = "DIMM"
        mt = MEM_TYPES.get(int(r.get("SMBIOSMemoryType") or 0), "")
        speed = int(r.get("ConfiguredClockSpeed") or r.get("Speed") or 0)
        out.append({"slot": loc or bank or "?", "channel": chan, "gb": round(int(r.get("Capacity") or 0) / 1024 ** 3),
                    "type": mt, "kind": kind, "speed": speed, "maker": _maker(r.get("Manufacturer")),
                    "part": (r.get("PartNumber") or "").strip()})
    return out


def ram_now():
    """(total_gb, free_gb) from the operating system, or (0, 0)."""
    if plat.IS_LINUX:
        try:
            t = open('/proc/meminfo').read()
            tot = int(re.search(r'MemTotal:\s+(\d+)', t).group(1)); av = int(re.search(r'MemAvailable:\s+(\d+)', t).group(1))
            return round(tot / 1024 ** 2, 1), round(av / 1024 ** 2, 1)
        except Exception:
            return 0.0, 0.0
    if not plat.IS_WIN:
        return 0.0, 0.0
    try:
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        s = MS(); s.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
        return round(s.ullTotalPhys / 1024 ** 3, 1), round(s.ullAvailPhys / 1024 ** 3, 1)
    except Exception:
        return 0.0, 0.0


def cpu_cores():
    """{'p': performance cores, 'e': efficiency cores, 'threads': n, 'hybrid': bool} using Windows core data."""
    if not plat.IS_WIN:
        n = os.cpu_count() or 4
        return {'p': max(n // 2, 1), 'e': 0, 'threads': n, 'hybrid': False}
    try:
        k = ctypes.windll.kernel32
        size = ctypes.c_ulong(0)
        k.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))      # 0 = RelationProcessorCore
        buf = ctypes.create_string_buffer(size.value)
        if not k.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
            raise OSError("no core data")
        raw = buf.raw; off = 0; cores = []
        while off < size.value:
            rel, sz = int.from_bytes(raw[off:off + 4], "little"), int.from_bytes(raw[off + 4:off + 8], "little")
            if sz <= 0:
                break
            if rel == 0:
                flags = raw[off + 8]; eff = raw[off + 9]
                cores.append((eff, 2 if flags & 1 else 1))
            off += sz
        classes = sorted({c[0] for c in cores})
        if len(classes) > 1:
            top = classes[-1]
            p = [c for c in cores if c[0] == top]; e = [c for c in cores if c[0] != top]
            return {"p": len(p), "e": len(e), "threads": sum(c[1] for c in cores), "hybrid": True}
        return {"p": len(cores), "e": 0, "threads": sum(c[1] for c in cores), "hybrid": False}
    except Exception:
        n = os.cpu_count() or 4
        return {"p": max(n // 2, 1), "e": 0, "threads": n, "hybrid": False}


def cpus():
    """One entry per processor socket: name, cores, threads."""
    if not plat.IS_WIN:
        import sysinfo
        d = sysinfo.detect_cpu_ram()
        return [{'name': d['cpu'], 'cores': d['cores'], 'threads': d['threads'], 'mhz': 0}]
    script = ("Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,"
              "MaxClockSpeed | ConvertTo-Json -Compress")
    try:
        rows = _list(json.loads(_ps(script) or "[]"))
    except Exception:
        rows = []
    out = []
    for r in rows:
        name = re.sub(r"\s+", " ", re.sub(r"\(R\)|\(TM\)|CPU|Processor", "", r.get("Name") or "")).strip()
        out.append({"name": name, "cores": int(r.get("NumberOfCores") or 0),
                    "threads": int(r.get("NumberOfLogicalProcessors") or 0), "mhz": int(r.get("MaxClockSpeed") or 0)})
    return out


def _vendor(name):
    n = name.lower()
    if "nvidia" in n or "geforce" in n or "rtx" in n or "quadro" in n or "tesla" in n:
        return "nvidia"
    if "moore threads" in n or n.startswith("mtt") or "mthreads" in n:
        return "moore"
    if "ascend" in n or "huawei" in n:
        return "huawei"
    if "amd" in n or "radeon" in n or "instinct" in n:
        return "amd"
    if "intel" in n or "arc " in n or "iris" in n or "uhd" in n:
        return "intel"
    return "other"


def all_gpus(nvidia):
    """Every graphics adapter. NVIDIA entries (from nvidia-smi) carry memory numbers; others only a name."""
    out = [dict(g, vendor="nvidia", n=i + 1) for i, g in enumerate(nvidia)]
    if plat.IS_WIN:
        rows = [x.strip() for x in _ps("Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }").splitlines() if x.strip()]
    else:
        import sysinfo
        rows = sysinfo.detect_other_gpus()
    for nm in rows:
        if re.search(r"nvidia|microsoft basic|remote|virtual|parsec|displaylink", nm, re.I):
            continue
        out.append({"name": re.sub(r"\(R\)|\(TM\)", "", nm).strip(), "vendor": _vendor(nm), "total_gb": None,
                    "used_gb": None, "free_gb": None, "n": len(out) + 1})
    return out


def accelerators(gpus):
    """Which compute back ends each card allows. Returns {backend: [gpu numbers]} for every known back end.
    CUDA = NVIDIA. ROCm/HIP = AMD. oneAPI = Intel. MUSA = Moore Threads. CANN = Huawei Ascend.
    Vulkan = any card when the Vulkan runtime (vulkan-1.dll) is installed."""
    res = {"CUDA": [], "ROCm": [], "oneAPI": [], "Vulkan": [], "MUSA": [], "CANN": []}
    if plat.IS_WIN:
        vk = os.path.exists(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "vulkan-1.dll"))
    else:
        import shutil, glob
        vk = bool(shutil.which("vulkaninfo") or glob.glob("/usr/lib*/**/libvulkan.so*", recursive=True) or glob.glob("/usr/local/lib/libvulkan*"))
    for g in gpus:
        v = g.get("vendor")
        key = {"nvidia": "CUDA", "amd": "ROCm", "intel": "oneAPI", "moore": "MUSA", "huawei": "CANN"}.get(v)
        if key:
            res[key].append(g["n"])
        if vk and v in ("nvidia", "amd", "intel", "moore"):
            res["Vulkan"].append(g["n"])
    return res


def gpu_caps(gpus):
    """Per card with memory info: (tensor_ok, pipeline_ok). Tensor needs 2+ cards of the same model;
    pipeline needs 2+ cards of any kind. Cards without memory numbers are not counted."""
    real = [g for g in gpus if g.get("total_gb")]
    caps = []
    for g in gpus:
        if not g.get("total_gb"):
            caps.append((False, False)); continue
        same = sum(1 for x in real if x["name"] == g["name"])
        caps.append((same >= 2, len(real) >= 2))
    return caps


def collect(nvidia):
    cores = cpu_cores(); sockets = cpus()
    gpus = all_gpus(nvidia)
    tot, free = ram_now()
    return {"ram_modules": ram_modules(), "ram_total_gb": tot, "ram_free_gb": free, "cpu_cores": cores,
            "sockets": sockets, "all_gpus": gpus, "accel": accelerators(gpus), "gpu_caps": gpu_caps(gpus)}


if __name__ == "__main__":
    import sysinfo
    print(json.dumps(collect(sysinfo.detect_gpus()), indent=2))
