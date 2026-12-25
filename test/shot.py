import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main
main.dark(app)
w = main.MainWindow(); w.show(); ed = w.ed
T = os.path.dirname(os.path.abspath(__file__))
ed.load(T+"/t.vproj.json")
import time
t0=time.time()
while time.time()-t0<4: app.processEvents(); time.sleep(0.02)
ed.select("v",1); ed.set_playhead(2.0)
app.processEvents(); w.timeline.canvas.fit(); app.processEvents()
w.grab().save(T+"/shot.png")
