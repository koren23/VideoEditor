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
for n,f in (("v.mp4","testsrc=s=640x360:r=25:d=20"),):
    os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i {f} -f lavfi -i sine=f=440:d=20 -c:v libx264 -preset ultrafast -c:a aac -shortest {T}/{n}')
for n,fr in (("m1.mp3",220),("m2.mp3",330),("m3.mp3",440)):
    os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i sine=f={fr}:d=12 {T}/{n}')
w = main.MainWindow(); w.show(); ed = w.ed
v=ed.import_media(f"{T}/v.mp4"); ed.add_clip(v.path)
ms=[ed.import_media(f"{T}/m{k}.mp3") for k in (1,2,3)]
ed.add_music(ms[0].path, 1.0); ed.add_music(ms[1].path, 4.0); ed.add_music(ms[2].path, 14.0)
spin(2.5)
c=w.timeline.canvas
print("lanes", c.lanes, "n", c.nlanes, "total_h", c.total_h, "a track", c.trk["a"], "s track", c.trk["s"])
print("rects", [(round(c.rect_of("a",i).top()), round(c.rect_of("a",i).height())) for i in range(3)])
# hit-test the second row
r=c.rect_of("a",1); print("hit row2 ->", c.hit(r.center().x(), r.center().y()), " hit row1 same x ->", c.hit(r.center().x(), c.rect_of("a",0).center().y()))
ed.move_audio(2, 5.0)   # now overlaps both -> third row
spin(0.5); print("after move lanes", c.lanes, c.nlanes)
ed.move_audio(2, 14.0); spin(0.3); print("moved away lanes", c.lanes, c.nlanes)
ed.move_audio(2, 5.0); spin(0.5)
w.grab().save(T+"/lanes.png")
