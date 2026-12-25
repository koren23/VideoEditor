import os, sys, time, subprocess
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from editor import Editor
import exporter, ffutil
from chat import Tools
ed=Editor(); T=os.path.dirname(os.path.abspath(__file__)); t=Tools(ed,None,None)
ed.add_clip(T+"/a4k.mp4")          # 6s
ed.add_clip(T+"/b1080.mp4")        # 5s  -> 11s
print(t._run("set_speed",{"speed":2,"start":1,"end":3})[1], [ (round(c.src_in,2),round(c.src_out,2),c.speed) for c in ed.project.vclips], "total", ed.project.total())
print(t._run("set_speed",{"speed":0.5,"start":4,"end":5})[1], "total", round(ed.project.total(),2))
print(t._run("cut_audio",{"start":6,"end":7})[1], [c.cut_audio for c in ed.project.vclips])
ed.undo(); ed.undo(); ed.undo(); ed.undo(); ed.redo()   # sanity
print("after undo/redo total", round(ed.project.total(),2), len(ed.project.vclips))
ed.undo(); ed.undo(); ed.undo()
print("back to", round(ed.project.total(),2), len(ed.project.vclips))
[ed.redo() for _ in range(5)]
# music range cut
ed.add_music(T+"/music.mp3", 0.0); ed.select("a",0); ed.cut_audio(2,3)
print("music pieces", [(round(a.start,2),round(a.end,2)) for a in ed.project.aclips])
ed.undo()
ed.select(None)
print("total", round(ed.project.total(),2))
out=T+"/sp.mp4"
wk=exporter.ExportWorker(ed.project.clone(),"1080p H.264 (1920x1080)",out,False); res=[]
wk.done.connect(lambda ok,m:res.append((ok,m))); wk.start()
while wk.isRunning(): app.processEvents(); time.sleep(0.05)
app.processEvents(); print(res)
print(ffutil.probe(out)["duration"])
# check audio silence in range 6..7 vs 5..6 (volume detect)
for a,b in ((5,6),(6,7)):
    r=ffutil.run(["-ss",str(a),"-t","1","-i",out,"-af","volumedetect","-f","null","-"])
    print((a,b),[l.strip() for l in r.stderr.splitlines() if "mean_volume" in l])
