import os, sys, time
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from editor import Editor
import exporter, ffutil
ed=Editor(); T=os.path.dirname(os.path.abspath(__file__))
ed.add_clip(T+"/a4k.mp4"); ed.add_clip(T+"/b1080.mp4")
ed.set_speed(2,1,3); ed.cut_audio(7,8)
print("total",ed.project.total(),[(c.speed,c.cut_audio) for c in ed.project.vclips])
out=T+"/sp.mp4"
wk=exporter.ExportWorker(ed.project.clone(),"1080p H.264 (1920x1080)",out,False); res=[]
wk.done.connect(lambda ok,m:res.append((ok,m))); wk.start()
while wk.isRunning(): app.processEvents(); time.sleep(0.05)
app.processEvents(); print(res, ffutil.probe(out)["duration"])
for a in (4,5,6,7,8,9):
    r=ffutil.run(["-ss",str(a),"-t","1","-i",out,"-af","volumedetect","-f","null","-"])
    print(a,[l.split("mean_volume:")[1].strip() for l in r.stderr.splitlines() if "mean_volume" in l])
