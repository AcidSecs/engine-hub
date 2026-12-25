"""Engine Hub: tray program to pick and switch local LLM engines.
Run: pythonw app.py   (needs PySide6, see requirements.txt)
Never stops or touches other engines that are already running (for example Strata).
"""
import os, sys, re, json, time, logging, traceback, datetime
from logging.handlers import TimedRotatingFileHandler

from PySide6.QtCore import Qt, QSize, QRectF, QPointF, QTimer, QThread, Signal
from PySide6.QtGui import (QAction, QColor, QIcon, QPixmap, QPainter, QPainterPath, QPen,
                           QLinearGradient, QRadialGradient, QPolygonF, QFont, QBrush, QFontMetrics)
from PySide6.QtWidgets import (QApplication, QSystemTrayIcon, QMenu, QMainWindow, QWidget, QVBoxLayout,
                               QHBoxLayout, QListWidget, QListWidgetItem, QLabel, QPushButton, QTextBrowser,
                               QCheckBox, QComboBox, QMessageBox, QDialog, QFrame, QGridLayout, QLineEdit, QFileDialog,
                               QTabWidget, QProgressBar, QAbstractButton)
try:
    from PySide6.QtTextToSpeech import QTextToSpeech
except ImportError:          # Linux without the sound libraries (a server, for example): read-aloud is simply switched off
    QTextToSpeech = None

from catalog_a import ENGINES_A
from catalog_b import ENGINES_B
from catalog_c import ENGINES_C
from catalog_d import ENGINES_D
from catalog_e import ENGINES_E
from catalog_f import ENGINES_F
import new_model_engines
import sysinfo, profiler, optimizer, executor
from optimizer import QUESTIONS, choose_engine

APP = "EngineHub"
ENGINES = ENGINES_A + ENGINES_B + ENGINES_C + ENGINES_D + ENGINES_E + ENGINES_F + new_model_engines.catalog()
BY_ID = {e["id"]: e for e in ENGINES}
optimizer.init(ENGINES)
ENGINE_ROOT = os.environ.get("ENGINE_HUB_ROOT") or (
    r"B:\B Drive\AI_Engines" if os.path.isdir(r"B:\B Drive")
    else os.path.join(os.path.expanduser("~"), "AI_Engines"))
import plat
DATA = plat.data_dir()
LOGS = os.path.join(DATA, "logs")
SETTINGS = os.path.join(DATA, "settings.json")
ACTIVE_FILE = os.path.join(DATA, "active_engine.json")
os.makedirs(LOGS, exist_ok=True)
plat.make_private(DATA)
executor.init(DATA)

import skins
VERSION = "1.5.1"
REPO_URL = "https://github.com/AcidSecs/engine-hub"
DEVELOPER = "Soroosh Hedayat"
COMPANIES = "Acid Secs Productions Inc. & VectorNine Systems Inc."
SUPPORT_EMAIL = "support@asp-inc.ca"
FEEDBACK_EMAIL = "feedback@asp-inc.ca"
TP_COLOR = "#35e0b0"; PP_COLOR = "#ffb347"; NO_COLOR = "#6b7a96"   # tensor, pipeline, neither (same in every skin)
skins.apply(skins.DEFAULT, sys.modules[__name__])

DEFAULTS = {"read_aloud_buttons": True, "tooltips": True, "logs": True, "start_at_signin": False,
            "active": "llama_cpp", "auto_mode": False, "last_answers": {}, "config": {},
            "recommended": "llama_cpp", "last_optimized": "", "adv_open": False, "active_auto": False,
            "skin": "Deep Current", "zoom": 100, "show_legend": True, "beginner_help": True, "profiles": {},
            "welcomed": False, "support_email": "", "engine_root": "", "plan_without_others": False,
            "server_port": 8080, "stranger_shield": True, "gateway_auto": True, "hide_to_tray": True, "show_info_engines": True}


