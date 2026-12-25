"""Simple Video Editor – main window."""
import json
import os
import sys

from PySide6.QtCore import Qt, QSize, QEvent, QTimer, QProcess
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QSplitter, QTabWidget, QListWidget, QListWidgetItem,
                               QVBoxLayout, QHBoxLayout, QFileDialog, QMessageBox, QToolBar, QLabel, QPushButton,
                               QDoubleSpinBox, QCheckBox, QFormLayout, QTableWidget, QTableWidgetItem, QHeaderView,
                               QAbstractItemView, QStyleFactory, QInputDialog, QDialog, QDialogButtonBox, QComboBox, QMenu,
                               QFontComboBox, QColorDialog, QGroupBox, QSpinBox, QProgressDialog)

import ffutil
from version import VERSION, BUILD
from editor import Editor
from exporter import ExportDialog
from model import fmt_time, parse_time, db_to_gain, gain_to_db, eff_style, DEFAULT_STYLE
from preview import Preview
from timeline import Timeline


def dark(app):
    app.setStyle(QStyleFactory.create("Fusion"))
    p = QPalette()
    for role, col in ((QPalette.Window, "#25272b"), (QPalette.WindowText, "#e6e6e6"), (QPalette.Base, "#1b1c1f"),
                      (QPalette.AlternateBase, "#25272b"), (QPalette.Text, "#e6e6e6"), (QPalette.Button, "#33363b"),
                      (QPalette.ButtonText, "#e6e6e6"), (QPalette.Highlight, "#3b78c4"),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#33363b"),
                      (QPalette.ToolTipText, "#e6e6e6"), (QPalette.PlaceholderText, "#7d828a")):
        p.setColor(role, QColor(col))
    for r in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, r, QColor("#6b7078"))
    app.setPalette(p)


class SpeedDialog(QDialog):
    def __init__(self, parent, text, value=1.0):
        super().__init__(parent)
        self.setWindowTitle("Speed")
        self.spin = QDoubleSpinBox()
        self.spin.setRange(0.1, 16.0); self.spin.setDecimals(2); self.spin.setSingleStep(0.25)
        self.spin.setSuffix("x"); self.spin.setValue(value)
        row = QHBoxLayout()
        for v in (0.25, 0.5, 1, 2, 4, 8):
            b = QPushButton(f"{v:g}x")
            b.clicked.connect(lambda _=False, v=v: self.spin.setValue(v))
            row.addWidget(b)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(text))
        lay.addWidget(self.spin)
        lay.addLayout(row)
        lay.addWidget(QLabel("Below 1x = slow motion, above 1x = fast motion.\nSound follows the speed (pitch is kept)."))
        lay.addWidget(bb)

    def value(self):
        return self.spin.value()


class VolumeDialog(QDialog):
    """Change the volume from a point in time. Level can be typed in % or dB."""

    def __init__(self, parent, time, name, simple=False, start_pct=70):
        super().__init__(parent)
        self.simple = simple
        self.start_pct = start_pct
        self.setWindowTitle("Clip volume" if simple else "Volume change")
        self.time = QDoubleSpinBox(); self.time.setRange(0, 86400); self.time.setDecimals(2)
        self.time.setSuffix(" s"); self.time.setValue(time)
        self.unit = QComboBox(); self.unit.addItems(["%", "dB"])
        self.level = QDoubleSpinBox(); self._pct()
        self.ramp = QDoubleSpinBox(); self.ramp.setRange(0, 30); self.ramp.setDecimals(2)
        self.ramp.setSuffix(" s"); self.ramp.setValue(0.3)
        self.hint = QLabel()
        self.unit.currentIndexChanged.connect(self._switch)
        self.level.valueChanged.connect(self._hint)
        lvl = QHBoxLayout(); lvl.addWidget(self.level, 1); lvl.addWidget(self.unit)
        form = QFormLayout()
        form.addRow("Starting at (timeline):", self.time)
        form.addRow("Change volume to:", lvl)
        form.addRow("Transition takes:", self.ramp)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Clip: {name}\n100 % = 0 dB = unchanged." + ("" if simple else
                             " Everything before this time keeps its level;\nthe new level lasts until the next change.")))
        lay.addLayout(form); lay.addWidget(self.hint); lay.addWidget(bb)
        if simple:
            form.setRowVisible(self.time, False)
            form.setRowVisible(self.ramp, False)
        self._hint()

    def _pct(self):
        self.level.blockSignals(True)
        self.level.setRange(0, 400); self.level.setDecimals(0); self.level.setSingleStep(5)
        self.level.setValue(self.start_pct); self.level.blockSignals(False)

    def gain(self):
        v = self.level.value()
        return v / 100.0 if self.unit.currentText() == "%" else db_to_gain(v)

    def _switch(self):
        g = self.gain() if False else None
        old_db = self.unit.currentText() == "dB"      # already switched
        self.level.blockSignals(True)
        if old_db:   # was %, now dB
            pct = self.level.value()
            self.level.setRange(-60, 12); self.level.setDecimals(1); self.level.setSingleStep(0.5)
            self.level.setValue(gain_to_db(pct / 100.0) if pct > 0 else -60)
        else:
            db = self.level.value()
            self.level.setRange(0, 400); self.level.setDecimals(0); self.level.setSingleStep(5)
            self.level.setValue(round(db_to_gain(db) * 100))
        self.level.blockSignals(False)
        self._hint()

    def _hint(self):
        g = self.gain()
        self.hint.setText(f"= {g*100:.0f} %  =  {gain_to_db(g):+.1f} dB")


class MediaBin(QListWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(120, 68))
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setWordWrap(True)
        self.setGridSize(QSize(140, 108))
        ed.changed.connect(self.rebuild)
        ed.media_updated.connect(self.rebuild)
        self.rebuild()

    def rebuild(self):
        self.clear()
        for m in self.ed.project.media:
            it = QListWidgetItem(m.name)
            it.setData(Qt.UserRole, m.path)
            if m.thumb and os.path.exists(m.thumb):
                it.setIcon(QIcon(m.thumb))
            else:
                pm = QPixmap(120, 68); pm.fill(QColor("#6b4a1f" if m.kind == "audio" else "#3a3d44"))
                it.setIcon(QIcon(pm))
            d = int(m.duration)
            it.setToolTip(f"{m.path}\n{d//60}:{d%60:02d}" + (f"  {m.w}x{m.h}" if m.kind == "video" else "  picture" if m.kind == "image" else "  audio")
                          + ("\npreview proxy ready" if m.proxy else ""))
            self.addItem(it)

    def current_path(self):
        it = self.currentItem()
        return it.data(Qt.UserRole) if it else None


def parent_window():
    return QApplication.activeWindow() or next(w for w in QApplication.topLevelWidgets() if isinstance(w, QMainWindow))


