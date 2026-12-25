import os, sys, time
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main
from chat import Tools
import exporter, ffutil
w=main.MainWindow(); ed=w.ed; T=os.path.dirname(os.path.abspath(__file__))
os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i testsrc=s=640x360:r=25:d=8 -f lavfi -i sine=f=440:d=8 -c:v libx264 -c:a aac -shortest {T}/c.mp4')
ed.add_clip(T+"/c.mp4"); t=Tools(ed,None,None)
print(t._run("volume_change",{"time":2,"percent":70,"ramp":0.2})[1])
print(t._run("volume_change",{"time":4,"db":1.58,"ramp":0.2})[1])
print(ed.project.vclips[0].vol_env)
d=main.VolumeDialog(w,1,"x"); d.unit.setCurrentText("dB"); d.level.setValue(-3); print("dialog -3dB ->", round(d.gain(),3), d.hint.text()); d.unit.setCurrentText("%"); print("back to %", d.level.value())
w.props.load(); ed.select("v",0); app.processEvents(); print("table rows", w.props.env.rowCount())
w.grab()
out=T+"/v.mp4"
wk=exporter.ExportWorker(ed.project.clone(),"1080p H.264 (1920x1080)",out,False); res=[]
wk.done.connect(lambda ok,m:res.append((ok,m))); wk.start()
while wk.isRunning(): app.processEvents(); time.sleep(0.05)
app.processEvents(); print(res)
for a,b in ((0.5,1.5),(2.5,3.5),(4.5,5.5)):
    r=ffutil.run(["-ss",str(a),"-t","1","-i",out,"-af","volumedetect","-f","null","-"])
    print((a,b),[l.split("mean_volume:")[1].strip() for l in r.stderr.splitlines() if "mean_volume" in l])
