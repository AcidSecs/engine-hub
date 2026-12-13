"""The "Where do you want to use this model?" window. Shown after a model is loaded and its health check passes.
Three choices: (a) in the browser, (b) in another program from the list (or add one), (c) just keep it running.
The logic is in publish.py, clients.py and chatpage.py; this file only draws the window."""
import os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit, QApplication,
                               QMessageBox, QFormLayout, QDialogButtonBox, QFileDialog, QFrame)
import core as C
from core import S
import publish, clients, chatpage


def _tip(w, text):
    w.setToolTip(text if S.get("tooltips", True) else "")


class AddProgramDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle("Add a program"); self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        info = QLabel("Tell Engine Hub about a chat window or interactive program. Only the name is needed. "
                      "If the program keeps its settings in a JSON file, give the file and the setting names and Engine Hub will fill in the address.\n"
                      "In the values you can use {base_url}, {model}, {api_key}, {host} and {port}.")
        info.setWordWrap(True); lay.addWidget(info)
        f = QFormLayout(); lay.addLayout(f)
        self.name = QLineEdit(); self.launch = QLineEdit(); self.url = QLineEdit(); self.cfgp = QLineEdit(); self.keys = QLineEdit()
        self.name.setPlaceholderText("for example My Chat App")
        self.launch.setPlaceholderText("full path of the program or script that starts it (optional)")
        self.url.setPlaceholderText("its web page, for example http://127.0.0.1:3000 (optional)")
        self.cfgp.setPlaceholderText("its settings file, ending in .json (optional)")
        self.keys.setPlaceholderText('setting names and values, for example: base_url={base_url}; model={model}')
        _tip(self.name, "The name shown in the list."); _tip(self.launch, "Engine Hub starts this hidden when the program is not already open.")
        _tip(self.url, "If something answers at this address, the program counts as already open."); _tip(self.cfgp, "A JSON settings file Engine Hub may update.")
        _tip(self.keys, "Pairs of setting=value, separated by semicolons. Only these settings are changed.")
        for lab, w in (("Name", self.name), ("Starts with", self.launch), ("Its page", self.url), ("Settings file", self.cfgp), ("Settings to fill in", self.keys)):
            f.addRow(lab, w)
        b = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel); b.accepted.connect(self.accept); b.rejected.connect(self.reject); lay.addWidget(b)

    def result_program(self):
        name = self.name.text().strip()
        if not name:
            return None
        h = {"type": "none"}
        if self.cfgp.text().strip() and self.keys.text().strip():
            pairs = {}
            for part in self.keys.text().split(";"):
                if "=" in part:
                    k, v = part.split("=", 1); pairs[k.strip()] = v.strip()
            h = {"type": "json_config", "path": self.cfgp.text().strip(), "set": pairs}
        return {"name": name, "launch": self.launch.text().strip(), "url": self.url.text().strip(), "handover": h}


