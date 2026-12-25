import os, sys, time, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication([])
import main
main.dark(app)
d = tempfile.mkdtemp()
main.RECENT_FILE = os.path.join(d, "recent.json")   # don't touch the real list
def spin(s):
    t=time.time()
    while time.time()-t<s: app.processEvents(); time.sleep(0.01)
for n in ("one","two"):
    open(os.path.join(d,n+".vproj.json"),"w").write('{"media":[],"vclips":[],"aclips":[],"subs":[]}')
w = main.MainWindow(); w.show(); spin(0.5)
print("welcome visible (empty):", w.welcome.isVisible(), "items", w.welcome.list.count())
w._remember(os.path.join(d,"one.vproj.json")); w._remember(os.path.join(d,"two.vproj.json")); w._remember(os.path.join(d,"one.vproj.json"))
w._welcome_update(); spin(0.2)
print("items", [w.welcome.list.item(i).data(0x100).split(os.sep)[-1] for i in range(w.welcome.list.count())])
w.grab().save(d+"/w.png"); print(d)
w.open_recent(os.path.join(d,"two.vproj.json")); spin(0.3)
print("opened:", w.ed.path.split(os.sep)[-1], "welcome visible:", w.welcome.isVisible())
w.recent_menu.aboutToShow.emit(); print("menu:", [a.text() for a in w.recent_menu.actions()])
