import os, sys, time, subprocess, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
T = os.path.dirname(os.path.abspath(__file__))
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
for n,src in (("red.mp4","color=c=red"),("blue.mp4","color=c=blue"),("green.mp4","color=c=green")):
    if not os.path.exists(f"{T}/{n}"):
        os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i {src}:s=1280x720:r=25:d=4 -f lavfi -i sine=f=440:d=4 -c:v libx264 -preset ultrafast -c:a aac -shortest {T}/{n}')
w = main.MainWindow(); w.show(); ed = w.ed
ms=[ed.import_media(f"{T}/{n}") for n in ("red.mp4","blue.mp4","green.mp4")]
for m in ms: ed.add_clip(m.path)
spin(3)
print("before total", ed.project.total())
print("xf eff", ed.set_xfade(0, 1.0)); print("starts", ed.project.starts(), "total", ed.project.total())
ed.set_xfade(1, 2.0); print("starts", ed.project.starts(), "total", ed.project.total())
ed.undo(); ed.redo()
cmd,total,enc = exporter.build_command(ed.project, list(exporter.PRESETS)[2], T+"/x_out.mp4", False, T)
r=subprocess.run(cmd,capture_output=True,text=True,cwd=T); print("rc",r.returncode, r.stderr[-300:])
d=subprocess.run([ffutil.FFMPEG,"-i",T+"/x_out.mp4"],capture_output=True,text=True).stderr
import re; print(re.search(r"Duration: [\d:.]+",d).group(0), "expected", round(total,2))
# sample the middle of each fade
for t,n in ((2.5,"f1"),(4.5,"f2"),(1.0,"r")):
    subprocess.run([ffutil.FFMPEG,"-v","error","-y","-ss",str(t),"-i",T+"/x_out.mp4","-frames:v","1","-vf","scale=1:1,format=rgb24","-f","rawvideo","-",],stdout=open(T+f"/{n}.raw","wb"))
    print(n, list(open(T+f"/{n}.raw","rb").read()))
