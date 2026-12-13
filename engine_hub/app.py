"""Engine Hub: tray program to pick and switch local LLM engines.
Run: pythonw app.py   (needs PySide6, see requirements.txt)
Never stops or touches other engines that are already running (for example Strata).
"""
import os, sys, re, json, time, logging, traceback, datetime
from logging.handlers import TimedRotatingFileHandler

from PySide6.QtCore import Qt, QSize, QRectF, QPointF, QTimer
from PySide6.QtGui import (QAction, QColor, QIcon, QPixmap, QPainter, QPainterPath, QPen,
                           QLinearGradient, QRadialGradient, QPolygonF, QFont, QBrush)
from PySide6.QtWidgets import (QApplication, QSystemTrayIcon, QMenu, QMainWindow, QWidget, QVBoxLayout,
                               QHBoxLayout, QListWidget, QListWidgetItem, QLabel, QPushButton, QTextBrowser,
                               QCheckBox, QComboBox, QMessageBox, QDialog)
from PySide6.QtTextToSpeech import QTextToSpeech

from catalog_a import ENGINES_A
from catalog_b import ENGINES_B
from catalog_c import ENGINES_C
from catalog_d import ENGINES_D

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

ACCENT = "#3fd0ff"; BG = "#0f1626"; CARD = "#18233a"; TEXT = "#e8f1ff"; DIM = "#9fb3d1"

