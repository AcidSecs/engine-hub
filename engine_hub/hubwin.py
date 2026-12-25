"""The Engine Hub window, menu bar and tray. Colours always come from core (C.*) so skins can change them."""
import os, sys, re, json, time, socket, datetime
import plat
from PySide6.QtCore import Qt, QSize, QTimer, QThread, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QSystemTrayIcon, QMenu, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                               QListWidget, QListWidgetItem, QLabel, QPushButton, QTextBrowser, QComboBox, QMessageBox,
                               QFrame, QGridLayout, QLineEdit, QFileDialog, QTabWidget, QProgressBar, QSpinBox,
                               QInputDialog, QScrollArea)

import core as C
from core import S, save_settings, log, ENGINES, BY_ID, engine_state, section_text, section_html, asset, glossy_icon, \
    hw_icon, Switch, TitleLabel, ReadAloud, ReadAloudBar, app_icon, setup_logging, crash_hook
import moe
import gpuusers
import installer, ready_engines, safety_windows, security_log
import publish, usewhere, clients
import connections
import look
from PySide6.QtGui import QFont
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QButtonGroup
import sysinfo, hwdetail, profiler, optimizer, executor, perf, launcher, skins, panels, dialogs, updater, autostart_guard
from optimizer import QUESTIONS, choose_engine

