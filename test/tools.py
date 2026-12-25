import os, sys, json
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
from editor import Editor
from chat import Tools, TOOLS
ed=Editor(); T=os.path.dirname(os.path.abspath(__file__))
t=Tools(ed,None,None)
calls=[("add_video_clip",{"path":T+"/a4k.mp4"}),("add_video_clip",{"path":T+"/b1080.mp4"}),("split_video_clip",{"time":2}),
("move_video_clip",{"from_index":0,"to_index":2}),("trim_clip",{"kind":"video","index":0,"src_in":1}),
("set_clip_audio",{"kind":"video","index":1,"volume":0.5,"mute":True,"fade_out":1}),("detach_audio",{"index":0}),
("add_audio_file",{"path":T+"/music.mp3","start":2}),("set_clip_audio",{"kind":"audio","index":1,"start":4,"volume":0.2}),
("import_srt",{"path":T+"/s.srt","offset":1}),("shift_subtitles",{"offset":-0.5}),("edit_subtitle",{"index":0,"text":"Hi"}),
("add_subtitle",{"start":0,"end":1,"text":"first"}),("set_all_subtitles",{"subtitles":[{"start":0,"end":1,"text":"x"}]}),
("read_text_file",{"path":T+"/s.srt"}),("delete_clip",{"kind":"audio","index":0}),("undo",{}),("get_project",{})]
for n,a in calls:
    try: r,d=t._run(n,a); print("OK ",n,"|",d,"|",r[:60].replace("\n"," "))
    except Exception as e: print("ERR",n,repr(e))
print(len(TOOLS),"tools")
