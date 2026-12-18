"""Dialog windows for Engine Hub: Settings, About, saved profiles, first-run welcome, Auto Mode questions."""
import plat
import os, sys, json, platform, urllib.parse
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox, QComboBox, QTabWidget,
                               QWidget, QLineEdit, QSpinBox, QFileDialog, QMessageBox, QListWidget, QApplication, QFrame)
import core as C
import skins
from core import S, save_settings, DEFAULTS
from optimizer import QUESTIONS


def support_email():
    return (S.get("support_email") or "").strip() or C.SUPPORT_EMAIL


def mailto(subject="Engine Hub feedback", extra="", to=None):
    body = (f"{extra}\n\n---\nEngine Hub {C.VERSION}\nWindows: {platform.version()}\n"
            "(Please describe what you were doing and what you expected. Add a screenshot if you can.)\n")
    return f"mailto:{to or support_email()}?subject={urllib.parse.quote(subject)}&body={urllib.parse.quote(body)}"


def open_mail(subject="Engine Hub feedback", extra="", to=None):
    plat.open_path(mailto(subject, extra, to))


def system_text(hw):
    g = ", ".join(f"{x['name']} {x['total_gb']} GB" for x in (hw or {}).get("gpus", [])) or "none found"
    return (f"Engine Hub {C.VERSION}\nWindows {platform.version()}\nGPUs: {g}\nCPU: {(hw or {}).get('cpu', '?')}\n"
            f"RAM: {(hw or {}).get('ram_gb', '?')} GB\nPython {sys.version.split()[0]}")


class AboutDialog(QDialog):
    def __init__(self, parent, hw=None, engine_count=0):
        super().__init__(parent); self.setWindowTitle("About Engine Hub"); self.resize(720, 760); self.hw = hw
        v = QVBoxLayout(self); v.setSpacing(10)
        logo = QLabel(); logo.setAlignment(Qt.AlignCenter)
        f = C.asset("logo.png")
        if os.path.isfile(f):
            pm = QPixmap(f); logo.setPixmap(pm.scaledToWidth(600, Qt.SmoothTransformation))
        else:
            logo.setPixmap(QPixmap(C.asset("icon.png")).scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        v.addWidget(logo)
        t = QLabel(f"<div style='text-align:center'><span style='font-size:26px;font-weight:700'>Engine Hub</span><br>"
                   f"<span style='color:{C.DIM}'>Version {C.VERSION} · {engine_count} engines</span><br><br>"
                   f"The right engine. The best configuration. Automatically.<br><br>"
                   f"<b>Created by {C.DEVELOPER}</b><br>Developer<br><br>"
                   f"<b>Agent tools:</b> Tools > Agent tools connects coding agents, skills, hooks, connectors and plugins to the running engine through a local gateway, and tests whether each one works.<br><br>"
                   f"{C.COMPANIES}<br>© 2026. Released under the MIT licence.</div>")
        t.setTextFormat(Qt.RichText); t.setAlignment(Qt.AlignCenter); t.setWordWrap(True); v.addWidget(t)
        row = QHBoxLayout(); v.addLayout(row)
        for text, fn in (("Send feedback", lambda: open_mail("Engine Hub feedback", "", C.FEEDBACK_EMAIL)),
                         ("Get support", lambda: open_mail("Engine Hub support")),
                         ("Project page on GitHub", lambda: plat.open_path(C.REPO_URL)),
                         ("Read the licence", self.licence)):
            b = QPushButton(text); b.clicked.connect(fn); row.addWidget(b)
        row2 = QHBoxLayout(); v.addLayout(row2)
        cp = QPushButton("Copy system details for a support email"); cp.clicked.connect(self.copy_sys); row2.addWidget(cp)
        ok = QPushButton("Close"); ok.clicked.connect(self.accept); row2.addWidget(ok)
        em = QLabel(f"<span style='color:{C.DIM}'>Support: {support_email()} · Feedback: {C.FEEDBACK_EMAIL}</span>"); em.setAlignment(Qt.AlignCenter); v.addWidget(em)

    def licence(self):
        f = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "LICENSE")
        if os.path.isfile(f):
            plat.open_path(f)
        else:
            plat.open_path(C.REPO_URL + "/blob/main/LICENSE")

    def copy_sys(self):
        QApplication.clipboard().setText(system_text(self.hw))


class WelcomeDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("Welcome to Engine Hub"); self.resize(600, 420)
        v = QVBoxLayout(self); v.setSpacing(12)
        h = QLabel("<span style='font-size:22px;font-weight:700'>Welcome. Three steps, no typing.</span>"); h.setTextFormat(Qt.RichText); v.addWidget(h)
        t = QLabel("<p><b>1. Look at the top.</b> The Hub has already read your graphics cards, memory and processor.</p>"
                   "<p><b>2. Pick your model.</b> On the Configuration tab press File and choose the model you downloaded.</p>"
                   "<p><b>3. Press Auto Mode.</b> The Hub chooses the engine and fills in every setting. "
                   "The Why this choice tab tells you why, in plain words.</p>"
                   f"<p style='color:{C.DIM}'>Everything can be changed by hand later. Hover over anything for a short explanation.</p>")
        t.setWordWrap(True); t.setTextFormat(Qt.RichText); v.addWidget(t, 1)
        row = QHBoxLayout(); row.addStretch(); v.addLayout(row)
        self.go = QPushButton("Turn on Auto Mode"); self.go.setObjectName("primary"); self.go.clicked.connect(self.accept)
        later = QPushButton("I will look around first"); later.clicked.connect(self.reject)
        row.addWidget(self.go); row.addWidget(later)


class ProfilesDialog(QDialog):
    """Saved profiles: one named bundle of engine + settings per model."""
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("Saved profiles"); self.resize(560, 420); self.chosen = None
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Each profile remembers an engine and all its settings for one model."))
        self.lst = QListWidget(); v.addWidget(self.lst, 1)
        self.fill()
        row = QHBoxLayout(); v.addLayout(row)
        load = QPushButton("Load"); load.clicked.connect(self.load)
        ren = QPushButton("Delete"); ren.clicked.connect(self.delete)
        close = QPushButton("Close"); close.clicked.connect(self.reject)
        row.addWidget(load); row.addWidget(ren); row.addStretch(); row.addWidget(close)
        self.lst.itemDoubleClicked.connect(lambda _i: self.load())

    def fill(self):
        self.lst.clear()
        for name, p in sorted(S.get("profiles", {}).items()):
            self.lst.addItem(f"{name}   ·   {p.get('engine', '?')}   ·   {os.path.basename(p.get('model', ''))}")
        self._names = sorted(S.get("profiles", {}).keys())

    def load(self):
        r = self.lst.currentRow()
        if r >= 0:
            self.chosen = self._names[r]; self.accept()

    def delete(self):
        r = self.lst.currentRow()
        if r >= 0 and QMessageBox.question(self, "Delete profile", f"Delete the profile '{self._names[r]}'?") == QMessageBox.Yes:
            S["profiles"].pop(self._names[r], None); save_settings(S); self.fill()


