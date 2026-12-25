"""Timeline widget: ruler, video track, clip-audio track, external audio track, subtitle track."""
import os

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QFontMetrics
from PySide6.QtWidgets import QWidget, QScrollArea, QInputDialog

from model import env_gain
from ffutil import PEAK_RATE

RULER_H = 24
TRACKS = {  # name: (top, height)
    "v": (28, 60),
    "va": (92, 46),
    "a": (142, 50),
    "s": (196, 34),
}
TOTAL_H = 236
ROW_H = 44          # height of one audio row when several audio clips overlap
EDGE = 7
COLORS = {"v": "#3b78c4", "va": "#3f9a6b", "a": "#d08a2e", "s": "#8a5cc4"}


def fmt(t):
    m, s = divmod(int(t), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class TimelineCanvas(QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.pps = 30.0
        self.drag = None
        self.show_wave = True
        self.host = None          # MainWindow: provides the right-click menu
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.trk, self.total_h, self.lanes, self.nlanes = dict(TRACKS), TOTAL_H, [], 1
        self.setMinimumHeight(TOTAL_H)
        ed.changed.connect(self.refresh)
        ed.selection_changed.connect(self.update)
        ed.media_updated.connect(self.update)
        ed.playhead_changed.connect(self._playhead)
        self.refresh()

    # -------------------------------------------------------------- geometry
    def _layout(self):
        """Audio clips that overlap in time get their own row (lane), one under the other."""
        lanes, ends = [], []
        for a in self.ed.project.aclips:
            for k, e in enumerate(ends):
                if a.start >= e - 1e-6:
                    lanes.append(k); ends[k] = a.end
                    break
            else:
                lanes.append(len(ends)); ends.append(a.end)
        n = max(1, len(ends))
        ah = max(TRACKS["a"][1], n * ROW_H)
        tr = dict(TRACKS)
        tr["a"] = (TRACKS["a"][0], ah)
        tr["s"] = (TRACKS["a"][0] + ah + 4, TRACKS["s"][1])
        self.lanes, self.nlanes, self.trk = lanes, n, tr
        self.total_h = tr["s"][0] + tr["s"][1] + 6
        if self.height() != self.total_h:
            self.setFixedHeight(self.total_h)

    def refresh(self):
        self._layout()
        w = int((self.ed.project.end_time() + 20) * self.pps)
        par = self.parentWidget()
        vw = par.width() if par else 0
        self.setFixedWidth(max(w, vw, 600))
        self.update()

    def _playhead(self, t):
        self.update()
        sa = self.scroll_area()
        if sa and not self.drag:
            x = int(t * self.pps)
            bar = sa.horizontalScrollBar()
            if x < bar.value() or x > bar.value() + sa.viewport().width() - 20:
                bar.setValue(max(0, x - sa.viewport().width() // 4))

    def scroll_area(self):
        p = self.parentWidget()
        while p and not isinstance(p, QScrollArea):
            p = p.parentWidget()
        return p

    def set_zoom(self, pps):
        sa = self.scroll_area()
        center_t = None
        if sa:
            center_t = (sa.horizontalScrollBar().value() + sa.viewport().width() / 2) / self.pps
        self.pps = max(2.0, min(600.0, pps))
        self.refresh()
        if sa and center_t is not None:
            sa.horizontalScrollBar().setValue(int(center_t * self.pps - sa.viewport().width() / 2))

    def fit(self):
        sa = self.scroll_area()
        total = max(self.ed.project.end_time(), 5.0)
        if sa:
            self.set_zoom((sa.viewport().width() - 40) / total)
            sa.horizontalScrollBar().setValue(0)

    def rect_of(self, kind, i):
        p = self.ed.project
        if kind == "v":
            t0 = p.vstart(i); d = p.vclips[i].dur
        elif kind == "va":
            t0 = p.vstart(i); d = p.vclips[i].dur
        elif kind == "a":
            t0 = p.aclips[i].start; d = p.aclips[i].dur
        else:
            t0 = p.subs[i].start; d = p.subs[i].end - p.subs[i].start
        top, h = self.trk[kind]
        if kind == "a" and i < len(self.lanes):
            h = h / self.nlanes
            top += self.lanes[i] * h
        return QRectF(t0 * self.pps, top, max(d * self.pps, 2), h)

    def hit(self, x, y):
        p = self.ed.project
        for kind, n in (("v", len(p.vclips)), ("a", len(p.aclips)), ("s", len(p.subs)), ("va", len(p.vclips))):
            top, h = self.trk[kind]
            if not (top <= y <= top + h):
                continue
            for i in reversed(range(n)):
                r = self.rect_of(kind, i)
                if r.left() <= x <= r.right() and r.top() <= y <= r.bottom():
                    zone = "m"
                    if kind in ("v", "a", "s") and r.width() > 20:
                        if x - r.left() < EDGE:
                            zone = "l"
                        elif r.right() - x < EDGE:
                            zone = "r"
                    return ("v" if kind == "va" else kind), i, zone
        return None

    # -------------------------------------------------------------- painting
    def paintEvent(self, ev):
        p = self.ed.project
        g = QPainter(self)
        g.setRenderHint(QPainter.Antialiasing)
        g.fillRect(self.rect(), QColor("#1e1f22"))
        vis = ev.rect()
        left = max(0, vis.left())
        font = QFont(); font.setPixelSize(11); g.setFont(font)
        fm = QFontMetrics(font)

        # track backgrounds
        for kind, (top, h) in self.trk.items():
            g.fillRect(left, top, vis.width() + 2, h, QColor("#26282c"))
        if self.nlanes > 1:                                   # separators between audio rows
            top, h = self.trk["a"]
            g.setPen(QColor("#1e1f22"))
            for k in range(1, self.nlanes):
                y = int(top + k * h / self.nlanes)
                g.drawLine(left, y, left + vis.width() + 2, y)
        # ruler
        g.fillRect(left, 0, vis.width() + 2, RULER_H, QColor("#2b2d31"))
        step = next((s for s in (0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600) if s * self.pps >= 70), 3600)
        t = int(left / self.pps / step) * step
        g.setPen(QColor("#9aa0a6"))
        while t * self.pps < vis.right() + 60:
            x = t * self.pps
            g.drawLine(QPointF(x, RULER_H - 7), QPointF(x, RULER_H))
            g.drawText(QPointF(x + 3, RULER_H - 9), fmt(t))
            t += step

        # track labels
        g.setPen(QColor(255, 255, 255, 120))
        for kind, label in (("v", "VIDEO"), ("va", "CLIP AUDIO"), ("a", "MUSIC / AUDIO"), ("s", "SUBTITLES")):
            sa = self.scroll_area()
            x0 = sa.horizontalScrollBar().value() if sa else 0
            g.drawText(QPointF(x0 + 6, self.trk[kind][0] + self.trk[kind][1] - 5), label)
        sel = self.ed.sel
        drag = self.drag
        # video clips + their audio
        for i, c in enumerate(p.vclips):
            for kind in ("v", "va"):
                r = self.rect_of(kind, i)
                if r.right() < vis.left() or r.left() > vis.right():
                    continue
                col = QColor(COLORS[kind])
                if c.is_gap:
                    col = QColor("#17181a" if kind == "v" else "#2a2c30")
                elif kind == "va" and (c.is_image or c.mute or not (p.find_media(c.path) and p.find_media(c.path).has_audio)):
                    col = QColor("#55585e")
                if drag and drag["kind"] == "v" and drag["zone"] == "m" and drag["idx"] == i and drag["moved"]:
                    col.setAlpha(90)
                spd = (f"   ⏩{c.speed:g}x" if abs(c.speed - 1) > 1e-6 else "") + \
                      (f"   ◐{round(c.bw * 100)}%" if c.bw > 0 else "")
                if c.is_gap:
                    label = "⬛ no video (black)" if kind == "v" else ""
                elif kind == "v":
                    label = ("🖼 " if c.is_image else "") + os.path.basename(c.path) + spd
                elif c.is_image:
                    label = ""
                else:
                    label = "🔇 muted" if c.mute else f"vol {int(c.volume*100)}%"
                self._clip(g, fm, r.adjusted(1, 1, -1, -1), col, label, sel == ("v", i))
                if kind == "va" and not c.is_still and self.show_wave and not c.mute:
                    self._wave(g, r.adjusted(1, 1, -1, -1), c, vis)
                if kind == "va" and c.vol_env:
                    self._env(g, r, c.vol_env, c.src_in, c.speed, c.dur)
                if kind == "va" and c.cut_audio:
                    start_x = r.left()
                    for ra, rb in c.cut_audio:
                        x1 = start_x + max(0.0, (ra - c.src_in) / c.speed) * self.pps
                        x2 = start_x + min(c.dur, (rb - c.src_in) / c.speed) * self.pps
                        if x2 - x1 > 0.5:
                            g.fillRect(QRectF(x1, r.top() + 2, x2 - x1, r.height() - 4), QColor("#1b1c1f"))
                            g.setPen(QColor("#ff8a80"))
                            g.drawLine(QPointF(x1, r.top() + 2), QPointF(x2, r.bottom() - 2))
                            g.drawLine(QPointF(x1, r.bottom() - 2), QPointF(x2, r.top() + 2))
        # cross-fade zones (where a clip overlaps the next one)
        st = p.starts()
        for i in range(len(p.vclips) - 1):
            xd = p.xf(i)
            if xd <= 0:
                continue
            y, h = self.trk["v"]
            zone = QRectF(st[i + 1] * self.pps, y + 1, xd * self.pps, h - 2)
            if zone.right() < vis.left() or zone.left() > vis.right():
                continue
            g.fillRect(zone, QColor(255, 255, 255, 110))
            g.setPen(QColor("#ffffff"))
            g.drawLine(zone.topLeft(), zone.bottomRight()); g.drawLine(zone.bottomLeft(), zone.topRight())
            if zone.width() > 36:
                g.drawText(zone.adjusted(4, 2, -2, 0), Qt.AlignTop | Qt.AlignLeft, f"{xd:g}s")
        # external audio
        for i, a in enumerate(p.aclips):
            r = self.rect_of("a", i)
            if r.right() < vis.left() or r.left() > vis.right():
                continue
            self._clip(g, fm, r.adjusted(1, 1, -1, -1), QColor("#6b6f76" if a.mute else COLORS["a"]),
                       ("🔇 " if a.mute else "") + os.path.basename(a.path) +
                       (f"   ⏩{a.speed:g}x" if abs(a.speed - 1) > 1e-6 else ""), sel == ("a", i))
            if self.show_wave and not a.mute:
                self._wave(g, r.adjusted(1, 1, -1, -1), a, vis)
            self._env(g, r, a.vol_env, a.src_in, a.speed, a.dur)
        # subtitles
        for i, s in enumerate(p.subs):
            r = self.rect_of("s", i)
            if r.right() < vis.left() or r.left() > vis.right():
                continue
            self._clip(g, fm, r.adjusted(0, 2, 0, -2), QColor(COLORS["s"]), s.text.replace("\n", " "), sel == ("s", i))
        # drop marker while reordering
        if drag and drag["kind"] == "v" and drag["zone"] == "m" and drag["moved"]:
            x = p.vstart(drag["drop"]) * self.pps if drag["drop"] <= drag["idx"] else \
                (p.vstart(drag["drop"]) + p.vclips[drag["drop"]].dur) * self.pps
            g.setPen(QPen(QColor("#ffd54a"), 3))
            g.drawLine(QPointF(x, self.trk["v"][0] - 2), QPointF(x, self.trk["v"][0] + self.trk["v"][1] + 2))
        # selected range
        rg = self.ed.range
        if rg:
            x1, x2 = rg[0] * self.pps, rg[1] * self.pps
            top, bot = self.trk["v"][0], self.trk["a"][0] + self.trk["a"][1]
            g.fillRect(QRectF(x1, top, x2 - x1, bot - top), QColor(255, 213, 74, 55))
            g.setPen(QPen(QColor("#ffd54a"), 2))
            g.drawLine(QPointF(x1, RULER_H), QPointF(x1, bot)); g.drawLine(QPointF(x2, RULER_H), QPointF(x2, bot))
            g.fillRect(QRectF(x1, 0, x2 - x1, 6), QColor("#ffd54a"))
            g.setPen(QColor("#ffd54a"))
            g.drawText(QPointF(x1 + 4, RULER_H + 12), f"{rg[1]-rg[0]:.2f}s")
        # playhead
        x = self.ed.playhead * self.pps
        g.setPen(QPen(QColor("#ff4d4d"), 2))
        g.drawLine(QPointF(x, 0), QPointF(x, self.total_h))
        g.setBrush(QColor("#ff4d4d")); g.setPen(Qt.NoPen)
        g.drawPolygon([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, 10)])

    def _wave(self, g, r, c, vis):
        """Waveform of the clip's audio, scaled by volume / volume changes / cuts (so it shows what you hear)."""
        peaks = self.ed.peaks.get(c.path)
        if not peaks:
            return
        mid = r.center().y()
        half = r.height() / 2 - 3
        step = 2
        x0 = max(r.left(), vis.left()); x1 = min(r.right(), vis.right() + step)
        n = len(peaks)
        cuts = getattr(c, "cut_audio", [])
        x = x0
        while x < x1:
            ts = c.src_in + (x - r.left()) / self.pps * c.speed
            te = ts + step / self.pps * c.speed
            i0, i1 = int(ts * PEAK_RATE), max(int(te * PEAK_RATE), int(ts * PEAK_RATE)) + 1
            if i0 >= n:
                break
            pk = max(peaks[i0:i1] or [0.0])
            if any(a <= ts < b for a, b in cuts):
                pk = 0.0
            lvl = pk * c.volume * env_gain(c.vol_env, ts)
            h = min(lvl, 1.0) * half
            g.setPen(QColor("#ff6b6b") if lvl > 1.0 else QColor(255, 255, 255, 200))
            g.drawLine(QPointF(x, mid - h), QPointF(x, mid + h)) if h > 0.4 else g.drawLine(QPointF(x, mid), QPointF(x + 1, mid))
            x += step

    def _env(self, g, r, env, src_in, speed, dur):
        """Draw the volume envelope as a line (0 % bottom ... 200 % top, dashed = 100 %)."""
        if not env:
            return
        top, bot = r.top() + 4, r.bottom() - 4
        yy = lambda gain: bot - min(max(gain, 0.0), 2.0) / 2.0 * (bot - top)
        g.setPen(QPen(QColor(255, 255, 255, 70), 1, Qt.DashLine))
        g.drawLine(QPointF(r.left(), yy(1.0)), QPointF(r.right(), yy(1.0)))
        pts = [(r.left(), yy(env[0][1]))]
        for t, gain in env:
            x = r.left() + (t - src_in) / speed * self.pps
            pts.append((min(max(x, r.left()), r.right()), yy(gain)))
        pts.append((r.right(), yy(env[-1][1])))
        g.setPen(QPen(QColor("#fff176"), 2))
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            g.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        g.setBrush(QColor("#fff176"))
        for t, gain in env:
            x = r.left() + (t - src_in) / speed * self.pps
            if r.left() <= x <= r.right():
                g.drawEllipse(QPointF(x, yy(gain)), 3, 3)

    def _clip(self, g, fm, r, col, text, selected):
        g.setPen(QPen(QColor("#ffffff") if selected else col.darker(140), 2 if selected else 1))
        g.setBrush(col)
        g.drawRoundedRect(r, 4, 4)
        if r.width() > 30:
            g.setPen(QColor("white"))
            g.drawText(r.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(text, Qt.ElideRight, int(r.width() - 10)))

    # -------------------------------------------------------------- mouse
    def snap_points(self, skip=None):
        p = self.ed.project
        pts = [0.0, self.ed.playhead]
        for s, c in zip(p.starts(), p.vclips):
            pts += [s, s + c.dur]
        for i, a in enumerate(p.aclips):
            if skip != ("a", i):
                pts += [a.start, a.end]
        for i, sb in enumerate(p.subs):
            if skip != ("s", i):
                pts += [sb.start, sb.end]
        return pts

    def snap(self, t_edges, skip):
        """t_edges: candidate times (start,end) of the dragged item; returns shift to apply."""
        best = None
        for e in t_edges:
            for q in self.snap_points(skip):
                d = q - e
                if abs(d) * self.pps <= 8 and (best is None or abs(d) < abs(best)):
                    best = d
        return best or 0.0

    def mousePressEvent(self, ev):
        self.setFocus()
        x, y = ev.position().x(), ev.position().y()
        h = self.hit(x, y) if y > RULER_H else None
        if ev.button() != Qt.LeftButton:
            return
        shift = bool(ev.modifiers() & Qt.ShiftModifier)
        in_audio_lane = self.trk["va"][0] <= y <= self.trk["va"][0] + self.trk["va"][1]
        if h and (shift or (in_audio_lane and h[0] == "v")):
            # drag here = select a time range (slow-mo / cut audio act on it)
            self.ed.select(h[0], h[1])
            self.drag = dict(kind="range", t0=x / self.pps, x0=x, moved=False)
            self.ed.set_playhead(x / self.pps)
        elif h:
            kind, i, zone = h
            self.ed.range = None
            self.ed.select(kind, i)
            self.drag = dict(kind=kind, idx=i, zone=zone, x0=x, moved=False, drop=i, cp=False)
            p = self.ed.project
            if kind == "v":
                c = p.vclips[i]; self.drag.update(a=c.src_in, b=c.src_out, spd=c.speed)
            elif kind == "a":
                c = p.aclips[i]; self.drag.update(a=c.src_in, b=c.src_out, start=c.start, spd=c.speed)
            else:
                c = p.subs[i]; self.drag.update(a=c.start, b=c.end, spd=1.0)
            # click inside a clip also moves the playhead there
            self.ed.set_playhead(x / self.pps)
        else:
            self.ed.range = None
            self.ed.select(None)
            self.drag = dict(kind="head")
            self.ed.set_playhead(max(0, x) / self.pps)

    def mouseMoveEvent(self, ev):
        x, y = ev.position().x(), ev.position().y()
        d = self.drag
        if not d:
            h = self.hit(x, y) if y > RULER_H else None
            self.setCursor(Qt.SizeHorCursor if h and h[2] in "lr" else Qt.ArrowCursor)
            return
        if d["kind"] == "head":
            self.ed.set_playhead(max(0, x) / self.pps)
            return
        if d["kind"] == "range":
            if abs(x - d["x0"]) < 4 and not d["moved"]:
                return
            d["moved"] = True
            t1 = max(0.0, x / self.pps)
            pts = self.snap_points()
            t0 = d["t0"]
            for q in pts:
                if abs(q - t1) * self.pps <= 8:
                    t1 = q
                if abs(q - t0) * self.pps <= 8:
                    t0 = q
            self.ed.set_range(t0, t1)
            return
        dt = (x - d["x0"]) / self.pps
        spd = d.get("spd", 1.0)
        if not d["moved"]:
            if abs(x - d["x0"]) < 4:
                return
            d["moved"] = True
            self.ed.checkpoint()
        p = self.ed.project
        kind, i, zone = d["kind"], d["idx"], d["zone"]
        if kind == "v":
            if zone == "m":
                # find drop slot by pointer position
                t = x / self.pps
                slot, s = 0, 0.0
                for k, c in enumerate(p.vclips):
                    if t > s + c.dur / 2:
                        slot = k
                    s += c.dur
                d["drop"] = min(slot, len(p.vclips) - 1)
                self.update()
            elif zone == "l":
                self.ed.trim("v", i, src_in=d["a"] + dt * spd, live=True)
            else:
                self.ed.trim("v", i, src_out=d["b"] + dt * spd, live=True)
        elif kind == "a":
            if zone == "m":
                st = d["start"] + dt
                dur = (d["b"] - d["a"]) / spd
                st += self.snap((st, st + dur), ("a", i))
                self.ed.move_audio(i, st, live=True)
            elif zone == "l":
                self.ed.trim("a", i, src_in=d["a"] + dt * spd, live=True)
            else:
                self.ed.trim("a", i, src_out=d["b"] + dt * spd, live=True)
        else:  # subtitle
            dur = d["b"] - d["a"]
            if zone == "m":
                st = d["a"] + dt
                st += self.snap((st, st + dur), ("s", i))
                self.ed.edit_sub(i, start=st, end=max(0, st) + dur, live=True)
            elif zone == "l":
                self.ed.edit_sub(i, start=min(d["a"] + dt, d["b"] - 0.1), live=True)
            else:
                self.ed.edit_sub(i, end=d["b"] + dt, live=True)

    def mouseReleaseEvent(self, ev):
        d, self.drag = self.drag, None
        if d and d.get("kind") == "v" and d["zone"] == "m" and d["moved"] and d["drop"] != d["idx"]:
            # undo entry was already pushed on first move; do the reorder without a second one
            v = self.ed.project.vclips
            v.insert(d["drop"], v.pop(d["idx"]))
            self.ed.sel = ("v", d["drop"])
            self.ed.selection_changed.emit()
            self.ed.changed.emit()
        if d and d.get("kind") == "s":
            self.ed.project.subs.sort(key=lambda s: s.start)
            self.ed.changed.emit()
        self.update()

    def mouseDoubleClickEvent(self, ev):
        h = self.hit(ev.position().x(), ev.position().y())
        if h and h[0] == "s":
            s = self.ed.project.subs[h[1]]
            text, ok = QInputDialog.getMultiLineText(self, "Subtitle text", "Text:", s.text)
            if ok:
                self.ed.edit_sub(h[1], text=text)

    def contextMenuEvent(self, ev):
        x, y = ev.pos().x(), ev.pos().y()
        if self.host:
            self.host.timeline_menu(self.hit(x, y) if y > RULER_H else None, x / self.pps, ev.globalPos())

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.pps * (1.25 if ev.angleDelta().y() > 0 else 0.8))
            ev.accept()
        else:
            ev.ignore()


class Timeline(QScrollArea):
    def __init__(self, ed):
        super().__init__()
        self.canvas = TimelineCanvas(ed)
        self.setWidget(self.canvas)
        self.setWidgetResizable(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setMinimumHeight(TOTAL_H + 20)
        self.setStyleSheet("QScrollArea{border:0}")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.canvas.refresh()