class Properties(QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.busy = False
        self.title = QLabel("Select a clip on the timeline")
        self.title.setWordWrap(True)
        self.vol = QDoubleSpinBox(); self.vol.setRange(0, 400); self.vol.setSuffix(" %"); self.vol.setDecimals(0)
        self.mute = QCheckBox("Mute clip audio")
        self.fi = QDoubleSpinBox(); self.fi.setRange(0, 60); self.fi.setSuffix(" s"); self.fi.setSingleStep(0.5)
        self.fo = QDoubleSpinBox(); self.fo.setRange(0, 60); self.fo.setSuffix(" s"); self.fo.setSingleStep(0.5)
        self.speed = QDoubleSpinBox(); self.speed.setRange(0.1, 16); self.speed.setSuffix("x")
        self.speed.setDecimals(2); self.speed.setSingleStep(0.25)
        self.restore = QPushButton("Restore cut audio")
        self.env = QTableWidget(0, 3)
        self.env.setHorizontalHeaderLabels(["At (s)", "Level %", "dB"])
        self.env.verticalHeader().setVisible(False)
        self.env.setMaximumHeight(150)
        self.env.itemChanged.connect(self._env_edited)
        self.envdel = QPushButton("Delete point"); self.envdel.clicked.connect(self._env_delete)
        self.envclr = QPushButton("Clear all"); self.envclr.clicked.connect(lambda: self._safe(lambda: ed.clear_env(*ed.sel)))
        self.envadd = QPushButton("Add volume change at playhead…")
        self.bw = QDoubleSpinBox(); self.bw.setRange(0, 100); self.bw.setSuffix(" %"); self.bw.setDecimals(0)
        self.bw.setSingleStep(10); self.bw.setSpecialValueText("off (colour)")
        self.xf = QDoubleSpinBox(); self.xf.setRange(0, 30); self.xf.setSuffix(" s"); self.xf.setSingleStep(0.5)
        self.xf.setSpecialValueText("off (hard cut)")
        self.start = QDoubleSpinBox(); self.start.setRange(0, 86400); self.start.setSuffix(" s"); self.start.setDecimals(2)
        self.detach = QPushButton("Detach audio to audio track")
        form = QFormLayout()
        form.addRow("Speed", self.speed)
        form.addRow("Volume", self.vol)
        form.addRow(self.mute)
        form.addRow("Fade in", self.fi)
        form.addRow("Fade out", self.fo)
        form.addRow("Black && white", self.bw)
        form.addRow("Fade into next video", self.xf)
        form.addRow("Starts at", self.start)
        lay = QVBoxLayout(self)
        lay.addWidget(self.title); lay.addLayout(form); lay.addWidget(self.detach); lay.addWidget(self.restore)
        lay.addWidget(QLabel("<b>Volume changes</b> (relative to clip volume)"))
        lay.addWidget(self.env)
        r = QHBoxLayout(); r.addWidget(self.envdel); r.addWidget(self.envclr)
        lay.addLayout(r); lay.addWidget(self.envadd); lay.addStretch(1)
        for w in (self.vol, self.fi, self.fo, self.start, self.speed, self.xf, self.bw):
            w.editingFinished.connect(self.apply)
        self.restore.clicked.connect(lambda: self._safe(ed.restore_audio))
        self.envadd.clicked.connect(lambda: parent_window().volume_dialog())
        self.mute.toggled.connect(lambda _: self.apply())
        self.detach.clicked.connect(self._detach)
        ed.selection_changed.connect(self.load)
        ed.changed.connect(self.load)
        self.load()

    def _cur(self):
        s = self.ed.sel
        if not s or s[0] == "s":
            return None, None
        lst = self.ed.project.vclips if s[0] == "v" else self.ed.project.aclips
        return (s[0], lst[s[1]]) if s[1] < len(lst) else (None, None)

    def load(self):
        kind, c = self._cur()
        gap = c is not None and getattr(c, "is_gap", False)
        on = c is not None and not gap
        for w in (self.vol, self.fi, self.fo, self.speed):
            w.setEnabled(on)
        self.restore.setEnabled(kind == "v")
        for w in (self.env, self.envdel, self.envclr, self.envadd):
            w.setEnabled(on)
        self._fill_env(c, kind)
        self.mute.setEnabled(on)
        self.start.setEnabled(kind == "a")
        self.bw.setEnabled(kind == "v" and on)
        self.xf.setEnabled(kind == "v" and on and self.ed.sel[1] + 1 < len(self.ed.project.vclips)
)
        self.detach.setEnabled(kind == "v" and on)
        if gap:
            self.title.setText("Black gap (no video). Drag its right edge on the timeline to change the length.")
            return
        if not on:
            self.title.setText("Select a video or audio clip on the timeline" if not self.ed.sel else
                               "Subtitles are edited in the Subtitles tab (or double-click on the timeline).")
            return
        self.busy = True
        self.title.setText(os.path.basename(c.path))
        self.vol.setValue(c.volume * 100)
        self.speed.setValue(c.speed)
        self.fi.setValue(c.fade_in); self.fo.setValue(c.fade_out)
        self.xf.setValue(getattr(c, "xfade", 0.0))
        self.bw.setValue(round(getattr(c, "bw", 0.0) * 100))
        self.mute.setChecked(getattr(c, "mute", False))
        self.start.setValue(c.start if kind == "a" else self.ed.project.vstart(self.ed.sel[1]))
        self.busy = False

    def apply(self):
        if self.busy:
            return
        kind, c = self._cur()
        if c is None:
            return
        new = dict(speed=self.speed.value(), volume=self.vol.value() / 100, fade_in=self.fi.value(), fade_out=self.fo.value())
        new["mute"] = self.mute.isChecked()
        if kind == "a":
            new["start"] = self.start.value()
        else:
            new["xfade"] = self.xf.value()
            new["bw"] = self.bw.value() / 100
        if all(abs(getattr(c, k) - v) < 1e-9 if not isinstance(v, bool) else getattr(c, k) == v for k, v in new.items()):
            return
        self.ed.set_props(kind, self.ed.sel[1], **new)

    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            QMessageBox.information(self, "Audio", str(e))

    def _fill_env(self, c, kind):
        self.busy = True
        pts = c.vol_env if c is not None else []
        self.env.setRowCount(len(pts))
        for r, (t, g) in enumerate(pts):
            for col, v in enumerate((f"{(t - c.src_in) / c.speed:.2f}", f"{g*100:.0f}", f"{gain_to_db(g):+.1f}")):
                it = self.env.item(r, col) or QTableWidgetItem()
                it.setText(v)
                self.env.setItem(r, col, it)
        self.busy = False

    def _env_edited(self, it):
        if self.busy or not self.ed.sel:
            return
        pts = []
        for r in range(self.env.rowCount()):
            try:
                t = float(self.env.item(r, 0).text())
                if r == it.row() and it.column() == 2:
                    g = db_to_gain(float(self.env.item(r, 2).text().replace("dB", "")))
                else:
                    g = float(self.env.item(r, 1).text().replace("%", "")) / 100.0
            except (ValueError, AttributeError):
                self.load(); return
            pts.append((t, g))
        self._safe(lambda: self.ed.set_env_points(self.ed.sel[0], self.ed.sel[1], pts))

    def _env_delete(self):
        r = self.env.currentRow()
        if r < 0 or not self.ed.sel:
            return
        pts = []
        for k in range(self.env.rowCount()):
            if k != r:
                pts.append((float(self.env.item(k, 0).text()), float(self.env.item(k, 1).text()) / 100.0))
        self._safe(lambda: self.ed.set_env_points(self.ed.sel[0], self.ed.sel[1], pts))

    def _detach(self):
        try:
            self.ed.detach_audio(self.ed.sel[1])
        except Exception as e:
            QMessageBox.information(self, "Detach audio", str(e))


RECENT_FILE = os.path.join(ffutil.APPDATA, "recent.json")


def load_recent():
    try:
        with open(RECENT_FILE, encoding="utf-8") as f:
            return [p for p in json.load(f) if isinstance(p, str)][:10]
    except Exception:
        return []


def save_recent(lst):
    try:
        os.makedirs(os.path.dirname(RECENT_FILE), exist_ok=True)
        with open(RECENT_FILE, "w", encoding="utf-8") as f:
            json.dump(lst[:10], f)
    except OSError:
        pass


class Welcome(QWidget):
    """Shown over the preview while no project is open: recent projects for quick access."""
    def __init__(self, win):
        super().__init__(win.preview)
        self.win = win
        self.setAutoFillBackground(True)
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        t = QLabel("Simple Video Editor"); t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet("font-size:24px;font-weight:bold")
        lay.addWidget(t)
        self.hint = QLabel(); self.hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.hint)
        self.list = QListWidget(); self.list.setMinimumWidth(480); self.list.setMaximumWidth(620); self.list.setMaximumHeight(240)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.itemActivated.connect(lambda it: win.open_recent(it.data(Qt.UserRole)))
        self.list.itemClicked.connect(lambda it: win.open_recent(it.data(Qt.UserRole)))
        row = QHBoxLayout(); row.addStretch(1); row.addWidget(self.list); row.addStretch(1)
        lay.addLayout(row)
        b1, b2 = QPushButton("Open project…"), QPushButton("Import media")
        b1.clicked.connect(win.open_project); b2.clicked.connect(win.import_dialog)
        r2 = QHBoxLayout(); r2.addStretch(1); r2.addWidget(b1); r2.addWidget(b2); r2.addStretch(1)
        lay.addLayout(r2)
        lay.addStretch(1)

    def refresh(self):
        self.list.clear()
        rec = [p for p in load_recent() if os.path.exists(p)]
        for p in rec:
            it = QListWidgetItem(f"{os.path.basename(p)}\n{os.path.dirname(p)}")
            it.setData(Qt.UserRole, p)
            self.list.addItem(it)
        self.list.setVisible(bool(rec))
        self.hint.setText("Recent projects (click to open):" if rec else
                          "Import media or drop files here to start a new project.")


