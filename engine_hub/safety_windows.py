"""Two small windows: the security log (what Stranger Shield took out or held back) and the credits with the licence texts. Reusable module."""
import html, os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QListWidget, QPushButton, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout)
import core as C
from core import S, ReadAloud, ReadAloudBar
import plat, security_log

HERE = os.path.dirname(os.path.abspath(__file__))


def _tip(w, t):
    w.setToolTip(t if S.get("tooltips", True) else "")


def text_file(name):
    """CREDITS.md and licenses/ are next to the source code, or inside the packaged program."""
    for base in (HERE, os.path.dirname(HERE)):
        p = os.path.join(base, *name.split("/"))
        if os.path.exists(p):
            return p
    return None


class SecurityLogDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle("Security log"); self.resize(1080, 680); self.ra = ReadAloud()
        v = QVBoxLayout(self); v.setSpacing(8)
        t = QLabel("<b>What Stranger Shield and the Hub's doors did.</b> An order that a stranger hid in a page, a mail or a file is taken out. An action you did not ask for is held back, "
                   "and a web page that tries to use the Hub is refused. The log stays on this computer. Passwords and keys are blacked out.")
        t.setWordWrap(True); t.setTextFormat(Qt.RichText); v.addWidget(t)
        row = QHBoxLayout(); v.addLayout(row)
        self.kind = QComboBox(); self.kind.addItem("Everything", "")
        for k, n in security_log.KINDS.items():
            self.kind.addItem(n, k)
        self.kind.currentIndexChanged.connect(self.fill); _tip(self.kind, "Show only one kind of entry.")
        b = QPushButton("Refresh"); b.clicked.connect(self.fill); _tip(b, "Reads the log again.")
        o = QPushButton("Open the log folder"); o.clicked.connect(lambda: plat.open_path(os.path.dirname(security_log.FILE))); _tip(o, "Opens the folder that holds security_log.jsonl.")
        row.addWidget(self.kind); row.addWidget(b); row.addWidget(o); row.addStretch(); self.count = QLabel(""); row.addWidget(self.count)
        self.table = QTableWidget(0, 4); self.table.setHorizontalHeaderLabels(["When", "What happened", "What it was", "Why"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers); self.table.setSelectionBehavior(QAbstractItemView.SelectRows); self.table.setWordWrap(True)
        h = self.table.horizontalHeader(); h.setSectionResizeMode(2, QHeaderView.Stretch); h.setSectionResizeMode(3, QHeaderView.Stretch); v.addWidget(self.table, 1)
        self.table.verticalHeader().setVisible(False)
        self.bar = ReadAloudBar(self.ra); self.bar.setVisible(S.get("read_aloud_buttons", True)); v.addWidget(self.bar)
        c = QPushButton("Close"); c.clicked.connect(self.accept); v.addWidget(c)
        self.fill()

    def fill(self, *_):
        k = self.kind.currentData(); rows = [x for x in security_log.read() if not k or x.get("kind") == k]
        self.table.setRowCount(len(rows)); say = []
        for r, x in enumerate(rows):
            name = security_log.KINDS.get(x.get("kind"), str(x.get("kind", "")))
            cells = (str(x.get("time", "")).replace("T", "  "), name, str(x.get("what", "")), str(x.get("why", "")))
            for i, s in enumerate(cells):
                self.table.setItem(r, i, QTableWidgetItem(s))      # plain text only: what a stranger wrote is never shown as a page
            if r < 20:
                say.append("%s. %s" % (name, x.get("why", "")))
        self.table.resizeColumnToContents(0); self.table.resizeColumnToContents(1); self.table.resizeRowsToContents()
        self.count.setText("%d entries" % len(rows) if rows else "Nothing yet. That is good news.")
        self.ra.load(" ".join(say) or "Nothing yet. That is good news.")

    def done(self, r):
        self.ra.halt(); super().done(r)


class CreditsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle("Credits and licences"); self.resize(1080, 720); self.ra = ReadAloud()
        v = QVBoxLayout(self); v.setSpacing(8); row = QHBoxLayout(); v.addLayout(row, 1)
        self.listw = QListWidget(); self.listw.setMaximumWidth(230); row.addWidget(self.listw)
        self.view = QTextBrowser(); self.view.setOpenExternalLinks(True); row.addWidget(self.view, 1)
        self.files = [("Thank you", text_file("CREDITS.md")), ("Engine Hub", text_file("licenses/Engine Hub.txt") or text_file("LICENSE"))]
        d = text_file("licenses")
        if d:
            self.files += [(os.path.splitext(f)[0], os.path.join(d, f)) for f in sorted(os.listdir(d), key=str.lower) if f.endswith(".txt") and f != "Engine Hub.txt"]
        ofl, three = text_file("assets/fonts/OFL.txt"), text_file("web/vendor/three/LICENSE")
        self.files += [(n, p) for n, p in (("Fira Sans", ofl), ("three.js", three)) if p]
        self.listw.addItems([n for n, _p in self.files]); self.listw.currentRowChanged.connect(self.show_file)
        _tip(self.listw, "Pick a name to read its licence.")
        self.bar = ReadAloudBar(self.ra); self.bar.setVisible(S.get("read_aloud_buttons", True)); v.addWidget(self.bar)
        c = QPushButton("Close"); c.clicked.connect(self.accept); v.addWidget(c)
        self.listw.setCurrentRow(0)

    def show_file(self, i):
        n, p = self.files[i]
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                t = f.read()
        except (OSError, TypeError):
            t = "This text is missing. You find it at " + C.REPO_URL
        if p and p.endswith(".md"):
            self.view.setMarkdown(t)
        else:
            self.view.setHtml("<pre style='white-space:pre-wrap'>%s</pre>" % html.escape(t))
        self.ra.load(self.view.toPlainText()[:20000])

    def done(self, r):
        self.ra.halt(); super().done(r)
