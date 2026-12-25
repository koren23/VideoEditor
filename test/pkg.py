import os, sys, time, subprocess, shutil, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
from editor import Editor
from PIL import Image
T = os.path.dirname(os.path.abspath(__file__))
SRC=T+"/pk_src"; DST=T+"/pk_dst"
for d in (SRC,DST): shutil.rmtree(d,ignore_errors=True)
os.makedirs(SRC); os.makedirs(DST)
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
F=ffutil.FFMPEG
subprocess.run([F,"-v","error","-y","-f","lavfi","-i","testsrc=s=640x360:r=25:d=3","-f","lavfi","-i","sine=f=440:d=3","-shortest","-c:v","libx264","-c:a","aac",SRC+"/clip.mp4"])
subprocess.run([F,"-v","error","-y","-f","lavfi","-i","sine=f=880:d=4",SRC+"/music.mp3"])
Image.new("RGB",(800,600),(200,40,40)).save(SRC+"/pic.png")
w=main.MainWindow(); ed=w.ed
v=ed.import_media(SRC+"/clip.mp4"); a=ed.import_media(SRC+"/music.mp3"); g=ed.import_media(SRC+"/pic.png"); spin(3)
ed.add_clip(v.path); ed.add_clip(g.path); ed.add_music(a.path)
ed.add_sub(0.5,2.0,"hello") if hasattr(ed,"add_sub") else None
prog=[]
n,size=ed.export_package(DST+"/share.zip", lambda d,t,nm: prog.append(nm) or True)
print("packed", n, "files", size, "bytes; progress calls", len(prog))
import zipfile; print(zipfile.ZipFile(DST+"/share.zip").namelist())
print(json.loads(zipfile.ZipFile(DST+"/share.zip").read("project.vproj.json"))["vclips"][0]["path"])
shutil.rmtree(SRC, ignore_errors=True)
p=Editor.unpack_package(DST+"/share.zip", DST+"/unpacked/deep folder")
ed2=main.MainWindow().ed; ed2.load(p); spin(4)
P=ed2.project
print("proxy paths:", [m.proxy and os.path.basename(m.proxy) for m in P.media]); print("media exist:", [os.path.exists(m.path) for m in P.media], "proxy ok:", [bool(m.proxy and os.path.exists(m.proxy)) for m in P.media])
print("clip paths exist:", [os.path.exists(c.path) for c in P.vclips+P.aclips], "subs", len(P.subs))
# move the folder elsewhere -> still works
shutil.copytree(DST+"/unpacked/deep folder", DST+"/moved")
ed3=main.MainWindow().ed; ed3.load(DST+"/moved/project.vproj.json"); spin(1)
print("after moving folder:", all(os.path.exists(m.path) for m in ed3.project.media), ed3.project.media[0].path)
cmd,total,enc=exporter.build_command(ed3.project, list(exporter.PRESETS)[2], DST+"/o.mp4", False, DST)
r=subprocess.run(cmd,capture_output=True,text=True,cwd=DST); print("export rc", r.returncode, "dur", round(total,1))
