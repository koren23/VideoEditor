import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main; main.dark(app)
w = main.MainWindow(); w.show(); ed = w.ed
T = os.path.dirname(os.path.abspath(__file__))
def spin(sec):
    t0=time.time()
    while time.time()-t0<sec: app.processEvents(); time.sleep(0.01)
ed.add_clip(T+"/a4k.mp4"); ed.add_clip(T+"/b1080.mp4")
ed.set_speed(2,1,3); ed.cut_audio(7,8)
ed.add_music(T+"/music.mp3", 0.5)
ed.set_range(3.5,5.5); ed.select("v",2)
spin(1); w.timeline.canvas.fit(); spin(0.3)
w.grab().save(T+"/shot3.png")
# playback with speed: clip 1 is 2x (src 1..3 => 1s on timeline)
ed.set_range(None); ed.set_playhead(0.5); spin(6)
w.preview.play(); t0=time.time(); h0=ed.playhead
spin(2.0)
print("played %.2fs wall -> timeline advanced %.2f" % (time.time()-t0, ed.playhead-h0), "cur", w.preview.cur)