class ColorButton(QPushButton):
    def __init__(self, on_change):
        super().__init__()
        self.setFixedWidth(64)
        self.val = "#ffffff"
        self.cb = on_change
        self.clicked.connect(self._pick)

    def set(self, v):
        self.val = v
        self.setStyleSheet(f"background:{v};border:1px solid #888;min-height:18px")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.val), self, "Choose color")
        if c.isValid():
            self.set(c.name())
            self.cb()


class SubStyleBox(QGroupBox):
    """Edit subtitle look for all subtitles, or override it for the selected one."""
    def __init__(self, ed):
        super().__init__("Subtitle style")
        self.ed = ed
        self.busy = False
        self.target = QComboBox()
        self.target.addItems(["All subtitles", "Selected subtitle only"])
        self.font = QFontComboBox()
        self.size = QDoubleSpinBox(); self.size.setRange(1, 30); self.size.setSuffix(" % of height"); self.size.setSingleStep(0.5)
        self.color = ColorButton(self._apply)
        self.bgc = ColorButton(self._apply)
        self.bgo = QSpinBox(); self.bgo.setRange(0, 100); self.bgo.setSuffix(" % (0 = none)")
        self.outc = ColorButton(self._apply)
        self.outw = QDoubleSpinBox(); self.outw.setRange(0, 12); self.outw.setSuffix(" px"); self.outw.setSingleStep(0.5)
        self.padx = QDoubleSpinBox(); self.padx.setRange(0, 200); self.padx.setSuffix(" px"); self.padx.setSingleStep(2)
        self.pady = QDoubleSpinBox(); self.pady.setRange(0, 100); self.pady.setSuffix(" px"); self.pady.setSingleStep(2)
        self.dir = QComboBox(); self.dir.addItems(["Auto (Hebrew/Arabic → right-to-left)", "Right-to-left", "Left-to-right"])
        self.bold = QCheckBox("Bold"); self.italic = QCheckBox("Italic")
        self.pos = QComboBox(); self.pos.addItems(["bottom", "middle", "top"])
        self.reset = QPushButton("Reset selected to 'All'")
        self.reset_all = QPushButton("Clear all per-subtitle overrides")
        f = QFormLayout(self)
        f.addRow("Apply to", self.target)
        f.addRow("Font", self.font)
        f.addRow("Size", self.size)
        f.addRow("Text color", self.color)
        f.addRow("Background", self._row(self.bgc, self.bgo))
        f.addRow("Outline", self._row(self.outc, self.outw))
        f.addRow("Box padding", self._row(QLabel("left/right"), self.padx, QLabel("up/down"), self.pady))
        f.addRow("Direction", self.dir)
        f.addRow(self._row(self.bold, self.italic))
        f.addRow("Position", self.pos)
        f.addRow(self.reset); f.addRow(self.reset_all)
        for w, sig in ((self.font, self.font.currentFontChanged), (self.size, self.size.editingFinished),
                       (self.bgo, self.bgo.editingFinished), (self.outw, self.outw.editingFinished),
                       (self.bold, self.bold.toggled), (self.italic, self.italic.toggled),
                       (self.padx, self.padx.editingFinished), (self.pady, self.pady.editingFinished),
                       (self.dir, self.dir.currentIndexChanged),
                       (self.pos, self.pos.currentIndexChanged)):
            sig.connect(self._apply)
        self.target.currentIndexChanged.connect(self.refresh)
        self.reset.clicked.connect(self._reset)
        self.reset_all.clicked.connect(self.ed.reset_sub_styles)
        ed.changed.connect(self.refresh)
        ed.selection_changed.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _row(*ws):
        w = QWidget(); l = QHBoxLayout(w); l.setContentsMargins(0, 0, 0, 0)
        for x in ws:
            l.addWidget(x)
        l.addStretch(1)
        return w

    def _index(self):
        """Subtitle index being edited, or None for global style."""
        if self.target.currentIndex() == 1:
            s = self.ed.sel
            if s and s[0] == "s" and s[1] < len(self.ed.project.subs):
                return s[1]
        return None

    def select_target(self, selected):
        self.target.setCurrentIndex(1 if selected else 0)

    def refresh(self):
        P = self.ed.project
        s = self.ed.sel
        has_sel = bool(s and s[0] == "s" and s[1] < len(P.subs))
        self.busy = True
        self.reset.setEnabled(has_sel and bool(P.subs[s[1]].style))
        self.reset_all.setEnabled(any(x.style for x in P.subs))
        idx = self._index()
        st = eff_style(P, P.subs[idx]) if idx is not None else {**DEFAULT_STYLE, **P.sub_style}
        self.font.setCurrentFont(QFont(st["font"]))
        self.size.setValue(st["size"])
        self.color.set(st["color"]); self.bgc.set(st["bg"]); self.outc.set(st["outline_color"])
        self.bgo.setValue(int(st["bg_opacity"])); self.outw.setValue(st["outline"])
        self.bold.setChecked(st["bold"]); self.italic.setChecked(st["italic"])
        self.pos.setCurrentText(st["pos"])
        self.padx.setValue(st["pad_x"]); self.pady.setValue(st["pad_y"])
        self.dir.setCurrentIndex({"auto": 0, "rtl": 1, "ltr": 2}[st["direction"]])
        self.busy = False

    def _apply(self, *_):
        if self.busy:
            return
        if self.target.currentIndex() == 1 and self._index() is None:
            return
        self.ed.set_sub_style(self._index(), font=self.font.currentFont().family(), size=self.size.value(),
                              color=self.color.val, bg=self.bgc.val, bg_opacity=self.bgo.value(),
                              outline_color=self.outc.val, outline=self.outw.value(),
                              bold=self.bold.isChecked(), italic=self.italic.isChecked(), pos=self.pos.currentText(),
                              pad_x=self.padx.value(), pad_y=self.pady.value(),
                              direction=("auto", "rtl", "ltr")[self.dir.currentIndex()])

    def _reset(self):
        i = self._index()
        if i is None:
            s = self.ed.sel
            i = s[1] if s and s[0] == "s" else None
        if i is not None:
            self.ed.reset_one_sub_style(i)