DEFAULTS = {"read_aloud_buttons": True, "tooltips": True, "logs": True, "start_at_signin": False,
            "active": "strata", "auto_mode": False, "last_answers": {}}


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
QMainWindow, QWidget, QDialog {{ background:{BG}; color:{TEXT}; font-size:14px; }}
QListWidget {{ background:{CARD}; border:1px solid {ACCENT}; border-radius:10px; padding:4px; }}
QListWidget::item {{ padding:8px; border-radius:8px; }}
QListWidget::item:selected {{ background:#223a5e; }}
QPushButton {{ background:{CARD}; border:1px solid {ACCENT}; border-radius:8px; padding:8px 14px; color:{TEXT}; }}
QPushButton:disabled {{ color:#5b6b86; border-color:#2a3a55; }}
QPushButton:hover:!disabled {{ background:#223a5e; }}
QTextBrowser {{ background:{CARD}; border:1px solid #2a3a55; border-radius:10px; padding:10px; }}
QCheckBox {{ padding:4px; }}
QLabel#title {{ color:{ACCENT}; font-size:21px; font-weight:bold; }}
QComboBox {{ background:{CARD}; border:1px solid {ACCENT}; border-radius:8px; padding:6px; }}
QToolTip {{ background:{CARD}; color:{TEXT}; border:1px solid {ACCENT}; }}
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


class AutoDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("Auto mode questions"); self.resize(620, 480)
        self.answers = {}; self.boxes = {}
        v = QVBoxLayout(self)
        intro = QLabel("The same four questions every time. Your answers decide the engine.")
        intro.setWordWrap(True); v.addWidget(intro)
        last = S.get("last_answers", {})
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


class Hub(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Engine Hub"); self.setWindowIcon(app_icon()); self.resize(1100, 780)
        self.ra = ReadAloud(); self.tray_cb = None
        root = QWidget(); self.setCentralWidget(root)
        v = QVBoxLayout(root)
        pic = QLabel(); _lg = QPixmap(asset("logo.png")) if os.path.isfile(asset("logo.png")) else glossy_icon(148); pic.setPixmap(_lg.scaled(146, 146, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        pic.setAlignment(Qt.AlignCenter); v.addWidget(pic)
        t = GradientLabel("Engine Hub"); t.setObjectName("title"); v.addWidget(t)
        self.bar = ReadAloudBar(self.ra); v.addWidget(self.bar)
        self.bar.setVisible(S.get("read_aloud_buttons", True))
        top = QHBoxLayout(); v.addLayout(top)
        self.auto_cb = QCheckBox("Auto mode (pick the best engine for me)")
        self.auto_cb.setChecked(S.get("auto_mode", False)); self.auto_cb.toggled.connect(self.on_auto)
        self.auto_btn = QPushButton("Ask me the questions"); self.auto_btn.clicked.connect(self.run_auto)
        top.addWidget(self.auto_cb); top.addWidget(self.auto_btn); top.addStretch()
        self.opts = QPushButton("Settings"); self.opts.clicked.connect(self.show_settings); top.addWidget(self.opts)
        body = QHBoxLayout(); v.addLayout(body, 1)
        self.listw = QListWidget(); self.listw.setMinimumWidth(400); body.addWidget(self.listw)
        right = QVBoxLayout(); body.addLayout(right, 1)
        self.view = QTextBrowser(); right.addWidget(self.view, 1)
        row = QHBoxLayout(); right.addLayout(row)
        self.use_btn = QPushButton("Use this engine"); self.use_btn.clicked.connect(lambda: self.use_selected())
        self.open_btn = QPushButton("Open project page"); self.open_btn.clicked.connect(self.open_link)
        row.addWidget(self.use_btn); row.addWidget(self.open_btn)
        self.status = QLabel(""); v.addWidget(self.status)
        self.fill_list(); self.listw.currentRowChanged.connect(self.show_entry)
        self.apply_tips()
        for i, e in enumerate(ENGINES):
            if e["id"] == S.get("active"):
                self.listw.setCurrentRow(i); break
        else:
            self.listw.setCurrentRow(0)

    def fill_list(self):
        cur = self.listw.currentRow()
        self.listw.blockSignals(True); self.listw.clear()
        for e in ENGINES:
            sel = (e["id"] == S.get("active")) and e["runs"] != "info"
            mark = "\u25c9" if sel else ("\u25cb" if e["runs"] != "info" else "\u00b7")
            it = QListWidgetItem(f"{mark}  {e['name']}   ({engine_state(e)})")
            if e["runs"] == "info":
                it.setForeground(QColor(DIM))
            self.listw.addItem(it)
        self.listw.setCurrentRow(cur); self.listw.blockSignals(False)

    def apply_tips(self):
        on = S.get("tooltips", True)
        tips = {self.auto_cb: "When on, the Hub picks the engine from your answers and shows why.",
                self.auto_btn: "Answer four short questions. The Hub shows its choice and its reasons.",
                self.opts: "Read aloud, tooltips, logs and start at sign-in.",
                self.use_btn: "Make this the active engine. Other running engines are not stopped.",
                self.open_btn: "Open the project page in your browser.",
                self.listw: "\u25c9 is the active engine. Grey dots are read-only entries."}
        for w, tx in tips.items():
            w.setToolTip(tx if on else "")

    def current(self):
        r = self.listw.currentRow()
        return ENGINES[r] if 0 <= r < len(ENGINES) else None

    def show_entry(self, _=None):
        e = self.current()
        if not e:
            return
        self.view.setHtml(section_html(e)); self.ra.load(section_text(e))
        self.use_btn.setEnabled(e["runs"] != "info")
        self.open_btn.setEnabled(bool(e.get("link")))

    def use_selected(self, eid=None, auto=False):
        e = BY_ID[eid] if isinstance(eid, str) else self.current()
        if not e or e["runs"] == "info":
            return
        S["active"] = e["id"]; save_settings(S); write_active(e["id"], auto)
        log.info("active engine set to %s (auto=%s)", e["id"], auto)
        self.fill_list(); self.status.setText(f"Active engine: {e['name']}  ({engine_state(e)})")
        if self.tray_cb:
            self.tray_cb()

    def open_link(self):
        e = self.current()
        if e and e.get("link"):
            os.startfile(e["link"])

    def on_auto(self, on):
        S["auto_mode"] = on; save_settings(S)
        if on:
            self.run_auto()

    def run_auto(self):
        dlg = AutoDialog(self)
        if not dlg.exec():
            return
        a = dlg.answers; S["last_answers"] = a; save_settings(S)
        res = choose_engine(a)
        if not res:
            QMessageBox.information(self, "Auto mode", "No engine fits those answers."); return
        best = res[0][1]
        self.use_selected(best, auto=True)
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
        QTimer.singleShot(1500, lambda: (win.grab().save(out), app.quit()))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
