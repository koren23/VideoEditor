"""Preview player: plays the timeline by driving one QMediaPlayer for video and one per music clip."""
from model import env_gain
from PySide6.QtCore import Qt, QObject, QUrl, QTimer, QSizeF, QElapsedTimer, QRectF
from PySide6.QtGui import QColor, QFont, QTextOption, QPixmap, QImage, QPainter
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGraphicsView, QGraphicsScene,
                               QGraphicsTextItem, QGraphicsPixmapItem, QGraphicsEffect, QPushButton, QLabel, QSlider, QFrame)

S = QMediaPlayer.MediaStatus


class Voice(QObject):
    """A QMediaPlayer that tolerates seek/play requests before the media has loaded."""

    def __init__(self, video_item=None):
        super().__init__()
        self.p = QMediaPlayer()
        self.ao = QAudioOutput()
        self.p.setAudioOutput(self.ao)
        if video_item is not None:
            self.p.setVideoOutput(video_item)
        self.src = ""
        self.ready = False
        self.pending = None
        self.want_play = False
        self.seeking = False
        self.loading_seen = False
        self.p.mediaStatusChanged.connect(self._status)

    def load(self, src):
        if src == self.src:
            return
        self.src, self.ready, self.pending, self.seeking = src, False, None, False
        self.loading_seen = False      # must be reset BEFORE stop(): stop() emits stale statuses
        self.p.stop()          # a player that is still "playing" restarts the new file from 0:00
        # setSource() immediately emits a stale "loaded" status from the previous file; only trust
        # statuses that arrive after this file's own LoadingMedia.
        self.loading_seen = False
        self.p.setSource(QUrl.fromLocalFile(src))
        QTimer.singleShot(2000, lambda: self._fallback_ready(src))

    def seek(self, sec):
        if self.ready:
            self.p.setPosition(int(sec * 1000))
        else:
            self.pending = sec

    def busy(self):
        """True while the media is loading or the first seek is still being applied."""
        return self.pending is not None or not self.ready or self.seeking

    def _apply_first_seek(self, sec):
        # Playing right after setPosition() on a freshly loaded file makes the backend restart from 0:00,
        # so seek while paused, wait a moment, check, and only then start playing.
        src = self.src
        self.seeking = True
        self.p.pause()
        self.p.setPosition(int(sec * 1000))

        def done(tries=[0]):
            if src != self.src:
                return
            if abs(self.p.position() / 1000.0 - sec) > 0.25 and tries[0] < 8:
                tries[0] += 1
                self.p.setPosition(int(sec * 1000))
                QTimer.singleShot(60, done)
                return
            self.seeking = False
            if self.want_play:
                self.p.play()
        QTimer.singleShot(60, done)

    def play(self):
        self.want_play = True
        if self.ready and not self.seeking:
            self.p.play()

    def pause(self):
        self.want_play = False
        if self.ready:
            self.p.pause()

    def pos(self):
        return self.p.position() / 1000.0

    def playing(self):
        return self.p.playbackState() == QMediaPlayer.PlayingState

    def rate(self, r):
        if abs(self.p.playbackRate() - r) > 1e-6:
            self.p.setPlaybackRate(r)

    def volume(self, v):
        self.ao.setVolume(max(0.0, min(1.0, v)))

    def _fallback_ready(self, src):
        if src == self.src and not self.ready and self.p.mediaStatus() in (S.LoadedMedia, S.BufferedMedia, S.BufferingMedia):
            self.loading_seen = True
            self._status(self.p.mediaStatus())

    def _status(self, s):
        if s == S.LoadingMedia:
            self.loading_seen = True
        if s in (S.LoadedMedia, S.BufferedMedia, S.BufferingMedia) and not self.ready and self.loading_seen:
            self.ready = True
            if self.pending is not None:
                sec, self.pending = self.pending, None
                self._apply_first_seek(sec)
            elif self.want_play:
                self.p.play()
            else:
                self.p.pause()          # shows the first frame
        elif s == S.InvalidMedia:
            self.ready = False


