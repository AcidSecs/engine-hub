"""One place for everything that differs between Windows, Linux and macOS.

Rule for the rest of Engine Hub: never test sys.platform, os.name or import winreg directly; call this module instead.
Windows behaviour is unchanged: every function below returns exactly what the old inline code did on Windows."""
import os, sys, subprocess, shutil, signal, webbrowser

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
NAME = "windows" if IS_WIN else ("mac" if IS_MAC else "linux")

# subprocess flag that hides the console window; 0 (harmless) elsewhere
NO_WINDOW = 0x08000000 if IS_WIN else 0
APP = "EngineHub"


def _give_back_library_path():
    """The packaged program (PyInstaller) points this variable at its own files. Engines started by the Hub must not get it: they would load the wrong libraries."""
    for v in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        if getattr(sys, "frozen", False) and v in os.environ:
            os.environ.pop(v)
            old = os.environ.pop(v + "_ORIG", None)
            if old:
                os.environ[v] = old


_give_back_library_path()


def data_dir():
    """Per-user settings folder: %APPDATA%\\EngineHub, ~/Library/Application Support/EngineHub, or ~/.config/EngineHub."""
    if IS_WIN:
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP)
    if IS_MAC:
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", APP)
    return os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config")), APP)


def local_programs_dir():
    """Where per-user installers put programs (%LOCALAPPDATA%\\Programs on Windows)."""
    if IS_WIN:
        return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")
    return os.path.join(os.path.expanduser("~"), ".local", "bin")


def machine_is_intel():
    """True on a processor of the Intel/AMD family (used to tell Intel Macs from Apple Silicon ones)."""
    import platform
    return platform.machine().lower() in ("x86_64", "amd64")


def exe(name):
    """'basalt' -> 'basalt.exe' on Windows, unchanged elsewhere. Names that already end in .exe are handled."""
    if IS_WIN:
        return name if name.lower().endswith(".exe") else name + ".exe"
    return name[:-4] if name.lower().endswith(".exe") else name


def venv_python(root):
    """Python inside a .venv folder: .venv\\Scripts\\python.exe or .venv/bin/python."""
    if IS_WIN:
        return os.path.join(root, ".venv", "Scripts", "python.exe")
    return os.path.join(root, ".venv", "bin", "python")


def gui_python():
    """Interpreter that starts Python without a console window (pythonw.exe on Windows)."""
    if IS_WIN:
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        return pyw if os.path.isfile(pyw) else sys.executable
    return sys.executable


def default_engine_root():
    env = os.environ.get("ENGINE_HUB_ROOT")
    if env:
        return env
    if IS_WIN and os.path.isdir(r"B:\B Drive\AI_Engines"):
        return r"B:\B Drive\AI_Engines"
    return os.path.join(os.path.expanduser("~"), "AI_Engines")


def open_path(target):
    """Open a file, folder or web address with the system's default program (os.startfile on Windows)."""
    target = str(target)
    if IS_WIN:
        os.startfile(target)  # noqa
    elif target.startswith(("http://", "https://", "mailto:")):
        webbrowser.open(target)
    else:
        subprocess.Popen(["open" if IS_MAC else "xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def kill_tree(pid, timeout=20, force=False):
    """Stop a process and everything it started. Linux and Mac: first a friendly request to end, with force=True at once."""
    sig = signal.SIGTERM if IS_WIN or not force else signal.SIGKILL
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return
    try:
        pgid = os.getpgid(int(pid))
        os.killpg(pgid, sig)
    except Exception:
        try:
            os.kill(int(pid), sig)
        except Exception:
            pass


def popen_new_group_kwargs():
    """Extra Popen arguments so kill_tree can later stop the whole group (own process group on Linux/Mac)."""
    if IS_WIN:
        return {"creationflags": NO_WINDOW}
    return {"start_new_session": True}


def pid_alive(pid, name=""):
    """Is the program with this number running? With a name, only when it is that program (numbers are used again after a restart)."""
    try:
        if IS_WIN:
            r = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/NH", "/FO", "CSV"], capture_output=True, text=True, errors="replace", timeout=10, creationflags=NO_WINDOW)
            row = [x.strip('"') for x in r.stdout.strip().split('","')]
            return len(row) > 1 and row[1] == str(int(pid)) and (not name or row[0].lower() == name.lower())
        r = subprocess.run(["ps", "-p", str(int(pid)), "-o", "stat=,command="], capture_output=True, text=True, errors="replace", timeout=10)
        out = r.stdout.strip()
        return bool(out) and not out.startswith("Z") and (not name or name in out)      # Z = ended, only its entry is left
    except Exception:
        return False


# ---------------------------------------------------------------- start with the computer
def _autostart_file():
    if IS_MAC:
        return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "com.vectornine.enginehub.plist")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config")), "autostart", "EngineHub.desktop")


def set_autostart(on, script):
    """Start Engine Hub when the user signs in. Windows: Run key. Linux: .desktop file. Mac: LaunchAgent."""
    if IS_WIN:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
        try:
            if on:
                winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, f'"{gui_python()}" "{os.path.abspath(script)}"')
            else:
                try:
                    winreg.DeleteValue(key, APP)
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
        return
    path = _autostart_file()
    if not on:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    py, sc = sys.executable, os.path.abspath(script)
    if IS_MAC:
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>\n'
                '<key>Label</key><string>com.vectornine.enginehub</string>\n'
                f'<key>ProgramArguments</key><array><string>{py}</string><string>{sc}</string></array>\n'
                '<key>RunAtLoad</key><true/></dict></plist>\n')
    else:
        body = f"[Desktop Entry]\nType=Application\nName=Engine Hub\nExec=\"{py}\" \"{sc}\"\nX-GNOME-Autostart-enabled=true\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)


def autostart_enabled():
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                winreg.QueryValueEx(k, APP)
            return True
        except Exception:
            return False
    return os.path.isfile(_autostart_file())


def which(name):
    """shutil.which that also finds the Windows .exe form."""
    return shutil.which(name) or (shutil.which(exe(name)) if IS_WIN else None)


def make_private(path):
    """Only the person's own account may read this file. On Windows the user's own folder already has that rule."""
    if not IS_WIN:
        try:
            os.chmod(path, 0o700 if os.path.isdir(path) else 0o600)
        except OSError:
            pass


def wsl_prefix(distro="Ubuntu", user=None, sep="--exec"):
    """Words that put a command inside WSL on Windows. On Linux and Mac the command already runs in a real shell, so nothing is added."""
    if not IS_WIN:
        return []
    p = ["wsl.exe", "-d", distro]
    if user:
        p += ["-u", user]
    return p + [sep]


def venv_python_in(env_dir):
    """Python inside a virtual-environment folder (the folder itself, not its parent)."""
    return os.path.join(env_dir, "Scripts", "python.exe") if IS_WIN else os.path.join(env_dir, "bin", "python")
