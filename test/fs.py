import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QProcess
app = QApplication([])
import main
w = main.MainWindow(); w._startup=True; w.showMaximized()
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
spin(0.6); print("startup maximized:", w.isMaximized(), "fullscreen:", w.isFullScreen())
w._startup=False; w.showNormal(); spin(0.4); w.showMaximized(); spin(0.6)
print("after square btn -> fullscreen:", w.isFullScreen())
w.toggle_fullscreen(); spin(0.4); print("after exit: fullscreen", w.isFullScreen(), w.fs_act.text())
calls=[]; QProcess.startDetached=staticmethod(lambda a,b: calls.append((a,b)) or True)
app.quit = lambda: calls.append("quit"); main.QApplication.quit=staticmethod(lambda: calls.append("quit"))
w.refresh_app(); print("refresh:", calls)