def fade_gain(t_in, dur, fi, fo):
    g = 1.0
    if fi > 0 and t_in < fi:
        g = min(g, t_in / fi)
    if fo > 0 and dur - t_in < fo:
        g = min(g, max(0.0, (dur - t_in) / fo))
    return g


def grey_image(img):
    """Grey copy of a QImage using the same Rec.601 brightness as ffmpeg's export (Qt's own conversion differs)."""
    try:
        from PIL import Image
        img = img.convertToFormat(QImage.Format_RGBA8888)
        w, h = img.width(), img.height()
        raw = bytes(img.constBits())
        lum = Image.frombuffer("RGBA", (w, h), raw, "raw", "RGBA", img.bytesPerLine(), 1).convert("L")
        out = QImage(lum.tobytes(), w, h, w, QImage.Format_Grayscale8).copy()
        return out
    except Exception:
        return img.convertToFormat(QImage.Format_Grayscale8)


class BWEffect(QGraphicsEffect):
    """Black & white filter with adjustable strength (blend between the colour picture and its grey version)."""

    def __init__(self, strength):
        super().__init__()
        self.strength = strength

    def draw(self, painter):
        res = self.sourcePixmap(Qt.LogicalCoordinates)
        if isinstance(res, tuple):
            pm, off = res[0], res[1]
        else:
            pm, off = res, self.sourceBoundingRect().topLeft().toPoint()
        if pm.isNull():
            return
        painter.drawPixmap(off, pm)
        if self.strength > 0:
            painter.setOpacity(min(1.0, self.strength))
            painter.drawImage(off, grey_image(pm.toImage()))


def set_bw(item, strength):
    """Attach/update/remove the black & white effect on a graphics item."""
    eff = item.graphicsEffect()
    if strength > 0:
        if isinstance(eff, BWEffect):
            if abs(eff.strength - strength) > 1e-6:
                eff.strength = strength
                eff.update()
        else:
            item.setGraphicsEffect(BWEffect(strength))
    elif eff is not None:
        item.setGraphicsEffect(None)


class SubItem(QGraphicsTextItem):
    """Subtitle text item that paints its own background box with adjustable padding."""
    box = None   # (QColor, pad_x_px, pad_y_px) or None

    def paint(self, painter, option, widget=None):
        if self.box:
            col, px, py = self.box
            doc = self.document()
            blk = doc.begin()
            while blk.isValid():
                lay = blk.layout()
                if lay is not None:
                    pos = lay.position()
                    for i in range(lay.lineCount()):
                        r = lay.lineAt(i).naturalTextRect().translated(pos)
                        if r.width() > 0:
                            painter.fillRect(r.adjusted(-px, -py, px, py), col)
                blk = blk.next()
        super().paint(painter, option, widget)


