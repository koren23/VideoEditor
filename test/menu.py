import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QMenu
app = QApplication([])
import main
w = main.MainWindow(); ed = w.ed
ed.add_sub(0,2,"a"); ed.add_sub(3,5,"b")
m = QMenu(); w._style_menu(m, 1)
for a in m.actions():
    if a.menu() and a.text()=="Background bar": a.menu().actions()[0].trigger()
    if a.text()=="Italic": a.trigger()
    if a.menu() and a.text()=="Position": a.menu().actions()[0].trigger()
print(ed.project.subs[1].style, ed.project.sub_style)
m = QMenu(); w._style_menu(m, None)
[a for a in m.actions() if a.menu() and a.text()=="Background bar"][0].menu().actions()[1].trigger()
print(ed.project.sub_style, [a.text() for a in m.actions()])
