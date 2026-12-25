import os, sys, time, tempfile, subprocess
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
from chat import Tools
main.dark(app)
T = os.path.dirname(os.path.abspath(__file__))
def spin(sec):
    t0=time.time()
    while time.time()-t0<sec: app.processEvents(); time.sleep(0.01)
f=T+"/s1080.mp4"
if not os.path.exists(f): os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i testsrc=s=1920x1080:r=25:d=6 -f lavfi -i sine=f=440:d=6 -c:v libx264 -preset ultrafast -c:a aac -shortest {f}')
w = main.MainWindow(); w.show(); ed = w.ed
m=ed.import_media(f); ed.add_clip(m.path)
ed.add_sub(0.5,2.5,"Global style line"); ed.add_sub(3,5,"Per-sub: big yellow on box")
ed.set_sub_style(None, size=7, color="#00ff00", outline=4, outline_color="#ff0000", pos="top")
ed.set_sub_style(1, color="#ffff00", bg_opacity=70, bg="#0000aa", pos="bottom", italic=True, size=9)
print("global", ed.project.sub_style, "sub1", ed.project.subs[1].style)
ed.undo(); print("after undo sub1", ed.project.subs[1].style); ed.redo()
ed.select("s",1); w.tabs.setCurrentWidget(w.subs); w.subs.style_box.select_target(True); spin(1)
print("box shows", w.subs.style_box.color.val, w.subs.style_box.pos.currentText())
r = Tools(ed,None,None)._run("set_subtitle_style", {"index":0, "bold":False}); print(r)
ed.set_playhead(3.5); spin(1.5)
w.grab().save(T+"/ss_style.png")
import model
open(T+"/t.ass","w",encoding="utf-8").write(model.format_ass(ed.project,1920,1080))
cmd,total,enc = exporter.build_command(ed.project, list(exporter.PRESETS)[1], T+"/s_out.mp4", True, T)
print(subprocess.run(cmd,capture_output=True,text=True,cwd=T).stderr[-400:])
for t,n in ((1.5,"a"),(4,"b")):
    subprocess.run([ffutil.FFMPEG,"-v","error","-y","-ss",str(t),"-i",T+"/s_out.mp4","-frames:v","1",T+f"/fr_{n}.png"])
ed.save(T+"/p.json"); ed.load(T+"/p.json"); print("reload", ed.project.sub_style, ed.project.subs[1].style)