class Preview(QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.playing = False
        self.cur = -1
        self._internal = False
        self.music = {}
        self.gap_clock = QElapsedTimer()
        self.gap_off = 0.0

        self.scene = QGraphicsScene(self)
        self.view = QGraphicsView(self.scene)
        self.view.setBackgroundBrush(QColor("black"))
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.vitem = QGraphicsVideoItem()
        self.vitem.setSize(QSizeF(1920, 1080))
        self.scene.addItem(self.vitem)
        self.text = SubItem()
        self.text.setDefaultTextColor(QColor("white"))
        self.text.setZValue(10)
        self.scene.addItem(self.text)
        self.vitem.nativeSizeChanged.connect(self._native)
        self.imgitem = QGraphicsPixmapItem()    # still pictures
        self.imgitem.setZValue(0.5)
        self.imgitem.setVisible(False)
        self.scene.addItem(self.imgitem)
        self.pix_cache = {}
        self.vitem2 = QGraphicsVideoItem()      # incoming clip while cross-fading
        self.vitem2.setSize(QSizeF(1920, 1080))
        self.vitem2.setZValue(1)
        self.vitem2.setVisible(False)
        self.scene.addItem(self.vitem2)
        self.vitem2.nativeSizeChanged.connect(self._native)

        self.video = Voice(self.vitem)
        self.video2 = Voice(self.vitem2)
        self.xf_a = 0.0
        self.ov = -1                            # index of the clip currently fading in on video2

        self.btn = QPushButton("▶")
        self.btn.setFixedWidth(46)
        self.btn.clicked.connect(self.toggle)
        self.time = QLabel("0:00.0 / 0:00.0")
        self.time.setMinimumWidth(130)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 10000)
        self.seek.sliderMoved.connect(self._slider)
        bar = QHBoxLayout()
        bar.addWidget(self.btn); bar.addWidget(self.seek, 1); bar.addWidget(self.time)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view, 1)
        lay.addLayout(bar)

        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.tick)

        ed.playhead_changed.connect(self._on_playhead)
        ed.changed.connect(self._on_changed)
        ed.media_updated.connect(self._on_media)
        self._fit()

    # ------------------------------------------------------------ layout
    def _native(self, size):
        if size.width() > 0:
            self.vitem.setSize(size)
            self.vitem2.setSize(size)
            self.scene.setSceneRect(self.vitem.boundingRect())
            self._fit()

    def _fit(self):
        r = self.vitem.boundingRect()
        self.scene.setSceneRect(r)
        self.view.fitInView(r, Qt.KeepAspectRatio)
        self.text.setTextWidth(r.width() * 0.9)
        self._place_text()

    def _place_text(self):
        r = self.vitem.boundingRect()
        self.text.document().setDefaultTextOption(QTextOption(Qt.AlignHCenter))
        self.text.setTextWidth(r.width() * 0.9)
        h = self.text.boundingRect().height()
        pos = getattr(self, "_pos", "bottom")
        y = {"top": r.height() * 0.04, "middle": (r.height() - h) / 2}.get(pos, r.height() - h - r.height() * 0.04)
        self.text.setPos(r.width() * 0.05, y)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    # ------------------------------------------------------------ control
    def toggle(self):
        self.pause() if self.playing else self.play()

    def play(self):
        p = self.ed.project
        if not p.vclips:
            return
        if self.ed.playhead >= p.total() - 0.05:
            self.ed.set_playhead(0.0)
            self.seek_to(0.0)
        self.playing = True
        self.btn.setText("⏸")
        cur = p.vclips[self.cur] if 0 <= self.cur < len(p.vclips) else None
        if cur is not None and cur.is_still:
            self.gap_clock.restart()
        else:
            self.video.play()
        if self.ov >= 0:
            self.video2.play()
        self.timer.start()

    def pause(self):
        self.playing = False
        self.btn.setText("▶")
        self.timer.stop()
        self.video.pause()
        self.video2.pause()
        for v in self.music.values():
            v.pause()

    def _src(self, path):
        m = self.ed.project.find_media(path)
        return m.proxy if m and m.proxy else path

    def seek_to(self, t):
        p = self.ed.project
        i, s = p.clip_at(t)
        if i < 0:
            self.cur = -1
            self._xf_off()
            self.text.setPlainText("")
            return
        c = p.vclips[i]
        self.cur = i
        self._xf_off()
        if c.is_still:
            self.video.pause()
            self._show_still(c)
            self.gap_off = max(0.0, min(t - s, c.dur))
            self.gap_clock.restart()
            self._update_overlay(t)
            self._xfade(t, i, s, force=True)
            self._xf_audio(t, i, s)
            return
        self._show_video()
        set_bw(self.vitem, c.bw)
        self.video.load(self._src(c.path))
        self.video.rate(c.speed)
        self.video.seek(c.src_in + max(0.0, min(t - s, c.dur)) * c.speed)
        self._update_overlay(t)
        self._volume(t, i, s)
        self._xfade(t, i, s, force=True)

    def _show_still(self, c):
        """Show a picture (image clip) or nothing (gap) instead of the video player."""
        self.vitem.setVisible(False)
        if c.is_image:
            m = self.ed.project.find_media(c.path)
            src = (m.proxy if m and m.proxy else c.path)
            pm = self.pix_cache.get(src)
            if pm is None:
                pm = self.pix_cache[src] = QPixmap(src)
                if len(self.pix_cache) > 12:
                    self.pix_cache.pop(next(iter(self.pix_cache)))
            r = self.vitem.boundingRect()
            if not pm.isNull():
                sp = pm.scaled(int(r.width()), int(r.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.imgitem.setPixmap(sp)
                self.imgitem.setPos((r.width() - sp.width()) / 2, (r.height() - sp.height()) / 2)
            set_bw(self.imgitem, c.bw)
            self.imgitem.setVisible(True)
        else:
            self.imgitem.setVisible(False)

    def _show_video(self):
        self.imgitem.setVisible(False)
        self.vitem.setVisible(True)

    def _xf_off(self):
        self.ov = -1
        self.xf_a = 0.0
        self.video2.pause()
        self.vitem2.setVisible(False)
        self.vitem2.setOpacity(1.0)
        self.vitem.setOpacity(1.0)
        self.imgitem.setOpacity(1.0)
        set_bw(self.vitem2, 0.0)

    def _xfade(self, t, i, start, force=False):
        """While clip i is fading into i+1: show i+1 on the second player, blended on top."""
        p = self.ed.project
        x = p.xf(i)
        j = i + 1
        t0 = start + p.vclips[i].dur - x
        if x <= 0 or t < t0:
            if self.ov >= 0 or self.xf_a:
                self._xf_off()
            return 0.0
        n = p.vclips[j]
        a = max(0.0, min(1.0, (t - t0) / x))
        self.xf_a = a
        if n.is_still:                     # fading into a gap/picture: dim the outgoing picture
            (self.imgitem if p.vclips[i].is_still else self.vitem).setOpacity(1 - a)
            return a
        if self.ov != j:
            self.ov = j
            set_bw(self.vitem2, n.bw)
            self.vitem2.setVisible(True)
            self.video2.load(self._src(n.path))
            self.video2.rate(n.speed)
            self.video2.seek(n.src_in + max(0.0, t - t0) * n.speed)
            self.video2.pause()
            if self.playing:
                self.video2.play()
        self.vitem2.setOpacity(a)
        return a

    def _set_head(self, t):
        self._internal = True
        self.ed.set_playhead(t)
        self._internal = False

    def _on_playhead(self, t):
        if not self._internal:
            for v in self.music.values():
                v.pause()
            self.seek_to(t)
        self._label(t)

    def _on_changed(self):
        for v in self.music.values():
            v.pause()
        self.music.clear()
        self.seek_to(min(self.ed.playhead, max(0.0, self.ed.project.total())))
        self._label(self.ed.playhead)

    def _on_media(self):
        # proxy became available: switch source if not playing
        if not self.playing and self.cur >= 0:
            self.seek_to(self.ed.playhead)

    def _slider(self, v):
        total = self.ed.project.total()
        self.ed.set_playhead(total * v / 10000.0)

    def _label(self, t):
        total = self.ed.project.total()
        f = lambda x: f"{int(x)//60}:{x%60:04.1f}"
        self.time.setText(f"{f(t)} / {f(total)}")
        if total > 0 and not self.seek.isSliderDown():
            self.seek.blockSignals(True)
            self.seek.setValue(int(10000 * min(t, total) / total))
            self.seek.blockSignals(False)

    # ------------------------------------------------------------ playback tick
    def _enter(self, idx):
        """Start playing clip idx from its beginning (used when playback reaches a clip boundary)."""
        p = self.ed.project
        self.cur = idx
        n = p.vclips[idx]
        if n.is_still:
            self.video.pause()
            self._xf_off()
            self._show_still(n)
            self.gap_off = p.xf(idx - 1)     # the fade already used this much of the gap
            self.gap_clock.restart()
        else:
            self._xf_off()
            self._show_video()
            set_bw(self.vitem, n.bw)
            self.video.load(self._src(n.path))
            self.video.rate(n.speed)
            self.video.seek(n.src_in)
            self.video.play()

    def tick(self):
        p = self.ed.project
        if not p.vclips or self.cur < 0 or self.cur >= len(p.vclips):
            self.pause(); return
        c = p.vclips[self.cur]
        start = p.vstart(self.cur)
        if c.is_still:
            t = start + self.gap_off + self.gap_clock.elapsed() / 1000.0
            if t >= start + c.dur - 0.005:
                self._next(start + c.dur)
                return
            self._set_head(t)
            self._update_overlay(t)
            self._xfade(t, self.cur, start)
            self._xf_audio(t, self.cur, start)
            self._sync_music(t)
            return
        if self.video.busy():
            return  # still loading / seeking
        pos = self.video.pos()
        if pos >= c.src_out - 0.03 or self.video.p.mediaStatus() == S.EndOfMedia:
            self._next(start + c.dur)
            return
        t = start + max(0.0, min((pos - c.src_in) / c.speed, c.dur))
        self._set_head(t)
        self._update_overlay(t)
        self._xfade(t, self.cur, start)
        self._volume(t, self.cur, start)
        self._sync_music(t)

    def _swap_players(self):
        """The fading-in clip becomes the main one (keeps playing without reloading)."""
        self.video, self.video2 = self.video2, self.video
        self.vitem, self.vitem2 = self.vitem2, self.vitem
        self.vitem.setZValue(0); self.vitem.setOpacity(1.0); self.vitem.setVisible(True)
        self.imgitem.setVisible(False)
        self.vitem2.setZValue(1)
        self._xf_off()

    def _next(self, t):
        p = self.ed.project
        if self.cur + 1 < len(p.vclips):
            if self.ov == self.cur + 1:
                self.cur += 1
                self._swap_players()
                self._set_head(t)
                self._update_overlay(t)
                return
            self._enter(self.cur + 1)
            self._set_head(t)
            self._update_overlay(t)
        else:
            self.pause()
            self._set_head(p.total())

    def _gain(self, t, i, start):
        c = self.ed.project.vclips[i]
        m = self.ed.project.find_media(c.path)
        src_t = c.src_in + (t - start) * c.speed
        return 0.0 if (c.mute or c.is_cut(src_t) or not (m and m.has_audio)) else \
            c.volume * env_gain(c.vol_env, src_t) * fade_gain(t - start, c.dur, c.fade_in, c.fade_out)

    def _xf_audio(self, t, i, start):
        """Incoming clip's sound during a cross-fade (second player)."""
        if self.ov == i + 1:
            p = self.ed.project
            self.video2.volume(self._gain(t, i + 1, start + p.vclips[i].dur - p.xf(i)) * self.xf_a)

    def _volume(self, t, i, start):
        self._xf_audio(t, i, start)
        self.video.volume(self._gain(t, i, start) * (1 - self.xf_a))

    def _update_overlay(self, t):
        from model import eff_style, is_rtl
        P = self.ed.project
        H = self.vitem.boundingRect().height()
        html, self._pos = [], "bottom"
        self.text.box = None
        for k, s in enumerate([s for s in P.subs if s.start <= t < s.end]):
            st = eff_style(P, s)
            if k == 0:
                self._pos = st["pos"]
                if st["bg_opacity"] > 0:
                    c = QColor(st["bg"]); c.setAlphaF(st["bg_opacity"] / 100.0)
                    self.text.box = (c, st["pad_x"] * H / 1080, st["pad_y"] * H / 1080)
            body = s.text.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
            html.append(
                f"<div dir='{'rtl' if is_rtl(s.text, st['direction']) else 'ltr'}' style='text-align:center'><span style=\"font-family:'{st['font']}';"
                f"font-size:{max(8, int(H * st['size'] / 100))}px;color:{st['color']};"
                f"font-weight:{700 if st['bold'] else 400};font-style:{'italic' if st['italic'] else 'normal'};"
                f"\">{body}</span></div>")
        self.text.setHtml("".join(html))
        self._place_text()

    def _sync_music(self, t):
        for i, a in enumerate(self.ed.project.aclips):
            active = a.start <= t < a.end
            v = self.music.get(i)
            if active and v is None:
                v = self.music[i] = Voice()
            if v is None:
                continue
            if active:
                v.volume((0.0 if a.mute else a.volume) * env_gain(a.vol_env, a.src_in + (t - a.start) * a.speed) * fade_gain(t - a.start, a.dur, a.fade_in, a.fade_out))
                if not v.playing() and (v.src != a.path or not v.want_play):
                    v.load(a.path)
                    v.rate(a.speed)
                    v.seek(a.src_in + (t - a.start) * a.speed)
                    v.play()
            elif v.want_play or v.playing():
                v.pause()
