import os, sys, time, subprocess, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
T = os.path.dirname(os.path.abspath(__file__))
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
w = main.MainWindow(); w.show(); ed = w.ed
for n in ("red.mp4","blue.mp4"):
    m=ed.import_media(f"{T}/{n}"); ed.add_clip(m.path)
ed.insert_gap(1, 2.0); spin(3)
ed.set_xfade(0, 1.0); ed.set_xfade(1, 1.0)
P=ed.project; print("starts", [round(x,2) for x in P.starts()], "total", round(P.total(),2), "gaps", [c.is_gap for c in P.vclips])
cmd,total,enc = exporter.build_command(P, list(exporter.PRESETS)[2], T+"/g_out.mp4", False, T)
r=subprocess.run(cmd,capture_output=True,text=True,cwd=T); print("rc",r.returncode, r.stderr[-300:])
d=subprocess.run([ffutil.FFMPEG,"-i",T+"/g_out.mp4"],capture_output=True,text=True).stderr
print(re.search(r"Duration: [\d:.]+",d).group(0), "expected", round(total,2))
for t in (1.0, 3.5, 4.5, 5.5, 8.0):
    out=subprocess.run([ffutil.FFMPEG,"-v","error","-y","-ss",str(t),"-i",T+"/g_out.mp4","-frames:v","1","-vf","scale=1:1,format=rgb24","-f","rawvideo","-"],capture_output=True).stdout
    print(t, list(out))
# preview playback
pv=w.preview; ed.set_playhead(0.0); spin(0.8); pv.play(); seen=[]; t0=time.time()
while time.time()-t0<12 and pv.playing:
    app.processEvents(); time.sleep(0.03)
    seen.append((round(ed.playhead,1), pv.cur, pv.ov, round(pv.xf_a,1), round(pv.vitem.opacity(),1)))
print("finished", not pv.playing, round(ed.playhead,2), "of", round(P.total(),2), round(time.time()-t0,1),"s")
prev=None
for s in seen:
    if (s[1],s[2],s[3]>0)!=prev: print(s); prev=(s[1],s[2],s[3]>0)
