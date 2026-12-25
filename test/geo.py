import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main
w = main.MainWindow(); w.show()
t=time.time()
while time.time()-t<1: app.processEvents()
print("screen", app.primaryScreen().availableGeometry(), "frame", w.frameGeometry())
