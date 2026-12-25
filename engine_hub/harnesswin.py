"""The "Agent tools" window: pick a coding agent, skill, hook, connector or plugin, see in plain words whether it works with the engine and model
that are running now, and set it up. Logic is in harness_catalog.py, gateway.py and compat.py; this file only draws the window.
Reusable: AgentToolsDialog(parent=None). Tooltips follow the Hub setting. Read aloud bar included."""
import os, sys, json, html
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QListWidget, QListWidgetItem, QTextBrowser,
                               QPlainTextEdit, QTabWidget, QWidget, QTableWidget, QTableWidgetItem, QHeaderView, QApplication, QMessageBox, QSplitter, QCheckBox)
import core as C
from core import S, ReadAloud, ReadAloudBar, save_settings
import plat
import harness_catalog as HC
import gateway, compat

MARK = {"works": "\u2714", "fix": "\u25D0", "fail": "\u2716", "untested": "\u2022", "n/a": "\u2013"}
WORDS = {"works": "Works", "fix": "Works with the Hub's help", "fail": "Does not work yet", "untested": "Not tested yet", "n/a": "Nothing to test"}
COLORS = {"works": "#3fb950", "fix": "#d29922", "fail": "#f85149", "untested": "#8b949e", "n/a": "#8b949e"}


def _tip(w, text):
    w.setToolTip(text if S.get("tooltips", True) else "")


def data_folder():
    d = os.path.join(plat.data_dir(), "agent_configs"); os.makedirs(d, exist_ok=True); return d


class TestThread(QThread):
    step = Signal(str, str)
    done = Signal(dict)

    def __init__(self, base, key, model, root):
        super().__init__(); self.a = (base, key, model, root)

    def run(self):
        def prog(cid, r):
            self.step.emit(cid, r["status"])
        self.done.emit(compat.run(*self.a, progress=prog))


def write_setup(item, ctx):
    """Writes the set-up files for one tool into its own folder under the Hub data folder. Never touches the tool's own settings.
    Returns (folder, [files written], text for the person)."""
    r = HC.recipe(item["id"], ctx); d = os.path.join(data_folder(), item["id"]); os.makedirs(d, exist_ok=True); files = []
    if r.get("text"):
        fn = r.get("file") or "setup.txt"
        p = os.path.join(d, fn)
        with open(p, "w", encoding="utf-8") as f:
            f.write(r["text"] + ("\n" if not r["text"].endswith("\n") else ""))
        files.append(p)
    if r.get("run") or r.get("env"):
        win = sys.platform.startswith("win")
        p = os.path.join(d, "start_%s.%s" % (item["id"], "cmd" if win else "sh"))
        lines = ["@echo off"] if win else ["#!/bin/sh"]
        for k, v in (r.get("env") or {}).items():
            lines.append(("set %s=%s" if win else 'export %s="%s"') % (k, v))
        if r.get("run"):
            lines.append(r["run"])
        with open(p, "w", encoding="utf-8", newline="\r\n" if win else "\n") as f:
            f.write("\n".join(lines) + "\n")
        if not win:
            os.chmod(p, 0o755)
        files.append(p)
    return d, files, r


class AgentToolsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle("Agent tools: harnesses, skills, hooks, connectors, plugins")
        self.resize(1180, 800); self.checks = {}; self.thread = None; self.ra = ReadAloud(); self.cur = None
        v = QVBoxLayout(self); v.setSpacing(8)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setTextFormat(Qt.RichText); v.addWidget(self.status)
        row = QHBoxLayout(); v.addLayout(row)
        self.gw_btn = QPushButton(); self.gw_btn.clicked.connect(self.toggle_gateway)
        self.test_btn = QPushButton("Test my engine and model"); self.test_btn.clicked.connect(self.run_test)
        _tip(self.gw_btn, "The gateway is one local address that agent tools use. It speaks the OpenAI and Anthropic styles, swaps in the model that is loaded and repairs tool calls.")
        _tip(self.test_btn, "Runs about nine quick checks on the running engine and model: answers, streaming, tool calls, a long prompt and the Anthropic style. One test covers every tool in the list.")
        self.sh_box = QCheckBox("Stranger Shield"); self.sh_box.setChecked(bool(S.get("stranger_shield", True)))
        gateway.set_shield(self.sh_box.isChecked()); self.sh_box.toggled.connect(self.set_shield)
        _tip(self.sh_box, "Keeps any model from obeying orders that a stranger hid in a web page, a mail or a tool answer. When the model wants to send, delete, save or run something you did not ask for, you get a question in the chat. Answer yes to allow exactly that. It works in the gateway and at the engine's own address.")
        self.door_box = QCheckBox("Guard the engine's own address"); self.door_box.setChecked(bool(S.get("front_door", True)))
        self.door_box.toggled.connect(self.set_door)
        _tip(self.door_box, "Some programs talk to the engine directly and not to the gateway. With this on, the shield answers at the engine's address and the engine itself sits behind it, on a hidden port. Turn it off only if a program does not get along with it. It counts from the next start of an engine.")
        self.auto_box = QCheckBox("Start the gateway with every engine"); self.auto_box.setChecked(bool(S.get("gateway_auto", True)))
        self.auto_box.toggled.connect(lambda on: (S.__setitem__("gateway_auto", bool(on)), save_settings(S)))
        _tip(self.auto_box, "The gateway is the address for agent tools. With this on, it comes up by itself when you start an engine in the Hub.")
        row.addWidget(self.gw_btn); row.addWidget(self.test_btn); row.addWidget(self.sh_box); row.addWidget(self.door_box); row.addWidget(self.auto_box); row.addStretch()
        self.prog = QLabel(""); row.addWidget(self.prog)
        self.tabs = QTabWidget(); v.addWidget(self.tabs, 1)
        self.tabs.currentChanged.connect(lambda _i: QTimer.singleShot(0, self.table.resizeRowsToContents) if hasattr(self, "table") else None)
        # ---- tab 1: pick a tool
        pick = QWidget(); self.tabs.addTab(pick, "Pick a tool"); pl = QHBoxLayout(pick)
        left = QVBoxLayout(); pl.addLayout(left, 2)
        self.filter = QComboBox(); self.filter.addItem("Everything", "all")
        for k, n in HC.KINDS:
            self.filter.addItem(n, k)
        self.filter.currentIndexChanged.connect(self.fill_list); _tip(self.filter, "Show only one kind of tool.")
        left.addWidget(self.filter)
        self.listw = QListWidget(); self.listw.currentRowChanged.connect(self.show_item); left.addWidget(self.listw, 1)
        _tip(self.listw, "Click a tool to read about it. The mark in front shows whether it works with your running engine and model.")
        right = QVBoxLayout(); pl.addLayout(right, 5)
        self.detail = QTextBrowser(); self.detail.setOpenExternalLinks(True); right.addWidget(self.detail, 3)
        self.recipe = QPlainTextEdit(); self.recipe.setReadOnly(True); self.recipe.setMaximumHeight(190); right.addWidget(self.recipe, 2)
        _tip(self.recipe, "The exact settings for this tool. Nothing is written until you press Set up.")
        b = QHBoxLayout(); right.addLayout(b)
        self.setup_btn = QPushButton("Set up this tool"); self.setup_btn.clicked.connect(self.do_setup)
        self.copy_btn = QPushButton("Copy the settings"); self.copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.recipe.toPlainText()))
        self.open_btn = QPushButton("Open the settings folder"); self.open_btn.clicked.connect(self.open_folder)
        self.link_btn = QPushButton("Project page"); self.link_btn.clicked.connect(lambda: self.cur and plat.open_path(self.cur["link"]))
        _tip(self.setup_btn, "Writes the settings and a small start file into this tool's own folder inside Engine Hub's data folder. It never changes the tool's own settings, and it tells you the exact path.")
        _tip(self.copy_btn, "Copies the settings text so you can paste it where the tool wants it.")
        _tip(self.open_btn, "Opens the folder where Engine Hub wrote this tool's files.")
        _tip(self.link_btn, "Opens the tool's own page so you download it from the source.")
        for x in (self.setup_btn, self.copy_btn, self.open_btn, self.link_btn):
            b.addWidget(x)
        # ---- tab 2: matrix
        self.table = QTableWidget(0, 4); self.table.setHorizontalHeaderLabels(["Tool", "Kind", "With my engine and model", "Why"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch); self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setWordWrap(True); self.tabs.addTab(self.table, "Works with my engine?")
        _tip(self.table, "Every tool, with a plain-English verdict for the engine and model that are running now.")
        self.bar = ReadAloudBar(self.ra); self.bar.setVisible(S.get("read_aloud_buttons", True)); v.addWidget(self.bar)
        close = QPushButton("Close"); close.clicked.connect(self.accept); v.addWidget(close)
        self.refresh_state(); self.fill_list(); self.fill_table()

    # ---- state
    def hub(self):
        return gateway.upstream_from_hub()

    def ctx(self):
        if not gateway.running():
            gateway.start()
        r = gateway.root_url(); u = self.hub()
        return {"root": r, "base": r + "/v1", "model": u.get("model") or "", "key": "enginehub"}

    def refresh_state(self):
        u = self.hub(); self.checks = compat.saved_for(u.get("engine"), u.get("model")) if u.get("base") else {}
        eng = (u.get("engine") or "none").replace("<", "")
        self.status.setText("<b>Engine:</b> %s &nbsp; <b>Model:</b> %s &nbsp; <b>Gateway:</b> %s &nbsp; <b>Stranger Shield:</b> %s" % (
            eng if u.get("base") else "none running (start one in Engine Hub first)", html.escape(u.get("model") or "not known"),
            gateway.root_url() if gateway.running() else "off", "on" if gateway.shield_on() else "off"))
        self.gw_btn.setText("Stop the gateway" if gateway.running() else "Start the gateway")
        self.test_btn.setEnabled(bool(u.get("base")))

    def set_shield(self, on):
        S["stranger_shield"] = bool(on); gateway.set_shield(on); save_settings(S); self.refresh_state()

    def set_door(self, on):
        S["front_door"] = bool(on); save_settings(S)
        self.prog.setText("Counts from the next start of an engine.")

    def toggle_gateway(self):
        gateway.stop() if gateway.running() else gateway.start(); self.refresh_state()

    # ---- list
    def fill_list(self):
        self.listw.blockSignals(True); self.listw.clear(); k = self.filter.currentData()
        self.visible = HC.by_kind(k)
        for it in self.visible:
            lab, _ = compat.verdict(it, self.checks)
            self.listw.addItem("%s  %s" % (MARK[lab], it["name"]))
        self.listw.blockSignals(False)
        if self.visible:
            self.listw.setCurrentRow(0)

    def fill_table(self):
        rows = compat.matrix(self.checks); self.table.setRowCount(len(rows))
        for r, (it, lab, why) in enumerate(rows):
            for c, t in enumerate((it["name"], dict(HC.KINDS)[it["kind"]], "%s  %s" % (MARK[lab], WORDS[lab]), why)):
                self.table.setItem(r, c, QTableWidgetItem(t))
        self.table.resizeColumnsToContents(); self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch); self.table.resizeRowsToContents()
        QTimer.singleShot(0, self.table.resizeRowsToContents)      # again when the columns have their real width, or the rows are far too high

    def show_item(self, row):
        if row < 0 or row >= len(self.visible):
            return
        it = self.visible[row]; self.cur = it; lab, why = compat.verdict(it, self.checks)
        r = HC.recipe(it["id"], self.ctx() if gateway.running() else {"root": "http://127.0.0.1:11500", "base": "http://127.0.0.1:11500/v1", "model": self.hub().get("model") or "", "key": "enginehub"})
        e = html.escape
        self.detail.setHtml(
            "<h2>%s</h2><p><b style='color:%s'>%s %s</b> &mdash; %s</p><p>%s</p><p><b>How it works.</b> %s</p><p><b>Why it exists.</b> %s</p>"
            "<p><b>Best for.</b> %s</p><p><b>When to use it.</b> %s</p><p><b>Needs from the engine and model:</b> %s</p>" % (
                e(it["name"]), COLORS[lab], MARK[lab], WORDS[lab], e(why), e(it["short"]), e(it["how"]), e(it["why"]), e(it["best"]), e(it["when"]),
                e(", ".join(it["needs"]) or "nothing (it does not talk to the model)")))
        self.recipe.setPlainText(r.get("title", "") + "\n\n" + (r.get("text") or "\n".join("%s=%s" % kv for kv in (r.get("env") or {}).items()) + "\n" + (r.get("run") or "")))
        self.ra.load(self.detail.toPlainText())
        self.open_btn.setEnabled(os.path.isdir(os.path.join(data_folder(), it["id"])))

    # ---- actions
    def do_setup(self):
        if not self.cur:
            return
        d, files, r = write_setup(self.cur, self.ctx()); self.refresh_state(); self.open_btn.setEnabled(True)
        QMessageBox.information(self, "Set up", "Files for %s were written to:\n\n%s\n\n%s\n\nYour tool's own settings were not changed. %s" % (
            self.cur["name"], d, "\n".join(os.path.basename(f) for f in files),
            "Run the start file to launch it already connected." if r.get("run") else "Copy the text into the tool where it asks for it."))

    def open_folder(self):
        if self.cur:
            plat.open_path(os.path.join(data_folder(), self.cur["id"]))

    def run_test(self):
        u = self.hub()
        if not u.get("base"):
            return
        c = self.ctx(); self.refresh_state(); self.test_btn.setEnabled(False); self.prog.setText("Testing...")
        self.thread = TestThread(u["base"], u.get("key") or "", u.get("model") or "", c["root"])
        self.thread.step.connect(lambda cid, st: self.prog.setText("%s: %s" % (dict(compat.CHECKS).get(cid, cid), st)))
        self.thread.done.connect(lambda res: self.test_done(u, res)); self.thread.start()

    def test_done(self, u, res):
        compat.save(u.get("engine"), u.get("model"), res); self.checks = res; self.prog.setText("Test finished")
        self.test_btn.setEnabled(True); self.fill_list(); self.fill_table(); self.tabs.setCurrentIndex(1)

    def done(self, r):
        self.ra.halt(); super().done(r)
