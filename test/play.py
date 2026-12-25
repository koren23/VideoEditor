import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main; main.dark(app)
w = main.MainWindow(); w.show(); ed = w.ed
T = os.path.dirname(os.path.abspath(__file__))
ed.load(T+"/t.vproj.json")
frames=[0]
w.preview.vitem.videoSink().videoFrameChanged.connect(lambda f: frames.__setitem__(0, frames[0]+1))
w.preview.video.p.errorOccurred.connect(lambda e,s: print("ERR",e,s))
def spin(sec):
    t0=time.time()
    while time.time()-t0<sec: app.processEvents(); time.sleep(0.01)
spin(8)   # let proxies build
print("proxy", [bool(m.proxy) for m in ed.project.media])
ed.set_playhead(0); spin(1)
w.preview.play()
for i in range(10):
    spin(1); print(f"t={ed.playhead:.2f} cur={w.preview.cur} frames={frames[0]} music={len(w.preview.music)} playing={w.preview.playing}")
    if not w.preview.playing: break
w.grab().save(T+"/shot2.png")
