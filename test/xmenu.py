import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QMenu
app = QApplication([])
import main
T = os.path.dirname(os.path.abspath(__file__))
w = main.MainWindow(); ed = w.ed
for n in ("red.mp4","blue.mp4","green.mp4"):
    ed.import_media(f"{T}/{n}"); ed.add_clip(os.path.abspath(f"{T}/{n}"))
def show(self,*a,**k):
    for x in self.actions():
        if x.menu() and "Fade" in x.text():
            print(x.text(), "enabled" if x.isEnabled() else "DISABLED", [y.text() for y in x.menu().actions()])
class FM(QMenu):
    exec = show
main.QMenu = FM
for i in (0, 2):
    print("clip", i); w.timeline_menu(("v", i, "m"), float(i), w.pos())
