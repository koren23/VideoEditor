import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QMenu
app = QApplication([])
import main
main.dark(app)
T = os.path.dirname(os.path.abspath(__file__))
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
w = main.MainWindow(); w.show(); ed = w.ed
ms=[ed.import_media(f"{T}/{n}") for n in ("red.mp4","blue.mp4","green.mp4")]
for m in ms: ed.add_clip(m.path)
spin(3)
ed.set_xfade(0, 1.0); ed.set_xfade(1, 2.0)
pv = w.preview
# paused scrub inside first fade (3.5s) -> blend visible
ed.set_playhead(3.5); spin(1.2)
print("scrub 3.5: cur", pv.cur, "ov", pv.ov, "opacity", round(pv.vitem2.opacity(),2), "vis", pv.vitem2.isVisible())
w.grab().save(T+"/xs.png")
ed.set_playhead(0.0); spin(0.8)
pv.play(); seen=[]; t0=time.time()
while time.time()-t0 < 11 and pv.playing:
    app.processEvents(); time.sleep(0.03)
    seen.append((round(ed.playhead,1), pv.cur, pv.ov, round(pv.vitem2.opacity(),1) if pv.ov>=0 else None))
print("finished playing:", not pv.playing, "playhead", round(ed.playhead,2), "of", round(ed.project.total(),2), "elapsed", round(time.time()-t0,1))
prev=None
for s in seen:
    key=(s[1],s[2])
    if key!=prev: print(s); prev=key
print("max opacity seen", max([s[3] for s in seen if s[3] is not None] or [0]))
m=QMenu(); w.timeline.canvas.host.timeline_menu(("v",0),1.0,None) if False else None
from PySide6.QtWidgets import QMenu
acts=[]
def fake(self,*a,**k):
    print("MENU", [x.text() for x in self.actions()])
    for x in self.actions():
        if x.menu() and "Fade" in x.text():
            acts.append((x.text(), x.isEnabled() if hasattr(x,'isEnabled') else None, [y.text() for y in x.menu().actions()]))
QMenu.exec = fake
ed.select("v",0); w.timeline_menu(("v",0,"m"), 1.0, w.pos()); ed.select("v",2); w.timeline_menu(("v",2,"m"), 8.0, w.pos())
print(acts)
# properties spin
ed.select("v",0); spin(0.2); print("props xf", w.props.xf.value(), w.props.xf.isEnabled())
w.props.xf.setValue(1.5); w.props.apply(); print("after set", ed.project.vclips[0].xfade, round(ed.project.total(),2))
ed.select("v",2); spin(0.2); print("last clip spin enabled:", w.props.xf.isEnabled())
ed.select("v",0); ed.split(1.0); print("split moves fade to 2nd half:", [round(c.xfade,1) for c in ed.project.vclips])
