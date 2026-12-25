import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
main.dark(app)
T = os.path.dirname(os.path.abspath(__file__))
def spin(sec):
    t0=time.time()
    while time.time()-t0<sec: app.processEvents(); time.sleep(0.01)
w = main.MainWindow(); w.show(); ed = w.ed
b=ed.import_media(T+"/b1080.mp4"); m=ed.import_media(T+"/music.mp3")
ed.add_clip(b.path, src_in=0, src_out=2); ed.insert_gap(1, 2.0); ed.add_clip(b.path, src_in=0, src_out=2)
ed.add_music(m.path, 0.0)
spin(8)
ed.set_playhead(1.0); spin(1.5); w.preview.play(); log=[]
t0=time.time()
for _ in range(14):
    spin(0.5); log.append((round(time.time()-t0,1), round(ed.playhead,2), w.preview.cur, len(w.preview.music)))
print(log, "playing", w.preview.playing)
w.grab().save(T+"/shot5.png")
out=T+"/g2.mp4"
wk=exporter.ExportWorker(ed.project.clone(),"1080p H.264 (1920x1080)",out,False); res=[]
wk.done.connect(lambda ok,msg:res.append((ok,msg))); wk.start()
while wk.isRunning(): app.processEvents(); time.sleep(0.05)
app.processEvents(); print(res, ffutil.probe(out)["duration"])
r=ffutil.run(["-i",out,"-vf","blackdetect=d=0.5:pix_th=0.05","-an","-f","null","-"])
print([l.strip() for l in r.stderr.splitlines() if "black_start" in l])