class SubsPanel(QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.busy = False
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Start", "End", "Text"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._picked)
        b = {n: QPushButton(n) for n in ("Add at playhead", "Delete", "Import SRT…", "Export SRT…", "Shift all…")}
        b["Add at playhead"].clicked.connect(lambda: self.ed.add_sub())
        b["Delete"].clicked.connect(self._delete)
        b["Import SRT…"].clicked.connect(self.import_srt)
        b["Export SRT…"].clicked.connect(self.export_srt)
        b["Shift all…"].clicked.connect(self._shift)
        r1, r2 = QHBoxLayout(), QHBoxLayout()
        r1.addWidget(b["Add at playhead"]); r1.addWidget(b["Delete"])
        r2.addWidget(b["Import SRT…"]); r2.addWidget(b["Export SRT…"]); r2.addWidget(b["Shift all…"])
        lay = QVBoxLayout(self)
        self.style_box = SubStyleBox(ed)
        lay.addWidget(self.table, 1); lay.addLayout(r1); lay.addLayout(r2); lay.addWidget(self.style_box)
        ed.changed.connect(self.rebuild)
        ed.selection_changed.connect(self._sync_sel)
        self.rebuild()

    def rebuild(self):
        self.busy = True
        subs = self.ed.project.subs
        self.table.setRowCount(len(subs))
        for r, s in enumerate(subs):
            for c, v in enumerate((fmt_time(s.start), fmt_time(s.end), s.text.replace("\n", " ⏎ "))):
                it = self.table.item(r, c) or QTableWidgetItem()
                it.setText(v)
                self.table.setItem(r, c, it)
        self.busy = False
        self._sync_sel()

    def _sync_sel(self):
        s = self.ed.sel
        if s and s[0] == "s" and s[1] < self.table.rowCount() and self.table.currentRow() != s[1]:
            self.busy = True
            self.table.selectRow(s[1])
            self.busy = False

    def _picked(self):
        if self.busy:
            return
        r = self.table.currentRow()
        if 0 <= r < len(self.ed.project.subs):
            self.ed.select("s", r)
            self.ed.set_playhead(self.ed.project.subs[r].start)

    def _edited(self, it):
        if self.busy:
            return
        r, c = it.row(), it.column()
        if c == 2:
            self.ed.edit_sub(r, text=it.text().replace(" ⏎ ", "\n"))
        else:
            t = parse_time(it.text())
            if t is None:
                self.rebuild(); return
            self.ed.edit_sub(r, **({"start": t} if c == 0 else {"end": t}))

    def _delete(self):
        r = self.table.currentRow()
        if r >= 0:
            self.ed.delete("s", r)

    def import_srt(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import subtitles", "", "Subtitles (*.srt)")
        if p:
            try:
                self.ed.import_srt(p)
            except Exception as e:
                QMessageBox.warning(self, "Import SRT", str(e))

    def export_srt(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export subtitles", "subtitles.srt", "Subtitles (*.srt)")
        if p:
            self.ed.export_srt(p)

    def _shift(self):
        v, ok = QInputDialog.getDouble(self, "Shift subtitles", "Seconds (negative = earlier):", 0.0, -3600, 3600, 2)
        if ok and v:
            self.ed.shift_subs(v)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.ed = Editor()
        self.resize(1500, 900)
        self.bin = MediaBin(self.ed)
        self.props = Properties(self.ed)
        self.subs = SubsPanel(self.ed)
        self.preview = Preview(self.ed)
        self.timeline = Timeline(self.ed)

        tabs = QTabWidget()
        tabs.addTab(self.bin, "Media")
        tabs.addTab(self.props, "Clip")
        tabs.addTab(self.subs, "Subtitles")
        self.tabs = tabs
        top = QSplitter(Qt.Horizontal)
        top.addWidget(tabs); top.addWidget(self.preview)
        top.setSizes([340, 1100])
        top.setStretchFactor(1, 1)
        main = QSplitter(Qt.Vertical)
        main.addWidget(top); main.addWidget(self.timeline)
        main.setSizes([600, 260])
        main.setStretchFactor(0, 1)
        self.setCentralWidget(main)

        self.timeline.canvas.host = self
        self.bin.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.bin.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bin.customContextMenuRequested.connect(self.bin_menu)
        self._actions()
        self.bin.itemDoubleClicked.connect(self._bin_double)
        self.ed.changed.connect(self._title)
        self.ed.selection_changed.connect(self._range_hint)
        self._title()
        self.setAcceptDrops(True)
        self.welcome = Welcome(self)
        self.preview.installEventFilter(self)
        self.ed.changed.connect(self._welcome_update)
        self._welcome_update()

    # -------------------------------------------------------------- actions
    def _act(self, text, fn, key=None, tip=None):
        a = QAction(text, self)
        a.triggered.connect(lambda *_: fn())
        if key:
            a.setShortcut(QKeySequence(key))
        if tip:
            a.setToolTip(tip)
        return a

    def _actions(self):
        ed = self.ed
        new = self._act("New", self.new_project, "Ctrl+N")
        opn = self._act("Open…", self.open_project, "Ctrl+O")
        sav = self._act("Save", self.save_project, "Ctrl+S")
        sva = self._act("Save as…", lambda: self.save_project(True), "Ctrl+Shift+S")
        imp = self._act("➕ Import media", self.import_dialog, "Ctrl+I")
        exp = self._act("⬇ Export video", self.export, "Ctrl+E")
        pkj = self._act("📤 Export project file to share…", self.export_json, None,
                        "Save a project file (.json) that opens on any computer - the videos/pictures/audio it uses are found by name")
        pkg = self._act("📦 Export project with all media (.zip)…", self.export_package, None,
                        "Pack the project AND all its videos/pictures/audio into one .zip")
        undo = self._act("↶ Undo", ed.undo, "Ctrl+Z")
        redo = self._act("↷ Redo", ed.redo, "Ctrl+Y")
        add = self._act("＋ Add to timeline", self.add_selected, None, "Add the selected media to the timeline (or double-click it)")
        split = self._act("✂ Split (S)", lambda: ed.split(), "S", "Cut the clip at the playhead")
        dele = self._act("🗑 Delete", self.delete_smart, "Delete", "Delete the selected clip (or the selected media files when the Media tab has focus)")
        copy_ = self._act("Copy", self.copy, "Ctrl+C")
        cut_ = self._act("Cut", self.cut, "Ctrl+X")
        paste_ = self._act("Paste", self.paste, "Ctrl+V")
        rmm = self._act("Remove selected media", self.remove_selected_media, None, "Remove the selected files from the media list")
        gap = self._act("⬛ Insert gap", self.insert_gap_dialog, None, "Insert black 'no video' time at the playhead")
        speed = self._act("⏩ Speed…", self.speed_dialog, "Ctrl+T", "Slow motion / fast motion for the selected range (or clip)")
        cuta = self._act("🔇 Cut audio", lambda: self._safe(ed.cut_audio), "Ctrl+K",
                         "Remove the sound inside the selected range - the picture stays untouched")
        vol = self._act("🔉 Volume change…", self.volume_dialog, "Ctrl+B", "Change the volume from a point in time (in % or dB)")
        resa = self._act("🔊 Restore audio", lambda: self._safe(ed.restore_audio), None, "Bring back audio you cut")
        mark_in = self._act("Mark in", self.mark_in, "I")
        mark_out = self._act("Mark out", self.mark_out, "O")
        clr = self._act("Clear range", lambda: ed.set_range(None), "Escape")
        music = self._act("♪ Add audio", self.add_audio, None, "Add an external audio file at the playhead")
        sub = self._act("💬 Add subtitle", lambda: ed.add_sub(), None, "Add a subtitle at the playhead")
        zin = self._act("🔍+", lambda: self.timeline.canvas.set_zoom(self.timeline.canvas.pps * 1.4), "=")
        zout = self._act("🔍−", lambda: self.timeline.canvas.set_zoom(self.timeline.canvas.pps / 1.4), "-")
        fit = self._act("Fit", self.timeline.canvas.fit, "F")
        self.fs_act = self._act("⛶ Full screen", self.toggle_fullscreen, "F11", "Hide the Windows taskbar and fill the screen (F11 / Esc to leave)")
        refresh = self._act("🔄 Refresh", self.refresh_app, "F5", "Restart the app and reopen the current project")
        wave = self._act("Show audio waveforms", self.toggle_wave)
        wave.setCheckable(True); wave.setChecked(True)

        mb = self.menuBar()
        f = mb.addMenu("&File")
        for a in (new, opn):
            f.addAction(a)
        self.recent_menu = f.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        for a in (sav, sva, pkj, pkg, None, imp, exp):
            f.addAction(a) if a else f.addSeparator()
        e = mb.addMenu("&Edit")
        for a in (undo, redo, None, copy_, cut_, paste_, None, split, dele, rmm, gap, None, speed, cuta, resa, vol, None, mark_in, mark_out, clr):
            e.addAction(a) if a else e.addSeparator()
        v = mb.addMenu("&View")
        for a in (zin, zout, fit, wave, self.fs_act, refresh):
            v.addAction(a)

        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        for a in (imp, add, None, split, dele, gap, None, speed, cuta, resa, vol, None, music, sub, None, undo, redo, None, zout, zin, fit, None, self.fs_act, refresh, exp):
            tb.addAction(a) if a else tb.addSeparator()
        self.addToolBar(tb)
        for a in (mark_in, mark_out, clr, copy_, cut_, paste_):
            self.addAction(a)
        self.addAction(self._act("Play", self.preview.toggle, "Space"))
        self.addAction(self._act("Back", lambda: ed.set_playhead(ed.playhead - 1 / 30), "Left"))
        self.addAction(self._act("Forward", lambda: ed.set_playhead(ed.playhead + 1 / 30), "Right"))
        self.addAction(self._act("Home", lambda: ed.set_playhead(0), "Home"))

    # -------------------------------------------------------------- clipboard / delete / media
    def copy(self):
        self.ed.copy()

    def cut(self):
        self.ed.copy(cut=True)

    def paste(self):
        self.ed.paste(after_selected=True)

    def toggle_wave(self):
        c = self.timeline.canvas
        c.show_wave = not c.show_wave
        c.update()

    def delete_smart(self):
        if self.bin.hasFocus() and self.bin.selectedItems():
            self.remove_selected_media()
        else:
            self.ed.delete()

    def remove_selected_media(self):
        paths = [it.data(Qt.UserRole) for it in self.bin.selectedItems()]
        if not paths:
            QMessageBox.information(self, "Remove media", "Select file(s) in the Media tab first.")
            return
        self.remove_media(paths)

    def remove_media(self, paths):
        used = {p: self.ed.media_usage(p) for p in paths if self.ed.media_usage(p)}
        if used:
            names = "\n".join(f"• {os.path.basename(p)} ({n}×)" for p, n in used.items())
            r = QMessageBox.question(self, "Remove media",
                                     f"These files are used on the timeline:\n{names}\n\n"
                                     "Remove them AND their clips from the timeline?")
            if r != QMessageBox.Yes:
                return
        for p in paths:
            self.ed.remove_media(p, with_clips=True)

    def bin_menu(self, pos):
        it = self.bin.itemAt(pos)
        m = QMenu(self)
        if it:
            if not it.isSelected():
                self.bin.clearSelection(); it.setSelected(True)
            path = it.data(Qt.UserRole)
            m.addAction("＋ Add to timeline", lambda: self._add_path(path))
            m.addAction("Show in folder", lambda: __import__("subprocess").Popen(["explorer", "/select,", os.path.normpath(path)]))
            m.addSeparator()
            m.addAction("🗑 Remove from media list", self.remove_selected_media)
        else:
            m.addAction("➕ Import media…", self.import_dialog)
        m.exec(self.bin.viewport().mapToGlobal(pos))

    # -------------------------------------------------------------- right-click menu on the timeline
    def _vol_menu(self, parent, kind, i):
        ed = self.ed
        c = (ed.project.vclips if kind == "v" else ed.project.aclips)[i]
        sub = parent.addMenu("🔉 Volume")
        for pct in (0, 25, 50, 70, 100, 125, 150, 200):
            a = sub.addAction(f"{pct}%" + ("  (silent)" if pct == 0 else "  (unchanged)" if pct == 100 else ""))
            a.setCheckable(True); a.setChecked(abs(c.volume * 100 - pct) < 0.5)
            a.triggered.connect(lambda _=False, p=pct: ed.set_props(kind, i, volume=p / 100))
        sub.addAction("Custom (% or dB)…", lambda: self.custom_volume(kind, i))
        sub.addSeparator()
        sub.addAction("Change volume from here on…", self.volume_dialog)
        a = sub.addAction("Clear volume changes"); a.setEnabled(bool(c.vol_env))
        a.triggered.connect(lambda: ed.clear_env(kind, i))

    def custom_volume(self, kind, i):
        c = (self.ed.project.vclips if kind == "v" else self.ed.project.aclips)[i]
        d = VolumeDialog(self, 0, os.path.basename(c.path), simple=True, start_pct=round(c.volume * 100))
        if d.exec():
            self._safe(lambda: self.ed.set_props(kind, i, volume=d.gain()))

    def insert_gap_dialog(self, index=None):
        ed = self.ed
        v, ok = QInputDialog.getDouble(self, "Black gap (no video)", "Length in seconds:", 2.0, 0.1, 3600, 2)
        if ok:
            ed.insert_gap(ed.insert_index_at(ed.playhead) if index is None else index, v)

    def _range_items(self, m):
        ed = self.ed
        if ed.range:
            m.addAction(f"Range {ed.range[1]-ed.range[0]:.2f}s:").setEnabled(False)
            m.addAction("   ⏩ Speed…", self.speed_dialog)
            m.addAction("   🔇 Cut audio", lambda: self._safe(ed.cut_audio))
            m.addAction("   🔊 Restore audio", lambda: self._safe(ed.restore_audio))
            m.addAction("   Clear range", lambda: ed.set_range(None))
            m.addSeparator()

    def timeline_menu(self, hit, t, gpos):
        ed, p = self.ed, self.ed.project
        m = QMenu(self)
        paste_txt = "📋 Paste here" if ed.clipboard else None
        if hit:
            kind, i, _ = hit
            ed.select(kind, i)
            ed.set_playhead(t)
        self._range_items(m)
        if hit and hit[0] == "v":
            c = p.vclips[i]
            if c.is_gap:
                m.addAction("Change length…", lambda: self._gap_length(i))
                m.addAction("Insert black gap before…", lambda: self.insert_gap_dialog(i))
                self._fade_menu(m, i, "🎞 Fade into next video (from black)")
                m.addSeparator()
                m.addAction("📋 Copy", self.copy)
                m.addAction("✂ Cut", self.cut)
                m.addAction("🗑 Delete gap", lambda: ed.delete("v", i))
            else:
                if c.is_image:
                    m.addAction("🖼 Picture length…", lambda: self._pic_length(i))
                m.addAction("✂ Split here", lambda: ed.split(t))
                m.addSeparator()
                self._vol_menu(m, "v", i)
                has_audio = bool(p.find_media(c.path) and p.find_media(c.path).has_audio)
                a = m.addAction("🔊 Unmute audio" if c.mute else "🔇 Mute audio (whole clip)")
                a.setEnabled(has_audio)
                a.triggered.connect(lambda: ed.set_props("v", i, mute=not c.mute))
                m.addAction("⏩ Speed…", self.speed_dialog)
                self._bw_menu(m, i)
                self._fade_menu(m, i)
                m.addSeparator()
                a = m.addAction("Detach audio to audio track"); a.setEnabled(has_audio and not c.mute)
                a.triggered.connect(lambda: self._safe(lambda: ed.detach_audio(i)))
                m.addAction("Remove video, keep audio (black)", lambda: ed.blank_video(i))
                a = m.addAction("Restore cut audio"); a.setEnabled(bool(c.cut_audio))
                a.triggered.connect(lambda: ed.restore_audio())
                m.addSeparator()
                m.addAction("⬛ Insert black gap before…", lambda: self.insert_gap_dialog(i))
                m.addAction("⬛ Insert black gap after…", lambda: self.insert_gap_dialog(i + 1))
                m.addSeparator()
                m.addAction("📋 Copy", self.copy)
                m.addAction("✂ Cut", self.cut)
                if ed.clipboard:
                    m.addAction("📋 Paste after", self.paste)
                m.addAction("🗑 Delete", lambda: ed.delete("v", i))
                m.addSeparator()
                m.addAction("Clip properties", lambda: self.tabs.setCurrentWidget(self.props))
        elif hit and hit[0] == "a":
            a_ = p.aclips[i]
            m.addAction("✂ Split here", lambda: ed.split(t))
            m.addSeparator()
            self._vol_menu(m, "a", i)
            m.addAction("🔊 Unmute" if a_.mute else "🔇 Mute (whole clip)",
                        lambda: ed.set_props("a", i, mute=not a_.mute))
            m.addAction("⏩ Speed…", self.speed_dialog)
            if ed.range:
                m.addAction("Remove the selected range from this audio", lambda: self._safe(ed.cut_audio))
            m.addSeparator()
            m.addAction("📋 Copy", self.copy)
            m.addAction("✂ Cut", self.cut)
            if ed.clipboard:
                m.addAction("📋 Paste here", lambda: ed.paste(t))
            m.addAction("🗑 Delete", lambda: ed.delete("a", i))
            m.addSeparator()
            m.addAction("Clip properties", lambda: self.tabs.setCurrentWidget(self.props))
        elif hit and hit[0] == "s":
            m.addAction("✎ Edit text…", lambda: self._edit_sub(i))
            self._style_menu(m.addMenu("🎨 Style this subtitle"), i)
            self._style_menu(m.addMenu("🎨 Style ALL subtitles"), None)
            m.addAction("Shift all subtitles…", self.subs._shift)
            m.addSeparator()
            m.addAction("📋 Copy", self.copy)
            m.addAction("✂ Cut", self.cut)
            if ed.clipboard:
                m.addAction("📋 Paste here", lambda: ed.paste(t))
            m.addAction("🗑 Delete", lambda: ed.delete("s", i))
        else:
            if ed.clipboard:
                m.addAction("📋 Paste here", lambda: ed.paste(t))
            m.addAction("💬 Add subtitle here", lambda: ed.add_sub(t))
            m.addAction("♪ Add audio file here…", lambda: self._add_audio_at(t))
            m.addAction("⬛ Insert black gap here…", lambda: self.insert_gap_dialog(ed.insert_index_at(t)))
            m.addSeparator()
            m.addAction("Fit timeline", self.timeline.canvas.fit)
            w = m.addAction("Show audio waveforms"); w.setCheckable(True)
            w.setChecked(self.timeline.canvas.show_wave); w.triggered.connect(self.toggle_wave)
        m.exec(gpos)

    def _bw_menu(self, m, i):
        ed, c = self.ed, self.ed.project.vclips[i]
        bm = m.addMenu(f"◐ Black && white ({round(c.bw * 100)}%)" if c.bw > 0 else "◐ Black && white")
        for pct in (25, 50, 75, 100):
            a = bm.addAction(f"{pct}%" + ("  (fully)" if pct == 100 else ""))
            a.triggered.connect(lambda _=False, pct=pct: self._safe(lambda: ed.set_bw(i, pct / 100)))
        bm.addAction("Custom strength…", lambda: self._bw_dialog(i))
        a = bm.addAction("Off (back to colour)"); a.setEnabled(c.bw > 0)
        a.triggered.connect(lambda: self._safe(lambda: ed.set_bw(i, 0)))

    def _bw_dialog(self, i):
        c = self.ed.project.vclips[i]
        v, ok = QInputDialog.getInt(self, "Black & white", "Strength (0 = colour, 100 = fully black & white):",
                                    round(c.bw * 100) or 100, 0, 100)
        if ok:
            self._safe(lambda: self.ed.set_bw(i, v / 100))

    def _fade_menu(self, m, i, title="🎞 Fade into next video"):
        ed, p = self.ed, self.ed.project
        c = p.vclips[i]
        nxt = i + 1 < len(p.vclips) and not (c.is_gap and p.vclips[i + 1].is_gap)
        fm_ = m.addMenu(title if not (nxt and p.vclips[i + 1].is_gap) else "🎞 Fade out to black (into the gap)")
        fm_.setEnabled(nxt)
        for sec in (0.5, 1.0, 2.0):
            fm_.addAction(f"{sec:g} seconds", lambda sec=sec: self._safe(lambda: ed.set_xfade(i, sec)))
        fm_.addAction("Custom time…", lambda: self._fade_dialog(i))
        a = fm_.addAction("Remove fade (hard cut)"); a.setEnabled(c.xfade > 0)
        a.triggered.connect(lambda: self._safe(lambda: ed.set_xfade(i, 0)))

    def _fade_dialog(self, i):
        c = self.ed.project.vclips[i]
        v, ok = QInputDialog.getDouble(self, "Fade into next video",
                                       "Fade length in seconds (the next clip starts this much earlier):",
                                       c.xfade or 1.0, 0.1, 30, 2)
        if ok:
            self._safe(lambda: self.ed.set_xfade(i, v))

    def _pic_length(self, i):
        c = self.ed.project.vclips[i]
        v, ok = QInputDialog.getDouble(self, "Picture length", "Show this picture for (seconds):", c.dur, 0.1, 3600, 2)
        if ok:
            self.ed.trim("v", i, src_out=c.src_in + v * c.speed)

    def _gap_length(self, i):
        c = self.ed.project.vclips[i]
        v, ok = QInputDialog.getDouble(self, "Black gap", "Length in seconds:", c.dur, 0.1, 3600, 2)
        if ok:
            self.ed.trim("v", i, src_out=v)

    def _style_menu(self, menu, idx):
        ed, P = self.ed, self.ed.project
        st = eff_style(P, P.subs[idx]) if idx is not None else {**DEFAULT_STYLE, **P.sub_style}
        S = lambda **kw: ed.set_sub_style(idx, **kw)

        def color(key, label):
            c = QColorDialog.getColor(QColor(st[key]), self, label)
            if c.isValid():
                S(**{key: c.name()})

        def size():
            v, ok = QInputDialog.getDouble(self, "Text size", "Size (% of video height, normal = 6):",
                                           st["size"], 1, 30, 1)
            if ok:
                S(size=v)

        def box(op):
            S(bg_opacity=op, **({"bg": "#000000"} if op and st["bg_opacity"] == 0 else {}))

        menu.addAction("Text color…", lambda: color("color", "Text color"))
        menu.addAction("Text size…", size)
        b = menu.addMenu("Background bar")
        b.addAction("Black bar (solid)", lambda: S(bg="#000000", bg_opacity=100))
        b.addAction("Black bar (see-through)", lambda: S(bg="#000000", bg_opacity=60))
        b.addAction("Other color…", lambda: (color("bg", "Bar color"), st["bg_opacity"] or box(80)))
        b.addAction("No bar", lambda: S(bg_opacity=0))
        p = menu.addMenu("Position")
        for pos in ("top", "middle", "bottom"):
            p.addAction(pos.capitalize(), lambda pos=pos: S(pos=pos))
        menu.addAction("Outline color…", lambda: color("outline_color", "Outline color"))
        def pad():
            v, ok = QInputDialog.getDouble(self, "Background padding", "Extra space left & right of the text (px at 1080p):",
                                           st["pad_x"], 0, 200, 0)
            if ok:
                S(pad_x=v, **({"bg_opacity": 100, "bg": "#000000"} if st["bg_opacity"] == 0 else {}))

        b.addAction("Padding left/right…", pad)
        d = menu.addMenu("Text direction")
        for label, v in (("Auto (Hebrew/Arabic → right-to-left)", "auto"), ("Right-to-left", "rtl"), ("Left-to-right", "ltr")):
            d.addAction(label, lambda v=v: S(direction=v))
        a = menu.addAction("Bold"); a.setCheckable(True); a.setChecked(st["bold"])
        a.triggered.connect(lambda v: S(bold=bool(v)))
        a = menu.addAction("Italic"); a.setCheckable(True); a.setChecked(st["italic"])
        a.triggered.connect(lambda v: S(italic=bool(v)))
        menu.addSeparator()
        if idx is not None:
            menu.addAction("Reset to the 'ALL' style", lambda: ed.reset_one_sub_style(idx))
        else:
            menu.addAction("Remove every per-subtitle override", ed.reset_sub_styles)
        menu.addAction("More options…", lambda: self._style_subs(idx is not None))

    def _style_subs(self, selected):
        self.tabs.setCurrentWidget(self.subs)
        self.subs.style_box.select_target(selected)

    def _edit_sub(self, i):
        s = self.ed.project.subs[i]
        text, ok = QInputDialog.getMultiLineText(self, "Subtitle text", "Text:", s.text)
        if ok:
            self.ed.edit_sub(i, text=text)

    def _add_audio_at(self, t):
        exts = " ".join("*" + e for e in sorted(ffutil.AUDIO_EXT | ffutil.VIDEO_EXT))
        p, _ = QFileDialog.getOpenFileName(self, "Add audio file", "", f"Audio ({exts});;All files (*)")
        if p:
            self._safe(lambda: self.ed.add_music(p, t))

    # -------------------------------------------------------------- range tools
    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            QMessageBox.information(self, "Can't do that", str(e))

    def mark_in(self):
        self._in = self.ed.playhead
        r = self.ed.range
        self.ed.set_range(self._in, r[1] if r and r[1] > self._in else self._in + 1.0)

    def mark_out(self):
        a = self.ed.range[0] if self.ed.range else getattr(self, "_in", 0.0)
        self.ed.set_range(min(a, self.ed.playhead), max(a, self.ed.playhead))

    def speed_dialog(self):
        ed = self.ed
        if not ed.range and not (ed.sel and ed.sel[0] in "va"):
            QMessageBox.information(self, "Speed", "First select a part of the video:\n"
                                    "• drag on the CLIP AUDIO lane (or Shift+drag on the video), or\n"
                                    "• press I and O at the start and end,\n"
                                    "or click a whole clip.")
            return
        what = (f"Change speed of the selected {ed.range[1]-ed.range[0]:.2f}s range:" if ed.range
                else "Change speed of the selected clip:")
        d = SpeedDialog(self, what, 1.0)
        if d.exec():
            self._safe(lambda: ed.set_speed(d.value()))

    def volume_dialog(self):
        ed = self.ed
        try:
            c, start, kind, i = ed._clip_for("v")
        except ValueError as e:
            QMessageBox.information(self, "Volume change", str(e))
            return
        t = ed.playhead
        if not (start <= t <= start + c.dur):
            t = start
        d = VolumeDialog(self, t, os.path.basename(c.path))
        if d.exec():
            self._safe(lambda: ed.add_volume_change(d.gain(), d.time.value(), d.ramp.value(), kind, i))

    def _range_hint(self):
        r = self.ed.range
        self.statusBar().showMessage(
            f"Range {r[0]:.2f}s – {r[1]:.2f}s selected: use ⏩ Speed or 🔇 Cut audio  (Esc clears)" if r else "", 0)

    # -------------------------------------------------------------- window / refresh
    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QEvent.WindowStateChange:
            # the title-bar square button maximizes -> go full screen instead (covers the taskbar)
            if self.isMaximized() and not getattr(self, "_startup", True) and not self.isFullScreen():
                QTimer.singleShot(0, self.showFullScreen)
            self.fs_act.setText("⛶ Exit full screen" if self.isFullScreen() else "⛶ Full screen")

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape and self.isFullScreen():
            self.toggle_fullscreen()
        else:
            super().keyPressEvent(ev)

    def refresh_app(self):
        """Restart the program and reopen the current project."""
        ed = self.ed
        if ed.dirty or (ed.project.media and not ed.path):
            r = QMessageBox.question(self, "Refresh", "Save the project before refreshing?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save_project()):
                return
        self.preview.pause()
        args = [] if getattr(sys, "frozen", False) else [os.path.abspath(sys.argv[0])]
        if ed.path:
            args.append(ed.path)
        self._refreshing = True
        if QProcess.startDetached(sys.executable, args):
            QApplication.quit()
        else:
            self._refreshing = False
            QMessageBox.warning(self, "Refresh", "Could not restart the app.")

    # -------------------------------------------------------------- file ops
    def eventFilter(self, obj, ev):
        if obj is self.preview and ev.type() == QEvent.Resize:
            self.welcome.setGeometry(self.preview.rect())
        return super().eventFilter(obj, ev)

    def _welcome_update(self):
        P = self.ed.project
        show = not (P.media or P.vclips or P.aclips or P.subs) and not self.ed.path
        if show:
            self.welcome.refresh()
            self.welcome.setGeometry(self.preview.rect())
        self.welcome.setVisible(show)
        if show:
            self.welcome.raise_()

    def _remember(self, path):
        path = os.path.abspath(path)
        save_recent([path] + [p for p in load_recent() if os.path.normcase(p) != os.path.normcase(path)])

    def open_recent(self, p):
        if not os.path.exists(p):
            QMessageBox.information(self, "Open", "That project file no longer exists.")
            save_recent([x for x in load_recent() if x != p]); self._welcome_update(); return
        if self._confirm_discard():
            try:
                self.ed.load(p)
                self._remember(p)
                self._check_missing()
            except Exception as e:
                QMessageBox.warning(self, "Open", str(e))
            self._welcome_update()

    def _fill_recent_menu(self):
        self.recent_menu.clear()
        rec = [p for p in load_recent() if os.path.exists(p)]
        for p in rec:
            self.recent_menu.addAction(os.path.basename(p), lambda p=p: self.open_recent(p)).setToolTip(p)
        if not rec:
            self.recent_menu.addAction("(none yet)").setEnabled(False)

    def _title(self):
        name = os.path.basename(self.ed.path) if self.ed.path else "Untitled"
        self.setWindowTitle(f"{name}{' *' if self.ed.dirty else ''} – Simple Video Editor v{VERSION} (build {BUILD})")

    def _confirm_discard(self):
        if not self.ed.dirty or not self.ed.project.media:
            return True
        r = QMessageBox.question(self, "Unsaved changes", "Save changes to the current project?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_project()
        return r == QMessageBox.Discard

    def new_project(self):
        if self._confirm_discard():
            self.ed.new()

    def _progress(self, title):
        dlg = QProgressDialog(title, "Cancel", 0, 1000, self)
        dlg.setWindowModality(Qt.WindowModal); dlg.setMinimumDuration(0); dlg.setAutoClose(False); dlg.setAutoReset(False)
        dlg.setValue(0)
        def cb(done, total, name):
            dlg.setLabelText(f"{title}\n{name}")
            dlg.setValue(int(1000 * done / total))
            QApplication.processEvents()
            return not dlg.wasCanceled()
        return dlg, cb

    def export_json(self):
        P = self.ed.project
        if not (P.vclips or P.aclips):
            QMessageBox.information(self, "Export project", "Put something on the timeline first.")
            return
        name = os.path.basename(self.ed.path).replace(".vproj.json", "") if self.ed.path else "project"
        dest, _ = QFileDialog.getSaveFileName(self, "Export project file to share", f"{name}.vproj.json", "Video project (*.vproj.json)")
        if not dest:
            return
        if not dest.endswith(".json"):
            dest += ".vproj.json"
        try:
            files = self.ed.export_json(dest)
        except Exception as ex:
            QMessageBox.warning(self, "Export project", str(ex)); return
        QMessageBox.information(self, "Export project", f"Saved:\n{dest}\n\nThis file does not contain the videos themselves. "
                                "Send it together with these files and tell the person to keep them in the same folder "
                                "(or in a folder called 'media' next to it):\n\n  " + "\n  ".join(files[:15]) +
                                ("\n  …" if len(files) > 15 else "") +
                                "\n\nIf they are somewhere else, the app will ask where to look when the project is opened.")

    def _check_missing(self):
        miss = self.ed.missing_media()
        while miss:
            r = QMessageBox.question(self, "Missing files",
                                     "These files used in the project were not found:\n\n  " + "\n  ".join(m.name for m in miss[:12]) +
                                     ("\n  …" if len(miss) > 12 else "") + "\n\nPick the folder where they are (sub-folders are searched too)?",
                                     QMessageBox.Yes | QMessageBox.No)
            if r != QMessageBox.Yes:
                break
            folder = QFileDialog.getExistingDirectory(self, "Folder with the missing files")
            if not folder:
                break
            self.ed.relink(folder)
            miss = self.ed.missing_media()

    def export_package(self):
        P = self.ed.project
        if not (P.vclips or P.aclips):
            QMessageBox.information(self, "Export project", "Put something on the timeline first.")
            return
        name = os.path.splitext(os.path.basename(self.ed.path))[0].replace(".vproj", "") if self.ed.path else "project"
        dest, _ = QFileDialog.getSaveFileName(self, "Export project to share", f"{name}.zip", "Zip file (*.zip)")
        if not dest:
            return
        if not dest.lower().endswith(".zip"):
            dest += ".zip"
        dlg, cb = self._progress("Packing the project…")
        try:
            n, size = self.ed.export_package(dest, cb)
        except InterruptedError:
            dlg.close(); self.statusBar().showMessage("Export cancelled", 4000); return
        except Exception as ex:
            dlg.close(); QMessageBox.warning(self, "Export project", str(ex)); return
        dlg.close()
        QMessageBox.information(self, "Export project", f"Done: {n} file(s), {size / 1048576:.0f} MB.\n\n{dest}\n\n"
                                "Send this zip. The other person opens it in Simple Video Editor with File > Open "
                                "(they pick where to unpack it) - it works from any folder.")

    def _open_package(self, zpath):
        base = os.path.join(os.path.expanduser("~"), "Documents")
        parent = QFileDialog.getExistingDirectory(self, "Where should the project be unpacked?", base)
        if not parent:
            return
        dest = os.path.join(parent, os.path.splitext(os.path.basename(zpath))[0])
        k = 2
        while os.path.exists(dest):
            dest = os.path.join(parent, f"{os.path.splitext(os.path.basename(zpath))[0]} ({k})"); k += 1
        dlg, cb = self._progress("Unpacking the project…")
        try:
            p = Editor.unpack_package(zpath, dest, cb)
            dlg.close()
            self.ed.load(p); self._remember(p)
        except InterruptedError:
            dlg.close()
            import shutil; shutil.rmtree(dest, ignore_errors=True)
        except Exception as ex:
            dlg.close(); QMessageBox.warning(self, "Open", str(ex))

    def open_project(self):
        if not self._confirm_discard():
            return
        p, _ = QFileDialog.getOpenFileName(self, "Open project", "", "Video project (*.vproj.json *.zip);;All files (*)")
        if p and p.lower().endswith(".zip"):
            self._open_package(p)
        elif p:
            try:
                self.ed.load(p)
                self._remember(p)
                self._check_missing()
            except Exception as e:
                QMessageBox.warning(self, "Open", str(e))

    def save_project(self, as_new=False):
        p = self.ed.path
        if as_new or not p:
            p, _ = QFileDialog.getSaveFileName(self, "Save project", "project.vproj.json", "Video project (*.vproj.json)")
            if not p:
                return False
            if not p.endswith(".json"):
                p += ".vproj.json"
        self.ed.save(p)
        self._remember(p)
        self._title()
        return True

    def import_dialog(self):
        exts = " ".join("*" + e for e in sorted(ffutil.VIDEO_EXT | ffutil.AUDIO_EXT | ffutil.IMAGE_EXT)) + " *.srt"
        files, _ = QFileDialog.getOpenFileNames(self, "Import media", "", f"Media, pictures and subtitles ({exts});;All files (*)")
        self.import_files(files)

    def import_files(self, files):
        for f in files:
            try:
                if f.lower().endswith(".srt"):
                    n = self.ed.import_srt(f)
                    self.statusBar().showMessage(f"Imported {n} subtitles", 4000)
                else:
                    self.ed.import_media(f)
            except Exception as e:
                QMessageBox.warning(self, "Import", f"{os.path.basename(f)}: {e}")
        self.tabs.setCurrentWidget(self.bin)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.import_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def add_selected(self):
        path = self.bin.current_path()
        if not path:
            QMessageBox.information(self, "Add to timeline", "Select a file in the Media tab first.")
            return
        self._add_path(path)

    def _bin_double(self, it):
        self._add_path(it.data(Qt.UserRole))

    def _add_path(self, path):
        m = self.ed.project.find_media(path)
        try:
            if m.kind in ("video", "image"):
                self.ed.add_clip(path)
            else:
                self.ed.add_music(path)
        except Exception as e:
            QMessageBox.warning(self, "Add", str(e))

    def add_audio(self):
        exts = " ".join("*" + e for e in sorted(ffutil.AUDIO_EXT | ffutil.VIDEO_EXT))
        p, _ = QFileDialog.getOpenFileName(self, "Add audio file", "", f"Audio ({exts});;All files (*)")
        if p:
            try:
                self.ed.add_music(p)
            except Exception as e:
                QMessageBox.warning(self, "Add audio", str(e))

    def export(self):
        if not self.ed.project.vclips:
            QMessageBox.information(self, "Export", "Add at least one video clip to the timeline first.")
            return
        self.preview.pause()
        ExportDialog(self.ed, self).exec()

    def closeEvent(self, e):
        if getattr(self, "_refreshing", False) or self._confirm_discard():
            self.preview.pause()
            e.accept()
        else:
            e.ignore()


def newest_release():
    """(folder_name, exe_path) of the newest deployed version next to this one, or None."""
    if not getattr(sys, "frozen", False):
        return None
    own = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))      # ...\releases\<ver>_<stamp>
    root = os.path.dirname(own)
    if os.path.basename(root).lower() != "releases":
        return None
    best = None
    for d in os.listdir(root):
        exe = os.path.join(root, d, "SimpleVideoEditor", "SimpleVideoEditor.exe")
        stamp = d.split("_", 1)[-1]
        if os.path.exists(exe) and (best is None or stamp > best[0]):
            best = (stamp, d, exe)
    own_stamp = os.path.basename(own).split("_", 1)[-1]
    if best and best[0] > own_stamp:
        return best[1], best[2]
    return None


def offer_update(w):
    """This window is an OLDER version than one that is already installed: offer to switch."""
    n = newest_release()
    if not n:
        return
    name, exe = n
    r = QMessageBox.question(w, "Newer version available",
                             f"You opened an older version ({VERSION}).\nA newer one is installed ({name.split('_')[0]}).\n\n"
                             "Open the newest version now?", QMessageBox.Yes | QMessageBox.No)
    if r == QMessageBox.Yes:
        args = [w.ed.path] if w.ed.path else []
        if QProcess.startDetached(exe, args):
            w._refreshing = True
            QApplication.quit()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Simple Video Editor")
    dark(app)
    w = MainWindow()
    w.showFullScreen()           # the app always starts full screen (Esc / F11 / the toolbar button leave it)
    QTimer.singleShot(800, lambda: setattr(w, "_startup", False))
    QTimer.singleShot(1200, lambda: offer_update(w))
    for a in sys.argv[1:]:
        if os.path.exists(a):
            if a.endswith(".json"):
                w.ed.load(a); w._remember(a); QTimer.singleShot(1500, w._check_missing)
            elif a.lower().endswith(".zip"):
                w._open_package(a)
            else:
                w.import_files([a])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