# ------------------------------------------------------------------ settings and logs
def load_settings():
    try:
        with open(SETTINGS, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    out = dict(DEFAULTS); out.update(d)
    return out


def save_settings(s):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
        plat.make_private(SETTINGS)
    except Exception:
        logging.exception("save settings failed")


S = load_settings()
skins.apply(S.get("skin"), sys.modules[__name__])
if S.get("engine_root"):
    ENGINE_ROOT = S["engine_root"]
log = logging.getLogger(APP)


def setup_logging():
    """One log file per day, the logger itself keeps only the last 14 days."""
    log.setLevel(logging.INFO)
    for h in list(log.handlers):
        log.removeHandler(h)
    if not S.get("logs", True):
        log.addHandler(logging.NullHandler()); return
    h = TimedRotatingFileHandler(os.path.join(LOGS, "enginehub.log"), when="midnight", backupCount=14, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)


def crash_hook(et, ev, tb):
    log.error("CRASH %s", "".join(traceback.format_exception(et, ev, tb)))
    sys.__excepthook__(et, ev, tb)


# ------------------------------------------------------------------ icons (drawn by us, glossy 3D look)
def glossy_icon(size=256, hue=QColor("#27b6ff")):
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    s = size
    sh = QRadialGradient(QPointF(s * .52, s * .9), s * .38)
    sh.setColorAt(0, QColor(0, 0, 0, 110)); sh.setColorAt(1, QColor(0, 0, 0, 0))
    p.setPen(Qt.NoPen); p.setBrush(sh); p.drawEllipse(QRectF(s * .12, s * .8, s * .78, s * .16))
    body = QPainterPath(); body.addRoundedRect(QRectF(s * .12, s * .16, s * .72, s * .66), s * .16, s * .16)
    g = QLinearGradient(0, s * .16, s * .5, s * .82)
    g.setColorAt(0, hue.lighter(150)); g.setColorAt(.55, hue); g.setColorAt(1, hue.darker(190))
    p.setBrush(g); p.drawPath(body)
    side = QPainterPath(); side.addRoundedRect(QRectF(s * .78, s * .24, s * .1, s * .6), s * .05, s * .05)
    p.setBrush(hue.darker(220)); p.drawPath(side)
    hl = QPainterPath(); hl.addRoundedRect(QRectF(s * .17, s * .2, s * .6, s * .24), s * .12, s * .12)
    hg = QLinearGradient(0, s * .2, 0, s * .44)
    hg.setColorAt(0, QColor(255, 255, 255, 190)); hg.setColorAt(1, QColor(255, 255, 255, 10))
    p.setBrush(hg); p.drawPath(hl)
    for i, c in enumerate(("#ffffff", "#ffe35c", "#ffffff")):
        p.setBrush(QColor(c)); p.drawEllipse(QRectF(s * (.28 + i * .17), s * .56, s * .09, s * .09))
    p.end()
    return pm


def asset(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", name)


def app_icon():
    ic = QIcon()
    found = False
    for sz in (16, 20, 24, 32, 40, 48, 64):
        f = asset(f"tray_{sz}.png")
        if os.path.isfile(f):
            ic.addFile(f, QSize(sz, sz)); found = True
    f = asset("icon.png")
    if os.path.isfile(f):
        ic.addFile(f, QSize(256, 256)); found = True
    if found and not ic.isNull():
        return ic
    for sz in (16, 24, 32, 48, 64, 128):
        ic.addPixmap(glossy_icon(sz * 2))
    return ic


APP_ID = "VectorNine.EngineHub.1"


def set_taskbar_identity(hwnd):
    if not plat.IS_WIN:
        return
    """Tell Windows how to relaunch Engine Hub and which icon to show, so a pinned taskbar
    button keeps the Engine Hub icon instead of falling back to the Python icon.
    Needs the optional pywin32 package; silently does nothing without it."""
    try:
        from win32com.propsys import propsys, pscon
        store = propsys.SHGetPropertyStoreForWindow(int(hwnd), propsys.IID_IPropertyStore)
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.isfile(pyw):
            pyw = sys.executable
        app = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID))
        store.SetValue(pscon.PKEY_AppUserModel_RelaunchCommand, propsys.PROPVARIANTType('"%s" "%s"' % (pyw, app)))
        store.SetValue(pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, propsys.PROPVARIANTType("Engine Hub"))
        store.SetValue(pscon.PKEY_AppUserModel_RelaunchIconResource, propsys.PROPVARIANTType(asset("icon.ico") + ",0"))
        store.Commit()
    except Exception:
        pass


