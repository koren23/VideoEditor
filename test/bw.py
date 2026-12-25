import os, sys, time, subprocess
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
from PIL import Image
T = os.path.dirname(os.path.abspath(__file__))
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
Image.new("RGB",(1280,720),(30,200,60)).save(T+"/g.png")
subprocess.run([ffutil.FFMPEG,"-v","error","-y","-f","lavfi","-i","color=c=red:s=1280x720:r=25:d=3","-f","lavfi","-i","color=c=blue:s=1280x720:r=25:d=3",
    "-filter_complex","[0][1]concat=n=2:v=1:a=0","-c:v","libx264","-preset","ultrafast",T+"/rb.mp4"])
w = main.MainWindow(); w.show(); ed = w.ed
v=ed.import_media(T+"/rb.mp4"); g=ed.import_media(T+"/g.png"); spin(3)
ed.add_clip(v.path); ed.add_clip(g.path); ed.trim("v",1,src_out=2.0)
P=ed.project
ed.set_bw(0, 1.0); ed.set_bw(1, 0.5); print("bw", [c.bw for c in P.vclips])
ed.undo(); ed.redo()
# export
cmd,total,enc = exporter.build_command(P, list(exporter.PRESETS)[2], T+"/bw_out.mp4", False, T)
r=subprocess.run(cmd,capture_output=True,text=True,cwd=T); print("export rc", r.returncode, r.stderr[-200:])
def px(t):
    out=subprocess.run([ffutil.FFMPEG,"-v","error","-y","-ss",str(t),"-i",T+"/bw_out.mp4","-frames:v","1","-vf","crop=1:1:960:540,format=rgb24","-f","rawvideo","-"],capture_output=True).stdout
    return list(out)
print("video @1s  (red,  bw 100%) ->", px(1.0), " (should be grey: R~G~B)")
print("video @4s  (blue, bw 100%) ->", px(4.0))
print("picture @6s (green, bw 50%) ->", px(6.0), " (half-way between green 30,200,60 and grey ~140)")
# preview
def grab_px(t):
    ed.set_playhead(t); spin(1.3)
    img=w.preview.view.grab().toImage(); c=img.pixelColor(img.width()//2, img.height()//2); return (c.red(), c.green(), c.blue())
print("preview video  @1s ->", grab_px(1.0))
print("preview picture@6s ->", grab_px(6.0))
ed.set_bw(1, 0.0); print("preview picture colour @6s ->", grab_px(6.0))
# properties + menu
ed.select("v",0); spin(0.3); print("props bw spin", w.props.bw.value(), w.props.bw.isEnabled())
w.props.bw.setValue(30); w.props.apply(); print("after spin", ed.project.vclips[0].bw)
ed.split(1.0); print("split keeps bw:", [round(c.bw,2) for c in ed.project.vclips])
