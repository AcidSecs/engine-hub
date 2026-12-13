r"""Makes proper Engine Hub shortcuts (own icon, same taskbar identity as the running window).
Usage: python make_shortcut.py [path of the .lnk to (re)write ...]
With no argument it writes a Start Menu shortcut. Needs: pip install pywin32."""
import os, sys, pythoncom
from win32com.client import Dispatch
from win32com.propsys import propsys, pscon

APPID = "VectorNine.EngineHub.1"
HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(HERE, "engine_hub", "assets", "icon.ico")
APP = os.path.join(HERE, "engine_hub", "app.py")
PYW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")


def make(lnk):
    sh = Dispatch("WScript.Shell")
    s = sh.CreateShortcut(lnk)
    s.TargetPath = PYW
    s.Arguments = '"%s"' % APP
    s.WorkingDirectory = HERE
    s.IconLocation = ICON + ",0"
    s.Description = "Engine Hub"
    s.Save()
    store = propsys.SHGetPropertyStoreFromParsingName(lnk, None, 2, propsys.IID_IPropertyStore)  # 2 = read/write
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APPID))
    store.Commit()
    print("wrote", lnk)


if __name__ == "__main__":
    targets = sys.argv[1:] or [os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", "Engine Hub.lnk")]
    for t in targets:
        make(t)