class GradientLabel(QLabel):
    """Title text painted with a blue to purple gradient, like the logo."""
    def __init__(self, text, size=30):
        super().__init__(text)
        f = QFont("Bahnschrift SemiBold", 1); f.setPixelSize(size)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 3)
        self.setFont(f); self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(size + 14)

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self.font())
        g = QLinearGradient(0, 0, self.width(), 0)
        g.setColorAt(0.0, QColor("#2fd0ff")); g.setColorAt(0.5, QColor("#7a8bff")); g.setColorAt(1.0, QColor("#c26bff"))
        p.setPen(QPen(QBrush(g), 1))
        p.drawText(self.rect(), Qt.AlignCenter, self.text())


def glyph(kind, size=22, color=None, disabled=False):
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    c = QColor("#7d8aa3" if disabled else (color or TEXT))
    p.setPen(Qt.NoPen); p.setBrush(c)
    s = size
    if kind == "play":
        p.drawPolygon(QPolygonF([QPointF(s * .28, s * .18), QPointF(s * .28, s * .82), QPointF(s * .82, s * .5)]))
    elif kind == "pause":
        p.drawRoundedRect(QRectF(s * .24, s * .2, s * .17, s * .6), 2, 2)
        p.drawRoundedRect(QRectF(s * .59, s * .2, s * .17, s * .6), 2, 2)
    elif kind == "stop":
        p.drawRoundedRect(QRectF(s * .24, s * .24, s * .52, s * .52), 3, 3)
    elif kind == "restart":
        pen = QPen(c, s * .11); pen.setCapStyle(Qt.RoundCap); p.setPen(pen); p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(s * .2, s * .2, s * .6, s * .6), 40 * 16, 280 * 16)
        p.setPen(Qt.NoPen); p.setBrush(c)
        p.drawPolygon(QPolygonF([QPointF(s * .62, s * .08), QPointF(s * .86, s * .3), QPointF(s * .56, s * .36)]))
    p.end()
    return QIcon(pm)


# ------------------------------------------------------------------ read aloud
def split_sentences(text):
    t = re.sub(r"\s+", " ", text).strip()
    return [x for x in re.split(r"(?<=[.!?])\s+", t) if x]


class _NoVoice:
    """Stand-in when this computer has no text-to-speech: every call does nothing."""
    class _Sig:
        def connect(self, *_a):
            pass
    stateChanged = _Sig()

    def setVolume(self, *_a):
        pass

    def say(self, *_a):
        pass

    def stop(self):
        pass


class ReadAloud:
    """States: idle, reading, paused, stopped. Pause remembers the sentence and restarts it."""
    def __init__(self):
        self.tts = QTextToSpeech() if QTextToSpeech else _NoVoice()
        if os.environ.get("ENGINE_HUB_SILENT") == "1":
            self.tts.setVolume(0.0)
        self.sentences = []; self.i = 0; self.state = "idle"; self.on_change = None
        self.tts.stateChanged.connect(self._ts)

    def _emit(self):
        if self.on_change:
            self.on_change(self.state)

    def load(self, text):
        self.halt(); self.sentences = split_sentences(text); self.i = 0; self.state = "idle"; self._emit()

    def _speak(self):
        if self.i >= len(self.sentences):
            self.state = "idle"; self.i = 0; self._emit(); return
        if not QTextToSpeech:
            self.state = "idle"; self.i = 0; self._emit(); return
        self.state = "reading"; self._emit()
        self.tts.say(self.sentences[self.i])

    def _ts(self, st):
        if QTextToSpeech and st == QTextToSpeech.State.Ready and self.state == "reading":
            self.i += 1; self._speak()

    def play(self):
        if self.state in ("idle", "stopped", "paused"):
            self._speak()

    def pause(self):
        if self.state == "reading":
            self.state = "paused"; self.tts.stop(); self._emit()

    def stop(self):
        if self.state in ("reading", "paused"):
            self.state = "stopped"; self.tts.stop(); self._emit()

    def restart(self):
        self.tts.stop(); self.i = 0; self._speak()

    def halt(self):
        self.state = "idle"; self.tts.stop(); self.i = 0


