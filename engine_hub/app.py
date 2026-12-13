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
from PySide6.QtTextToSpeech import QTextToSpeech

from catalog_a import ENGINES_A
from catalog_b import ENGINES_B
from catalog_c import ENGINES_C
from catalog_d import ENGINES_D
import sysinfo

APP = "EngineHub"
ENGINES = ENGINES_A + ENGINES_B + ENGINES_C + ENGINES_D
BY_ID = {e["id"]: e for e in ENGINES}
ENGINE_ROOT = os.environ.get("ENGINE_HUB_ROOT") or (
    r"B:\B Drive\AI_Engines" if os.path.isdir(r"B:\B Drive")
    else os.path.join(os.path.expanduser("~"), "AI_Engines"))
DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP)
LOGS = os.path.join(DATA, "logs")
SETTINGS = os.path.join(DATA, "settings.json")
ACTIVE_FILE = os.path.join(DATA, "active_engine.json")
os.makedirs(LOGS, exist_ok=True)

ACCENT = "#3fd0ff"; BG = "#0a1124"; CARD = "#0f1a33"; TEXT = "#e8f1ff"; DIM = "#93a8c9"
GREEN = "#38e07b"; PURPLE = "#8a5cff"; LINE = "#1f3358"

DEFAULTS = {"read_aloud_buttons": True, "tooltips": True, "logs": True, "start_at_signin": False,
            "active": "strata", "auto_mode": False, "last_answers": {}, "config": {},
            "recommended": "strata", "last_optimized": ""}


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
    except Exception:
        logging.exception("save settings failed")


S = load_settings()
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


def glyph(kind, size=22, color="#e8f1ff", disabled=False):
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    c = QColor("#5b6b86" if disabled else color)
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


class ReadAloud:
    """States: idle, reading, paused, stopped. Pause remembers the sentence and restarts it."""
    def __init__(self):
        self.tts = QTextToSpeech()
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
        self.state = "reading"; self._emit()
        self.tts.say(self.sentences[self.i])

    def _ts(self, st):
        if st == QTextToSpeech.State.Ready and self.state == "reading":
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


# ------------------------------------------------------------------ auto mode
QUESTIONS = [
    ("format", "What format is the model in?",
     [("gguf", "GGUF file (one file, llama.cpp style)"), ("hf", "Hugging Face folder (safetensors)"),
      ("exl", "EXL2 or EXL3 (ExLlama)"), ("onnx", "ONNX"), ("bit", "1-bit BitNet model"),
      ("moe_pack", "A Strata pack or other huge mixture of experts model")]),
    ("fit", "How does the model fit in video memory?",
     [("fits", "Fits fully on the graphics card"), ("part", "A bit too big, some must go to system memory"),
      ("huge", "Far too big for the card"), ("none", "No usable graphics card")]),
    ("job", "What is the job?",
     [("chat", "Chat for one person"), ("many", "Serve many users or many agent calls"),
      ("long", "Very long context (huge documents or code)"), ("agent", "Coding agent or tool use"),
      ("quick", "Tiny quick decisions, start fast"), ("story", "Stories or role play"),
      ("web", "Run inside a web page"), ("train", "Fine-tune or experiment")]),
    ("gpu", "Which graphics hardware?",
     [("nvidia", "NVIDIA"), ("other", "AMD, Intel or unknown"), ("cpu", "Processor only")]),
]


def choose_engine(a):
    """Returns list of (score, engine_id, reasons), best first. Only selectable engines."""
    sc = {}

    def add(i, pts, why):
        sc.setdefault(i, [0, []]); sc[i][0] += pts; sc[i][1].append(why)
    f, fit, job, gpu = a["format"], a["fit"], a["job"], a["gpu"]
    if f == "gguf":
        for i in ("llama_cpp", "ollama", "koboldcpp", "kinetic", "ik_llama_cpp", "mistral_rs", "llamafile", "llama_cpp_python"):
            add(i, 3, "reads GGUF files")
    if f == "hf":
        for i in ("vllm", "mistral_rs", "lmdeploy", "litgpt", "candle"):
            add(i, 3, "reads Hugging Face model folders")
    if f == "exl":
        for i in ("exllamav3", "exllamav2", "tabbyapi"):
            add(i, 6, "is the engine made for EXL files")
    if f == "onnx":
        for i in ("onnxruntime_genai", "openvino_genai", "transformers_js"):
            add(i, 6, "runs ONNX models")
    if f == "bit":
        add("bitnet_cpp", 10, "is made for 1-bit models")
    if f == "moe_pack":
        for i in ("strata", "polystrata", "speedy"):
            add(i, 8, "is built for huge mixture of experts models")
    if fit == "fits" and gpu == "nvidia":
        for i in ("exllamav3", "exllamav2", "vllm", "llama_cpp"):
            add(i, 2, "the whole model fits on an NVIDIA card, so a card-only engine is fast")
    if fit == "part":
        for i in ("llama_cpp", "ik_llama_cpp", "koboldcpp", "ollama"):
            add(i, 4, "can split layers between graphics card and system memory")
    if fit == "huge":
        for i in ("strata", "polystrata", "speedy", "ik_llama_cpp"):
            add(i, 5, "can run models much larger than video memory")
        add("airllm", 1, "can run any size, but slowly, one layer at a time")
    if fit == "none" or gpu == "cpu":
        for i in ("llama_cpp", "rai", "bitnet_cpp", "openvino_genai", "llamafile"):
            add(i, 4, "works well on the processor alone")
    if gpu == "other":
        for i in ("llama_cpp", "onnxruntime_genai", "koboldcpp", "openvino_genai"):
            add(i, 3, "does not need an NVIDIA card (Vulkan, DirectML or similar)")
    if gpu != "nvidia":
        for i in ("exllamav2", "exllamav3", "tabbyapi", "vllm", "lmdeploy"):
            add(i, -6, "needs an NVIDIA card")
    jobmap = {
        "chat": [("ollama", 3, "easiest everyday chat"), ("llama_cpp", 3, "dependable for one user")],
        "many": [("vllm", 8, "serves many requests in parallel"), ("lmdeploy", 4, "fast batched serving")],
        "long": [("speedy", 6, "tuned for very long context"), ("kinetic", 4, "very fast after long prompts"),
                 ("strata", 3, "handles big context packs")],
        "agent": [("strata", 4, "fits long coding sessions"), ("llama_swap", 3, "switches models automatically"),
                  ("llama_cpp", 2, "OpenAI style server for tools")],
        "quick": [("reflex", 8, "fastest start for one-shot decisions"), ("rai", 2, "tiny and starts at once")],
        "story": [("koboldcpp", 8, "built for stories and role play"), ("exllamav3", 2, "fast sampling")],
        "web": [("webllm", 8, "runs fully in the browser"), ("transformers_js", 6, "runs in JavaScript")],
        "train": [("litgpt", 8, "readable base for fine-tuning"), ("candle", 2, "Rust base to modify")],
    }
    for i, pts, why in jobmap[job]:
        add(i, pts, why)
    out = [(v[0], k, v[1]) for k, v in sc.items() if k in BY_ID and BY_ID[k]["runs"] != "info"]
    out.sort(key=lambda t: -t[0])
    return out


