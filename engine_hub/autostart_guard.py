"""Keeps AI engines from starting with Windows (does nothing on Linux and macOS), so they only start through Engine Hub.
It uses Windows' own StartupApproved switch (the same one Task Manager > Startup uses), so nothing is deleted
and every entry can be switched back on in Task Manager. Engine Hub itself is never touched."""
import os, struct, time
import plat
if plat.IS_WIN:
    import winreg

# words that identify an engine program in a startup entry (lower case)
ENGINE_WORDS = ("ollama", "lm studio", "lmstudio", "koboldcpp", "kobold", "llama-server", "llama.cpp", "llamafile", "vllm",
                "strata", "gpt4all", "localai", "open-webui", "openwebui", "text-generation", "jan.exe", "msty",
                "anythingllm", "anything llm", "basalt", "sglang", "exo ", "tabbyapi", "mlc_llm", "lemonade")
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_RUN = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
APPROVED_FOLDER = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"


def _is_engine(text):
    t = (text or "").lower()
    if "engine_hub" in t or "enginehub" in t:
        return False
    return any(w in t for w in ENGINE_WORDS)


def _approved_state(subkey, name):
    """True when Windows will start this entry, False when it is switched off."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as k:
            data, _ = winreg.QueryValueEx(k, name)
            return not (data and data[0] in (3, 7))
    except OSError:
        return True


def _switch_off(subkey, name):
    ft = int((time.time() + 11644473600) * 10000000)
    data = struct.pack("<I", 3) + struct.pack("<Q", ft)
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, data)


def scan():
    """Every engine entry that Windows would start at login: [{'kind','name','command','on'}]."""
    found = []
    if not plat.IS_WIN:      # Windows-only switch; Linux and macOS have no StartupApproved list
        return found
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            i = 0
            while True:
                try:
                    name, val, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                if _is_engine(name) or _is_engine(str(val)):
                    found.append({"kind": "run", "name": name, "command": str(val), "on": _approved_state(APPROVED_RUN, name)})
    except OSError:
        pass
    folder = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "Startup")
    if os.path.isdir(folder):
        for fn in os.listdir(folder):
            if fn.lower().endswith(".disabled"):
                continue
            if _is_engine(fn):
                found.append({"kind": "folder", "name": fn, "command": os.path.join(folder, fn), "on": _approved_state(APPROVED_FOLDER, fn)})
    return found


def switch_off_all():
    """Switches off every engine entry that is on. Returns the names switched off."""
    done = []
    for it in scan():
        if it["on"]:
            _switch_off(APPROVED_RUN if it["kind"] == "run" else APPROVED_FOLDER, it["name"])
            done.append(it["name"])
    return done