class ReadAloudBar(QWidget):
    """Two same-size buttons on one centered line, both always shown, unusable one grayed."""
    def __init__(self, ra):
        super().__init__(); self.ra = ra
        lay = QHBoxLayout(self); lay.setAlignment(Qt.AlignCenter); lay.setContentsMargins(0, 8, 0, 8)
        self.a = QPushButton(); self.b = QPushButton()
        for b in (self.a, self.b):
            b.setFixedSize(230, 44); b.setIconSize(QSize(22, 22)); lay.addWidget(b)
        self.a.clicked.connect(self._a); self.b.clicked.connect(self._b)
        ra.on_change = self.refresh; self.refresh(ra.state)

    def _a(self):
        self.ra.pause() if self.ra.state == "reading" else self.ra.play()

    def _b(self):
        self.ra.restart() if self.ra.state == "stopped" else self.ra.stop()

    def refresh(self, st):
        def setb(btn, kind, text, on, tip):
            btn.setIcon(glyph(kind, 22, disabled=not on)); btn.setText(" " + text); btn.setEnabled(on)
            btn.setToolTip(tip if S.get("tooltips", True) else "")
        if st == "reading":
            setb(self.a, "pause", "Pause", True, "Pause. Play continues from the start of this sentence.")
            setb(self.b, "stop", "Stop", True, "Stop reading.")
        elif st == "paused":
            setb(self.a, "play", "Play", True, "Continue reading.")
            setb(self.b, "stop", "Stop", True, "Stop reading.")
        elif st == "stopped":
            setb(self.a, "play", "Play", True, "Continue where you stopped.")
            setb(self.b, "restart", "Restart from beginning", True, "Read from the very start.")
        else:
            setb(self.a, "play", "Read aloud", True, "Read this page out loud.")
            setb(self.b, "stop", "Stop", False, "Nothing is being read.")


# ------------------------------------------------------------------ helpers about the PC
def engine_state(e):
    if e["runs"] == "info":
        return "read only"
    import ready_engines
    if e["id"] in ready_engines.FOUND_BY_US:      # looked up on this computer, never taken for granted
        return "installed" if ready_engines.is_here(e["id"]) else "not downloaded yet"
    if e["id"] in ready_engines.FILES:
        import launcher
        return "installed" if launcher.find_exe(e["id"]) else "not downloaded yet" if ready_engines.can_install(e["id"]) else "set up by hand"
    marker = os.path.join(ENGINE_ROOT, "installed", e["id"] + ".ok")
    if os.path.exists(marker):
        return "set up in WSL" if e["runs"] == "wsl" and plat.IS_WIN else "installed"
    if e["runs"] == "wsl" and not plat.IS_WIN:      # a real Linux needs no WSL; on a Mac these engines do not run
        return "not downloaded yet" if plat.IS_LINUX else "needs Linux"
    if e["runs"] == "wsl":
        folder = os.path.join(ENGINE_ROOT, e["id"])
        if os.path.isdir(folder) and os.listdir(folder):
            return "set up in WSL"
        return "WSL - not set up yet"
    folder = os.path.join(ENGINE_ROOT, e["id"])
    if os.path.isdir(folder) and os.listdir(folder):
        return "downloaded"
    if _found_elsewhere(e):
        return "installed"
    import installer
    return "not downloaded yet" if installer.can_install(e["id"]) else "set up by hand"


def _found_elsewhere(e):
    """True when the engine is already on this PC outside the Hub folder (winget or pip)."""
    get = e.get("get", "")
    try:
        if get.startswith("winget:"):
            key = get.split(":", 1)[1].lower()
            pk = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
            if os.path.isdir(pk) and any(d.lower().startswith(key + "_") or d.lower() == key for d in os.listdir(pk)):
                return True
        elif get.startswith("pip:"):
            import importlib.metadata as md
            md.version(get.split(":", 1)[1].split("[")[0].split("=")[0])
            return True
    except Exception:
        pass
    return False


