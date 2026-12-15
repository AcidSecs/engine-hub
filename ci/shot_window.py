"""Saves a picture of the Engine Hub window (offscreen). Run: python ci/shot_window.py out.png"""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine_hub"))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import hubwin
h = hubwin.Hub(); h.resize(1100, 760); h.show(); app.processEvents(); h.listw.setCurrentRow(0); h.show_entry(); app.processEvents()
h.grab().save(sys.argv[1] if len(sys.argv) > 1 else "shot.png")
print("saved")
