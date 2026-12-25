"""Engine Hub - Windows tray program that picks and configures local AI engines.
Run: pythonw app.py   (needs PySide6, see requirements.txt)
This file only starts the program. The pieces:
  core.py      settings, logs, icons, read aloud, style sheet     skins.py     colour themes
  sysinfo.py   hardware reading     hwdetail.py  memory sticks, P/E cores, GPU back ends
  profiler.py / optimizer.py / executor.py   facts, ranking, record keeping
  perf.py      memory plan and speed estimate     launcher.py  one-click start and stop (llama.cpp)
  panels.py    drawn widgets      dialogs.py   settings, about, profiles      hubwin.py   the window
Never stops or touches other engines that are already running (for example Strata)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import self_test
        code = self_test.run(sys.argv[sys.argv.index("--self-test") + 1])
        os._exit(code)
    import hubwin
    hubwin.main()
