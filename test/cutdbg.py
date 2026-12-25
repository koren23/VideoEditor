import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, preview
T = os.path.dirname(os.path.abspath(__file__))
t00=time.time()
def log(*a): print(f"{time.time()-t00:6.2f}", *a)
orig_status = preview.Voice._status
def st(self, s):
    log("status", s.name, "pos", round(self.p.position()/1000,2), "ready", self.ready, "seen", self.loading_seen, "pending", self.pending, "want", self.want_play, os.path.basename(self.src))
    orig_status(self, s)
preview.Voice._status = st
for nm in ("seek","play","pause","load"):
    o=getattr(preview.Voice,nm)
    def mk(o,nm):
        def f(self,*a):
            if self is self_video[0]: log("CALL",nm,a if nm!="load" else os.path.basename(a[0]))
            return o(self,*a)
        return f
    setattr(preview.Voice,nm,mk(o,nm))
self_video=[None]
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
w = main.MainWindow(); w.show(); ed = w.ed; self_video[0]=w.preview.video
a=ed.import_media(f"{T}/ta.mp4"); b=ed.import_media(f"{T}/tb.mp4"); spin(3)
ed.add_clip(a.path); ed.add_clip(b.path)
ed.project.vclips[0].src_in, ed.project.vclips[0].src_out = 1,3
ed.project.vclips[1].src_in, ed.project.vclips[1].src_out = 6,8
ed._commit(); spin(1); ed.set_playhead(0); spin(1)
log("=== PLAY"); w.preview.play(); spin(4.5)