def link_colour(app):
    """Links in the colour of the skin. The system's dark blue cannot be read on a dark window."""
    from PySide6.QtGui import QPalette
    p = app.palette()
    for g in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
        p.setColor(g, QPalette.Link, QColor(ACCENT)); p.setColor(g, QPalette.LinkVisited, QColor(ACCENT))
    app.setPalette(p)


def set_startup(on):
    plat.set_autostart(on, os.path.abspath(__file__))


# ------------------------------------------------------------------ window
def build_style(zoom=1.0):
    import look
    return _build_style_base(zoom) + look.extra_qss(sys.modules[__name__], zoom)


def _build_style_base(zoom=1.0):
    """The whole-window style sheet for the current skin. zoom scales every font size."""
    def z(n):
        return max(int(round(n * zoom)), 8)
    return f"""
QMainWindow, QDialog {{ background:{BG}; }}
QTableWidget {{ background:{INNER}; color:{TEXT}; gridline-color:{LINE}; border:1px solid {LINE}; border-radius:8px; selection-background-color:{SEL}; selection-color:{TEXT}; }}
QTableWidget::item {{ color:{TEXT}; padding:4px; }}
QHeaderView {{ background:{BG}; border:0; }}
QHeaderView::section, QTableCornerButton::section {{ background:{BG}; color:{TEXT}; border:0; border-bottom:1px solid {LINE}; padding:7px 6px; font-weight:600; }}
QWidget {{ color:{TEXT}; font-size:{z(14)}px; }}
QWidget#root {{ background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 {BG1},stop:0.55 {BG},stop:1 {BG3}); }}
QFrame#card {{ background:{CARD}; border:1px solid {LINE}; border-radius:12px; }}
QFrame#cell {{ background:{INNER}; border:1px solid {BORDER}; border-radius:8px; }}
QFrame#tip {{ background:{INNER}; border:1px solid {BORDER}; border-radius:10px; }}
QFrame#toggle {{ background:{INNER}; border:1px solid {BORDER2}; border-radius:10px; }}
QFrame#bar {{ background:transparent; border-top:1px solid {LINE}; }}
QLabel {{ background:transparent; }}
QMenuBar {{ background:{BG}; color:{TEXT}; padding:2px 6px; }}
QMenuBar::item {{ background:transparent; padding:6px 12px; border-radius:6px; }}
QMenuBar::item:selected {{ background:{BTNH}; }}
QMenu {{ background:{CARD}; color:{TEXT}; border:1px solid {BORDER2}; padding:4px; }}
QMenu::item {{ padding:7px 26px 7px 22px; border-radius:6px; }}
QMenu::item:selected {{ background:{SEL}; }}
QMenu::item:disabled {{ color:{DIM}; }}
QMenu::separator {{ height:1px; background:{LINE}; margin:4px 8px; }}
QPushButton {{ background:{BTN}; border:1px solid {ACCENT}; border-radius:8px; padding:9px 16px; color:{TEXT}; }}
QPushButton:disabled {{ color:{DIM}; border-color:{BORDER}; }}
QPushButton:hover:!disabled {{ background:{BTNH}; }}
QPushButton:checked {{ background:{BTNH}; border:1px solid {GREEN}; }}
QPushButton#small {{ padding:5px 10px; border-color:{BORDER2}; }}
QPushButton#zoom {{ padding:2px 6px; border-color:{BORDER2}; min-width:34px; }}
QPushButton#primary {{ background:{BTNH}; border-color:{PURPLE}; }}
QPushButton#fold {{ text-align:left; padding:8px 12px; border-color:{BORDER2}; background:{INNER}; }}
QListWidget {{ background:transparent; border:none; outline:0; }}
QListWidget::item {{ border:1px solid transparent; border-radius:8px; margin:2px 3px; }}
QListWidget::item:selected {{ background:{SEL}; border:2px solid {ACCENT}; }}
QListWidget::item:hover:!selected {{ background:{BTNH}; }}
QTextBrowser {{ background:{INNER}; border:1px solid {BORDER}; border-radius:10px; padding:10px; }}
QCheckBox {{ padding:4px; }}
QComboBox, QSpinBox {{ background:{INPUT}; border:1px solid {BORDER2}; border-radius:6px; padding:5px 8px; color:{COMBO}; }}
QComboBox QAbstractItemView {{ background:{INNER}; color:{TEXT}; selection-background-color:{SEL}; }}
QLineEdit {{ background:{INPUT}; border:1px solid {BORDER2}; border-radius:6px; padding:5px 8px; color:{COMBO}; }}
QTabWidget::pane {{ border:none; }}
QTabBar::tab {{ background:transparent; color:{DIM}; padding:8px 16px; border-bottom:2px solid transparent; font-size:{z(15)}px; }}
QTabBar::tab:selected {{ color:{TEXT}; border-bottom:2px solid {ACCENT}; }}
QProgressBar {{ background:{INPUT}; border:none; border-radius:4px; height:8px; }}
QProgressBar::chunk {{ background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {ACCENT},stop:1 {PURPLE}); border-radius:4px; }}
QScrollBar:vertical {{ background:transparent; width:10px; }}
QScrollBar::handle:vertical {{ background:{BORDER2}; border-radius:5px; min-height:30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
QToolTip {{ background:{CARD}; color:{TEXT}; border:1px solid {ACCENT}; padding:4px; }}
"""