QUANTS = ["Q2_K", "Q3_K_M", "Q4_K_S", "Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "IQ4_XS", "FP8", "FP16", "BF16", "NVFP4", "MXFP4", "AWQ", "GPTQ"]
TAB_CFG, TAB_PLAN, TAB_WHY, TAB_PERF, TAB_ABOUT, TAB_MOE = range(6)


def fmt_ctx(k):
    return "1M" if k >= 1024 else f"{k}K"


class _ConnSig(QObject):
    done = Signal(str)


class HwWorker(QThread):
    done = Signal(object)

    def run(self):
        try:
            info = sysinfo.detect(C.ENGINE_ROOT)
            info["detail"] = hwdetail.collect(info.get("gpus") or [])
            self.done.emit(info)
        except Exception:
            log.exception("hardware detection failed"); self.done.emit({})


class LiveWorker(QThread):
    """Light refresh of free video memory and free RAM (no PowerShell)."""
    done = Signal(object)

    def run(self):
        try:
            g = sysinfo.detect_gpus(); tot, free = hwdetail.ram_now()
            self.done.emit({"gpus": g, "ram_total": tot, "ram_free": free})
        except Exception:
            self.done.emit(None)


class GpuWhoWorker(QThread):
    """Reads which programs hold video memory (hidden PowerShell, a few seconds, never blocks the window)."""
    done = Signal(object)

    def run(self):
        try:
            g = sysinfo.detect_gpus()
            self.done.emit({"gpus": g, "snap": gpuusers.snapshot(g)})
        except Exception:
            log.exception("gpu users failed"); self.done.emit(None)


class RunWorker(QThread):
    """Starts an engine and waits for it, or runs the speed test."""
    done = Signal(object)
    say = Signal(str)
    begun = Signal()

    def __init__(self, job, eid, cfg, hw, port, st=None):
        super().__init__(); self.job, self.eid, self.cfg, self.hw, self.port, self.st = job, eid, cfg, hw, port, st

    def run(self):
        try:
            if self.job == "start":
                st = launcher.start(self.eid, self.cfg, self.hw, self.port)
                self.begun.emit()
                ok = launcher.wait_ready(st, 1200 if st.get("service") else 300, longest=3 * 3600, say=self.say.emit)
                self.done.emit({"job": "start", "ok": ok, "st": st})
            else:
                r = launcher.speed_test(self.st)
                self.done.emit({"job": "test", "ok": True, "r": r})
        except Exception as e:
            self.done.emit({"job": self.job, "ok": False, "error": str(e)})


class InstWorker(QThread):
    """Installs one engine in the background with the Hub's own recipes."""
    done = Signal(object)
    say = Signal(str)

    def __init__(self, eid):
        super().__init__(); self.eid = eid

    def run(self):
        try:
            ok, msg = installer.install(self.eid, lambda t: self.say.emit(str(t)[-160:]))
        except Exception as ex:
            ok, msg = False, str(ex)
        self.done.emit({"id": self.eid, "ok": ok, "msg": msg})


class UpdWorker(QThread):
    """Checks engines for newer versions, or updates them one after the other."""
    done = Signal(object)
    say = Signal(str)

    def __init__(self, job, engines):
        super().__init__(); self.job, self.engines = job, engines

    def run(self):
        out = []
        try:
            for e in self.engines:
                if self.job == "check":
                    self.say.emit(f"Checking {e['name']} for updates...")
                    out.append(updater.check(e, C.ENGINE_ROOT))
                else:
                    self.say.emit(f"Updating {e['name']}...")
                    ok, msg = updater.update(e, C.ENGINE_ROOT, lambda t, e=e: self.say.emit(f"{e['name']}: {t}"))
                    out.append({"id": e["id"], "name": e["name"], "ok": ok, "msg": msg})
        except Exception as ex:
            log.exception("update worker failed"); out.append({"id": "", "name": "", "ok": False, "msg": str(ex)})
        self.done.emit({"job": self.job, "res": out})


class Hub(QMainWindow):
    def __init__(self):
        super().__init__()
        look.use_same_font_everywhere()
        self.setWindowTitle("Engine Hub"); self.setWindowIcon(app_icon()); self.setMinimumSize(820, 560); self.fit_to_screen()
        self.ra = ReadAloud(); self.tray_cb = None; self.hw = {}; self._loading = False
        self.worker = None; self.live = None; self.runner = None; self.cur_id = None; self._pick_after_hw = False
        self.upd_info = {}; self.updw = None
        self._explain_html = ""; self._why = ""; self._scores = {}; self._mem_base = 0.0; self.vis = []
        self.build_menu()
        self.build_ui()
        QTimer.singleShot(200, self.detect_hardware)
        QTimer.singleShot(2500, self.who_refresh)
        QTimer.singleShot(4000, self.guard_startup)
        QTimer.singleShot(6000, self.newest_engine_list)
        security_log.connect()
        self.timer = QTimer(self); self.timer.timeout.connect(self.live_refresh); self.timer.start(15000)
        if not S.get("welcomed") and "--nowelcome" not in sys.argv:
            QTimer.singleShot(1500, self.welcome)

    def newest_engine_list(self):
        """Fetches the public list of ready-made engines for new models in the background; new ones show up at the next start."""
        import threading, new_model_engines
        if QApplication.platformName() != "offscreen":
            threading.Thread(target=new_model_engines.refresh, daemon=True).start()

    # ------------------------------------------------------------------ menu bar
    def fit_to_screen(self):
        scr = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        w, h = (min(1400, scr.width() - 40), min(1020, scr.height() - 60)) if scr else (1400, 980)
        self.resize(max(w, 1000), max(h, 680))

    def act(self, menu, text, fn, shortcut=None, checkable=False, checked=False):
        a = QAction(text, self); a.setCheckable(checkable)
        if checkable:
            a.setChecked(checked)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if checkable:
            a.toggled.connect(fn)
        else:
            a.triggered.connect(lambda _=False: fn())
        menu.addAction(a); return a

    def build_menu(self):
        mb = self.menuBar(); mb.clear()
        f = mb.addMenu("&File")
        self.act(f, "Save profile for this model...", self.save_profile, "Ctrl+S")
        self.act(f, "Load a saved profile...", self.load_profile, "Ctrl+O")
        f.addSeparator()
        self.act(f, "Export my settings...", self.export_settings)
        self.act(f, "Import settings...", self.import_settings)
        f.addSeparator()
        self.act(f, "Settings...", self.show_settings, "Ctrl+,")
        self.act(f, "Quit Engine Hub", lambda: (log.info("exit"), QApplication.instance().quit()), "Ctrl+Q")
        v = mb.addMenu("&View")
        self.act(v, "Make text larger", lambda: self.set_zoom(S.get("zoom", 100) + 10), "Ctrl+=")
        self.act(v, "Make text smaller", lambda: self.set_zoom(S.get("zoom", 100) - 10), "Ctrl+-")
        self.act(v, "Normal text size", lambda: self.set_zoom(100), "Ctrl+0")
        v.addSeparator()
        sk = v.addMenu("Skin"); grp = QActionGroup(self); self.skin_acts = {}
        for n in skins.ORDER:
            a = QAction(n, self); a.setCheckable(True); a.setChecked(n == S.get("skin", skins.DEFAULT)); grp.addAction(a)
            a.setToolTip(skins.get(n)["note"]); a.triggered.connect(lambda _=False, name=n: self.change_skin(name))
            sk.addAction(a); self.skin_acts[n] = a
        v.addSeparator()
        self.m_leg = self.act(v, "Show colour legend and back ends", lambda on: self.set_flag("show_legend", on), checkable=True, checked=S.get("show_legend", True))
        self.m_help = self.act(v, "Plain help under each setting", lambda on: self.set_flag("beginner_help", on), checkable=True, checked=S.get("beginner_help", True))
        self.m_tips = self.act(v, "Tooltips", lambda on: self.set_flag("tooltips", on), checkable=True, checked=S.get("tooltips", True))
        self.m_info = self.act(v, "Show information-only engines", lambda on: self.set_flag("show_info_engines", on), checkable=True, checked=S.get("show_info_engines", True))
        t = mb.addMenu("&Tools")
        self.m_auto = self.act(t, "Auto Mode (pick the best engine)", lambda on: self.auto_btn.setChecked(on), "Ctrl+A", checkable=True, checked=S.get("auto_mode", False))
        self.act(t, "Ask me the questions...", self.run_auto)
        self.act(t, "Open Studio (chat, code, 3D)", self.open_studio, "Ctrl+Shift+S")
        self.act(t, "Agent tools: harnesses, skills, hooks, connectors, plugins...", self.open_agent_tools, "Ctrl+G")
        self.act(t, "Optimize for my system", self.optimize)
        self.act(t, "Read my hardware again", self.detect_hardware, "F5")
        t.addSeparator()
        self.act(t, "Check this setup", self.check_setup, "Ctrl+K")
        self.act(t, "Start the selected engine", self.start_engine)
        self.act(t, "Stop the engine the Hub started", self.stop_engine)
        t.addSeparator()
        self.act(t, "Check engines for updates", self.check_updates)
        self.act(t, "Update the selected engine", self.update_selected)
        self.act(t, "Update all engines", self.update_all)
        self.m_guard = self.act(t, "Keep engines from starting with Windows (they start only here)", self.guard_toggled, checkable=True,
                                checked=S.get("keep_engines_off_startup", True))
        self.act(t, "Security log...", lambda: safety_windows.SecurityLogDialog(self).exec())
        t.addSeparator()
        self.act(t, "Open the engine folder", lambda: plat.open_path(C.ENGINE_ROOT) if os.path.isdir(C.ENGINE_ROOT) else None)
        self.act(t, "Open the log folder", lambda: plat.open_path(C.LOGS))
        h = mb.addMenu("&Help")
        self.act(h, "Welcome steps", self.welcome)
        self.act(h, "About the selected engine", lambda: self.tabs.setCurrentIndex(TAB_ABOUT))
        h.addSeparator()
        self.act(h, "Send feedback...", lambda: dialogs.open_mail("Engine Hub feedback", "", C.FEEDBACK_EMAIL))
        self.act(h, "Get support...", lambda: dialogs.open_mail("Engine Hub support"))
        self.act(h, "Report a problem...", lambda: dialogs.open_mail("Engine Hub problem report", "What went wrong:\n\n" + dialogs.system_text(self.hw)))
        self.act(h, "Project page on GitHub", lambda: plat.open_path(C.REPO_URL))
        h.addSeparator()
        self.act(h, "Credits and licences", lambda: safety_windows.CreditsDialog(self).exec())
        self.act(h, "About Engine Hub", self.about)

    # ------------------------------------------------------------------ building the window
    def build_ui(self):
        z = S.get("zoom", 100) / 100.0
        root = QWidget(); root.setObjectName("root")
        page = QScrollArea(); page.setObjectName("page"); page.setWidgetResizable(True); page.setFrameShape(QFrame.NoFrame)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded); page.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)   # bars only when the window is too small
        page.setWidget(root); self.setCentralWidget(page)       # small windows scroll instead of squeezing the contents
        v = QVBoxLayout(root); v.setContentsMargins(22, 10, 22, 34); v.setSpacing(10)
        v.addLayout(self.build_header(z))
        v.addLayout(self.build_buttons())
        v.addLayout(self.build_connections())
        body = QHBoxLayout(); body.setSpacing(14); v.addLayout(body, 1)
        body.addWidget(self.build_left(), 4); body.addWidget(self.build_right(), 7)
        v.addWidget(self.build_status_bar())
        self.listw.currentRowChanged.connect(self.show_entry)
        self.listw.itemDoubleClicked.connect(lambda _it: self.use_selected())
        self.fill_list()
        for i, e in enumerate(self.vis):
            if e["id"] == S.get("active"):
                self.listw.setCurrentRow(i); break
        else:
            self.listw.setCurrentRow(0)
        self.show_entry(); self.apply_tips(); self.set_auto_label()
        if self.hw:
            self.on_hw(self.hw, rebuild=True)
        self.apply_zoom()

    def build_header(self, z):
        h = QHBoxLayout(); h.setSpacing(18)
        left = QVBoxLayout(); left.setSpacing(4); left.setContentsMargins(0, 0, 0, 0)
        pic = QLabel(); pic.setProperty("noglow", True)
        src = asset("logo.png") if os.path.isfile(asset("logo.png")) else asset("icon.png")
        pm = QPixmap(src) if os.path.isfile(src) else glossy_icon(256)
        pic.setPixmap(pm.scaled(int(150 * z), int(150 * z), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        pic.setAlignment(Qt.AlignCenter)
        left.addWidget(pic, 0, Qt.AlignHCenter)
        left.addWidget(TitleLabel(int(44 * z)), 0, Qt.AlignHCenter)
        sub = QLabel("UNIVERSAL LOCAL AI ENGINE MANAGER"); sub.setAlignment(Qt.AlignCenter)
        sf = sub.font(); sf.setLetterSpacing(QFont.AbsoluteSpacing, 2); sub.setFont(sf)
        sub.setStyleSheet("font-size:15px;font-weight:600")
        tag = QLabel("The right engine. The best configuration. Automatically."); tag.setAlignment(Qt.AlignCenter)
        tag.setStyleSheet("font-size:13px")
        left.addWidget(sub); left.addWidget(tag)
        lw = QWidget(); lw.setLayout(left); lw.setFixedWidth(int(470 * z))
        h.addWidget(lw, 0)
        h.addWidget(self.build_hw_card(), 1)
        return h

    def stat_wrap(self, kind, title, widget):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(8, 2, 8, 2); h.setSpacing(10)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 46, C.ACCENT)); ic.setFixedSize(48, 48); h.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout(); col.setSpacing(2)
        t = QLabel(title); t.setStyleSheet(f"color:{C.DIM};font-size:12px")
        col.addWidget(t); col.addWidget(widget); col.addStretch(); h.addLayout(col, 1)
        return w

    def build_hw_card(self):
        card = look.Plate(S.get("skin"), skins.is_light(S.get("skin"))); card.setMinimumWidth(700)
        v = QVBoxLayout(card); v.setContentsMargins(16, 10, 16, 10); v.setSpacing(6)
        top = QHBoxLayout()
        self.dot = QLabel("●"); self.dot.setStyleSheet(f"color:{C.GREEN};font-size:16px")
        self.auto_state = QLabel("AUTO MODE: OFF"); self.auto_state.setStyleSheet(f"color:{C.GREEN};font-size:16px;font-weight:700")
        self.opt_btn = QPushButton("✦  Optimize for My System"); self.opt_btn.setObjectName("primary"); self.opt_btn.clicked.connect(self.optimize)
        self.auto_pick = QLabel(""); self.auto_pick.setStyleSheet(f"color:{C.TEXT};background:{C.SEL};border-radius:10px;padding:3px 12px")
        self.auto_pick.setVisible(False)
        top.addWidget(self.dot); top.addWidget(self.auto_state); top.addWidget(self.auto_pick); top.addStretch(); top.addWidget(self.opt_btn)
        v.addLayout(top)
        row = QHBoxLayout(); row.setSpacing(0)
        self.gpu_list = panels.GpuNumbered("gpu"); self.vram_list = panels.GpuNumbered("vram")
        self.cpu_val = QLabel("Detecting..."); self.cpu_val.setWordWrap(True); self.cpu_val.setTextFormat(Qt.RichText)
        self.os_val = QLabel("Detecting..."); self.os_val.setWordWrap(True); self.os_val.setStyleSheet("font-size:14px;font-weight:600")
        blocks = ((self.stat_wrap("gpu", "GPUs", self.gpu_list), 4), (self.stat_wrap("vram", "VRAM per GPU", self.vram_list), 3),
                  (self.stat_wrap("cpu", "CPU", self.cpu_val), 4), (self.stat_wrap("os", "OS / Runtime", self.os_val), 3))
        for i, (w, st) in enumerate(blocks):
            if i:
                sep = QFrame(); sep.setFrameShape(QFrame.VLine); sep.setStyleSheet(f"color:{C.LINE}"); row.addWidget(sep)
            row.addWidget(w, st)
        v.addLayout(row)
        self.chip_row = QWidget(); cr = QHBoxLayout(self.chip_row); cr.setContentsMargins(0, 2, 0, 0)
        self.accel = panels.AccelChips(); self.legend = panels.Legend()
        cr.addWidget(self.accel, 3); cr.addWidget(self.legend, 3)
        self.chip_row.setVisible(S.get("show_legend", True)); v.addWidget(self.chip_row)
        self.gpu_who = QLabel("Reading which programs use the video memory..."); self.gpu_who.setWordWrap(True)
        self.gpu_who.setTextFormat(Qt.RichText); self.gpu_who.setToolTip(
            "Which program holds the video memory on each card right now, which model it loaded, its context size "
            "and how much memory it uses. It also sees engines the Hub did not start.")
        self.gpu_who.setStyleSheet("font-size:13px")
        if not hasattr(self, "gpu_snap"):   # the card is rebuilt on skin change: keep the running reader and its last answer
            self.gpu_snap = []; self.gpu_who_worker = None
        elif getattr(self, "_who_html", ""):
            self.gpu_who.setText(self._who_html)
        self.gpu_who.setVisible(False); v.addWidget(self.gpu_who)
        return card

    def build_buttons(self):
        r = QHBoxLayout(); r.setSpacing(12)
        self.auto_btn = QPushButton("✦  Auto Mode (Pick Best Engine)"); self.auto_btn.setCheckable(True)
        self.auto_btn.setChecked(S.get("auto_mode", False)); self.auto_btn.toggled.connect(self.on_auto)
        self.ask_btn = QPushButton("?  Ask Me the Questions"); self.ask_btn.clicked.connect(self.run_auto)
        self.opts = QPushButton("⚙  Settings"); self.opts.clicked.connect(self.show_settings)
        self.z_out = QPushButton("A−"); self.z_out.setObjectName("zoom"); self.z_out.clicked.connect(lambda: self.set_zoom(S.get("zoom", 100) - 10))
        self.z_in = QPushButton("A+"); self.z_in.setObjectName("zoom"); self.z_in.clicked.connect(lambda: self.set_zoom(S.get("zoom", 100) + 10))
        self.z_box = QSpinBox(); self.z_box.setRange(70, 200); self.z_box.setSingleStep(10); self.z_box.setSuffix(" %")
        self.z_box.setValue(int(S.get("zoom", 100))); self.z_box.setFixedWidth(104); self.z_box.setAlignment(Qt.AlignCenter)
        self.z_box.editingFinished.connect(lambda: self.set_zoom(self.z_box.value()))
        for b in (self.auto_btn, self.ask_btn, self.opts, self.z_out, self.z_in):
            b.setMinimumHeight(46)
        self.z_box.setMinimumHeight(46)
        r.addWidget(self.auto_btn); r.addWidget(self.ask_btn); r.addStretch()
        r.addWidget(self.z_out); r.addWidget(self.z_box); r.addWidget(self.z_in); r.addSpacing(10); r.addWidget(self.opts)
        return r


    # ---- connections row: Studio, Model Lab switch, ComfyUI switch
    def make_seg(self, items, handler):
        """Two or three joined buttons where exactly one is on. items = [(text, value, tip)]."""
        fr = QFrame(); fr.setObjectName("seg"); h = QHBoxLayout(fr); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        fr.setStyleSheet(f"QFrame#seg{{border:1px solid {C.LINE};border-radius:10px}}"
                         f"QFrame#seg QPushButton{{border:0;border-radius:0;padding:6px 18px;background:transparent}}"
                         f"QFrame#seg QPushButton:checked{{background:{C.PURPLE};color:#ffffff}}"
                         f"QFrame#seg QPushButton:disabled{{color:{C.DIM}}}")
        grp = QButtonGroup(fr); grp.setExclusive(True); btns = []
        for i, (text, val, tip) in enumerate(items):
            b = QPushButton(text); b.setCheckable(True); b.setMinimumHeight(40); b.setProperty("val", val); b.setProperty("tip", tip)
            grp.addButton(b); h.addWidget(b); btns.append(b)
            b.clicked.connect(lambda _=False, bb=b: handler(bb.property("val")))
        return fr, btns

    def build_connections(self):
        r = QHBoxLayout(); r.setSpacing(12)
        self.studio_btn = QPushButton("\u25A3  Studio: Chat, Code, 3D"); self.studio_btn.setObjectName("primary"); self.studio_btn.setMinimumHeight(46)
        self.studio_btn.clicked.connect(self.open_studio)
        lab_l = QLabel("Model Lab:"); lab_l.setStyleSheet(f"color:{C.DIM}")
        self.lab_seg, self.lab_btns = self.make_seg([("Use with Engine Hub", True, "Model Lab Recursive Learning uses the model that Engine Hub is running."),
                                                     ("Do not use with Engine Hub", False, "Model Lab Recursive Learning uses its own model server, as before.")], self.on_lab_seg)
        cf_l = QLabel("ComfyUI:"); cf_l.setStyleSheet(f"color:{C.DIM}")
        self.cf_seg, self.cf_btns = self.make_seg([("No ComfyUI", "none", "Engine Hub does not start or touch ComfyUI."),
                                                   ("Automated ComfyUI", "automated", "Starts ComfyUI and the Automated ComfyUI helper, hidden."),
                                                   ("Regular ComfyUI", "regular", "Starts the regular ComfyUI, hidden.")], self.on_cf_seg)
        self.conn_note = QLabel(""); self.conn_note.setWordWrap(True); self.conn_note.setStyleSheet(f"color:{C.DIM};font-size:12px")
        r1 = QHBoxLayout(); r1.setSpacing(12); r2 = QHBoxLayout(); r2.setSpacing(12)
        r1.addWidget(self.studio_btn); r1.addSpacing(8); r1.addWidget(lab_l); r1.addWidget(self.lab_seg); r1.addStretch()
        r2.addWidget(cf_l); r2.addWidget(self.cf_seg); r2.addSpacing(8); r2.addWidget(self.conn_note, 1)
        col = QVBoxLayout(); col.setSpacing(8); col.addLayout(r1); col.addLayout(r2); r.addLayout(col, 1)
        for w in (lab_l, self.lab_seg):      # only on a computer that has the program
            w.setVisible(connections.lab_installed())
        cs = connections.comfy_state()
        for w in (cf_l, self.cf_seg, self.conn_note):
            w.setVisible(bool(cs["comfy_installed"] or cs["auto_installed"]))
        self.conn_busy = False
        self.conn_sig = _ConnSig(); self.conn_sig.done.connect(self.on_conn_done)
        self.conn_timer = QTimer(self); self.conn_timer.timeout.connect(self.sync_connections); self.conn_timer.start(4000)
        self.sync_connections()
        return r

    def sync_connections(self):
        if self.conn_busy:
            return
        inst = connections.lab_installed(); use = connections.lab_source() == "engine_hub"; mode = connections.comfy_mode()
        for b in self.lab_btns:
            b.setEnabled(inst); b.setChecked(inst and bool(b.property("val")) == use)
        for b in self.cf_btns:
            b.setChecked(b.property("val") == mode)

    def run_conn(self, fn, *a):
        import threading
        self.conn_busy = True; self.conn_note.setText("Working...")
        for b in self.lab_btns + self.cf_btns:
            b.setEnabled(False)

        def go():
            try:
                msg = fn(*a)
            except Exception as ex:
                msg = "That did not work: %s" % ex
            self.conn_sig.done.emit(str(msg))
        threading.Thread(target=go, daemon=True).start()

    def on_conn_done(self, msg):
        self.conn_busy = False; self.conn_note.setText(msg)
        for b in self.cf_btns:
            b.setEnabled(True)
        for b in self.lab_btns:
            b.setEnabled(connections.lab_installed())
        self.sync_connections()

    def on_lab_seg(self, use_hub):
        self.run_conn(connections.set_lab_use_hub, bool(use_hub))

    def on_cf_seg(self, mode):
        self.run_conn(connections.set_comfy_mode, mode)

    def open_agent_tools(self):
        import harnesswin
        dlg = harnesswin.AgentToolsDialog(self); dlg.exec()

    def open_studio(self):
        import studiowin
        if getattr(self, "studio", None) is None:
            self.studio = studiowin.StudioWindow()
        self.studio.show_studio()

    def build_left(self):
        card = look.Plate(S.get("skin"), skins.is_light(S.get("skin"))); card.setMinimumWidth(300)
        v = QVBoxLayout(card); v.setContentsMargins(14, 12, 14, 12); v.setSpacing(8)
        top = QHBoxLayout()
        t = QLabel("Available Engines"); t.setStyleSheet("font-size:18px;font-weight:600")
        self.info_lab = QLabel("ⓘ"); self.info_lab.setStyleSheet(f"color:{C.DIM};font-size:18px")
        top.addWidget(t); top.addStretch(); top.addWidget(self.info_lab)
        v.addLayout(top)
        self.listw = QListWidget(); self.listw.setMinimumHeight(220); v.addWidget(self.listw, 1)
        tip = QFrame(); tip.setObjectName("tip"); th = QHBoxLayout(tip); th.setContentsMargins(12, 10, 12, 10)
        bulb = QLabel("✦"); bulb.setStyleSheet("color:#ffd45c;font-size:22px"); th.addWidget(bulb, 0, Qt.AlignTop)
        tx = QLabel(f"<span style='color:{C.ACCENT}'>Auto Mode analyzes</span> your model, hardware, VRAM and runtime "
                    "to select the best engine, context window and configuration automatically.")
        tx.setWordWrap(True); th.addWidget(tx, 1)
        v.addWidget(tip)
        return card

    def cell(self, kind, label, widget, hint=""):
        f = QFrame(); f.setObjectName("cell")
        outer = QVBoxLayout(f); outer.setContentsMargins(10, 6, 10, 6); outer.setSpacing(2)
        h = QHBoxLayout(); h.setSpacing(8); outer.addLayout(h)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 24, C.ACCENT)); ic.setFixedWidth(26)
        lb = QLabel(label); lb.setFixedWidth(142)
        h.addWidget(ic); h.addWidget(lb); h.addWidget(widget, 1)
        if hint:
            hl = QLabel(hint); hl.setWordWrap(True); hl.setStyleSheet(f"color:{C.DIM};font-size:11px")
            hl.setVisible(S.get("beginner_help", True)); self.hints.append(hl); outer.addWidget(hl)
        return f

    def combo(self, items):
        cb = QComboBox(); cb.setMinimumHeight(32)
        for text, data in items:
            cb.addItem(text, data)
        cb.currentIndexChanged.connect(self.on_cfg_changed)
        return cb

    def toggle_card(self, title, kind):
        f = QFrame(); f.setObjectName("toggle"); h = QHBoxLayout(f); h.setContentsMargins(14, 10, 14, 10); h.setSpacing(12)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 40, C.PURPLE)); h.addWidget(ic)
        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel(title); t.setStyleSheet("font-size:15px;font-weight:600")
        sub = QLabel("Detecting hardware..."); sub.setStyleSheet(f"color:{C.DIM};font-size:12px"); sub.setWordWrap(True)
        col.addWidget(t); col.addWidget(sub); h.addLayout(col, 1)
        sw = Switch(); h.addWidget(sw)
        return f, sw, sub

    def build_right(self):
        self.hints = []; self.bars = []
        card = look.Plate(S.get("skin"), skins.is_light(S.get("skin")))
        v = QVBoxLayout(card); v.setContentsMargins(16, 12, 16, 12); v.setSpacing(8)
        head = QHBoxLayout(); head.setSpacing(10)
        self.name_lab = QLabel(""); self.name_lab.setStyleSheet("font-size:24px;font-weight:700")
        self.pill = QLabel(""); self.pill.setStyleSheet(f"color:{C.GREEN};background:{C.INNER};border-radius:10px;padding:3px 12px")
        self.run_btn = QPushButton("▶  Start"); self.run_btn.clicked.connect(self.toggle_engine)
        self.upd_btn = QPushButton("\u27f3  Update"); self.upd_btn.clicked.connect(self.update_selected); self.upd_btn.setVisible(False)
        self.inst_btn = QPushButton("\u2b07  Install"); self.inst_btn.clicked.connect(self.install_selected); self.inst_btn.setVisible(False); self.instw = None
        self.use_btn = QPushButton("Use this engine"); self.use_btn.setObjectName("primary"); self.use_btn.clicked.connect(lambda: self.use_selected())
        self.open_btn = QPushButton("Project page"); self.open_btn.clicked.connect(self.open_link)
        self.name_lab.setMinimumWidth(1); self.pill.setMinimumWidth(1)
        head.addWidget(self.name_lab); head.addWidget(self.pill); head.addStretch()
        head.addWidget(self.inst_btn); head.addWidget(self.upd_btn); head.addWidget(self.run_btn); head.addWidget(self.use_btn); head.addWidget(self.open_btn)
        v.addLayout(head)
        self.short_lab = QLabel(""); self.short_lab.setWordWrap(True); self.short_lab.setStyleSheet(f"color:{C.DIM};font-size:14px")
        v.addWidget(self.short_lab)
        self.tabs = QTabWidget(); self.tabs.setMinimumHeight(int(340 * S.get("zoom", 100) / 100.0)); v.addWidget(self.tabs, 1)

        # ---- configuration
        self.cfg_tab = QWidget(); cv = QVBoxLayout(self.cfg_tab); cv.setContentsMargins(0, 8, 0, 0); cv.setSpacing(8)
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
        grid.addWidget(self.cell("box", "Model", mw, "The model file or folder you downloaded. The Hub reads its size and name."), 1, 0, 1, 2)
        grid.addWidget(self.cell("vram", "Quantization", self.quant_cb, "How compressed the model is. Lower numbers need less memory and are a little less exact."), 2, 0)
        grid.addWidget(self.cell("gauge", "Context Window", self.ctx_cb, "How much text the model can keep in mind at once. Bigger needs more memory."), 2, 1)
        row = QHBoxLayout(); cv.addLayout(row)
        self.adv_btn = QPushButton(); self.adv_btn.setObjectName("small"); self.adv_btn.setCheckable(True)
        self.chk_btn = QPushButton("✓  Check this setup"); self.chk_btn.setObjectName("small"); self.chk_btn.clicked.connect(self.check_setup)
        self.sv_btn = QPushButton("Save profile for this model"); self.sv_btn.setObjectName("small"); self.sv_btn.clicked.connect(self.save_profile)
        row.addWidget(self.adv_btn); row.addStretch(); row.addWidget(self.chk_btn); row.addWidget(self.sv_btn)
        self.adv_box = QWidget(); av = QVBoxLayout(self.adv_box); av.setContentsMargins(0, 0, 0, 0); av.setSpacing(8)
        g2 = QGridLayout(); g2.setHorizontalSpacing(10); g2.setVerticalSpacing(8); av.addLayout(g2)
        g2.addWidget(self.cell("gpu", "GPU Layers", self.layers_cb, "How much of the model lives on the graphics cards. More is usually faster."), 0, 0)
        g2.addWidget(self.cell("layers", "Batch Size", self.batch_cb, "How many words are processed together. Bigger can be faster but uses more memory."), 0, 1)
        g2.addWidget(self.cell("cpu", "MTP", self.mtp_cb, "A helper some models carry that lets them write several words at once."), 1, 0)
        g2.addWidget(self.cell("ram", "Threads / Workers", self.threads_cb, "How many processor cores the engine may use."), 1, 1)
        trow = QHBoxLayout(); trow.setSpacing(12); av.addLayout(trow)
        tf, self.tp_sw, self.tp_lab = self.toggle_card("Tensor Parallelism", "gpu")
        pf, self.pp_sw, self.pp_lab = self.toggle_card("Pipeline Parallelism", "layers")
        self.tp_sw.toggled.connect(lambda on: self.on_parallel("tp", on))
        self.pp_sw.toggled.connect(lambda on: self.on_parallel("pp", on))
        trow.addWidget(tf); trow.addWidget(pf)
        note = QLabel("The Hub passes your choice to engines it can start (llama.cpp today). For the others it records it. "
                      "The Windows GPU-linking tool is planned.")
        note.setWordWrap(True); note.setStyleSheet(f"color:{C.DIM};font-size:12px"); av.addWidget(note)
        cv.addWidget(self.adv_box)
        self.adv_btn.setChecked(bool(S.get("adv_open", False))); self.on_adv(self.adv_btn.isChecked())
        self.adv_btn.toggled.connect(self.on_adv)
        cv.addStretch()
        cfg_scroll = QScrollArea(); cfg_scroll.setWidgetResizable(True); cfg_scroll.setFrameShape(QFrame.NoFrame)
        cfg_scroll.setStyleSheet("QScrollArea{background:transparent;border:none}"); cfg_scroll.viewport().setAutoFillBackground(False)
        self.cfg_tab.setAutoFillBackground(False); cfg_scroll.setWidget(self.cfg_tab)
        self.tabs.addTab(cfg_scroll, "Configuration")

        # ---- memory plan
        pt = QWidget(); pv = QVBoxLayout(pt); pv.setContentsMargins(0, 8, 0, 0); pv.setSpacing(8)
        self.plan_sum = QLabel(""); self.plan_sum.setWordWrap(True); self.plan_sum.setTextFormat(Qt.RichText)
        pv.addWidget(self.plan_sum)
        self.budget = panels.Budget(); sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); sc.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(self.budget); pv.addWidget(sc, 1)
        self.plan_note = QLabel(""); self.plan_note.setWordWrap(True); self.plan_note.setStyleSheet(f"color:{C.DIM};font-size:12px")
        pv.addWidget(self.plan_note)
        self.tabs.addTab(pt, "Memory plan")

        # ---- why this choice
        wt = QWidget(); wv = QVBoxLayout(wt); wv.setContentsMargins(0, 6, 0, 0); wv.setSpacing(8)
        b = ReadAloudBar(self.ra); b.setVisible(S.get("read_aloud_buttons", True)); self.bars.append(b); wv.addWidget(b)
        self.why_head = QLabel(""); self.why_head.setWordWrap(True); self.why_head.setTextFormat(Qt.RichText); wv.addWidget(self.why_head)
        self.f_engine = panels.Fold("Why this engine was selected"); self.f_quant = panels.Fold("Why this quantization")
        self.f_ctx = panels.Fold("How the context window was calculated")
        for fo in (self.f_engine, self.f_quant, self.f_ctx):
            wv.addWidget(fo)
        wv.addStretch()
        self.tabs.addTab(wt, "Why this choice")

        # ---- performance
        ft = QWidget(); fv = QVBoxLayout(ft); fv.setContentsMargins(0, 8, 0, 0); fv.setSpacing(8)
        tiles = QHBoxLayout(); fv.addLayout(tiles)
        self.t_est = QLabel(); self.t_meas = QLabel(); self.t_diff = QLabel()
        for lab in (self.t_est, self.t_meas, self.t_diff):
            lab.setTextFormat(Qt.RichText); lab.setWordWrap(True)
            fr = QFrame(); fr.setObjectName("cell"); fl = QVBoxLayout(fr); fl.setContentsMargins(12, 8, 12, 8); fl.addWidget(lab); tiles.addWidget(fr, 1)
        form = QHBoxLayout(); fv.addLayout(form)
        self.test_btn = QPushButton("Run speed test"); self.test_btn.setObjectName("small"); self.test_btn.clicked.connect(self.run_test)
        self.m_tok = QLineEdit(); self.m_tok.setPlaceholderText("tokens per second"); self.m_lat = QLineEdit(); self.m_lat.setPlaceholderText("first-word delay (ms)")
        self.m_mem = QLineEdit(); self.m_mem.setPlaceholderText("video memory used (GB)")
        memb = QPushButton("Read memory now"); memb.setObjectName("small"); memb.clicked.connect(self.read_mem_now)
        saveb = QPushButton("Save"); saveb.setObjectName("small"); saveb.clicked.connect(self.save_manual)
        self.use_btn = QPushButton("Use this model..."); self.use_btn.setObjectName("small"); self.use_btn.clicked.connect(lambda: self.ask_where())
        self.use_btn.setToolTip("Choose where to use the running model: your browser, another program, or just keep it running." if S.get("tooltips", True) else "")
        for w in (self.test_btn, self.use_btn, self.m_tok, self.m_lat, self.m_mem, memb, saveb):
            form.addWidget(w)
        self.perf_view = QTextBrowser(); fv.addWidget(self.perf_view, 1)
        self.tabs.addTab(ft, "Performance")

        # ---- about the engine
        ex = QWidget(); ev = QVBoxLayout(ex); ev.setContentsMargins(0, 6, 0, 0)
        b2 = ReadAloudBar(self.ra); b2.setVisible(S.get("read_aloud_buttons", True)); self.bars.append(b2); ev.addWidget(b2)
        self.view = QTextBrowser(); ev.addWidget(self.view, 1)
        self.tabs.addTab(ex, "About this engine")

        # ---- mixture of experts (grayed out unless the chosen model is one)
        mt = QWidget(); mv = QVBoxLayout(mt); mv.setContentsMargins(0, 6, 0, 0); mv.setSpacing(6)
        mb2 = ReadAloudBar(self.ra); mb2.setVisible(S.get("read_aloud_buttons", True)); self.bars.append(mb2); mv.addWidget(mb2)
        self.moe_view = QTextBrowser(); mv.addWidget(self.moe_view, 1)
        self.tabs.addTab(mt, "MoE")
        self.tabs.setTabEnabled(TAB_MOE, False)
        self.ra.on_change = lambda st: [x.refresh(st) for x in self.bars]
        self.tabs.currentChanged.connect(self.on_tab)

        # ---- bottom strip
        strip = QFrame(); strip.setObjectName("cell"); sh = QHBoxLayout(strip); sh.setContentsMargins(12, 8, 12, 8); sh.setSpacing(0)
        self.s_vram, self.vbar = self.bar_cell(sh, "VRAM (free now)", first=True)
        self.s_ram, self.rbar = self.bar_cell(sh, "System RAM (free now)")
        self.s_disk = self.strip_cell(sh, "disk", "Engine storage")
        self.s_speed = self.strip_cell(sh, "gauge", "Measured speed")
        v.addWidget(strip)
        self.dimms = panels.Dimms(); v.addWidget(self.dimms)
        panels.shrinkable(strip)
        return card

    def bar_cell(self, row, title, first=False):
        if not first:
            sep = QFrame(); sep.setFrameShape(QFrame.VLine); sep.setStyleSheet(f"color:{C.LINE}"); row.addWidget(sep)
        w = QWidget(); vl = QVBoxLayout(w); vl.setContentsMargins(10, 0, 12, 0); vl.setSpacing(2)
        t = QLabel(title); t.setStyleSheet(f"color:{C.DIM};font-size:12px")
        val = QLabel("..."); val.setStyleSheet("font-size:15px;font-weight:600")
        bar = QProgressBar(); bar.setRange(0, 1000); bar.setTextVisible(False); bar.setFixedHeight(8)
        vl.addWidget(t); vl.addWidget(val); vl.addWidget(bar); row.addWidget(w, 4)
        return val, bar

    def strip_cell(self, row, kind, title):
        sep = QFrame(); sep.setFrameShape(QFrame.VLine); sep.setStyleSheet(f"color:{C.LINE}"); row.addWidget(sep)
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(12, 0, 8, 0); h.setSpacing(8)
        ic = QLabel(); ic.setPixmap(hw_icon(kind, 26, C.ACCENT)); h.addWidget(ic)
        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel(title); t.setStyleSheet(f"color:{C.DIM};font-size:12px")
        val = QLabel("..."); val.setWordWrap(True); val.setStyleSheet("font-size:14px;font-weight:600")
        col.addWidget(t); col.addWidget(val); h.addLayout(col, 1)
        row.addWidget(w, 3)
        return val

    def build_status_bar(self):
        bar = QFrame(); bar.setObjectName("bar"); h = QHBoxLayout(bar); h.setContentsMargins(4, 6, 4, 14); h.setSpacing(14); bar.setMinimumHeight(44)
        d = QLabel("●"); d.setStyleSheet(f"color:{C.GREEN};font-size:14px")
        ready = QLabel("Ready"); ready.setStyleSheet(f"color:{C.GREEN};font-weight:600")
        self.opt_lab = QLabel(""); self.opt_lab.setStyleSheet(f"color:{C.DIM}")
        self.status = QLabel(""); self.status.setStyleSheet(f"color:{C.DIM}")
        h.addWidget(d); h.addWidget(ready); h.addWidget(self.opt_lab); h.addStretch(); h.addWidget(self.status)
        self.set_opt_label()
        return bar

    # ------------------------------------------------------------------ zoom, skins, flags
    def apply_zoom(self):
        z = S.get("zoom", 100) / 100.0
        QApplication.instance().setStyleSheet(C.build_style(z))
        for w in self.findChildren(QWidget):
            ss = w.styleSheet()
            if not ss and w.property("ss0") is None:
                continue
            orig = w.property("ss0")
            if orig is None:
                orig = ss; w.setProperty("ss0", orig)
            if "font-size" in orig:
                w.setStyleSheet(re.sub(r"font-size:(\d+)px", lambda m: f"font-size:{max(int(round(int(m.group(1)) * z)), 8)}px", orig))
        self.z_box.blockSignals(True); self.z_box.setValue(int(S.get("zoom", 100))); self.z_box.blockSignals(False)
        _light = skins.is_light(S.get("skin"))
        look.apply_glow(self.centralWidget(), _light); look.style_tabs(self.tabs.tabBar(), _light)

    def set_zoom(self, pct):
        pct = max(70, min(200, int(round(pct / 10.0) * 10)))
        if pct == S.get("zoom", 100):
            self.z_box.setValue(pct); return
        S["zoom"] = pct; save_settings(S)
        self.rebuild()

    def change_skin(self, name):
        S["skin"] = name; save_settings(S); skins.apply(name, C)
        self.rebuild()

    def rebuild(self):
        """Rebuild the window after a skin or text size change, keeping the selection and the hardware reading."""
        cur = self.cur_id; tab = self.tabs.currentIndex() if hasattr(self, "tabs") else 0
        self.ra.halt(); self.build_ui()
        for i, e in enumerate(self.vis):
            if e["id"] == cur:
                self.listw.setCurrentRow(i); break
        self.tabs.setCurrentIndex(tab); self.refresh_why(); self.refresh_perf()
        if hasattr(self, "skin_acts") and S.get("skin") in self.skin_acts:
            self.skin_acts[S["skin"]].setChecked(True)

    def set_flag(self, key, on):
        S[key] = bool(on); save_settings(S)
        if key == "show_legend":
            self.chip_row.setVisible(bool(on))
        elif key == "beginner_help":
            for h in self.hints:
                h.setVisible(bool(on))
        elif key == "tooltips":
            self.apply_tips()
        elif key == "show_info_engines":
            self.fill_list()

    # ------------------------------------------------------------------ engine list
    def make_row(self, e):
        w = QWidget(); w.setAttribute(Qt.WA_TranslucentBackground)
        lay = QHBoxLayout(w); lay.setContentsMargins(8, 0, 8, 0); lay.setSpacing(6)
        info = e["runs"] == "info"
        active = (e["id"] == S.get("active")) and not info
        radio = QLabel("◉" if active else ("○" if not info else "·"))
        radio.setStyleSheet(f"color:{C.ACCENT if active else C.DIM};font-size:18px")
        name = QLabel(e["name"]); name.setStyleSheet(f"color:{C.DIM if info else C.TEXT};font-size:15px")
        lay.addWidget(radio); lay.addWidget(name)
        if active and S.get("active_auto"):
            ap = QLabel("AUTO"); ap.setStyleSheet(f"color:{C.TEXT};background:{C.SEL};border-radius:8px;padding:1px 8px;font-size:11px;font-weight:700"); lay.addWidget(ap)
        if e["id"] == S.get("recommended", "llama_cpp") and not info:
            rec = QLabel("★"); rec.setStyleSheet(f"color:{C.GREEN};font-size:16px"); rec.setToolTip("Recommended for your PC" if S.get("tooltips", True) else ""); lay.addWidget(rec)
        if launcher.can_launch(e["id"]) and launcher.status(e["id"]).get("running"):
            run = QLabel("● running"); run.setStyleSheet(f"color:{C.GREEN};font-size:12px"); lay.addWidget(run)
        lay.addStretch()
        st = engine_state(e)
        good = st in ("installed", "downloaded", "set up in WSL")
        up = " \u00b7 update available" if self.upd_info.get(e["id"], {}).get("state") == "update available" else ""
        sl = QLabel(st + up); sl.setStyleSheet(f"color:{C.GREEN if good else C.DIM};font-size:13px"); lay.addWidget(sl)
        word, tip = self.action_for(e)
        if word == "Update" and self.upd_info.get(e["id"], {}).get("state") != "update available" and updater.kind(e) != "wslpip":
            word = ""     # only offer Update in the row when a newer version is known
        if word:
            rb = QPushButton(word); rb.setObjectName("rowact"); rb.setProperty("act", word.lower().replace(" ", "_"))
            rb.setToolTip(tip if S.get("tooltips", True) else ""); rb.setCursor(Qt.PointingHandCursor)
            rb.clicked.connect(lambda _=False, eid=e["id"], wd=word: self.row_action(eid, wd)); lay.addWidget(rb)
        return w

    def row_action(self, eid, word):
        row = next((i for i, x in enumerate(self.vis) if x["id"] == eid), None)
        if row is None:
            return
        self.listw.setCurrentRow(row)
        (self.update_selected if word == "Update" else self.install_selected)()

    def fill_list(self):
        cur_id = self.cur_id
        sb = self.listw.verticalScrollBar().value()
        self.vis = [e for e in ENGINES if S.get("show_info_engines", True) or e["runs"] != "info"]
        self.listw.blockSignals(True); self.listw.clear()
        for e in self.vis:
            it = QListWidgetItem(); it.setSizeHint(QSize(0, 38)); self.listw.addItem(it)
            self.listw.setItemWidget(it, self.make_row(e))
        row = next((i for i, e in enumerate(self.vis) if e["id"] == cur_id), 0)
        self.listw.setCurrentRow(row); self.listw.blockSignals(False)
        self.listw.verticalScrollBar().setValue(sb)
        if self.vis and (cur_id is None or self.vis[row]["id"] != cur_id):
            self.show_entry()

    def current(self):
        r = self.listw.currentRow()
        return self.vis[r] if 0 <= r < len(self.vis) else None

    def show_entry(self, _=None):
        e = self.current()
        if not e:
            return
        self.cur_id = e["id"]
        st = engine_state(e)
        self.name_lab.setText(e["name"]); self.short_lab.setText(e["short"])
        good = st in ("installed", "downloaded", "set up in WSL")
        self.pill.setText(st.capitalize())
        self.pill.setStyleSheet(f"color:{C.GREEN if good else C.DIM};background:{C.INNER};border-radius:10px;padding:3px 12px")
        self.eng_lab.setText(f"{e['name']}  ({st})")
        self.view.setHtml(section_html(e))
        if self.tabs.currentIndex() == TAB_ABOUT:
            self.ra.load(section_text(e))
        self.use_btn.setEnabled(e["runs"] != "info"); self.open_btn.setEnabled(bool(e.get("link")))
        self.cfg_tab.setEnabled(e["runs"] != "info")
        self.sync_run_button()
        self.load_cfg(e["id"]); self.update_speed(); self.refresh_why(); self.refresh_perf()

    def on_tab(self, i):
        e = self.current()
        if i == TAB_ABOUT and e:
            self.ra.load(section_text(e))
        elif i == TAB_WHY:
            self.refresh_why(); self.ra.load(re.sub(r"<[^>]+>", " ", self.why_text()))
        elif i == TAB_PERF:
            self.refresh_perf()
        elif i == TAB_PLAN:
            self.refresh_plan()

    # ------------------------------------------------------------------ configuration
    def update_speed(self):
        m = executor.last_measured(self.cur_id) if self.cur_id else None
        self.s_speed.setText(f"{m['tokens_per_second']:.1f} tok/s ({m['time'][:10]})" if m else "Measured after first run")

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

    def on_adv(self, on):
        self.adv_box.setVisible(bool(on))
        self.adv_btn.setText(("▾  Hide advanced settings" if on else "▸  Advanced settings (GPU layers, batch, MTP, threads, parallelism)"))
        if S.get("adv_open") != bool(on):
            S["adv_open"] = bool(on); save_settings(S)

    def on_cfg_changed(self, *_):
        if self._loading or not self.cur_id:
            return
        cfg = self.cfg_of(self.cur_id)
        cfg.update({"model": self.model_edit.text().strip(), "quant": self.quant_cb.currentData(),
                    "mtp": self.mtp_cb.currentData(), "ctx": self.ctx_cb.currentData(),
                    "layers": self.layers_cb.currentData(), "batch": self.batch_cb.currentData(),
                    "threads": self.threads_cb.currentData()})
        save_settings(S); self.refresh_auto()

    def after_model_pick(self):
        self.on_cfg_changed()
        path = self.model_edit.text().strip().lower()
        for name, p in S.get("profiles", {}).items():
            if path and p.get("model", "").strip().lower() == path:
                self.apply_profile(name, quiet=True)
                self.status.setText(f"Loaded your saved profile '{name}' for this model"); break

    def pick_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Pick a model file", self.model_edit.text() or "", "Models (*.gguf *.basalt *.safetensors *.onnx *.bin *.pt);;All files (*)")
        if f:
            self.model_edit.setText(os.path.normpath(f)); self.after_model_pick()

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Pick a model folder", self.model_edit.text() or "")
        if d:
            self.model_edit.setText(os.path.normpath(d)); self.after_model_pick()

    def auto_for(self, model_path):
        return optimizer.auto_values(profiler.profile(model_path, self.hw), self.hw)

    LAYER_TEXT = optimizer.LAYER_TEXT

    def refresh_auto(self):
        a = self.auto_for(self.model_edit.text())
        self.quant_cb.setItemText(0, f"Auto ({a['quant']})" if a["quant"] else "Auto (read from the file)")
        self.mtp_cb.setItemText(0, "Auto (On)" if a["mtp"] else "Auto (Off)")
        self.ctx_cb.setItemText(0, f"Auto ({fmt_ctx(a['ctx'])})")
        self.layers_cb.setItemText(0, f"Auto ({self.LAYER_TEXT[a['layers']]})")
        self.batch_cb.setItemText(0, f"Auto ({a['batch']})")
        self.threads_cb.setItemText(0, f"Auto ({a['threads']})")
        self.update_parallel(); self.refresh_plan()

    def parallel_suggestion(self):
        return optimizer.parallel_suggestion(self.hw)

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
        self.cfg_of(self.cur_id)[key] = bool(on); save_settings(S); self.update_parallel(); self.refresh_plan()

    def resolved_cfg(self, eid):
        cfg = S.get("config", {}).get(eid, {})
        return optimizer.resolve(cfg, profiler.profile(cfg.get("model", ""), self.hw), self.hw)

    # ------------------------------------------------------------------ profiles
    def save_profile(self):
        if not self.cur_id:
            return
        cfg = dict(self.cfg_of(self.cur_id))
        if not cfg.get("model"):
            QMessageBox.information(self, "Save profile", "Pick a model first (Configuration tab, File or Folder). A profile belongs to one model."); return
        default = os.path.splitext(os.path.basename(cfg["model"]))[0] or self.cur_id
        name, ok = QInputDialog.getText(self, "Save profile", "Name this profile:", text=default)
        if ok and name.strip():
            S.setdefault("profiles", {})[name.strip()] = {"engine": self.cur_id, "model": cfg["model"], "cfg": cfg}
            save_settings(S); self.status.setText(f"Profile '{name.strip()}' saved")

    def load_profile(self):
        dlg = dialogs.ProfilesDialog(self)
        if dlg.exec() and dlg.chosen:
            self.apply_profile(dlg.chosen)

    def apply_profile(self, name, quiet=False):
        p = S.get("profiles", {}).get(name)
        if not p:
            return
        S.setdefault("config", {})[p["engine"]] = dict(p["cfg"]); save_settings(S)
        for i, e in enumerate(self.vis):
            if e["id"] == p["engine"]:
                self.listw.setCurrentRow(i); break
        self.load_cfg(p["engine"])
        if not quiet:
            self.status.setText(f"Profile '{name}' loaded")

    def export_settings(self):
        f, _ = QFileDialog.getSaveFileName(self, "Export settings", "EngineHub_settings.json", "JSON (*.json)")
        if f:
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(S, fh, indent=2)

    def import_settings(self):
        f, _ = QFileDialog.getOpenFileName(self, "Import settings", "", "JSON (*.json)")
        if not f:
            return
        try:
            with open(f, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            S.update({k: v for k, v in d.items() if k in C.DEFAULTS}); save_settings(S)
            skins.apply(S.get("skin"), C); self.rebuild()
        except Exception as e:
            QMessageBox.warning(self, "Import failed", str(e))

    # ------------------------------------------------------------------ hardware
    def detect_hardware(self):
        if self.worker and self.worker.isRunning():
            return
        self.worker = HwWorker(); self.worker.done.connect(self.on_hw); self.worker.start()

    def live_refresh(self):
        if not self.isVisible() or (self.live and self.live.isRunning()):
            return
        self.live = LiveWorker(); self.live.done.connect(self.on_live); self.live.start()
        self.who_refresh()

    def who_refresh(self):
        if self.gpu_who_worker and self.gpu_who_worker.isRunning():
            return
        self.gpu_who_worker = GpuWhoWorker(); self.gpu_who_worker.done.connect(self.on_who); self.gpu_who_worker.start()

    def on_who(self, d):
        if not d:
            return
        self.gpu_snap = d["snap"]
        self.gpu_idle = gpuusers.idle_notes(d["snap"])
        try:
            self.refresh_plan()
        except Exception:
            log.exception("bars failed")
        html = gpuusers.compact_html(d["snap"], d["gpus"], C.DIM)
        self._who_html = (html if html else
                          f"<span style='color:{C.DIM}'>No video memory numbers found for the cards.</span>")
        self.gpu_who.setText(self._who_html)
        full = gpuusers.explain_html(d["snap"], d["gpus"], C.DIM)
        if full:
            self.gpu_who.setToolTip("<div style='max-width:760px'>" + full + "</div>")
        self.refresh_plan()

    def on_live(self, d):
        if not d or not self.hw:
            return
        if d["gpus"]:
            for old, new in zip(self.hw.get("gpus", []), d["gpus"]):
                old.update({"used_gb": new["used_gb"], "free_gb": new["free_gb"]})
            for og, g in zip(self.hw.get("detail", {}).get("all_gpus", []), d["gpus"]):
                og.update({"used_gb": g["used_gb"], "free_gb": g["free_gb"]})
            self.hw["vram_free"] = round(sum(g["free_gb"] for g in d["gpus"]), 1)
        if d["ram_total"]:
            self.hw.setdefault("detail", {}).update({"ram_total_gb": d["ram_total"], "ram_free_gb": d["ram_free"]})
        self.paint_live(); self.refresh_plan()

    def paint_live(self):
        h = self.hw; tot = h.get("vram_total") or 0; fr = h.get("vram_free") or 0
        self.s_vram.setText(f"{fr:.1f} GB free of {tot:.1f} GB"); self.vbar.setValue(int(1000 * fr / tot) if tot else 0)
        d = h.get("detail", {}); rt = d.get("ram_total_gb") or h.get("ram_gb") or 0; rf = d.get("ram_free_gb") or 0
        self.s_ram.setText(f"{rf:.0f} GB free of {rt:.0f} GB"); self.rbar.setValue(int(1000 * rf / rt) if rt else 0)
        self.vram_list.fill(d.get("all_gpus", []), d.get("gpu_caps", []))

    def on_hw(self, info, rebuild=False):
        self.hw = info or {}
        h = self.hw
        if not h:
            for lab in (self.cpu_val, self.os_val):
                lab.setText("Not detected")
            self.gpu_list.show_text("Not detected"); self.vram_list.show_text("Not detected")
            return
        d = h.get("detail", {}); gp = d.get("all_gpus", []); caps = d.get("gpu_caps", [])
        self.gpu_list.fill(gp, caps); self.accel.fill(d.get("accel", {}))
        cc = d.get("cpu_cores", {}); socks = d.get("sockets", [])
        lines = []
        for s in (socks or [{"name": h["cpu"], "cores": h["cores"], "threads": h.get("threads", 0)}]):
            lines.append(f"<b>{s['name']}</b><br><span style='color:{C.DIM}'>{s['cores']} cores · {s['threads']} threads</span>")
        if len(socks) <= 1 and cc:
            kinds = (f"{cc['p']} performance (P) + {cc['e']} efficiency (E) cores" if cc.get("hybrid") else f"{cc['p']} cores")
            lines.append(f"<span style='color:{C.ACCENT}'>{kinds}</span>")
        self.cpu_val.setText("<br>".join(lines)); self.cpu_val.setStyleSheet("font-size:13px")
        self.os_val.setText(h["os"] + ((" (WSL ready)" if plat.IS_WIN else " (native Linux shell)") if h.get("wsl") else ""))
        self.paint_live()
        self.dimms.fill(d.get("ram_modules", []))
        st = h.get("storage") or {}
        self.s_disk.setText(f"{st.get('free_gb', 0):.0f} GB free on {st.get('drive', '')}")
        if not rebuild:
            self.refresh_auto()
            log.info("hardware: %s | VRAM %.1f GB | %s | RAM %s GB", sysinfo.gpu_summary(h), h.get("vram_total") or 0, h.get("cpu"), h.get("ram_gb"))
            if self._pick_after_hw:
                self._pick_after_hw = False; self.pick_best()
        else:
            self.refresh_plan()

    # ------------------------------------------------------------------ memory plan, why, performance
    def current_plan(self):
        if not self.hw or not self.cur_id:
            return None, {}
        cfg = self.resolved_cfg(self.cur_id)
        prof = profiler.profile(cfg.get("model", ""), self.hw)
        gb = prof.get("size_gb") or 0.0
        gpus = [dict(g, n=i + 1) for i, g in enumerate(self.hw.get("gpus", []))]
        p = perf.plan(gpus, gb, cfg.get("context_k_tokens") or 8, bool(cfg.get("tensor_parallel")),
                      bool(cfg.get("pipeline_parallel")), S.get("plan_without_others", False), cpu_only=(cfg.get("gpu_layers") == "cpu"))
        return p, cfg

    def estimate(self):
        p, cfg = self.current_plan()
        if not p:
            return None
        d = self.hw.get("detail", {})
        mi = moe.info(cfg.get("model", "")); frac = 1.0
        if mi and p.get("model_gb"):
            frac = moe.split_gb(mi, p["model_gb"])["active"] / p["model_gb"]
        est, note = perf.estimate_tok_s(p, perf.ram_bw(d.get("ram_modules"), self.hw.get("ram_speed", 0)), frac)
        fac, n = executor.calibration(self.cur_id)
        adj = est * fac if (est and fac) else est
        mem = sum(r["model"] + r["ctx"] + r["runtime"] for r in p["rows"])
        return {"plan": p, "est": est, "adj": adj, "factor": fac, "runs": n, "note": note, "mem": mem, "cfg": cfg}

    def refresh_plan(self):
        self.refresh_plan_core()
        try:
            self.refresh_moe()
        except Exception:
            log.exception("moe panel failed")

    def refresh_moe(self):
        """Fills the MoE tab, or grays the tab out and clears it when the model is not a mixture of experts."""
        if not hasattr(self, "moe_view") or not self.cur_id:
            return
        cfg = S.get("config", {}).get(self.cur_id, {})
        path = cfg.get("model", "")
        d = moe.info(path)
        on = bool(d)
        self.tabs.setTabEnabled(TAB_MOE, on)
        tip = "" if on else "Grayed out until the chosen model is a mixture-of-experts (MoE) model."
        self.tabs.setTabToolTip(TAB_MOE, tip if S.get("tooltips", True) else "")
        if not on:
            self.moe_view.clear()
            if self.tabs.currentIndex() == TAB_MOE:
                self.tabs.setCurrentIndex(TAB_CFG)
            return
        prof = profiler.profile(path, self.hw); gb = prof.get("size_gb") or 0.0
        p, rcfg = self.current_plan()
        rows = p["rows"] if p else []
        ramfree = (self.hw.get("detail", {}) or {}).get("ram_free_gb") or 0.0
        pl = moe.place(d, gb, [r for r in rows if r["used_by_plan"]], ramfree)
        s = pl["split"]
        e, k, sh = d["experts"], d["used"], d["shared"]
        h = [f"<h3 style='color:{C.ACCENT}'>Mixture of experts</h3>"]
        facts = []
        if e:
            facts.append(f"<b>{e}</b> routed experts per layer, <b>{k or '?'}</b> used for each word")
        facts.append(f"<b>{sh}</b> shared (always-on) expert{'s' if sh != 1 else ''} per layer" if sh else "no shared expert (all experts are routed)")
        if d["layers"]:
            facts.append(f"{d['layers']} layers" + (f", the first {d['dense_lead']} are plain (no experts)" if d["dense_lead"] else ""))
        h.append("<p>" + "<br>".join(facts) + f"<br><span style='color:{C.DIM}'>Read from {d['source']}.</span></p>")
        if gb:
            ab = d.get("active_b")
            act_txt = f"about {s['active']:.1f} GB of the {gb:.1f} GB file is read for each word" + (f" (about {ab:g} billion active parameters, from the name)" if ab else "")
            h.append(f"<p><b>Active part:</b> {act_txt}. "
                     f"Always used (attention, shared experts, embeddings): about {s['always']:.1f} GB. "
                     f"Routed experts: about {s['routed']:.1f} GB in total, of which {k or '?'} of {e} are picked per word."
                     + ("" if s["known"] else " <i>Sizes are a rough guess because only the name was available.</i>") + "</p>")
            if pl["cards"]:
                h.append(f"<h3 style='color:{C.ACCENT}'>Where it would sit</h3><table cellpadding=5>"
                         "<tr><th align=left>Place</th><th align=left>Always used</th><th align=left>Routed experts</th><th align=left>Share of all experts</th></tr>")
                for c in pl["cards"]:
                    share = (c["experts"] / s["routed"] * 100) if s["routed"] else 0
                    h.append(f"<tr><td>GPU {c['n']}  {c['name']}</td><td>{c['always']:.1f} GB</td><td>{c['experts']:.1f} GB</td><td>{share:.0f} %</td></tr>")
                sh_ram = (pl["ram_experts"] / s["routed"] * 100) if s["routed"] else 0
                h.append(f"<tr><td>System RAM</td><td>{pl['ram_always']:.1f} GB</td><td>{pl['ram_experts']:.1f} GB</td><td>{sh_ram:.0f} %</td></tr></table>")
                if pl["ram_experts"] > 0.05:
                    h.append(f"<p>{pl['ram_experts']:.1f} GB of experts do not fit on the cards, so they stay in system RAM"
                             + (f" ({ramfree:.0f} GB free right now)" if ramfree else "")
                             + ". That works well for a mixture model: only {0} of {1} experts are read for each word, so the slow part is small. "
                             "llama.cpp gets <i>--n-cpu-moe</i> from the Hub for this.".format(k or "a few", e) + "</p>")
                else:
                    h.append("<p>All experts fit on the cards.</p>")
                if len([c for c in pl['cards'] if c['always'] + c['experts'] > 0.05]) > 1:
                    h.append("<p>With several cards, pipeline mode puts different layers (and their experts) on different cards. "
                             "True expert parallelism (each card owns whole experts) is not offered by llama.cpp yet.</p>")
            h.append(f"<p style='color:{C.DIM}'>All numbers are estimates. The model keeps its real routing choices secret until it runs, so which experts get used most is unknown here.</p>")
        else:
            h.append("<p>Pick a model file to see how big the active part is and where each part would sit.</p>")
        self.moe_view.setHtml("".join(h))

    def refresh_plan_core(self):
        if not hasattr(self, "budget") or not self.hw:
            return
        p, cfg = self.current_plan()
        for r in (p or {}).get("rows", []):
            sn = next((s for s in self.gpu_snap if s["card"] == r["n"] - 1), None)
            names = sorted({q["name"] for q in sn["programs"]}) if sn else []
            r["other_label"] = ", ".join(names) if names else "other programs"
            cs = gpuusers.card_split(self.gpu_snap, r["n"] - 1) if sn else None
            if cs and cs["label"]:
                mdl = (" · model: " + ", ".join(cs["models"])) if cs.get("models") else ""
                r["run_label"] = cs["label"] + mdl + " (" + ("measured" if cs["measured"] else "estimated") + ")" + getattr(self, "gpu_idle", {}).get(r["n"] - 1, "")
            if cs and not p.get("model_gb"):
                # nothing picked yet: show what the running engine really holds, in the model / context / overhead colours
                r["model"], r["ctx"], r["runtime"], r["other"] = cs["model"], cs["ctx"], cs["runtime"], cs["other"]
                r["other_label"] = "other programs"
                r["free"] = max(r["total"] - cs["model"] - cs["ctx"] - cs["runtime"] - cs["other"], 0.0)
        self.budget.set_plan(p)
        if not p or not p["rows"]:
            self.plan_sum.setText("No graphics card with memory numbers was found."); return
        if not p["model_gb"]:
            self.plan_sum.setText("<b>Pick a model</b> on the Configuration tab to see how it would be split over your cards. "
                                  "The bars below already show what other programs are using right now.")
            self.plan_note.setText(""); return
        parts = [f"model {p['model_gb']:.1f} GB", f"context {p['kv']:.1f} GB", f"overhead about {perf.RUNTIME_GB_PER_GPU:.1f} GB per card used"]
        used = [r for r in p["rows"] if r["used_by_plan"]]
        where = ", ".join(f"GPU {r['n']} ({r['model'] + r['ctx']:.1f} GB)" for r in used) or "none"
        s = f"<b>Needs about {p['need']:.1f} GB</b> ({' + '.join(parts)}).<br>Placed on: {where}. Mode: {p['mode']}."
        if p["spill"] > 0.05:
            s += f"<br><span style='color:#ffb347'><b>{p['spill']:.1f} GB will not fit on the cards</b> and would run from system RAM, which is much slower.</span>"
        else:
            s += f"<br><span style='color:{C.GREEN}'>Everything fits in video memory.</span>"
        self.plan_sum.setText(s)
        other = sum(r["other"] for r in p["rows"])
        self.plan_note.setText(f"Other programs are using {other:.1f} GB of video memory right now (for example a running engine). "
                               "The Hub never closes them. Turn on 'Plan as if other programs were closed' in Settings to see the plan without them. "
                               "All numbers are estimates.")

    def why_text(self):
        parts = [self._explain_html or "Auto Mode has not picked an engine yet. Press Auto Mode or Ask Me the Questions and the reasons appear here."]
        for fo in (self.f_quant, self.f_ctx):
            parts.append(fo.title + ". " + re.sub(r"<[^>]+>", " ", fo.body.text()))
        return " ".join(parts)

    def refresh_why(self):
        if not hasattr(self, "f_ctx"):
            return
        cfg = S.get("config", {}).get(self.cur_id or "", {})
        prof = profiler.profile(cfg.get("model", ""), self.hw); res = self.resolved_cfg(self.cur_id) if self.cur_id else {}
        self.why_head.setText(f"<span style='font-size:16px'>{self._why or 'Plain reasons for every automatic choice. Open a section to read it.'}</span>")
        self.f_engine.set_text(self._explain_html or "Auto Mode has not made a choice yet. Press Auto Mode and the reasons for the engine appear here.")
        self.f_quant.set_text(perf.explain_quant(prof.get("name", ""), prof.get("quant", ""), cfg.get("quant", "auto"), res.get("quantization", ""), prof.get("fit", "unknown")))
        self.f_ctx.set_text(perf.explain_context(self.hw or {}, prof.get("size_gb") or 0.0, res.get("context_k_tokens")) +
                            ("" if cfg.get("ctx", "auto") == "auto" else " You chose the window yourself, so Auto Mode left it alone."))

    def refresh_perf(self):
        if not hasattr(self, "perf_view") or not self.cur_id:
            return
        e = self.estimate()
        m = executor.last_measured(self.cur_id)
        est_txt = "Pick a model"
        if e and e["adj"]:
            est_txt = f"{e['adj']:.1f} tok/s" + (f" <span style='color:{C.DIM}'>(scaled by your past runs ×{e['factor']:.2f})</span>" if e["factor"] else " <span style='font-size:11px'>rough</span>")
        elif e:
            est_txt = f"<span style='color:{C.DIM};font-size:12px'>{e['note']}</span>"
        small = f"color:{C.DIM};font-size:12px"
        self.t_est.setText(f"<span style='{small}'>Estimated speed</span><br><b style='font-size:17px'>{est_txt}</b>")
        if m:
            self.t_meas.setText(f"<span style='{small}'>Last measured</span><br><b style='font-size:17px'>{m['tokens_per_second']:.1f} tok/s</b>")
            if m.get("est_tok_s"):
                dp = (m["tokens_per_second"] - m["est_tok_s"]) / m["est_tok_s"] * 100
                self.t_diff.setText(f"<span style='{small}'>Measured vs estimated</span><br><b style='font-size:17px'>{dp:+.0f} %</b>")
            else:
                self.t_diff.setText(f"<span style='{small}'>Measured vs estimated</span><br><span style='color:{C.DIM}'>no estimate was saved with that run</span>")
        else:
            self.t_meas.setText(f"<span style='{small}'>Last measured</span><br><span style='color:{C.DIM}'>nothing yet</span>")
            self.t_diff.setText(f"<span style='{small}'>Measured vs estimated</span><br><span style='color:{C.DIM}'>after the first run</span>")
        st = launcher.status(self.cur_id) if launcher.can_launch(self.cur_id) else {}
        self.test_btn.setEnabled(bool(st.get("running")))
        self.test_btn.setToolTip(("Asks the running engine for a short answer and reads its own timings." if st.get("running")
                                  else "Start the engine first (the Start button at the top).") if S.get("tooltips", True) else "")
        rows = executor.measurements(self.cur_id)
        h = [f"<h3 style='color:{C.ACCENT}'>Runs of {BY_ID[self.cur_id]['name']}</h3>"]
        if not rows:
            h.append("<p>No runs saved for this engine yet. Start it and press Run speed test, or type in numbers you measured and press Save. "
                     "Each saved run teaches the estimate to be more accurate for your PC.</p>")
        else:
            h.append("<table cellpadding=4><tr><th align=left>Date</th><th align=left>Model</th><th>Estimated</th><th>Measured</th><th>Difference</th><th>Memory est. / used</th><th>First word</th></tr>")
            for r in reversed(rows[-12:]):
                es = r.get("est_tok_s"); ms = r["tokens_per_second"]
                df = f"{(ms - es) / es * 100:+.0f} %" if es else "-"
                mem = f"{r.get('est_mem_gb') or 0:.1f} / {r.get('mem_gb') or 0:.1f} GB" if r.get("mem_gb") else "-"
                lat = f"{r['latency_ms']:.0f} ms" if r.get("latency_ms") else "-"
                est_s = f"{es:.1f}" if es else "-"
                h.append(f"<tr><td>{r['time'][:16].replace('T', ' ')}</td><td>{os.path.basename(r.get('model') or '') or '-'}</td>"
                         f"<td align=center>{est_s}</td><td align=center>{ms:.1f}</td><td align=center>{df}</td>"
                         f"<td align=center>{mem}</td><td align=center>{lat}</td></tr>")
            h.append("</table>")
        fac, n = executor.calibration(None)
        if fac:
            h.append(f"<p style='color:{C.DIM}'>Across {n} runs the estimate was on average {fac * 100:.0f} % of what you measured, so new estimates are scaled by that.</p>")
        best = {}
        for r in executor.measurements():
            best[(r["engine"], os.path.basename(r.get("model") or ""))] = r
        if best:
            h.append(f"<h3 style='color:{C.ACCENT}'>All engines and models you measured</h3><table cellpadding=4>"
                     "<tr><th align=left>Engine</th><th align=left>Model</th><th>tok/s</th><th>First word</th><th>Video memory</th></tr>")
            for (eid, mn), r in sorted(best.items(), key=lambda kv: -kv[1]["tokens_per_second"]):
                nm = BY_ID.get(eid, {}).get("name", eid)
                lat = f"{r['latency_ms']:.0f} ms" if r.get("latency_ms") else "-"
                mem = f"{r['mem_gb']:.1f} GB" if r.get("mem_gb") else "-"
                h.append(f"<tr><td>{nm}</td><td>{mn or '-'}</td><td align=center>{r['tokens_per_second']:.1f}</td>"
                         f"<td align=center>{lat}</td><td align=center>{mem}</td></tr>")
            h.append("</table>")
        self.perf_view.setHtml("".join(h))

    def read_mem_now(self):
        g = sysinfo.detect_gpus()
        self.m_mem.setText(f"{sum(x['used_gb'] for x in g):.1f}")

    def save_manual(self):
        try:
            tok = float(self.m_tok.text().replace(",", "."))
        except ValueError:
            QMessageBox.information(self, "Save run", "Type the tokens per second as a number first."); return
        e = self.estimate() or {}
        cfg = e.get("cfg", {})

        def num(w):
            try:
                return float(w.text().replace(",", "."))
            except ValueError:
                return None
        executor.record_measurement(self.cur_id, tok, model=cfg.get("model", ""), est_tok_s=e.get("adj") or e.get("est"),
                                    mem_gb=num(self.m_mem), latency_ms=num(self.m_lat), est_mem_gb=e.get("mem"))
        for w in (self.m_tok, self.m_lat, self.m_mem):
            w.clear()
        self.update_speed(); self.refresh_perf(); self.status.setText("Run saved")

    # ------------------------------------------------------------------ start, stop, test
    def sync_install_button(self):
        e = self.current()
        label, tip = self.action_for(e)
        ok = label in ("Download", "Install", "Set up in WSL", "NVIDIA version")
        self.inst_btn.setVisible(ok)
        if ok:
            self.inst_btn.setText({"Download": "\u2b07  Download", "Install": "\u2699  Install", "Set up in WSL": "\u25a3  Set up in WSL", "NVIDIA version": "\u2b07  NVIDIA version"}[label])
            self.inst_btn.setToolTip(tip if S.get("tooltips", True) else "")

    def action_for(self, e):
        """(button word, tooltip) for an engine: Download = not downloaded, Install = downloaded, Update = installed, Set up in WSL = WSL engine not set up."""
        if not e or not installer.can_install(e["id"]):
            return ("Update", "") if e and updater.can_update(e) and engine_state(e) in ("installed", "set up in WSL") else ("", "")
        st = engine_state(e)
        if e["id"] == "llama_cpp" and ready_engines.nvidia_better():
            return "NVIDIA version", "llama.cpp works already. This downloads the official build for NVIDIA cards, which is usually faster (about 700 MB). The one you have is kept."
        if e["id"] == "strata" and st == "installed" and not ready_engines.strata_program():
            return "Install", "The Strata on this PC belongs to the Claude desktop app. This installs one that the Hub can start, with Strata's own installer."
        if st == "not downloaded yet":
            return "Download", "Downloads this engine and sets it up for you (it can take several minutes). Nothing is deleted."
        if st == "downloaded":
            return "Install", "This engine is downloaded but not installed yet. Installs it for you. Nothing is deleted."
        if st == "WSL - not set up yet":
            return "Set up in WSL", "Sets this engine up inside WSL (Ubuntu) for you. It can take several minutes. Nothing is deleted."
        if st in ("installed", "set up in WSL") and updater.can_update(e):
            return "Update", "Updates this engine to the newest version. The Hub never deletes the old one."
        return "", ""

    def install_selected(self):
        e = self.current()
        if not e or (self.instw and self.instw.isRunning()):
            self.status.setText("An install is already running"); return
        self.inst_btn.setEnabled(False)
        self.instw = InstWorker(e["id"]); self.instw.say.connect(lambda t, n=e["name"]: self.status.setText(f"{n}: {t}"))
        self.instw.done.connect(self.on_installed); self.instw.start()

    def on_installed(self, r):
        self.inst_btn.setEnabled(True)
        self.status.setText(("Installed: " if r["ok"] else "Install failed: ") + r["msg"])
        self.fill_list(); self.sync_run_button()

    def sync_update_button(self):
        self.sync_install_button()
        e = self.current()
        ok = bool(e) and updater.can_update(e) and engine_state(e) in ("installed", "set up in WSL")
        self.upd_btn.setVisible(ok)
        if ok:
            r = self.upd_info.get(e["id"], {})
            self.upd_btn.setText("\u27f3  Update" + (f" to {r['latest']}" if r.get("state") == "update available" and r.get("latest") else ""))
            self.upd_btn.setToolTip("Updates this engine to the newest version. The Hub never deletes the old one." if S.get("tooltips", True) else "")

    def sync_run_button(self):
        self.sync_update_button()
        e = self.current()
        can = bool(e) and launcher.can_launch(e["id"])
        self.run_btn.setVisible(can)
        if can:
            st = launcher.status(e["id"])
            self.run_btn.setText("■  Stop" if st.get("running") else "▶  Start")
            self.run_btn.setToolTip("Starts this engine with your settings. The Hub only stops engines it started itself." if S.get("tooltips", True) else "")

    def toggle_engine(self):
        if launcher.status(self.cur_id).get("running"):
            self.stop_engine()
        else:
            self.start_engine()

    def start_engine(self):
        e = self.current()
        if not e or not launcher.can_launch(e["id"]):
            why = launcher.why_not(e["id"], e.get("runs", "")) if e else None
            QMessageBox.information(self, "Start", why or "This engine cannot be started from the Hub."); return
        if launcher.status().get("running"):
            QMessageBox.information(self, "Start", "An engine started by the Hub is already running. Stop it first."); return
        cfg = self.resolved_cfg(e["id"])
        mi = moe.info(cfg.get("model", ""))
        if mi:
            prof = profiler.profile(cfg.get("model", ""), self.hw)
            pp_, _c = self.current_plan()
            pl = moe.place(mi, prof.get("size_gb") or 0.0, [r for r in (pp_["rows"] if pp_ else []) if r["used_by_plan"]])
            if pl["ram_experts"] > 0.05 and pl["split"]["routed"]:
                moe_layers = max((mi["layers"] or 0) - mi["dense_lead"], 0)
                if moe_layers:
                    cfg["n_cpu_moe"] = max(1, min(moe_layers, int(round(moe_layers * pl["ram_experts"] / pl["split"]["routed"] + 0.49))))
                else:
                    cfg["cpu_moe"] = True
        try:
            launcher.build_command(e["id"], cfg, self.hw, int(S.get("server_port", 8080)))
        except Exception as ex:
            QMessageBox.information(self, "Start", str(ex)); return
        if not self.model_is_fine(cfg.get("model", "")):
            return
        warn = self.busy_card_warning(cfg)
        if warn and QMessageBox.question(self, "Busy graphics card", warn + ".\n\nSomething else is using memory on a card this model may use. "
                                         "The Hub will not stop it. Start anyway?") != QMessageBox.Yes:
            return
        self._mem_base = sum(g["used_gb"] for g in sysinfo.detect_gpus())
        launcher.DOOR = bool(S.get("front_door", True))      # the shield at the engine's own address
        import front_door
        front_door.write_switch(launcher.DATA, S.get("stranger_shield", True))
        self.status.setText(f"Starting {e['name']}... this can take a minute while the model loads")
        self.run_btn.setEnabled(False)
        self.runner = RunWorker("start", e["id"], cfg, self.hw, int(S.get("server_port", 8080))); self.runner.done.connect(self.on_run)
        self.starting = e["name"]; self.stopped_by_me = False
        self.runner.say.connect(self.on_start_says); self.runner.begun.connect(self.on_start_begun)
        self.runner.start()

    def on_start_says(self, line):
        self.status.setText("Starting %s: %s" % (self.starting, line))

    def on_start_begun(self):
        """A long start can be stopped: Strata fetches its engine and prepares a model at the first start."""
        self.run_btn.setEnabled(True); self.sync_run_button()

    def start_gateway(self):
        """The gateway, and Stranger Shield in it, comes up with the engine, so that agent tools are protected without a second click (switch: Agent tools window)."""
        if not S.get("gateway_auto", True):
            return
        try:
            import gateway
            gateway.set_shield(S.get("stranger_shield", True))
            if not gateway.running():
                gateway.start()
            log.info("gateway on %s, shield %s", gateway.root_url(), gateway.shield_on())
        except Exception:
            log.exception("the gateway did not start")

    def model_is_fine(self, path):
        """Looks into a model file before its first start (model_file_check.py). A warning is a question: the person decides, and is asked once for each file."""
        try:
            import model_file_check
        except ImportError:
            return True
        if not path or not os.path.exists(path):
            return True
        try:
            st = os.stat(path); key = "%s|%d|%d" % (os.path.abspath(path), st.st_size, int(st.st_mtime))
            seen = S.setdefault("models_checked", {})
            if key in seen:
                return True
            self.status.setText("Looking into the model file first..."); QApplication.processEvents()
            r = model_file_check.check(path)
        except Exception:
            log.exception("model check failed"); return True
        why = " ".join(str(x) for x in r.get("why") or [])
        if r.get("verdict") in ("careful", "stop"):
            security_log.add("model_file", {"what": os.path.basename(path), "why": why})
            stop = r["verdict"] == "stop"
            box = QMessageBox(self); box.setIcon(QMessageBox.Critical if stop else QMessageBox.Warning); box.setWindowTitle("Check this model")
            box.setText("This model file looks dangerous." if stop else "Please look at this first."); box.setInformativeText(why + "\n\nDid it come from a place you trust?")
            yes = box.addButton("Open it anyway", QMessageBox.AcceptRole); no = box.addButton("Do not open it", QMessageBox.RejectRole); box.setDefaultButton(no); box.exec()
            if box.clickedButton() is not yes:
                self.status.setText("The model was not opened"); return False
        while len(seen) > 300:
            seen.pop(next(iter(seen)))
        seen[key] = r.get("verdict", "ok"); save_settings(S)
        return True

    # ------------------------------------------------------------------ updates and startup guard
    def _updatable(self):
        return updater.candidates(ENGINES, engine_state)

    def check_updates(self):
        if self.updw and self.updw.isRunning():
            self.status.setText("An update job is already running"); return
        self.updw = UpdWorker("check", self._updatable()); self.updw.say.connect(self.status.setText)
        self.updw.done.connect(self.on_upd); self.updw.start()

    def update_selected(self):
        e = self.current()
        if not e or not updater.can_update(e):
            QMessageBox.information(self, "Update", "This engine has no automatic update. Open its project page to update it by hand."); return
        self._start_update([e])

    def update_all(self):
        es = self._updatable()
        if not es:
            self.status.setText("No installed engine can be updated automatically"); return
        if QMessageBox.question(self, "Update all engines", "Update " + ", ".join(e["name"] for e in es) + "?\n\n"
                                "Engines the Hub started are stopped first. Old versions are kept.") != QMessageBox.Yes:
            return
        self._start_update(es)

    def _start_update(self, es):
        if self.updw and self.updw.isRunning():
            self.status.setText("An update job is already running"); return
        if launcher.status().get("running") and launcher.status().get("engine") in [e["id"] for e in es]:
            launcher.stop(); self.sync_run_button()
        for e in es:
            if e["id"] == "ollama" and launcher._port_open(launcher.OLLAMA_PORT) and not launcher.status("ollama").get("running"):
                QMessageBox.information(self, "Update", "Ollama is running outside the Hub. Quit it from its tray icon first, then update."); return
        self.upd_btn.setEnabled(False)
        self.updw = UpdWorker("update", es); self.updw.say.connect(self.status.setText)
        self.updw.done.connect(self.on_upd); self.updw.start()

    def on_upd(self, r):
        self.upd_btn.setEnabled(True)
        if r["job"] == "check":
            for x in r["res"]:
                self.upd_info[x["id"]] = x
            n = sum(1 for x in r["res"] if x["state"] == "update available")
            self.status.setText(f"{n} engine update(s) available" if n else "All checked engines are up to date")
            self.fill_list(); self.sync_update_button()
        else:
            lines = [f"{x['name']}: " + ("done - " if x["ok"] else "FAILED - ") + x["msg"] for x in r["res"]]
            self.status.setText("; ".join(lines)[:200])
            QMessageBox.information(self, "Updates", "\n".join(lines))
            for x in r["res"]:
                if x["ok"]:
                    self.upd_info.pop(x["id"], None)
            self.fill_list(); self.sync_update_button()

    def guard_startup(self, show=False):
        try:
            if not S.get("keep_engines_off_startup", True):
                return
            off = autostart_guard.switch_off_all()
            if off:
                log.info("engines switched off at Windows start: %s", off)
                self.status.setText("Switched off Windows startup for: " + ", ".join(off))
            elif show:
                self.status.setText("No engine starts with Windows")
        except Exception:
            log.exception("autostart guard failed")

    def guard_toggled(self, on):
        self.set_flag("keep_engines_off_startup", on)
        if on:
            self.guard_startup(show=True)

    def ask_where(self):
        """Plain question after a model is loaded: browser, another program, or just keep it running."""
        try:
            if publish.read().get("state") != "running":
                self.status.setText("No model is running, so there is nothing to use yet"); return
            if getattr(self, "_where", None) and self._where.isVisible():
                self._where.refresh(); self._where.raise_(); return
            self._where = usewhere.WhereDialog(self, self.ra); self._where.setModal(False); self._where.show()
        except Exception:
            log.exception("use-where window failed")

    def busy_card_warning(self, cfg):
        """Text naming graphics cards that already hold memory, or '' when none. Used before starting a model."""
        if cfg.get("gpu_layers") == "cpu":
            return ""
        busy = [g for g in sysinfo.detect_gpus() if g.get("used_gb", 0) >= 1.0]
        if not busy:
            return ""
        return "; ".join("%s already has %.1f GB in use" % (g["name"], g["used_gb"]) for g in busy)

    def stop_engine(self):
        self.stopped_by_me = True
        if launcher.stop():
            self.status.setText("Engine stopped")
        else:
            self.status.setText("The Hub did not start any engine, so there is nothing to stop")
        self.sync_run_button(); self.fill_list(); self.refresh_perf()

    def run_test(self):
        st = launcher.status(self.cur_id)
        if not st.get("running"):
            return
        self.status.setText("Running a short speed test..."); self.test_btn.setEnabled(False)
        self.runner = RunWorker("test", self.cur_id, {}, self.hw, 0, st); self.runner.done.connect(self.on_run); self.runner.start()

    def on_run(self, r):
        self.run_btn.setEnabled(True)
        if r["job"] == "start":
            if r["ok"]:
                self.status.setText(f"Running at {r['st']['url']}  (open it in your browser to chat)")
                self.fill_list(); self.sync_run_button(); self.refresh_perf()
                QTimer.singleShot(200, lambda: self.run_test())
                QTimer.singleShot(600, lambda: self.ask_where())
                self.start_gateway()
            elif getattr(self, "stopped_by_me", False) and not r.get("error"):
                self.status.setText("Engine stopped"); self.sync_run_button()
            else:
                why = r.get("error") or launcher.why_failed(r.get("st") or {})
                launcher.stop(); self.sync_run_button()
                QMessageBox.warning(self, "Start", "The engine did not start.\n\n" + (why or "It wrote nothing about the reason.") + "\n\nThe log folder has everything it wrote.")
        else:
            if r["ok"]:
                e = self.estimate() or {}
                mem = max(sum(g["used_gb"] for g in sysinfo.detect_gpus()) - self._mem_base, 0.0)
                executor.record_measurement(self.cur_id, r["r"]["tok_s"], model=(e.get("cfg") or {}).get("model", ""),
                                            est_tok_s=e.get("adj") or e.get("est"), mem_gb=round(mem, 1) or None,
                                            latency_ms=r["r"]["latency_ms"], est_mem_gb=e.get("mem"))
                self.status.setText(f"Speed test: {r['r']['tok_s']:.1f} tok/s"); self.update_speed()
            else:
                self.status.setText("Speed test failed: " + (r.get("error") or ""))
            self.refresh_perf()

    def check_setup(self):
        e = self.current()
        if not e or e["runs"] == "info":
            return
        res = []
        st = engine_state(e)
        res.append((st in ("installed", "downloaded", "set up in WSL"), f"Engine: {st}"))
        cfg = self.resolved_cfg(e["id"]); prof = profiler.profile(cfg.get("model", ""), self.hw)
        res.append((bool(cfg.get("model")) and bool(prof.get("exists")), "Model: " + (os.path.basename(cfg["model"]) if cfg.get("model") else "none picked yet")))
        if e["id"] == "llama_cpp" and prof.get("exists"):
            res.append((prof.get("format") == "gguf", f"Format: {prof.get('format')} (llama.cpp needs a .gguf file)"))
        if e["id"] == "basalt":
            bw = sysinfo.blackwell_cards(self.hw)
            res.append((bool(bw), "Blackwell card: " + (", ".join(f"GPU {i + 1} {g['name']}" for i, g in bw) if bw else "none found (Basalt cannot run on this PC)")))
            if prof.get("exists"):
                res.append((prof.get("format") == "basalt", f"Format: {prof.get('format')} (Basalt needs a .basalt file)"))
            res.append((bool(launcher.find_exe("basalt")), "Basalt program: " + ("found" if launcher.find_exe("basalt") else "missing, download Basalt first")))
        res.append((bool(self.hw.get("gpus")), f"Graphics cards: {len(self.hw.get('gpus', []))} found"))
        p, _ = self.current_plan()
        if p and p["model_gb"]:
            res.append((p["spill"] <= 0.05, "Memory: everything fits on the cards" if p["spill"] <= 0.05 else f"Memory: {p['spill']:.1f} GB would run from system RAM (slower)"))
            free = (self.hw.get("detail", {}).get("ram_free_gb") or 0)
            if p["spill"] > 0.05:
                res.append((free > p["spill"] * 1.2, f"System RAM free: {free:.0f} GB for the {p['spill']:.1f} GB overflow"))
        if launcher.can_launch(e["id"]):
            port = int(S.get("server_port", 8080)); s = socket.socket(); s.settimeout(0.5)
            busy = s.connect_ex(("127.0.0.1", port)) == 0; s.close()
            res.append((not busy or bool(launcher.status(e["id"]).get("running")), f"Port {port}: " + ("free" if not busy else "already in use")))
        txt = "\n".join(("✓  " if ok else "✗  ") + t for ok, t in res)
        (QMessageBox.information if all(ok for ok, _ in res) else QMessageBox.warning)(self, "Check this setup", txt)

    # ------------------------------------------------------------------ tips, active engine, links
    def apply_tips(self):
        on = S.get("tooltips", True)
        tips = {self.auto_btn: "When on, the Hub picks the engine for your model and hardware and shows why.",
                self.ask_btn: "Answer four short questions. Answers the Hub can read from your PC are filled in.",
                self.opts: "Skins, text size, tooltips, logs, start at sign-in and more.",
                self.z_out: "Make all text smaller.", self.z_in: "Make all text larger.", self.z_box: "Text size in percent.",
                self.opt_btn: "Read the hardware again and set this engine back to Auto values.",
                self.use_btn: "Make this the active engine. Other running engines are not stopped.",
                self.open_btn: "Open the project page in your browser.",
                self.listw: "Click to read about an engine. Double-click to make it the active engine.",
                self.info_lab: "The dot marks the active engine. Grey entries are information only.",
                self.model_edit: "The model file or folder. The Hub reads its size and name to work out the Auto values.",
                self.mtp_cb: "MTP (multi-token prediction) is an extra output head some models ship for faster answers. The Hub records your choice; the engine decides whether it can use it.",
                self.ctx_cb: "How much text the model can hold at once. Auto is a rule-of-thumb estimate from video memory.",
                self.layers_cb: "How much of the model sits on the graphics cards instead of system memory.",
                self.tp_sw: "Splits each layer across several cards at once. Best with identical cards.",
                self.pp_sw: "Puts different layers on different cards. Works with cards of different sizes.",
                self.chk_btn: "Checks the engine, model, memory and port before you start.",
                self.sv_btn: "Remembers this engine and all its settings for this model."}
        tips[self.studio_btn] = "Talk to the running model, attach files and pictures, write code, view 3D."
        for b in self.lab_btns + self.cf_btns:
            tips[b] = b.property("tip")
        for w, tx in tips.items():
            w.setToolTip(tx if on else "")

    def use_selected(self, eid=None, auto=False):
        e = BY_ID[eid] if isinstance(eid, str) else self.current()
        if not e or e["runs"] == "info":
            return
        S["active"] = e["id"]; S["active_auto"] = bool(auto); save_settings(S)
        try:
            executor.apply(e["id"], e["name"], auto, self.resolved_cfg(e["id"]), self.hw,
                           score=self._scores.get(e["id"]), why=self._why if auto else "")
        except Exception:
            log.exception("apply failed")
        log.info("active engine set to %s (auto=%s)", e["id"], auto)
        self.fill_list(); self.status.setText(f"Active engine: {e['name']}  ({engine_state(e)})")
        self.set_auto_label()
        if self.tray_cb:
            self.tray_cb()

    def open_link(self):
        e = self.current()
        if e and e.get("link"):
            plat.open_path(e["link"])

    # ------------------------------------------------------------------ auto mode
    def set_auto_label(self):
        on = S.get("auto_mode", False)
        self.auto_state.setText("AUTO MODE: ON" if on else "AUTO MODE: OFF")
        self.auto_state.setStyleSheet(f"color:{C.GREEN if on else C.DIM};font-size:16px;font-weight:700")
        pick = BY_ID.get(S.get("active"), {}).get("name", "") if (on and S.get("active_auto")) else ""
        self.auto_pick.setText(f"Auto picked: {pick}"); self.auto_pick.setVisible(bool(pick))
        self.auto_pick.setToolTip(self._why if S.get("tooltips", True) else "")
        self.dot.setStyleSheet(f"color:{C.GREEN if on else C.DIM};font-size:16px")
        if hasattr(self, "m_auto") and self.m_auto.isChecked() != on:
            self.m_auto.blockSignals(True); self.m_auto.setChecked(on); self.m_auto.blockSignals(False)

    def set_opt_label(self):
        self.opt_lab.setText(f"Last optimized: {S.get('last_optimized') or 'not yet'}")

    def on_auto(self, on):
        S["auto_mode"] = bool(on); save_settings(S); self.set_auto_label()
        if on:
            self.pick_best()

    def derive_answers(self):
        cfg = S.get("config", {}).get(self.cur_id or "", {})
        return optimizer.derive_answers(S.get("last_answers"), profiler.profile(cfg.get("model", ""), self.hw), self.hw)

    def pick_best(self):
        self.apply_answers(self.derive_answers())

    def run_auto(self):
        dlg = dialogs.AutoDialog(self, self.derive_answers())
        if not dlg.exec():
            return
        self.apply_answers(dlg.answers)

    def apply_answers(self, a):
        S["last_answers"] = a; save_settings(S)
        res = choose_engine(a, self.hw)
        usable = [r for r in res if engine_state(BY_ID[r[1]]) not in ("set up by hand", "needs Linux")]
        res = usable or res      # do not recommend what this computer cannot get with one click
        if not res:
            QMessageBox.information(self, "Auto mode", "No engine fits those answers."); return
        best = res[0][1]
        cfg = S.get("config", {}).get(self.cur_id or "", {})
        ex = optimizer.explain(best, res, a, profiler.profile(cfg.get("model", ""), self.hw), self.hw)
        self._scores = {i: sc for sc, i, _ in res}; self._why = ex["summary"]
        S["recommended"] = best; S["last_optimized"] = datetime.datetime.now().strftime("%b %d, %I:%M %p")
        self.use_selected(best, auto=True); self.set_opt_label()
        for i, e in enumerate(self.vis):
            if e["id"] == best:
                self.listw.setCurrentRow(i); break
        log.info("auto answers %s -> %s", a, best)
        txt = [f"<p><b>{ex['summary']}</b></p>", "<p><b>Your answers</b></p>"]
        for key, q, opts in QUESTIONS:
            txt.append(f"{q}<br><i>{dict(opts)[a[key]]}</i><br>")
        txt.append("<p><b>Reasons</b></p><ul>")
        for r in ex["reasons"]:
            txt.append(f"<li>It {r}</li>")
        txt.append("</ul><p><b>Runners up</b></p><ul>")
        for nm, why in ex["runners"]:
            txt.append(f"<li>{nm}: {why}</li>")
        txt.append("</ul>")
        self._explain_html = "".join(txt)
        self.refresh_why(); self.f_engine.btn.setChecked(True)
        self.tabs.setCurrentIndex(TAB_WHY); self.set_auto_label()
        self.ra.load(re.sub(r"<[^>]+>", " ", self.why_text()))

    def optimize(self):
        if self.cur_id:
            S.get("config", {}).pop(self.cur_id, None)
        S["last_optimized"] = datetime.datetime.now().strftime("%b %d, %I:%M %p"); save_settings(S); self.set_opt_label()
        self.load_cfg(self.cur_id) if self.cur_id else None
        self._pick_after_hw = bool(S.get("auto_mode")); self.detect_hardware()

    # ------------------------------------------------------------------ dialogs
    def show_settings(self):
        old = (S.get("skin"), S.get("zoom"), S.get("show_info_engines"))
        dlg = dialogs.SettingsDialog(self)
        if dlg.exec():
            skins.apply(S.get("skin"), C)
            if old != (S.get("skin"), S.get("zoom"), S.get("show_info_engines")) or dlg.reset_done:
                self.rebuild(); self.build_menu()
            else:
                self.apply_tips()
            for b in self.bars:
                b.setVisible(S.get("read_aloud_buttons", True))
            self.chip_row.setVisible(S.get("show_legend", True))
            for h in self.hints:
                h.setVisible(S.get("beginner_help", True))
            setup_logging(); self.refresh_plan()
            if dlg.rewelcome:
                self.welcome()

    def about(self):
        dialogs.AboutDialog(self, self.hw, len(ENGINES)).exec()

    def welcome(self):
        S["welcomed"] = True; save_settings(S)
        dlg = dialogs.WelcomeDialog(self)
        if dlg.exec():
            self.auto_btn.setChecked(True)

    def closeEvent(self, ev):
        self.ra.halt()
        if S.get("hide_to_tray", True):
            ev.ignore(); self.hide(); log.info("window hidden to tray")
        else:
            log.info("exit"); QApplication.instance().quit()


INSTANCE_KEY = os.environ.get("ENGINE_HUB_INSTANCE", "VectorNine.EngineHub.1.single")  # tests set their own so they never hit a real copy


def main():
    sys.excepthook = crash_hook
    setup_logging(); log.info("start; python %s", sys.version.split()[0])
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VectorNine.EngineHub.1")
    except Exception:
        pass
    app = QApplication(sys.argv); app.setApplicationName(C.APP)
    C.link_colour(app)
    app.setStyleSheet(C.build_style(S.get("zoom", 100) / 100.0)); app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)
    # One copy only: a second launch just brings the first window forward and exits.
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    _sock = QLocalSocket(); _sock.connectToServer(INSTANCE_KEY)
    if _sock.waitForConnected(500):
        _sock.write(b"show"); _sock.flush(); _sock.waitForBytesWritten(500)
        log.info("already running; asked the running copy to show its window")
        sys.exit(0)
    QLocalServer.removeServer(INSTANCE_KEY)
    _server = QLocalServer(app); _server.listen(INSTANCE_KEY)
    launcher.init(C.DATA)
    win = Hub()
    def _bring_forward():
        win.showNormal(); win.raise_(); win.activateWindow()
    def _on_second_launch():
        c = _server.nextPendingConnection()
        if c:
            c.readyRead.connect(lambda: (c.readAll(), _bring_forward())); c.disconnected.connect(c.deleteLater)
            if c.bytesAvailable():
                c.readAll(); _bring_forward()
    _server.newConnection.connect(_on_second_launch)
    C.set_taskbar_identity(win.winId())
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
    stu = QAction("Open Studio (chat, code, 3D)", menu)
    stu.triggered.connect(lambda: (win.show(), win.open_studio())); menu.addAction(stu)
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
    ab = QAction("About Engine Hub", menu); ab.triggered.connect(lambda: (win.show(), win.about())); menu.addAction(ab)
    logs = QAction("Open log folder", menu); logs.triggered.connect(lambda: plat.open_path(C.LOGS)); menu.addAction(logs)
    q = QAction("Quit Engine Hub", menu); q.triggered.connect(lambda: (log.info("exit"), app.quit())); menu.addAction(q)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: (win.show(), win.raise_()) if r == QSystemTrayIcon.Trigger else None)
    win.tray_cb = refresh_tray; refresh_tray(); tray.show()
    # The window opens on every normal start. Only "--tray" starts it hidden in the tray.
    if "--tray" not in sys.argv:
        win.show(); win.raise_(); win.activateWindow()
    if "--shot" in sys.argv:
        out = sys.argv[sys.argv.index("--shot") + 1]
        QTimer.singleShot(12000, lambda: (win.grab().save(out), app.quit()))
    sys.exit(app.exec())

