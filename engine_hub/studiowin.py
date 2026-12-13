"""The Studio window: a Qt window around the local Studio web page (studio.py). The native folder picker lives here, so only a click
inside this app can give Studio a folder. Reusable: StudioWindow(parent=None) and nothing else is needed."""
import threading
from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtWidgets import QMainWindow, QFileDialog, QApplication
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings

import studio


class StudioWindow(QMainWindow):
    pick_req = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Engine Hub Studio")
        self._ev = threading.Event(); self._result = ""
        self.view = QWebEngineView(self)
        st = self.view.settings()
        st.setAttribute(QWebEngineSettings.JavascriptCanAccessClipboard, True)
        st.setAttribute(QWebEngineSettings.WebGLEnabled, True)
        st.setAttribute(QWebEngineSettings.Accelerated2dCanvasEnabled, True)
        self.setCentralWidget(self.view)
        self.pick_req.connect(self._do_pick, Qt.QueuedConnection)
        studio.set_picker(self._picker)
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1320, scr.width() - 60), min(860, scr.height() - 80))
        self.setMinimumSize(520, 420)
        self._loaded = False

    def load(self):
        if not self._loaded:
            self.view.setUrl(QUrl(studio.url())); self._loaded = True

    def show_studio(self):
        self.load(); self.show(); self.raise_(); self.activateWindow()

    # called from the web server's thread
    def _picker(self, mode):
        self._ev.clear(); self._result = ""
        self.pick_req.emit(mode)
        self._ev.wait(600)
        return self._result

    def _do_pick(self, mode):
        self.show(); self.raise_(); self.activateWindow()
        msg = "Pick a folder Studio may read and write" if mode == "write" else "Pick a folder Studio may only read"
        d = QFileDialog.getExistingDirectory(self, msg, "")
        self._result = d or ""; self._ev.set()
