import os, sys, time, subprocess
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
main.dark(app)
T = os.path.dirname(os.path.abspath(__file__))
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
f=T+"/s1080.mp4"
if not os.path.exists(f): os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i color=c=gray:s=1920x1080:r=25:d=4 -f lavfi -i sine=f=440:d=4 -c:v libx264 -preset ultrafast -c:a aac -shortest {f}')
w = main.MainWindow(); w.show(); ed = w.ed
m=ed.import_media(f); ed.add_clip(m.path)
heb = "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd!"
ed.add_sub(0.2,1.8,heb); ed.add_sub(2,3.8,heb+"\n"+"\u05e9\u05d5\u05e8\u05d4 \u05e9\u05e0\u05d9\u05d9\u05d4?")
ed.set_sub_style(None, size=8, bg="#000000", bg_opacity=100, pad_x=60, pad_y=10)
ed.set_sub_style(1, pad_x=0)
ed.set_playhead(0.8); spin(1.2); w.grab().save(T+"/rtl_prev.png")
cmd,total,enc = exporter.build_command(ed.project, list(exporter.PRESETS)[2], T+"/r_out.mp4", True, T)
print(subprocess.run(cmd,capture_output=True,text=True,cwd=T).stderr[-300:])
for t,n in ((1,"a"),(3,"b")):
    subprocess.run([ffutil.FFMPEG,"-v","error","-y","-ss",str(t),"-i",T+"/r_out.mp4","-frames:v","1",T+f"/rf_{n}.png"])