# ------------------------------------------------------------------ helpers about the PC
def engine_state(e):
    if e["runs"] == "info":
        return "read only"
    if e.get("get", "") == "installed":
        return "installed"
    if e["runs"] == "wsl":
        folder = os.path.join(ENGINE_ROOT, e["id"])
        if os.path.isdir(folder) and os.listdir(folder):
            return "set up in WSL"
        return "WSL - not set up yet"
    folder = os.path.join(ENGINE_ROOT, e["id"])
    if os.path.isdir(folder) and os.listdir(folder):
        return "downloaded"
    return "not downloaded yet"


def write_active(eid, auto=False):
    try:
        with open(ACTIVE_FILE, "w", encoding="utf-8") as f:
            json.dump({"active": eid, "auto": auto, "name": BY_ID[eid]["name"],
                       "time": datetime.datetime.now().isoformat(timespec="seconds")}, f, indent=2)
    except Exception:
        log.exception("write active failed")


def set_startup(on):
    import winreg
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
    if on:
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.exists(pyw):
            pyw = sys.executable
        winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, f'"{pyw}" "{os.path.abspath(__file__)}"')
    else:
        try:
            winreg.DeleteValue(key, APP)
        except FileNotFoundError:
            pass
    winreg.CloseKey(key)


# ------------------------------------------------------------------ window
STYLE = f"""
QMainWindow, QDialog {{ background:{BG}; }}
QWidget {{ color:{TEXT}; font-size:14px; }}
QWidget#root {{ background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #0b1530,stop:0.55 #0a1124,stop:1 #0c0f22); }}
QFrame#card {{ background:{CARD}; border:1px solid {LINE}; border-radius:12px; }}
QFrame#cell {{ background:#0d172d; border:1px solid #1a2a4a; border-radius:8px; }}
QFrame#tip {{ background:#0d172d; border:1px solid #1a2a4a; border-radius:10px; }}
QFrame#toggle {{ background:#0d172d; border:1px solid #2a3f6b; border-radius:10px; }}
QFrame#bar {{ background:transparent; border-top:1px solid {LINE}; }}
QLabel {{ background:transparent; }}
QPushButton {{ background:#0f1d38; border:1px solid {ACCENT}; border-radius:8px; padding:9px 16px; color:{TEXT}; }}
QPushButton:disabled {{ color:#5b6b86; border-color:#2a3a55; }}
QPushButton:hover:!disabled {{ background:#18305a; }}
QPushButton:checked {{ background:#15325c; border:1px solid {GREEN}; }}
QPushButton#small {{ padding:5px 10px; border-color:#2a3f6b; }}
QPushButton#primary {{ background:#1a2f66; border-color:{PURPLE}; }}
QListWidget {{ background:transparent; border:none; outline:0; }}
QListWidget::item {{ border:1px solid transparent; border-radius:8px; margin:2px 3px; }}
QListWidget::item:selected {{ background:#10315a; border:1px solid {ACCENT}; }}
QListWidget::item:hover:!selected {{ background:#0f2243; }}
QTextBrowser {{ background:#0d172d; border:1px solid #1a2a4a; border-radius:10px; padding:10px; }}
QCheckBox {{ padding:4px; }}
QComboBox {{ background:#0a1327; border:1px solid #2a3f6b; border-radius:6px; padding:5px 8px; color:#a8dcff; }}
QComboBox QAbstractItemView {{ background:#0d172d; color:{TEXT}; selection-background-color:#18407a; }}
QLineEdit {{ background:#0a1327; border:1px solid #2a3f6b; border-radius:6px; padding:5px 8px; color:#a8dcff; }}
QTabWidget::pane {{ border:none; }}
QTabBar::tab {{ background:transparent; color:{DIM}; padding:8px 20px; border-bottom:2px solid transparent; font-size:15px; }}
QTabBar::tab:selected {{ color:{TEXT}; border-bottom:2px solid {ACCENT}; }}
QProgressBar {{ background:#0a1327; border:none; border-radius:4px; height:8px; }}
QProgressBar::chunk {{ background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {ACCENT},stop:1 {PURPLE}); border-radius:4px; }}
QScrollBar:vertical {{ background:transparent; width:10px; }}
QScrollBar::handle:vertical {{ background:#2a3f6b; border-radius:5px; min-height:30px; }}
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
    return (f"<h2>{e['name']}</h2><p><i>{e['short']}</i></p><p style='color:{DIM}'>Status: {engine_state(e)}</p>"
            + blk("How it works", e["how"]) + blk("Why use it", e["why"])
            + blk("Best for", e["best"]) + blk("When to use it", e["when"]) + link)


def write_active(eid, auto=False, cfg=None, hw=None):
    """Records the active engine plus its resolved settings, so a launcher can read one small file."""
    try:
        d = {"active": eid, "auto": auto, "name": BY_ID[eid]["name"],
             "time": datetime.datetime.now().isoformat(timespec="seconds"), "settings": cfg or {}}
        if hw:
            d["hardware"] = {"gpus": [f"{g['name']} {g['total_gb']} GB" for g in hw.get("gpus", [])],
                             "vram_total_gb": hw.get("vram_total"), "cpu": hw.get("cpu"),
                             "ram_gb": hw.get("ram_gb"), "ram_speed_mts": hw.get("ram_speed"), "os": hw.get("os")}
        with open(ACTIVE_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
    except Exception:
        log.exception("write active failed")


# ------------------------------------------------------------------ small drawing helpers
def hw_icon(kind, size=40, color="#3fd0ff"):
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
    """'Engine' in white and 'Hub' in the blue to purple gradient."""
    def __init__(self, size=56):
        super().__init__()
        f = QFont("Bahnschrift SemiBold", 1); f.setPixelSize(size); f.setLetterSpacing(QFont.AbsoluteSpacing, 1)
        self.f = f; fm = QFontMetrics(f)
        self.w1 = fm.horizontalAdvance("Engine "); self.w2 = fm.horizontalAdvance("Hub")
        self.setFixedSize(self.w1 + self.w2 + 10, fm.height() + 8)

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setFont(self.f)
        fm = QFontMetrics(self.f); base = 4 + fm.ascent()
        p.setPen(QColor("#f3f8ff")); p.drawText(2, base, "Engine ")
        g = QLinearGradient(self.w1, 0, self.w1 + self.w2, 0)
        g.setColorAt(0.0, QColor("#3fd0ff")); g.setColorAt(1.0, QColor("#b46bff"))
        p.setPen(QPen(QBrush(g), 1)); p.drawText(2 + self.w1, base, "Hub")


class HwWorker(QThread):
    done = Signal(object)

    def run(self):
        try:
            self.done.emit(sysinfo.detect(ENGINE_ROOT))
        except Exception:
            log.exception("hardware detection failed"); self.done.emit({})


def fmt_ctx(k):
    return "1M" if k >= 1024 else f"{k}K"


# ------------------------------------------------------------------ dialogs
class AutoDialog(QDialog):
    def __init__(self, parent, defaults=None):
        super().__init__(parent); self.setWindowTitle("Auto mode questions"); self.resize(640, 500)
        self.answers = {}; self.boxes = {}
        v = QVBoxLayout(self)
        intro = QLabel("The same four questions every time. Answers the Hub could read from your PC are filled in for you.")
        intro.setWordWrap(True); v.addWidget(intro)
        last = defaults if defaults is not None else S.get("last_answers", {})
        for key, q, opts in QUESTIONS:
            lab = QLabel(q); lab.setStyleSheet(f"color:{ACCENT};font-weight:bold"); v.addWidget(lab)
            cb = QComboBox()
            for code, text in opts:
                cb.addItem(text, code)
            if key in last:
                cb.setCurrentIndex(max(cb.findData(last[key]), 0))
            if S.get("tooltips", True):
                cb.setToolTip("Pick the closest answer.")
            v.addWidget(cb); self.boxes[key] = cb
        row = QHBoxLayout(); v.addLayout(row)
        ok = QPushButton("Choose for me"); ok.clicked.connect(self.accept)
        no = QPushButton("Cancel"); no.clicked.connect(self.reject)
        row.addStretch(); row.addWidget(ok); row.addWidget(no)

    def accept(self):
        self.answers = {k: b.currentData() for k, b in self.boxes.items()}
        super().accept()


class SettingsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("Settings"); self.resize(460, 300)
        v = QVBoxLayout(self); self.cbs = {}
        for key, text, tip in [
                ("read_aloud_buttons", "Show the Read aloud buttons", "Hides every Read aloud button when off."),
                ("tooltips", "Show tooltips", "Little help notes when the mouse rests on something."),
                ("logs", "Write log files", "Plain text logs with no private content, kept for about 14 days."),
                ("start_at_signin", "Start Engine Hub when I sign in", "Adds or removes the Windows start-up entry.")]:
            c = QCheckBox(text); c.setChecked(S.get(key, DEFAULTS[key]))
            if S.get("tooltips", True):
                c.setToolTip(tip)
            v.addWidget(c); self.cbs[key] = c
        lb = QPushButton("Open log folder"); lb.clicked.connect(lambda: os.startfile(LOGS)); v.addWidget(lb)
        row = QHBoxLayout(); v.addLayout(row); row.addStretch()
        ok = QPushButton("Save"); ok.clicked.connect(self.save); row.addWidget(ok)
        no = QPushButton("Close"); no.clicked.connect(self.reject); row.addWidget(no)

    def save(self):
        for k, c in self.cbs.items():
            S[k] = c.isChecked()
        save_settings(S)
        try:
            set_startup(S["start_at_signin"])
        except Exception:
            log.exception("startup entry failed")
        self.accept()


# ------------------------------------------------------------------ main window
QUANTS = ["Q2_K", "Q3_K_M", "Q4_K_S", "Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "IQ4_XS", "FP8", "FP16", "BF16", "NVFP4", "MXFP4", "AWQ", "GPTQ"]


class Hub(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Engine Hub"); self.setWindowIcon(app_icon()); self.resize(1380, 940); self.setMinimumSize(1120, 800)
        self.ra = ReadAloud(); self.tray_cb = None; self.hw = {}; self._loading = False
        self.worker = None; self.cur_id = None; self._pick_after_hw = False
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        v = QVBoxLayout(root); v.setContentsMargins(22, 16, 22, 8); v.setSpacing(12)
        v.addLayout(self.build_header())
        v.addLayout(self.build_buttons())
        body = QHBoxLayout(); body.setSpacing(14); v.addLayout(body, 1)
        body.addWidget(self.build_left(), 4); body.addWidget(self.build_right(), 7)
        v.addWidget(self.build_status_bar())
        self.listw.currentRowChanged.connect(self.show_entry)
        self.listw.itemDoubleClicked.connect(lambda _it: self.use_selected())
        self.fill_list()
        for i, e in enumerate(ENGINES):
            if e["id"] == S.get("active"):
                self.listw.setCurrentRow(i); break
        else:
            self.listw.setCurrentRow(0)
        self.show_entry(); self.apply_tips(); self.set_auto_label()
        QTimer.singleShot(200, self.detect_hardware)

    # ---- building blocks
    def build_header(self):
        h = QHBoxLayout(); h.setSpacing(18)
        pic = QLabel(); pm = QPixmap(asset("icon.png")) if os.path.isfile(asset("icon.png")) else glossy_icon(128)
        pic.setPixmap(pm.scaled(132, 132, Qt.KeepAspectRatio, Qt.SmoothTransformation)); pic.setFixedSize(138, 138)
        h.addWidget(pic)
        col = QVBoxLayout(); col.setSpacing(2); col.addStretch()
        col.addWidget(TitleLabel(54), 0, Qt.AlignLeft)
        sub = QLabel("Universal Local AI Engine Manager"); sub.setStyleSheet("font-size:19px;color:#dbe8ff"); sub.setWordWrap(True); sub.setMaximumWidth(420)
        tag = QLabel("The right engine. The best configuration. Automatically."); tag.setStyleSheet(f"font-size:14px;color:{DIM}"); tag.setWordWrap(True); tag.setMaximumWidth(420)
        col.addWidget(sub); col.addWidget(tag); col.addStretch()
        h.addLayout(col, 0)
        h.addWidget(self.build_hw_card(), 1)
        return h

    def stat_block(self, kind, title, wide=False):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(8, 2, 8, 2); h.setSpacing(10)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 36)); ic.setFixedSize(38, 38); h.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel(title); t.setStyleSheet(f"color:{DIM};font-size:12px")
        val = QLabel("Detecting..."); val.setWordWrap(True); val.setStyleSheet("font-size:14px;font-weight:600")
        col.addWidget(t); col.addWidget(val); col.addStretch(); h.addLayout(col, 1)
        return w, val

    def build_hw_card(self):
        card = QFrame(); card.setObjectName("card"); card.setMinimumWidth(700)
        v = QVBoxLayout(card); v.setContentsMargins(16, 12, 16, 12); v.setSpacing(8)
        top = QHBoxLayout()
        self.dot = QLabel("●"); self.dot.setStyleSheet(f"color:{GREEN};font-size:16px")
        self.auto_state = QLabel("AUTO MODE: OFF"); self.auto_state.setStyleSheet(f"color:{GREEN};font-size:16px;font-weight:700")
        self.opt_btn = QPushButton("✦  Optimize for My System"); self.opt_btn.setObjectName("primary")
        self.opt_btn.clicked.connect(self.optimize)
        top.addWidget(self.dot); top.addWidget(self.auto_state); top.addStretch(); top.addWidget(self.opt_btn)
        v.addLayout(top)
        row = QHBoxLayout(); row.setSpacing(0)
        w1, self.gpu_val = self.stat_block("gpu", "GPUs")
        w2, self.vram_val = self.stat_block("vram", "Total VRAM")
        w3, self.cpu_val = self.stat_block("cpu", "CPU")
        w4, self.os_val = self.stat_block("os", "OS / Runtime")
        for i, (w, st) in enumerate(((w1, 5), (w2, 2), (w3, 3), (w4, 3))):
            if i:
                sep = QFrame(); sep.setFrameShape(QFrame.VLine); sep.setStyleSheet(f"color:{LINE}"); row.addWidget(sep)
            row.addWidget(w, st)
        v.addLayout(row)
        return card

    def build_buttons(self):
        r = QHBoxLayout(); r.setSpacing(12)
        self.auto_btn = QPushButton("✦  Auto Mode (Pick Best Engine)"); self.auto_btn.setCheckable(True)
        self.auto_btn.setChecked(S.get("auto_mode", False)); self.auto_btn.toggled.connect(self.on_auto)
        self.ask_btn = QPushButton("?  Ask Me the Questions"); self.ask_btn.clicked.connect(self.run_auto)
        self.opts = QPushButton("⚙  Settings"); self.opts.clicked.connect(self.show_settings)
        for b in (self.auto_btn, self.ask_btn, self.opts):
            b.setMinimumHeight(46)
        r.addWidget(self.auto_btn); r.addWidget(self.ask_btn); r.addStretch(); r.addWidget(self.opts)
        return r

    def build_left(self):
        card = QFrame(); card.setObjectName("card"); card.setMinimumWidth(380)
        v = QVBoxLayout(card); v.setContentsMargins(14, 12, 14, 12); v.setSpacing(8)
        top = QHBoxLayout()
        t = QLabel("Available Engines"); t.setStyleSheet("font-size:18px;font-weight:600")
        self.info_lab = QLabel("ⓘ"); self.info_lab.setStyleSheet(f"color:{DIM};font-size:18px")
        top.addWidget(t); top.addStretch(); top.addWidget(self.info_lab)
        v.addLayout(top)
        self.listw = QListWidget(); v.addWidget(self.listw, 1)
        tip = QFrame(); tip.setObjectName("tip"); th = QHBoxLayout(tip); th.setContentsMargins(12, 10, 12, 10)
        bulb = QLabel("✦"); bulb.setStyleSheet("color:#ffd45c;font-size:22px"); th.addWidget(bulb, 0, Qt.AlignTop)
        tx = QLabel(f"<span style='color:{ACCENT}'>Auto Mode analyzes</span> your model, hardware, VRAM and runtime "
                    "to select the best engine, context window and configuration automatically.")
        tx.setWordWrap(True); th.addWidget(tx, 1)
        v.addWidget(tip)
        return card

    def cell(self, kind, label, widget):
        f = QFrame(); f.setObjectName("cell"); f.setMinimumHeight(48); h = QHBoxLayout(f); h.setContentsMargins(10, 6, 10, 6); h.setSpacing(8)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 24, "#7fb4ff")); ic.setFixedWidth(26)
        lb = QLabel(label); lb.setFixedWidth(142)
        h.addWidget(ic); h.addWidget(lb); h.addWidget(widget, 1)
        return f

    def combo(self, items):
        cb = QComboBox(); cb.setMinimumHeight(32)
        for text, data in items:
            cb.addItem(text, data)
        cb.currentIndexChanged.connect(self.on_cfg_changed)
        return cb

    def toggle_card(self, title, kind):
        f = QFrame(); f.setObjectName("toggle"); h = QHBoxLayout(f); h.setContentsMargins(14, 10, 14, 10); h.setSpacing(12)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 40, "#b99bff")); h.addWidget(ic)
        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel(title); t.setStyleSheet("font-size:15px;font-weight:600")
        sub = QLabel("Detecting hardware..."); sub.setStyleSheet(f"color:{DIM};font-size:12px"); sub.setWordWrap(True)
        col.addWidget(t); col.addWidget(sub); h.addLayout(col, 1)
        sw = Switch(); h.addWidget(sw)
        return f, sw, sub

    def build_right(self):
        card = QFrame(); card.setObjectName("card")
        v = QVBoxLayout(card); v.setContentsMargins(16, 12, 16, 12); v.setSpacing(8)
        head = QHBoxLayout(); head.setSpacing(10)
        self.name_lab = QLabel(""); self.name_lab.setStyleSheet("font-size:24px;font-weight:700")
        self.pill = QLabel(""); self.pill.setStyleSheet(f"color:{GREEN};background:#0f3a28;border-radius:10px;padding:3px 12px")
        self.use_btn = QPushButton("Use this engine"); self.use_btn.setObjectName("primary"); self.use_btn.clicked.connect(lambda: self.use_selected())
        self.open_btn = QPushButton("Project page"); self.open_btn.clicked.connect(self.open_link)
        head.addWidget(self.name_lab); head.addWidget(self.pill); head.addStretch(); head.addWidget(self.use_btn); head.addWidget(self.open_btn)
        v.addLayout(head)
        self.short_lab = QLabel(""); self.short_lab.setWordWrap(True); self.short_lab.setStyleSheet(f"color:{DIM};font-size:14px")
        v.addWidget(self.short_lab)
        self.tabs = QTabWidget(); v.addWidget(self.tabs, 1)

        # tab 1: configuration
        self.cfg_tab = QWidget(); cv = QVBoxLayout(self.cfg_tab); cv.setContentsMargins(0, 8, 0, 0); cv.setSpacing(10)
        grid = QGridLayout(); grid.setHorizontalSpacing(10); grid.setVerticalSpacing(8); cv.addLayout(grid)
        self.eng_lab = QLabel(""); self.eng_lab.setStyleSheet("font-weight:600")
        mw = QWidget(); mh = QHBoxLayout(mw); mh.setContentsMargins(0, 0, 0, 0); mh.setSpacing(6)
        self.model_edit = QLineEdit(); self.model_edit.setMinimumHeight(32); self.model_edit.setPlaceholderText("Pick a model file or folder")
        self.model_edit.editingFinished.connect(self.on_cfg_changed)
        bf = QPushButton("File"); bf.setObjectName("small"); bf.clicked.connect(self.pick_file)
        bd = QPushButton("Folder"); bd.setObjectName("small"); bd.clicked.connect(self.pick_folder)
        mh.addWidget(self.model_edit, 1); mh.addWidget(bf); mh.addWidget(bd)
        self.quant_cb = self.combo([("Auto", "auto")] + [(q, q) for q in QUANTS])
        self.mtp_cb = self.combo([("Auto", "auto"), ("On", "on"), ("Off", "off")])
        self.ctx_cb = self.combo([("Auto", "auto")] + [(fmt_ctx(k), k) for k in sysinfo.CONTEXT_STEPS])
        self.layers_cb = self.combo([("Auto", "auto"), ("All on GPU", "all"), ("Partly on GPU", "part"), ("CPU only", "cpu")])
        self.batch_cb = self.combo([("Auto", "auto")] + [(str(b), b) for b in (128, 256, 512, 1024, 2048, 4096)])
        self.threads_cb = self.combo([("Auto", "auto")] + [(str(t), t) for t in (4, 8, 12, 16, 24, 32)])
        grid.addWidget(self.cell("cpu", "Engine", self.eng_lab), 0, 0, 1, 2)
        grid.addWidget(self.cell("box", "Model", mw), 1, 0, 1, 2)
        grid.addWidget(self.cell("vram", "Quantization", self.quant_cb), 2, 0)
        grid.addWidget(self.cell("gauge", "Context Window", self.ctx_cb), 2, 1)
        grid.addWidget(self.cell("gpu", "GPU Layers", self.layers_cb), 3, 0)
        grid.addWidget(self.cell("layers", "Batch Size", self.batch_cb), 3, 1)
        grid.addWidget(self.cell("cpu", "MTP", self.mtp_cb), 4, 0)
        grid.addWidget(self.cell("ram", "Threads / Workers", self.threads_cb), 4, 1)
        trow = QHBoxLayout(); trow.setSpacing(12); cv.addLayout(trow)
        tf, self.tp_sw, self.tp_lab = self.toggle_card("Tensor Parallelism", "gpu")
        pf, self.pp_sw, self.pp_lab = self.toggle_card("Pipeline Parallelism", "layers")
        self.tp_sw.toggled.connect(lambda on: self.on_parallel("tp", on))
        self.pp_sw.toggled.connect(lambda on: self.on_parallel("pp", on))
        trow.addWidget(tf); trow.addWidget(pf)
        note = QLabel("Your choices are recorded for the engine launcher. The Windows GPU-linking tool is planned, "
                      "so these switches do not link the cards yet.")
        note.setWordWrap(True); note.setStyleSheet(f"color:{DIM};font-size:12px"); cv.addWidget(note)
        cv.addStretch()
        self.tabs.addTab(self.cfg_tab, "Configuration")

        # tab 2: explanation with the Read aloud bar
        ex = QWidget(); ev = QVBoxLayout(ex); ev.setContentsMargins(0, 6, 0, 0)
        self.bar = ReadAloudBar(self.ra); self.bar.setVisible(S.get("read_aloud_buttons", True)); ev.addWidget(self.bar)
        self.view = QTextBrowser(); ev.addWidget(self.view, 1)
        self.tabs.addTab(ex, "About this engine")

        # bottom strip
        strip = QFrame(); strip.setObjectName("cell"); sh = QHBoxLayout(strip); sh.setContentsMargins(12, 8, 12, 8); sh.setSpacing(0)
        vw = QWidget(); vl = QVBoxLayout(vw); vl.setContentsMargins(6, 0, 12, 0); vl.setSpacing(2)
        t1 = QLabel("VRAM (free now)"); t1.setStyleSheet(f"color:{DIM};font-size:12px")
        self.s_vram = QLabel("..."); self.s_vram.setStyleSheet("font-size:15px;font-weight:600")
        self.vbar = QProgressBar(); self.vbar.setRange(0, 1000); self.vbar.setTextVisible(False); self.vbar.setFixedHeight(8)
        vl.addWidget(t1); vl.addWidget(self.s_vram); vl.addWidget(self.vbar)
        sh.addWidget(vw, 3)
        self.s_ram = self.strip_cell(sh, "ram", "System RAM")
        self.s_disk = self.strip_cell(sh, "disk", "Engine storage")
        self.s_speed = self.strip_cell(sh, "gauge", "Estimated speed")
        self.s_speed.setText("Measured after first run")
        v.addWidget(strip)
        return card

    def strip_cell(self, row, kind, title):
        sep = QFrame(); sep.setFrameShape(QFrame.VLine); sep.setStyleSheet(f"color:{LINE}"); row.addWidget(sep)
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(12, 0, 8, 0); h.setSpacing(8)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 28)); h.addWidget(ic)
        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel(title); t.setStyleSheet(f"color:{DIM};font-size:12px")
        val = QLabel("..."); val.setWordWrap(True); val.setStyleSheet("font-size:14px;font-weight:600")
        col.addWidget(t); col.addWidget(val); h.addLayout(col, 1)
        row.addWidget(w, 3)
        return val

    def build_status_bar(self):
        bar = QFrame(); bar.setObjectName("bar"); h = QHBoxLayout(bar); h.setContentsMargins(4, 6, 4, 2); h.setSpacing(14)
        d = QLabel("●"); d.setStyleSheet(f"color:{GREEN};font-size:14px")
        rd = QLabel("Ready"); rd.setStyleSheet(f"color:{GREEN};font-weight:600")
        self.opt_lab = QLabel(""); self.opt_lab.setStyleSheet(f"color:{DIM}")
        self.status = QLabel(""); self.status.setStyleSheet(f"color:{DIM}")
        h.addWidget(d); h.addWidget(rd); h.addWidget(self.opt_lab); h.addStretch(); h.addWidget(self.status)
        self.set_opt_label()
        return bar

    # ---- engine list
    def make_row(self, e):
        w = QWidget(); w.setAttribute(Qt.WA_TranslucentBackground)
        lay = QHBoxLayout(w); lay.setContentsMargins(10, 2, 10, 2); lay.setSpacing(10)
        info = e["runs"] == "info"
        active = (e["id"] == S.get("active")) and not info
        radio = QLabel("◉" if active else ("○" if not info else "·"))
        radio.setStyleSheet(f"color:{ACCENT if active else DIM};font-size:18px")
        name = QLabel(e["name"]); name.setStyleSheet(f"color:{DIM if info else TEXT};font-size:15px")
        lay.addWidget(radio); lay.addWidget(name)
        if e["id"] == S.get("recommended", "strata") and not info:
            rec = QLabel("Recommended ✓"); rec.setStyleSheet(f"color:{GREEN};font-size:13px"); lay.addWidget(rec)
        lay.addStretch()
        st = engine_state(e)
        good = st in ("installed", "downloaded", "set up in WSL")
        sl = QLabel(st); sl.setStyleSheet(f"color:{GREEN if good else DIM};font-size:13px"); lay.addWidget(sl)
        return w

    def fill_list(self):
        cur = self.listw.currentRow(); sb = self.listw.verticalScrollBar().value()
        self.listw.blockSignals(True); self.listw.clear()
        for e in ENGINES:
            it = QListWidgetItem(); it.setSizeHint(QSize(0, 42)); self.listw.addItem(it)
            self.listw.setItemWidget(it, self.make_row(e))
        self.listw.setCurrentRow(cur); self.listw.blockSignals(False)
        self.listw.verticalScrollBar().setValue(sb)

    def current(self):
        r = self.listw.currentRow()
        return ENGINES[r] if 0 <= r < len(ENGINES) else None

    def show_entry(self, _=None):
        e = self.current()
        if not e:
            return
        self.cur_id = e["id"]
        st = engine_state(e)
        self.name_lab.setText(e["name"]); self.short_lab.setText(e["short"])
        good = st in ("installed", "downloaded", "set up in WSL")
        self.pill.setText(st.capitalize())
        self.pill.setStyleSheet(f"color:{GREEN if good else DIM};background:{'#0f3a28' if good else '#1b2740'};border-radius:10px;padding:3px 12px")
        self.eng_lab.setText(f"{e['name']}  ({st})")
        self.view.setHtml(section_html(e)); self.ra.load(section_text(e))
        self.use_btn.setEnabled(e["runs"] != "info"); self.open_btn.setEnabled(bool(e.get("link")))
        self.cfg_tab.setEnabled(e["runs"] != "info")
        self.load_cfg(e["id"])

    # ---- configuration
    def cfg_of(self, eid):
        return S.setdefault("config", {}).setdefault(eid, {})

    def set_combo(self, cb, value):
        i = cb.findData(value)
        cb.setCurrentIndex(i if i >= 0 else 0)

    def load_cfg(self, eid):
        cfg = S.get("config", {}).get(eid, {})
        self._loading = True
        self.model_edit.setText(cfg.get("model", ""))
        self.set_combo(self.quant_cb, cfg.get("quant", "auto")); self.set_combo(self.mtp_cb, cfg.get("mtp", "auto"))
        self.set_combo(self.ctx_cb, cfg.get("ctx", "auto")); self.set_combo(self.layers_cb, cfg.get("layers", "auto"))
        self.set_combo(self.batch_cb, cfg.get("batch", "auto")); self.set_combo(self.threads_cb, cfg.get("threads", "auto"))
        self._loading = False
        self.refresh_auto()

    def on_cfg_changed(self, *_):
        if self._loading or not self.cur_id:
            return
        cfg = self.cfg_of(self.cur_id)
        cfg.update({"model": self.model_edit.text().strip(), "quant": self.quant_cb.currentData(),
                    "mtp": self.mtp_cb.currentData(), "ctx": self.ctx_cb.currentData(),
                    "layers": self.layers_cb.currentData(), "batch": self.batch_cb.currentData(),
                    "threads": self.threads_cb.currentData()})
        save_settings(S); self.refresh_auto()

    def pick_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Pick a model file", self.model_edit.text() or "", "Models (*.gguf *.safetensors *.onnx *.bin *.pt);;All files (*)")
        if f:
            self.model_edit.setText(os.path.normpath(f)); self.on_cfg_changed()

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Pick a model folder", self.model_edit.text() or "")
        if d:
            self.model_edit.setText(os.path.normpath(d)); self.on_cfg_changed()

    def auto_for(self, model_path):
        """Automatic values from the detected hardware and the chosen model (rule-of-thumb estimates)."""
        info = self.hw or {}
        path = (model_path or "").strip()
        name = os.path.basename(path.rstrip("\\/")) if path else ""
        gb = sysinfo.model_size_gb(path) if path and os.path.exists(path) else 0.0
        vt = info.get("vram_total") or 0
        if not info.get("gpus"):
            layers = "cpu"
        elif gb and gb > vt * 0.9:
            layers = "part"
        else:
            layers = "all"
        return {"ctx": sysinfo.auto_context_k(info, gb), "batch": sysinfo.auto_batch(info),
                "threads": sysinfo.auto_threads(info), "quant": sysinfo.guess_quant(name),
                "mtp": sysinfo.auto_mtp(name), "layers": layers, "model_gb": gb}

    LAYER_TEXT = {"all": "All on GPU", "part": "Partly on GPU", "cpu": "CPU only"}

    def refresh_auto(self):
        a = self.auto_for(self.model_edit.text())
        self.quant_cb.setItemText(0, f"Auto ({a['quant']})" if a["quant"] else "Auto (read from the file)")
        self.mtp_cb.setItemText(0, "Auto (On)" if a["mtp"] else "Auto (Off)")
        self.ctx_cb.setItemText(0, f"Auto ({fmt_ctx(a['ctx'])})")
        self.layers_cb.setItemText(0, f"Auto ({self.LAYER_TEXT[a['layers']]})")
        self.batch_cb.setItemText(0, f"Auto ({a['batch']})")
        self.threads_cb.setItemText(0, f"Auto ({a['threads']})")
        self.update_parallel()

    def parallel_suggestion(self):
        g = self.hw.get("gpus") or []
        n = len(g); same = n >= 2 and len({round(x["total_gb"]) for x in g}) == 1
        return n, same, (n >= 2 and same), (n >= 2 and not same)

    def update_parallel(self):
        if not self.hw:
            return
        cfg = S.get("config", {}).get(self.cur_id or "", {})
        n, same, s_tp, s_pp = self.parallel_suggestion()
        for sw, lab, key, sug in ((self.tp_sw, self.tp_lab, "tp", s_tp), (self.pp_sw, self.pp_lab, "pp", s_pp)):
            val = cfg.get(key)
            self._loading = True
            sw.setEnabled(n >= 2); sw.setChecked(bool(sug if val is None else val) if n >= 2 else False)
            self._loading = False
            if n < 2:
                lab.setText("Needs 2 or more graphics cards")
            elif val is None:
                lab.setText("Auto (suggested: " + ("On" if sug else "Off") + (", cards differ in size" if key == "tp" and not same else "") + ")")
            else:
                lab.setText("Set by you: " + ("On" if val else "Off"))

    def on_parallel(self, key, on):
        if self._loading or not self.cur_id:
            return
        self.cfg_of(self.cur_id)[key] = bool(on); save_settings(S); self.update_parallel()

    def resolved_cfg(self, eid):
        """The final numbers for an engine after Auto is worked out."""
        cfg = S.get("config", {}).get(eid, {})
        a = self.auto_for(cfg.get("model", ""))
        n, same, s_tp, s_pp = self.parallel_suggestion()

        def pick(key, auto):
            v = cfg.get(key, "auto")
            return auto if v == "auto" else v
        mtp = cfg.get("mtp", "auto")
        return {"model": cfg.get("model", ""),
                "quantization": pick("quant", a["quant"] or "from file"),
                "mtp": a["mtp"] if mtp == "auto" else (mtp == "on"),
                "context_k_tokens": pick("ctx", a["ctx"]),
                "gpu_layers": pick("layers", a["layers"]),
                "batch_size": pick("batch", a["batch"]),
                "threads": pick("threads", a["threads"]),
                "tensor_parallel": cfg["tp"] if "tp" in cfg and cfg["tp"] is not None else s_tp,
                "pipeline_parallel": cfg["pp"] if "pp" in cfg and cfg["pp"] is not None else s_pp}

    # ---- hardware
    def detect_hardware(self):
        if self.worker and self.worker.isRunning():
            return
        self.worker = HwWorker(); self.worker.done.connect(self.on_hw); self.worker.start()

    def on_hw(self, info):
        self.hw = info or {}
        h = self.hw
        if not h:
            for lab in (self.gpu_val, self.vram_val, self.cpu_val, self.os_val):
                lab.setText("Not detected")
            return
        self.gpu_val.setText(sysinfo.gpu_summary(h))
        self.vram_val.setText(f"{h['vram_total']:.1f} GB" if h.get("vram_total") else "None found")
        self.cpu_val.setText(f"{h['cpu']} ({h['cores']} cores)")
        self.os_val.setText(h["os"] + (" (WSL ready)" if h.get("wsl") else ""))
        tot = h.get("vram_total") or 0; fr = h.get("vram_free") or 0
        self.s_vram.setText(f"{fr:.1f} GB free of {tot:.1f} GB")
        self.vbar.setValue(int(1000 * fr / tot) if tot else 0)
        self.s_ram.setText(f"{h['ram_gb']:.0f} GB" + (f" at {h['ram_speed']} MT/s" if h.get("ram_speed") else ""))
        st = h.get("storage") or {}
        self.s_disk.setText(f"{st.get('free_gb', 0):.0f} GB free on {st.get('drive', '')}")
        self.refresh_auto()
        log.info("hardware: %s | VRAM %.1f GB | %s | RAM %s GB", sysinfo.gpu_summary(h), tot, h.get("cpu"), h.get("ram_gb"))
        if self._pick_after_hw:
            self._pick_after_hw = False; self.pick_best()

    # ---- tips, active engine, links
    def apply_tips(self):
        on = S.get("tooltips", True)
        tips = {self.auto_btn: "When on, the Hub picks the engine for your model and hardware and shows why.",
                self.ask_btn: "Answer four short questions. Answers the Hub can read from your PC are filled in.",
                self.opts: "Read aloud, tooltips, logs and start at sign-in.",
                self.opt_btn: "Read the hardware again and set this engine back to Auto values.",
                self.use_btn: "Make this the active engine. Other running engines are not stopped.",
                self.open_btn: "Open the project page in your browser.",
                self.listw: "Click to read about an engine. Double-click to make it the active engine.",
                self.info_lab: "The dot marks the active engine. Grey entries are information only.",
                self.model_edit: "The model file or folder. The Hub reads its size and name to work out the Auto values.",
                self.mtp_cb: "MTP (multi-token prediction) is an extra output head some models ship for faster answers. "
                             "The Hub records your choice; the engine decides whether it can use it.",
                self.ctx_cb: "How much text the model can hold at once. Auto is a rule-of-thumb estimate from video memory.",
                self.layers_cb: "How much of the model sits on the graphics cards instead of system memory.",
                self.tp_sw: "Splits each layer across several cards at once. Best with identical cards.",
                self.pp_sw: "Puts different layers on different cards. Works with cards of different sizes.",
                self.info_lab: "The dot marks the active engine."}
        for w, tx in tips.items():
            w.setToolTip(tx if on else "")

    def use_selected(self, eid=None, auto=False):
        e = BY_ID[eid] if isinstance(eid, str) else self.current()
        if not e or e["runs"] == "info":
            return
        S["active"] = e["id"]; save_settings(S)
        write_active(e["id"], auto, self.resolved_cfg(e["id"]), self.hw)
        log.info("active engine set to %s (auto=%s)", e["id"], auto)
        self.fill_list(); self.status.setText(f"Active engine: {e['name']}  ({engine_state(e)})")
        if self.tray_cb:
            self.tray_cb()

    def open_link(self):
        e = self.current()
        if e and e.get("link"):
            os.startfile(e["link"])

    # ---- auto mode
    def set_auto_label(self):
        on = S.get("auto_mode", False)
        self.auto_state.setText("AUTO MODE: ON" if on else "AUTO MODE: OFF")
        self.auto_state.setStyleSheet(f"color:{GREEN if on else DIM};font-size:16px;font-weight:700")
        self.dot.setStyleSheet(f"color:{GREEN if on else DIM};font-size:16px")

    def set_opt_label(self):
        t = S.get("last_optimized") or "not yet"
        self.opt_lab.setText(f"Last optimized: {t}")

    def on_auto(self, on):
        S["auto_mode"] = bool(on); save_settings(S); self.set_auto_label()
        if on:
            self.pick_best()

    def derive_answers(self):
        """Answers to the four questions, read from the PC where possible, otherwise the last answers."""
        a = {"format": "gguf", "fit": "part", "job": "chat", "gpu": "nvidia"}
        a.update(S.get("last_answers") or {})
        h = self.hw or {}
        if h:
            a["gpu"] = "nvidia" if h.get("gpus") else ("other" if h.get("other_gpus") else "cpu")
            if not h.get("gpus"):
                a["fit"] = "none"
        cfg = S.get("config", {}).get(self.cur_id or "", {})
        path = (cfg.get("model") or "").strip()
        if path and os.path.exists(path):
            low = path.lower()
            if os.path.isfile(path):
                a["format"] = "onnx" if low.endswith(".onnx") else "gguf"
            elif any(f.lower().endswith(".gguf") for f in os.listdir(path)):
                a["format"] = "gguf"
            else:
                a["format"] = "hf"
            gb = sysinfo.model_size_gb(path); vt = (h.get("vram_total") or 0)
            if h.get("gpus") and gb:
                a["fit"] = "fits" if gb <= vt * 0.9 else ("part" if gb <= vt * 2.5 else "huge")
        return a

    def pick_best(self):
        self.apply_answers(self.derive_answers())

    def run_auto(self):
        dlg = AutoDialog(self, self.derive_answers())
        if not dlg.exec():
            return
        self.apply_answers(dlg.answers)

    def apply_answers(self, a):
        S["last_answers"] = a; save_settings(S)
        res = choose_engine(a)
        if not res:
            QMessageBox.information(self, "Auto mode", "No engine fits those answers."); return
        best = res[0][1]
        S["recommended"] = best; S["last_optimized"] = datetime.datetime.now().strftime("%b %d, %I:%M %p")
        self.use_selected(best, auto=True); self.set_opt_label()
        for i, e in enumerate(ENGINES):
            if e["id"] == best:
                self.listw.setCurrentRow(i); break
        log.info("auto answers %s -> %s", a, best)
        txt = ["<h2>Auto mode answers</h2>"]
        for key, q, opts in QUESTIONS:
            txt.append(f"<p><b>{q}</b><br>{dict(opts)[a[key]]}</p>")
        txt.append(f"<h2>Choice: {BY_ID[best]['name']}</h2><p>Because it:</p><ul>")
        for r in dict.fromkeys(res[0][2]):
            txt.append(f"<li>{r}</li>")
        txt.append("</ul><p><b>Runners up</b></p><ul>")
        for _, i, why in res[1:4]:
            txt.append(f"<li>{BY_ID[i]['name']}: {'; '.join(dict.fromkeys(why))}</li>")
        txt.append("</ul>")
        html = "".join(txt)
        self.view.setHtml(html); self.ra.load(re.sub(r"<[^>]+>", ". ", html))
        self.tabs.setCurrentIndex(1)

    def optimize(self):
        if self.cur_id:
            S.get("config", {}).pop(self.cur_id, None)
        S["last_optimized"] = datetime.datetime.now().strftime("%b %d, %I:%M %p"); save_settings(S); self.set_opt_label()
        self.load_cfg(self.cur_id) if self.cur_id else None
        self._pick_after_hw = bool(S.get("auto_mode")); self.detect_hardware()

    def show_settings(self):
        if SettingsDialog(self).exec():
            self.bar.setVisible(S.get("read_aloud_buttons", True))
            self.apply_tips(); setup_logging(); self.bar.refresh(self.ra.state)

    def closeEvent(self, ev):
        self.ra.halt(); ev.ignore(); self.hide()
        log.info("window hidden to tray")


def main():
    sys.excepthook = crash_hook
    setup_logging(); log.info("start; python %s", sys.version.split()[0])
    app = QApplication(sys.argv); app.setApplicationName(APP); app.setStyleSheet(STYLE)
    app.setQuitOnLastWindowClosed(False)
    win = Hub()
    tray = QSystemTrayIcon(app_icon(), app)
    menu = QMenu()
    act_info = QAction("Active: ", menu); act_info.setEnabled(False)

    def refresh_tray():
        a = BY_ID.get(S.get("active"), {}).get("name", "none")
        tray.setToolTip(f"Engine Hub - active: {a}" + (" (auto)" if S.get("auto_mode") else ""))
        act_info.setText(f"Active: {a}")
    menu.addAction(act_info)
    openw = QAction("Open Engine Hub", menu)
    openw.triggered.connect(lambda: (win.show(), win.raise_(), win.activateWindow())); menu.addAction(openw)
    auto = QAction("Auto mode: ask me the questions", menu)
    auto.triggered.connect(lambda: (win.show(), win.run_auto())); menu.addAction(auto)
    menu.addSeparator()
    sub = menu.addMenu("Switch engine")
    for e in ENGINES:
        if e["runs"] == "info":
            continue
        a = QAction(e["name"], sub)
        a.triggered.connect(lambda _=False, i=e["id"]: win.use_selected(i)); sub.addAction(a)
    menu.addSeparator()
    logs = QAction("Open log folder", menu); logs.triggered.connect(lambda: os.startfile(LOGS)); menu.addAction(logs)
    q = QAction("Quit Engine Hub", menu); q.triggered.connect(lambda: (log.info("exit"), app.quit())); menu.addAction(q)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: (win.show(), win.raise_()) if r == QSystemTrayIcon.Trigger else None)
    win.tray_cb = refresh_tray; refresh_tray(); tray.show()
    if "--show" in sys.argv or "--shot" in sys.argv:
        win.show()
    if "--shot" in sys.argv:
        out = sys.argv[sys.argv.index("--shot") + 1]
        QTimer.singleShot(12000, lambda: (win.grab().save(out), app.quit()))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