class WhereDialog(QDialog):
    def __init__(self, parent, ra=None):
        super().__init__(parent); self.setWindowTitle("Where do you want to use this model?"); self.setMinimumWidth(640)
        self.ra = ra
        d = publish.read()
        lay = QVBoxLayout(self)
        t = QLabel("Where do you want to use this model?"); t.setStyleSheet("font-size:20px;font-weight:bold"); lay.addWidget(t)
        self.sub = QLabel(); self.sub.setWordWrap(True); lay.addWidget(self.sub)
        self.msg = QLabel(""); self.msg.setWordWrap(True)

        # a. browser
        url, own = chatpage.page_url(d) if d.get("state") == "running" else ("", False)
        self.a_btn = QPushButton("In my browser"); self.a_btn.setMinimumHeight(44); self.a_btn.clicked.connect(self.in_browser)
        _tip(self.a_btn, "Opens a chat page in your normal web browser. " + ("This engine has its own page, so that opens." if own else "This engine has no page of its own, so Engine Hub serves a simple chat page on your PC only."))
        lay.addWidget(self.a_btn)
        # b. other program
        row = QHBoxLayout(); self.b_btn = QPushButton("In another program"); self.b_btn.setMinimumHeight(44); self.b_btn.clicked.connect(self.in_program)
        self.combo = QComboBox(); self.fill_combo()
        _tip(self.b_btn, "Gives the chosen program the address, the model name and the key, and writes them into its settings where it can. It then opens the program.")
        _tip(self.combo, "Programs Engine Hub knows. Pick Add a program to teach it a new one.")
        row.addWidget(self.b_btn, 1); row.addWidget(self.combo, 2); lay.addLayout(row)
        self.note = QLabel(); self.note.setWordWrap(True); self.note.setStyleSheet("opacity:.7"); lay.addWidget(self.note)
        self.combo.currentIndexChanged.connect(self.show_note); self.show_note()
        # c. keep running
        self.c_btn = QPushButton("Just keep it running"); self.c_btn.setMinimumHeight(44); self.c_btn.clicked.connect(self.keep)
        _tip(self.c_btn, "Does nothing more. The address stays available in a file other programs can read, and you can copy it here.")
        lay.addWidget(self.c_btn)
        self.addr = QLineEdit(); self.addr.setReadOnly(True); self.copy = QPushButton("Copy address"); self.copy.clicked.connect(self.copy_addr)
        _tip(self.addr, "The address of the running model, in the common chat format."); _tip(self.copy, "Copies the address.")
        ar = QHBoxLayout(); ar.addWidget(self.addr, 1); ar.addWidget(self.copy); lay.addLayout(ar)
        lay.addWidget(self.msg)
        if ra is not None and S.get("read_aloud_buttons", True):
            self.bar = C.ReadAloudBar(ra); lay.addWidget(self.bar)
            ra.load("Where do you want to use this model? In my browser opens a chat page. In another program gives that program the address. "
                    "Just keep it running only shows the address to copy.")
        close = QPushButton("Close"); close.clicked.connect(self.accept); lay.addWidget(close)
        self.refresh()

    def refresh(self):
        d = publish.read(); run = d.get("state") == "running"
        self.sub.setText(("Model: <b>%s</b> in %s<br>Address: %s" % (d.get("model_name") or "(name not reported)", d.get("engine_name") or d.get("engine"), d.get("base_url")))
                         if run else "No model is running right now. Start one first.")
        self.sub.setTextFormat(Qt.RichText)
        for b in (self.a_btn, self.b_btn, self.c_btn, self.copy): b.setEnabled(run)
        self.addr.setText(d.get("base_url", "") if run else "")

    def fill_combo(self):
        self.combo.clear()
        for c in clients.load():
            self.combo.addItem(c["name"], c)
        self.combo.addItem("Add a program...", None)

    def show_note(self):
        c = self.combo.currentData()
        self.note.setText(c.get("note", "") if c else "Add a program: tell Engine Hub its name and how to start it.")

    def say(self, text):
        self.msg.setText(text)

    def in_browser(self):
        try:
            url, own = chatpage.open_chat()
            self.say("Opened %s in your browser." % url)
        except Exception as e:
            self.say("Could not open the browser page: %s" % e)

    def in_program(self):
        c = self.combo.currentData()
        if c is None:
            dlg = AddProgramDialog(self)
            if dlg.exec() == QDialog.Accepted:
                prog = dlg.result_program()
                if prog:
                    clients.save_custom(prog); self.fill_combo()
                    self.combo.setCurrentIndex(self.combo.count() - 2); self.say("Saved %s. Press the button again to use the model there." % prog["name"])
            else:
                self.combo.setCurrentIndex(0)
            return
        ok, m = clients.use(c)
        self.say(m if ok else "Could not finish: " + m)

    def keep(self):
        self.say("The model keeps running. Address to copy: %s" % publish.read().get("base_url", ""))

    def copy_addr(self):
        QApplication.clipboard().setText(self.addr.text()); self.say("Address copied.")

    def done(self, r):
        if self.ra is not None:
            try:
                self.ra.halt()
            except Exception:
                pass
        super().done(r)