def section_text(e):
    return (f"{e['name']}. {e['short']} How it works. {e['how']} Why use it. {e['why']} "
            f"Best for. {e['best']} When to use it. {e['when']}")


def section_html(e):
    def blk(h, t):
        return f"<h3 style='color:{ACCENT};margin-bottom:2px'>{h}</h3><p>{t}</p>"
    link = f"<p style='color:{DIM}'>Project page: {e['link']}</p>" if e.get("link") else ""
    import launcher
    why = launcher.why_not(e['id'], e.get('runs', ''))
    start = (f"Start from the Hub: {why}" if why else "Start from the Hub: yes, use the Start button once a model is picked.") if not launcher.can_launch(e['id']) or why else "Start from the Hub: yes, use the Start button once a model is picked."
    return (f"<h2>{e['name']}</h2><p><i>{e['short']}</i></p><p style='color:{DIM}'>Status: {engine_state(e)}<br>{start}</p>"
            + blk("How it works", e["how"]) + blk("Why use it", e["why"])
            + blk("Best for", e["best"]) + blk("When to use it", e["when"]) + link)


# ------------------------------------------------------------------ small drawing helpers
def hw_icon(kind, size=40, color="#3fd0ff"):
    import look
    _pic = look.kind_icon(kind, size)
    if _pic is not None:
        return _pic
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), max(size / 20.0, 1.6)); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush); s = float(size)
    if kind == "gpu":
        p.drawRoundedRect(QRectF(s * .06, s * .24, s * .88, s * .5), s * .06, s * .06)
        p.drawEllipse(QPointF(s * .32, s * .49), s * .12, s * .12)
        p.drawEllipse(QPointF(s * .66, s * .49), s * .12, s * .12)
        p.drawLine(QPointF(s * .14, s * .84), QPointF(s * .5, s * .84))
    elif kind == "vram":
        p.drawRoundedRect(QRectF(s * .1, s * .28, s * .8, s * .42), s * .05, s * .05)
        for i in range(5):
            x = s * (.2 + i * .15); p.drawLine(QPointF(x, s * .7), QPointF(x, s * .84))
        p.drawLine(QPointF(s * .24, s * .49), QPointF(s * .76, s * .49))
    elif kind == "cpu":
        p.drawRoundedRect(QRectF(s * .25, s * .25, s * .5, s * .5), s * .05, s * .05)
        p.drawRect(QRectF(s * .38, s * .38, s * .24, s * .24))
        for i in range(3):
            t = s * (.34 + i * .16)
            p.drawLine(QPointF(t, s * .25), QPointF(t, s * .1)); p.drawLine(QPointF(t, s * .75), QPointF(t, s * .9))
            p.drawLine(QPointF(s * .25, t), QPointF(s * .1, t)); p.drawLine(QPointF(s * .75, t), QPointF(s * .9, t))
    elif kind == "os":
        p.setBrush(QColor(color)); p.setPen(Qt.NoPen)
        for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
            p.drawRoundedRect(QRectF(s * (.16 + dx * .36), s * (.16 + dy * .36), s * .32, s * .32), 2, 2)
    elif kind == "ram":
        p.drawRoundedRect(QRectF(s * .06, s * .3, s * .88, s * .36), s * .04, s * .04)
        for i in range(4):
            x = s * (.18 + i * .2); p.drawRect(QRectF(x, s * .4, s * .1, s * .16))
        for i in range(6):
            x = s * (.14 + i * .14); p.drawLine(QPointF(x, s * .66), QPointF(x, s * .76))
    elif kind == "disk":
        p.drawEllipse(QRectF(s * .18, s * .12, s * .64, s * .24))
        p.drawLine(QPointF(s * .18, s * .24), QPointF(s * .18, s * .72)); p.drawLine(QPointF(s * .82, s * .24), QPointF(s * .82, s * .72))
        p.drawArc(QRectF(s * .18, s * .6, s * .64, s * .24), 180 * 16, 180 * 16)
        p.drawArc(QRectF(s * .18, s * .36, s * .64, s * .24), 180 * 16, 180 * 16)
    elif kind == "gauge":
        p.drawArc(QRectF(s * .12, s * .2, s * .76, s * .76), 20 * 16, 140 * 16)
        p.drawLine(QPointF(s * .5, s * .58), QPointF(s * .7, s * .36))
    elif kind == "layers":
        for i in range(3):
            y = s * (.28 + i * .2)
            p.drawRoundedRect(QRectF(s * .14, y, s * .72, s * .13), 2, 2)
    else:  # box
        p.drawRoundedRect(QRectF(s * .18, s * .18, s * .64, s * .64), s * .1, s * .1)
        p.drawLine(QPointF(s * .18, s * .4), QPointF(s * .82, s * .4))
    p.end()
    return pm


