import os, sys, time
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from editor import Editor
import exporter
from main import MainWindow
w = MainWindow(); ed = w.ed
T = os.path.dirname(os.path.abspath(__file__))
a = ed.import_media(T+"/a4k.mp4"); b = ed.import_media(T+"/b1080.mp4"); m = ed.import_media(T+"/music.mp3")
print("probe", a.w, a.h, a.fps, a.duration, a.has_audio, "|", b.w, b.h, b.fps, "|", m.kind, m.duration)
ed.add_clip(a.path); ed.add_clip(b.path)
print("total", ed.project.total())
ed.set_playhead(3.0); print("split", ed.split(), len(ed.project.vclips))
ed.move_vclip(0, 2); print([ (round(c.src_in,1), round(c.src_out,1), os.path.basename(c.path)) for c in ed.project.vclips])
ed.trim("v", 0, src_out=3.0)  # b clip 0..3
ed.undo(); ed.redo()
ed.add_music(m.path, 1.0); ed.set_props("a", 0, volume=0.3, fade_in=1, fade_out=1)
n = ed.import_srt(T+"/s.srt"); ed.shift_subs(0.5)
ed.set_props("v", 0, fade_in=0.5)
print("subs", n, [(s.start,s.end) for s in ed.project.subs], "total", ed.project.total())
ed.set_playhead(2); app.processEvents()
w.grab()  # paint
ed.save(T+"/t.vproj.json"); ed2 = Editor(); ed2.load(T+"/t.vproj.json"); print("reload ok", len(ed2.project.vclips))
for preset in ("1080p H.264 (1920x1080)", "4K H.264 (3840x2160)"):
    out = T+f"/out_{preset[:2]}.mp4"
    wk = exporter.ExportWorker(ed.project.clone(), preset, out, True)
    res = []
    wk.done.connect(lambda ok,msg: res.append((ok,msg)))
    t0=time.time(); wk.start()
    while wk.isRunning(): app.processEvents(); time.sleep(0.05)
    app.processEvents()
    print(preset, res, round(time.time()-t0,1),"s", os.path.exists(out) and os.path.getsize(out))
