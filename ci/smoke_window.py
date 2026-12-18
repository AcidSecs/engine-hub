"""Smoke test for every platform: builds the Engine Hub window with no screen (offscreen) and selects every engine once.
Run: python ci/smoke_window.py     (exit code 0 = passed)"""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine_hub"))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import plat, core, hubwin, sysinfo
print("platform:", plat.NAME, "| data folder:", core.DATA)
hw = sysinfo.detect()
print("cpu:", hw["cpu"], "| ram_gb:", hw["ram_gb"], "| os:", hw["os"])
h = hubwin.Hub()
assert len(h.vis) > 40, "engine list is too short"
for i, e in enumerate(h.vis):
    h.listw.setCurrentRow(i); h.show_entry(); h.sync_run_button()
print("window built and walked %d engines" % len(h.vis))

import harnesswin
d = harnesswin.AgentToolsDialog(); d.listw.setCurrentRow(3); d.table.rowCount()
assert d.listw.count() > 20 and d.table.rowCount() > 20
print("agent tools window built with %d tools" % d.listw.count())
