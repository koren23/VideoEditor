import os, sys, time, subprocess, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
from PIL import Image, ImageDraw
import pillow_heif; pillow_heif.register_heif_opener()
T = os.path.dirname(os.path.abspath(__file__))
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
# test pictures
im=Image.new("RGB",(1600,1200),(220,40,40)); ImageDraw.Draw(im).rectangle((0,0,400,300),fill=(255,255,0)); 
ex=Image.Exif(); ex[0x0112]=6      # "rotate 90 cw to display" -> shown portrait 1200x1600
im.save(T+"/p_rot.jpg", exif=ex, quality=92)
Image.new("RGB",(1280,720),(30,200,60)).save(T+"/p_green.png")
Image.new("RGB",(1000,1000),(40,60,220)).save(T+"/p_blue.heic")
os.system(f'"{ffutil.FFMPEG}" -v error -y -f lavfi -i color=c=white:s=1280x720:r=25:d=4 -f lavfi -i sine=f=440:d=4 -c:v libx264 -preset ultrafast -c:a aac -shortest {T}/vid.mp4')
w = main.MainWindow(); w.show(); ed = w.ed
ms={}
for n in ("p_rot.jpg","p_green.png","p_blue.heic","vid.mp4"):
    m=ed.import_media(f"{T}/{n}"); ms[n]=m; print(n, m.kind, m.w, m.h, "proxy" if m.proxy else "-")
spin(3)
for n in ("p_rot.jpg","p_green.png","p_blue.heic","vid.mp4"): ed.add_clip(ms[n].path)
P=ed.project
print("clips", [(os.path.basename(c.path), round(c.dur,1), c.is_image) for c in P.vclips])
ed.trim("v",0,src_out=2.0); ed.trim("v",1,src_out=2.0); ed.trim("v",2,src_out=2.0)
ed.set_xfade(2, 1.0)    # picture -> video fade
print("total", round(P.total(),2), "starts", [round(x,2) for x in P.starts()])
# export 1080p
cmd,total,enc = exporter.build_command(P, list(exporter.PRESETS)[2], T+"/img_out.mp4", False, T)
r=subprocess.run(cmd,capture_output=True,text=True,cwd=T); print("export rc",r.returncode, r.stderr[-300:])
d=subprocess.run([ffutil.FFMPEG,"-i",T+"/img_out.mp4"],capture_output=True,text=True).stderr
print(re.search(r"Duration: [\d:.]+",d).group(0), "expected", round(total,2), "| audio stream:", "Audio" in d)
def px(t, x, y):
    out=subprocess.run([ffutil.FFMPEG,"-v","error","-y","-ss",str(t),"-i",T+"/img_out.mp4","-frames:v","1","-vf",f"crop=1:1:{x}:{y},format=rgb24","-f","rawvideo","-"],capture_output=True).stdout
    return list(out)
print("rot jpg: left edge (letterbox black) ->", px(1.0, 20, 540), " centre (red) ->", px(1.0, 960, 540), " top-left of picture (yellow) ->", px(1.0, 700, 20))
print("green png centre ->", px(3.0, 960, 540), " heic centre (blue) ->", px(5.0, 960, 540))
# preview playback through all clips
pv=w.preview; ed.set_playhead(2.5); spin(1.0); w.grab().save(T+"/img_ui.png"); ed.set_playhead(0); spin(0.8); pv.play(); seen=[]; t0=time.time()
while time.time()-t0<14 and pv.playing:
    app.processEvents(); time.sleep(0.03); seen.append((round(ed.playhead,1), pv.cur, pv.imgitem.isVisible(), pv.vitem.isVisible()))
print("preview finished", not pv.playing, round(ed.playhead,2), "of", round(P.total(),2))
prev=None
for s in seen:
    if s[1:]!=prev: print("  ", s); prev=s[1:]
w.grab().save(T+"/img_ui.png")
