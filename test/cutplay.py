import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, ffutil
main.dark(app)
T = os.path.dirname(os.path.abspath(__file__))
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
for n,f in (("ta.mp4","testsrc=s=640x360:r=25:d=12"),("tb.mp4","testsrc2=s=640x360:r=25:d=12")):
    if not os.path.exists(f"{T}/{n}"):
        os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i {f} -f lavfi -i sine=f=440:d=12 -c:v libx264 -preset ultrafast -g 5 -c:a aac -shortest {T}/{n}')
w = main.MainWindow(); w.show(); ed = w.ed
a=ed.import_media(f"{T}/ta.mp4"); b=ed.import_media(f"{T}/tb.mp4"); spin(4)
def run(label, specs):
    ed.new(); 
    for path,i,o in specs:
        ed.add_clip(path); c=ed.project.vclips[-1]; c.src_in, c.src_out = i, o
    ed._commit(); spin(1.0)
    pv=w.preview; ed.set_playhead(0.0); spin(1.0); pv.play(); log=[]; t0=time.time(); last=-1
    while time.time()-t0 < 9 and pv.playing:
        app.processEvents(); time.sleep(0.02)
        if pv.cur!=last:
            last=pv.cur; log.append(("enter", pv.cur, "expected src_in", ed.project.vclips[pv.cur].src_in, []))
        elif len(log) and len(log[-1][4])<12 and pv.video.ready:
            log[-1][4].append(round(pv.video.pos(),1))
    print(label)
    for e in log: print("  clip", e[1], "src_in", e[3], "player positions:", e[4][:8])
run("SAME FILE, two cuts  [1-3] + [6-8]", [(a.path,1,3),(a.path,6,8)])
run("DIFFERENT FILES      A[1-3] + B[6-8]", [(a.path,1,3),(b.path,6,8)])
run("DIFF then SAME       A[1-3] + B[6-8] + B[9-11]", [(a.path,1,3),(b.path,6,8),(b.path,9,11)])
