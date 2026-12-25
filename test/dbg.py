import os, sys, tempfile
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from editor import Editor
import exporter
ed=Editor(); T=os.path.dirname(os.path.abspath(__file__))
ed.add_clip(T+"/b1080.mp4"); ed.cut_audio(1,2)
print([c.cut_audio for c in ed.project.vclips])
cmd,total,enc=exporter.build_command(ed.project,"1080p H.264 (1920x1080)",T+"/dbg.mp4",False,tempfile.mkdtemp())
print(cmd[cmd.index("-filter_complex")+1])
