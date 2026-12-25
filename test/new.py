import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QMenu
app = QApplication([])
import main, exporter, ffutil
from chat import Tools
main.dark(app)
T = os.path.dirname(os.path.abspath(__file__))
def spin(sec):
    t0=time.time()
    while time.time()-t0<sec: app.processEvents(); time.sleep(0.01)
for f,args in (("a4k.mp4","-f lavfi -i testsrc2=s=3840x2160:r=30:d=6 -f lavfi -i sine=f=440:d=6 -c:v libx264 -preset ultrafast -crf 28 -c:a aac -shortest"),
               ("b1080.mp4","-f lavfi -i testsrc=s=1920x1080:r=25:d=5 -f lavfi -i sine=f=880:d=5 -c:v libx264 -preset ultrafast -c:a aac -shortest"),
               ("music.mp3","-f lavfi -i sine=f=220:d=10")):
    if not os.path.exists(f"{T}/{f}"): os.system(f'"{ffutil.FFMPEG}" -v error -y {args} {T}/{f}')
w = main.MainWindow(); w.show(); ed = w.ed
a=ed.import_media(T+"/a4k.mp4"); b=ed.import_media(T+"/b1080.mp4"); m=ed.import_media(T+"/music.mp3")
ed.add_clip(a.path); ed.add_clip(b.path)
spin(12)
pk = ed.peaks.get(a.path)
print("peaks", len(pk or []), "max", max(pk or [0]))
# gap
ed.insert_gap(1, 2.0); print("gap clips", [(c.is_gap, round(c.dur,2)) for c in ed.project.vclips], "total", ed.project.total())
# mute audio clip + copy/paste
ed.add_music(m.path, 0.0); ed.set_props("a",0,mute=True)
ed.select("v",0); ed.copy(); ed.paste(after_selected=True); print("after paste", len(ed.project.vclips))
ed.select("a",0); ed.copy(); ed.paste(3.0); print("aclips", [(round(x.start,1),x.mute) for x in ed.project.aclips])
ed.add_sub(1,2,"hi"); ed.select("s",0); ed.copy(); ed.paste(4.0); print("subs", [(s.start,s.text) for s in ed.project.subs])
ed.undo(); ed.undo()
# blank video keep audio
n0=len(ed.project.aclips); ed.blank_video(0); print("blank: aclips", n0,"->",len(ed.project.aclips), ed.project.vclips[0].is_gap)
ed.undo()
# menus: run each without showing
QMenu.exec = lambda self,*a,**k: print("  menu:", [x.text() for x in self.actions() if x.text()][:6], "...", len(self.actions()))
w.timeline.canvas.update(); spin(0.3)
for name,hit in (("video",("v",0,"m")),("gap",("v",1,"m")),("audio",("a",0,"m")),("sub",("s",0,"m")),("empty",None)):
    ed.select(hit[0],hit[1]) if hit else None
    print(name); w.timeline_menu(hit, 2.0, w.pos())
w.bin.setCurrentRow(0); w.bin.item(0).setSelected(True); w.bin_menu(w.bin.visualItemRect(w.bin.item(0)).center())
w.grab().save(T+"/shot4.png")
# export with gap + muted music
out=T+"/g.mp4"
wk=exporter.ExportWorker(ed.project.clone(),"1080p H.264 (1920x1080)",out,False); res=[]
wk.done.connect(lambda ok,msg:res.append((ok,msg))); wk.start()
while wk.isRunning(): app.processEvents(); time.sleep(0.05)
app.processEvents(); print(res, "export dur", ffutil.probe(out)["duration"], "expected", ed.project.total())
r=ffutil.run(["-ss","6.2","-t","1.5","-i",out,"-af","volumedetect","-vf","blackdetect=d=0.5","-f","null","-"])
print([l.strip() for l in r.stderr.splitlines() if "mean_volume" in l or "black_start" in l])
# remove media
print("usage", ed.media_usage(a.path)); ed.remove_media(a.path, with_clips=True); print("after remove: media", len(ed.project.media), "vclips", len(ed.project.vclips))
# playback across a gap
ed.undo(); ed.set_playhead(0.0); spin(1)
ed.project.vclips[:] = ed.project.vclips  # noop
w.preview.seek_to(0.0); ed.set_playhead(ed.project.vstart(0)+ed.project.vclips[0].dur-0.5)
spin(1.5); w.preview.play(); log=[]
for _ in range(14):
    spin(0.5); log.append((round(ed.playhead,1), w.preview.cur))
print(log)