class AutoDialog(QDialog):
    def __init__(self, parent, defaults=None):
        super().__init__(parent); self.setWindowTitle("Auto mode questions"); self.resize(640, 500)
        self.answers = {}; self.boxes = {}
        v = QVBoxLayout(self)
        intro = QLabel("The same four questions every time. Answers the Hub could read from your PC are filled in for you.")
        intro.setWordWrap(True); v.addWidget(intro)
        last = defaults if defaults is not None else S.get("last_answers", {})
        for key, q, opts in QUESTIONS:
            lab = QLabel(q); lab.setStyleSheet(f"color:{C.ACCENT};font-weight:bold"); v.addWidget(lab)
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
        super().__init__(parent); self.setWindowTitle("Settings"); self.resize(640, 560)
        self.cbs = {}; self.parent_hub = parent
        v = QVBoxLayout(self)
        tabs = QTabWidget(); v.addWidget(tabs, 1)

        def page(title):
            w = QWidget(); lay = QVBoxLayout(w); lay.setSpacing(6); tabs.addTab(w, title); return lay

        def check(lay, key, text, tip):
            c = QCheckBox(text); c.setChecked(S.get(key, DEFAULTS[key]))
            if S.get("tooltips", True):
                c.setToolTip(tip)
            lay.addWidget(c); self.cbs[key] = c

        g = page("General")
        check(g, "start_at_signin", "Start Engine Hub when I sign in", "Adds or removes the Windows start-up entry.")
        check(g, "hide_to_tray", "Keep running in the tray when I close the window", "Off means closing the window quits the Hub.")
        g.addWidget(QLabel("Engine folder (where engines are downloaded). Takes effect after a restart."))
        r = QHBoxLayout(); self.root_edit = QLineEdit(S.get("engine_root") or C.ENGINE_ROOT); r.addWidget(self.root_edit, 1)
        b = QPushButton("Browse"); b.setObjectName("small"); b.clicked.connect(self.browse); r.addWidget(b); g.addLayout(r)
        g.addWidget(QLabel("Port used when the Hub starts an engine for you"))
        self.port = QSpinBox(); self.port.setRange(1024, 65535); self.port.setValue(int(S.get("server_port", 8080))); g.addWidget(self.port)
        wl = QPushButton("Show the welcome steps again"); wl.clicked.connect(self.again); g.addWidget(wl)
        g.addStretch()

        d = page("Display")
        d.addWidget(QLabel("Skin (colour theme)"))
        self.skin = QComboBox()
        for n in skins.ORDER:
            self.skin.addItem(n)
        self.skin.setCurrentText(S.get("skin", skins.DEFAULT)); d.addWidget(self.skin)
        self.skin_note = QLabel(""); self.skin_note.setWordWrap(True); self.skin_note.setStyleSheet(f"color:{C.DIM}")
        d.addWidget(self.skin_note); self.skin.currentTextChanged.connect(lambda n: self.skin_note.setText(skins.get(n)["note"]))
        self.skin_note.setText(skins.get(self.skin.currentText())["note"])
        d.addWidget(QLabel("Text size (percent)"))
        self.zoom = QSpinBox(); self.zoom.setRange(70, 200); self.zoom.setSingleStep(10); self.zoom.setSuffix(" %")
        self.zoom.setValue(int(S.get("zoom", 100))); d.addWidget(self.zoom)
        check(d, "show_legend", "Show the colour legend and graphics-card back ends", "The small key under the hardware strip.")
        check(d, "beginner_help", "Show a plain one-line help under each setting", "Turn off for a tighter, expert look.")
        check(d, "tooltips", "Show tooltips", "Little help notes when the mouse rests on something.")
        check(d, "read_aloud_buttons", "Show the Read aloud buttons", "Hides every Read aloud button when off.")
        check(d, "show_info_engines", "Show information-only entries in the engine list", "Grey entries that cannot be run on Windows.")
        d.addStretch()

        m = page("Memory plan")
        check(m, "plan_without_others", "Plan as if other programs were closed",
              "Shows the plan as it would look if the memory used by other programs (for example a running engine) were free.")
        m.addWidget(QLabel("The plan is a rough estimate. Other programs are never closed by the Hub."))
        m.addStretch()

        s = page("Support and data")
        check(s, "logs", "Write log files", "Plain text logs with no private content, kept for about 14 days.")
        lb = QPushButton("Open log folder"); lb.clicked.connect(lambda: plat.open_path(C.LOGS)); s.addWidget(lb)
        s.addWidget(QLabel(f"Support email (leave empty to use {C.SUPPORT_EMAIL})"))
        self.mail = QLineEdit(S.get("support_email", "")); s.addWidget(self.mail)
        row = QHBoxLayout(); s.addLayout(row)
        ex = QPushButton("Export my settings"); ex.clicked.connect(self.export)
        im = QPushButton("Import settings"); im.clicked.connect(self.import_)
        rs = QPushButton("Reset everything"); rs.clicked.connect(self.reset)
        for x in (ex, im, rs):
            row.addWidget(x)
        s.addStretch()

        row = QHBoxLayout(); v.addLayout(row); row.addStretch()
        ok = QPushButton("Save"); ok.setObjectName("primary"); ok.clicked.connect(self.save); row.addWidget(ok)
        no = QPushButton("Close"); no.clicked.connect(self.reject); row.addWidget(no)
        self.reset_done = False; self.rewelcome = False

    def browse(self):
        d = QFileDialog.getExistingDirectory(self, "Pick the engine folder", self.root_edit.text())
        if d:
            self.root_edit.setText(os.path.normpath(d))

    def again(self):
        self.rewelcome = True; QMessageBox.information(self, "Welcome", "The welcome steps will show when you press Save.")

    def export(self):
        f, _ = QFileDialog.getSaveFileName(self, "Export settings", "EngineHub_settings.json", "JSON (*.json)")
        if f:
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(S, fh, indent=2)

    def import_(self):
        f, _ = QFileDialog.getOpenFileName(self, "Import settings", "", "JSON (*.json)")
        if not f:
            return
        try:
            with open(f, "r", encoding="utf-8") as fh:
                d = json.load(fh)
            S.update({k: v for k, v in d.items() if k in DEFAULTS}); save_settings(S); self.reset_done = True
            QMessageBox.information(self, "Imported", "Settings imported.")
        except Exception as e:
            QMessageBox.warning(self, "Import failed", str(e))

    def reset(self):
        if QMessageBox.question(self, "Reset everything", "Put every setting, profile and choice back to the starting values?") == QMessageBox.Yes:
            S.clear(); S.update(json.loads(json.dumps(DEFAULTS))); save_settings(S); self.reset_done = True
            self.accept()

    def save(self):
        for k, c in self.cbs.items():
            S[k] = c.isChecked()
        S["skin"] = self.skin.currentText(); S["zoom"] = self.zoom.value(); S["server_port"] = self.port.value()
        S["support_email"] = self.mail.text().strip()
        root = self.root_edit.text().strip()
        S["engine_root"] = "" if os.path.normpath(root) == os.path.normpath(C.ENGINE_ROOT) else root
        save_settings(S)
        try:
            C.set_startup(S["start_at_signin"])
        except Exception:
            C.log.exception("startup entry failed")
        self.accept()