class Switch(QAbstractButton):
    """Round on/off switch drawn by us (purple when on)."""
    def __init__(self):
        super().__init__(); self.setCheckable(True); self.setFixedSize(56, 30); self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        on, en = self.isChecked(), self.isEnabled()
        track = QColor("#2a3a55" if not on else "#7a4dff")
        if not en:
            track = QColor("#1c2638")
        p.setPen(Qt.NoPen); p.setBrush(track); p.drawRoundedRect(QRectF(1, 2, 54, 26), 13, 13)
        p.setBrush(QColor("#ffffff" if en else "#59657c"))
        p.drawEllipse(QRectF(30 if on else 4, 4, 22, 22))


class TitleLabel(QWidget):
    """'Engine Hub' in Fira Sans Black Italic with a light halo, in the skin's accent colour."""
    def __init__(self, size=56):
        super().__init__()
        import look
        f = QFont(look.title_family(), 1); f.setPixelSize(size); f.setWeight(QFont.Black); f.setItalic(True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 3)
        self.f = f; fm = QFontMetrics(f); self.txt = "Engine Hub"
        self.setFixedSize(fm.horizontalAdvance(self.txt) + 28, fm.height() + 12)

    def paintEvent(self, ev):
        from PySide6.QtGui import QPainterPath
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        fm = QFontMetrics(self.f); base = 6 + fm.ascent()
        path = QPainterPath(); path.addText(14, base, self.f, self.txt)
        acc = QColor(ACCENT)
        for width, alpha in ((10, 22), (6, 40), (3, 70)):
            c = QColor(acc); c.setAlpha(alpha)
            pen = QPen(c, width); pen.setJoinStyle(Qt.RoundJoin); p.strokePath(path, pen)
        g = QLinearGradient(0, 6, 0, 6 + fm.height())
        g.setColorAt(0.0, acc.lighter(150)); g.setColorAt(0.55, acc); g.setColorAt(1.0, acc.darker(135))
        p.fillPath(path, QBrush(g))
