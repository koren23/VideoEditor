import os, sys, time, subprocess, shutil, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main, exporter, ffutil
from PIL import Image
T=os.path.dirname(os.path.abspath(__file__)); A=T+"/pj_a"; B=T+"/pj_b"; C=T+"/pj_c/deep/er"
for d in (A,B,C): shutil.rmtree(d,ignore_errors=True)
for d in (A,B,C): os.makedirs(d)
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
subprocess.run([ffutil.FFMPEG,"-v","error","-y","-f","lavfi","-i","testsrc=s=640x360:r=25:d=3","-f","lavfi","-i","sine=f=440:d=3","-shortest","-c:v","libx264","-c:a","aac",A+"/clip.mp4"])
Image.new("RGB",(800,600),(200,40,40)).save(A+"/pic.png")
ed=main.MainWindow().ed
v=ed.import_media(A+"/clip.mp4"); g=ed.import_media(A+"/pic.png"); spin(2)
ed.add_clip(v.path); ed.add_clip(g.path)
files=ed.export_json(B+"/share.vproj.json"); print("files to send:", files)
d=json.load(open(B+"/share.vproj.json")); print("paths in json:", [m["path"] for m in d["media"]], [c["path"] for c in d["vclips"]])
# case 1: media next to the json
for f in files: shutil.copy(A+"/"+f, B+"/"+f)
e1=main.MainWindow().ed; e1.load(B+"/share.vproj.json"); print("next to json: missing =", len(e1.missing_media()))
# case 2: media missing, then relinked from another folder
B2=T+"/pj_b2"; shutil.rmtree(B2,ignore_errors=True); os.makedirs(B2); shutil.copy(B+"/share.vproj.json",B2+"/share.vproj.json"); B=B2
for f in files: shutil.copy(A+"/"+f, C+"/"+f)
e2=main.MainWindow().ed; e2.load(B2+"/share.vproj.json"); print("missing before relink:", [m.name for m in e2.missing_media()])
print("relinked:", e2.relink(T+"/pj_c"), "missing after:", len(e2.missing_media())); spin(2)
cmd,total,enc=exporter.build_command(e2.project, list(exporter.PRESETS)[2], B+"/o.mp4", False, B)
r=subprocess.run(cmd,capture_output=True,text=True,cwd=B); print("export rc", r.returncode, round(total,1))
