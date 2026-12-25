"""Editor: owns the project, selection, playhead and undo history. All edits go through here
(UI and Claude both), so everything is undoable."""
import copy
import json
import os
import threading

from PySide6.QtCore import QObject, Signal

import ffutil
from model import (Project, Media, VClip, AClip, Sub, parse_srt, format_srt, read_text, env_gain,
                   IMAGE_EXT, IMAGE_SECS)

MIN_LEN = 0.1


class Editor(QObject):
    changed = Signal()            # project content changed
    selection_changed = Signal()
    playhead_changed = Signal(float)
    media_updated = Signal()      # proxy/thumbnail ready (no undo entry)

    def __init__(self):
        super().__init__()
        self.project = Project()
        self.undo_stack, self.redo_stack = [], []
        self.sel = None           # ("v"|"a"|"s", index) or None
        self.range = None         # (start, end) timeline seconds, or None
        self.playhead = 0.0
        self.path = None          # project file
        self.dirty = False
        self._bg = []
        self.peaks = {}           # path -> waveform peaks (see ffutil.compute_peaks)
        self.clipboard = None     # (kind, object)

    # ------------------------------------------------------------ undo
    def checkpoint(self):
        self.undo_stack.append(self.project.to_dict())
        del self.undo_stack[:-100]
        self.redo_stack.clear()
        self.dirty = True

    def _commit(self):
        self.dirty = True
        self.changed.emit()

    def undo(self):
        if not self.undo_stack:
            return False
        self.redo_stack.append(self.project.to_dict())
        self.project = Project.from_dict(self.undo_stack.pop())
        self.sel = None
        self.selection_changed.emit()
        self._commit()
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        self.undo_stack.append(self.project.to_dict())
        self.project = Project.from_dict(self.redo_stack.pop())
        self.sel = None
        self.selection_changed.emit()
        self._commit()
        return True

    # ------------------------------------------------------------ state
    def select(self, kind, idx=0):
        self.sel = (kind, idx) if kind else None
        self.selection_changed.emit()

    def set_range(self, a=None, b=None):
        if a is None or b is None or abs(b - a) < 0.02:
            self.range = None
        else:
            self.range = (max(0.0, min(a, b)), max(a, b))
        self.selection_changed.emit()

    def set_playhead(self, t):
        self.playhead = max(0.0, t)
        self.playhead_changed.emit(self.playhead)

    def new(self):
        self.project = Project()
        self.undo_stack.clear(); self.redo_stack.clear()
        self.sel, self.path, self.dirty = None, None, False
        self.playhead = 0.0
        self.selection_changed.emit()
        self.changed.emit()

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.project.to_dict(), f, indent=1, ensure_ascii=False)
        self.path, self.dirty = path, False

    def load(self, path):
        with open(path, encoding="utf-8") as f:
            self.project = Project.from_dict(json.load(f))
        self._resolve_paths(os.path.dirname(os.path.abspath(path)))
        self.undo_stack.clear(); self.redo_stack.clear()
        self.sel, self.path, self.dirty = None, path, False
        for m in self.project.media:
            if os.path.exists(m.path):
                self._start_bg(m)
        self.selection_changed.emit()
        self.changed.emit()

    def _resolve_paths(self, base):
        """Make media paths work on this computer: relative paths (shared packages) are resolved against the
        project's folder; a missing file is looked up by name next to the project / in its media folder.
        Cached previews that don't exist here are rebuilt."""
        P = self.project
        remap = {}
        for m in P.media:
            old = m.path
            p = old if os.path.isabs(old) else os.path.normpath(os.path.join(base, old))
            if not os.path.exists(p):
                name = os.path.basename(old.replace("\\", "/"))
                for cand in (os.path.join(base, name), os.path.join(base, "media", name)):
                    if os.path.exists(cand):
                        p = cand
                        break
            if p != old:
                remap[old] = p
                m.path = p
            if m.proxy and not os.path.exists(m.proxy):
                m.proxy = ""
            if m.kind == "image" and not m.proxy and os.path.exists(m.path):
                try:
                    m.proxy = ffutil.prepare_image(m.path)[0]
                except Exception:
                    pass
            if m.thumb and not os.path.exists(m.thumb):
                m.thumb = ""
        if remap:
            for c in P.vclips + P.aclips:
                if c.path in remap:
                    c.path = remap[c.path]

    def missing_media(self):
        used = {c.path for c in self.project.vclips + self.project.aclips if c.path}
        return [m for m in self.project.media if m.path in used and not os.path.exists(m.path)]

    def relink(self, folder):
        """Look for the missing media files (by file name) inside folder and its sub-folders. Returns how many were found."""
        miss = {m.name.lower(): m for m in self.missing_media()}
        found = {}
        for root, _, files in os.walk(folder):
            for f in files:
                m = miss.get(f.lower())
                if m and m.path not in found:
                    found[m.path] = os.path.join(root, f)
        if found:
            self.checkpoint()
            for m in self.project.media:
                if m.path in found:
                    m.path = found[m.path]
                    m.proxy = "" if m.kind != "image" else m.proxy
                    self._start_bg(m)
            for c in self.project.vclips + self.project.aclips:
                if c.path in found:
                    c.path = found[c.path]
            self._commit()
        return len(found)

    def export_json(self, dest):
        """Write a portable project file: media referred to by file name only (no folders from this PC).
        Whoever opens it keeps the media files next to it (or in a 'media' folder), or points the app at them."""
        P = self.project
        names, taken = {}, set()
        for m in P.media:
            base, ext = os.path.splitext(m.name)
            n, k = m.name, 2
            while n.lower() in taken:
                n, k = f"{base}_{k}{ext}", k + 1
            taken.add(n.lower())
            names[m.path] = n
        d = P.to_dict()
        d["media"] = [dict(x, path=names[x["path"]], proxy="", thumb="") for x in d["media"]]
        for k in ("vclips", "aclips"):
            for c in d[k]:
                if c["path"]:
                    c["path"] = names[c["path"]]
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1, ensure_ascii=False)
        used = {c.path for c in P.vclips + P.aclips if c.path}
        return sorted({names[m.path] for m in P.media if m.path in used})

    def export_package(self, dest_zip, progress=None):
        """Write a zip with the project and every media file it uses (paths relative), so it can be
        sent to someone and opened anywhere. progress(done_bytes, total_bytes, name) -> False to cancel."""
        import zipfile
        P = self.project
        used = {c.path for c in P.vclips + P.aclips if c.path}
        media = [m for m in P.media if m.path in used and os.path.exists(m.path)]
        missing = [m.name for m in P.media if m.path in used and not os.path.exists(m.path)]
        if missing:
            raise ValueError("These files are missing on this computer: " + ", ".join(missing[:5]))
        names, taken = {}, set()
        for m in media:
            base, ext = os.path.splitext(m.name)
            n, k = m.name, 2
            while n.lower() in taken:
                n, k = f"{base}_{k}{ext}", k + 1
            taken.add(n.lower())
            names[m.path] = "media/" + n
        d = P.to_dict()
        d["media"] = [dict(x, path=names[x["path"]], proxy="", thumb="") for x in d["media"] if x["path"] in names]
        for k in ("vclips", "aclips"):
            for c in d[k]:
                if c["path"]:
                    c["path"] = names[c["path"]]
        total = sum(os.path.getsize(m.path) for m in media) or 1
        done = 0
        tmp = dest_zip + ".part"
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
                z.writestr("project.vproj.json", json.dumps(d, indent=1, ensure_ascii=False))
                z.writestr("README.txt", "Simple Video Editor project.\r\nUnzip this folder anywhere, then open "
                           "project.vproj.json with the Simple Video Editor (File > Open). Keep the 'media' folder next to it.\r\n")
                for m in media:
                    with open(m.path, "rb") as src, z.open(names[m.path], "w", force_zip64=True) as out:
                        while True:
                            buf = src.read(8 << 20)
                            if not buf:
                                break
                            out.write(buf)
                            done += len(buf)
                            if progress and progress(done, total, m.name) is False:
                                raise InterruptedError("cancelled")
            os.replace(tmp, dest_zip)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return len(media), total

    @staticmethod
    def unpack_package(zip_path, dest_dir, progress=None):
        """Unzip a shared project into dest_dir; returns the path of its project file."""
        import zipfile
        with zipfile.ZipFile(zip_path) as z:
            infos = z.infolist()
            root = os.path.realpath(dest_dir)
            for zi in infos:   # refuse paths that escape the folder
                if not os.path.realpath(os.path.join(root, zi.filename)).startswith(root):
                    raise ValueError("Unsafe file in package")
            total = sum(i.file_size for i in infos) or 1
            done = 0
            os.makedirs(dest_dir, exist_ok=True)
            for zi in infos:
                z.extract(zi, dest_dir)
                done += zi.file_size
                if progress and progress(done, total, zi.filename) is False:
                    raise InterruptedError("cancelled")
        p = os.path.join(dest_dir, "project.vproj.json")
        if not os.path.exists(p):
            raise ValueError("This zip is not a Simple Video Editor project.")
        return p

    # ------------------------------------------------------------ media
    def import_media(self, path):
        """Add a file to the media bin. Returns Media, or None for subtitle files / failures."""
        path = os.path.abspath(path)
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        if path.lower().endswith(".srt"):
            return None
        m = self.project.find_media(path)
        if m:
            return m
        if os.path.splitext(path)[1].lower() in IMAGE_EXT:
            try:
                png, w, h = ffutil.prepare_image(path)
            except Exception as ex:
                raise ValueError(f"Can't open picture: {os.path.basename(path)} ({ex})")
            m = Media(path=path, kind="image", duration=3600.0, has_audio=False, w=w, h=h, proxy=png)
            self.checkpoint()
            self.project.media.append(m)
            self._commit()
            self._start_bg(m)
            return m
        info = ffutil.probe(path)
        if info["kind"] == "unknown" or info["duration"] <= 0:
            raise ValueError(f"Can't read media: {path}")
        m = Media(path=path, **info)
        self.checkpoint()
        self.project.media.append(m)
        self._commit()
        self._start_bg(m)
        return m

    def _start_bg(self, m):
        def work():
            try:
                m.thumb = (ffutil.make_thumb(m.proxy, 0) if m.kind == "image" else
                           ffutil.make_thumb(m.path, m.duration) if m.kind == "video" else "")
                self.media_updated.emit()
                if m.has_audio and m.path not in self.peaks:
                    self.peaks[m.path] = ffutil.compute_peaks(m.path)
                    self.media_updated.emit()
                if m.kind == "video" and not m.proxy:
                    m.proxy = ffutil.make_proxy(m.path, m.h)
                    self.media_updated.emit()
            except Exception:
                pass
        t = threading.Thread(target=work, daemon=True)
        t.start()

    def remove_media(self, path, with_clips=False):
        """Remove a file from the media list. If it is used on the timeline, with_clips=True also
        deletes those clips; otherwise a ValueError is raised."""
        p = self.project
        used = any(c.path == path for c in p.vclips) or any(a.path == path for a in p.aclips)
        if used and not with_clips:
            raise ValueError("used")
        self.checkpoint()
        p.vclips = [c for c in p.vclips if c.path != path]
        p.aclips = [a for a in p.aclips if a.path != path]
        p.media = [m for m in p.media if m.path != path]
        self.sel = None
        self.selection_changed.emit()
        self._commit()

    def media_usage(self, path):
        p = self.project
        return sum(c.path == path for c in p.vclips) + sum(a.path == path for a in p.aclips)

    def _media_dur(self, path):
        m = self.project.find_media(path)
        return m.duration if m else 1e9

    # ------------------------------------------------------------ video clips
    def add_clip(self, path, index=None, src_in=0.0, src_out=None):
        m = self.project.find_media(path) or self.import_media(path)
        if not m or m.kind not in ("video", "image"):
            raise ValueError("Only videos and pictures can go on the video track.")
        if src_out is None:
            src_out = IMAGE_SECS if m.kind == "image" else m.duration
        src_out = min(src_out, m.duration)
        src_in = max(0.0, src_in)
        if src_out - src_in < MIN_LEN:
            raise ValueError("Clip would be too short.")
        self.checkpoint()
        c = VClip(m.path, src_in, src_out)
        i = len(self.project.vclips) if index is None else max(0, min(index, len(self.project.vclips)))
        self.project.vclips.insert(i, c)
        self.sel = ("v", i)
        self.selection_changed.emit()
        self._commit()
        return i

    def insert_gap(self, index, dur=2.0):
        """Insert black 'no video' time before video clip `index` (index == len -> at the end)."""
        v = self.project.vclips
        index = max(0, min(index, len(v)))
        self.checkpoint()
        v.insert(index, VClip("", 0.0, max(0.1, float(dur))))
        self.sel = ("v", index)
        self.selection_changed.emit()
        self._commit()
        return index

    def blank_video(self, i):
        """Remove the picture of clip i but keep its sound (moved to the audio track) and its timing."""
        c = self.project.vclips[i]
        if c.is_gap:
            return
        m = self.project.find_media(c.path)
        self.checkpoint()
        if m and m.has_audio and not c.mute:
            self.project.aclips.append(AClip(c.path, self.project.vstart(i), c.src_in, c.src_out, c.volume,
                                             c.fade_in, c.fade_out, c.speed, [list(r) for r in c.vol_env]))
        self.project.vclips[i] = VClip("", 0.0, c.dur)
        self.sel = None
        self.selection_changed.emit()
        self._commit()

    def insert_index_at(self, t):
        v = self.project.vclips
        if not v:
            return 0
        i, s = self.project.clip_at(t)
        return i + 1 if t > s + v[i].dur / 2 else i

    # ------------------------------------------------------------ clipboard
    def copy(self, cut=False):
        if not self.sel:
            return False
        kind, i = self.sel
        lst = {"v": self.project.vclips, "a": self.project.aclips, "s": self.project.subs}[kind]
        if i >= len(lst):
            return False
        self.clipboard = (kind, copy.deepcopy(lst[i]))
        if cut:
            self.delete(kind, i)
        return True

    def paste(self, t=None, after_selected=False):
        """Paste the clipboard: video clip at the nearest clip boundary to t (or right after the selected
        clip), audio clip / subtitle at t."""
        if not self.clipboard:
            return False
        t = self.playhead if t is None else t
        kind, obj = self.clipboard
        obj = copy.deepcopy(obj)
        p = self.project
        self.checkpoint()
        if kind == "v":
            if after_selected and self.sel and self.sel[0] == "v" and self.sel[1] < len(p.vclips):
                idx = self.sel[1] + 1
            else:
                idx = self.insert_index_at(t)
            p.vclips.insert(idx, obj)
            self.sel = ("v", idx)
        elif kind == "a":
            obj.start = max(0.0, t)
            p.aclips.append(obj)
            self.sel = ("a", len(p.aclips) - 1)
        else:
            d = obj.end - obj.start
            obj.start, obj.end = max(0.0, t), max(0.0, t) + d
            p.subs.append(obj)
            p.subs.sort(key=lambda x: x.start)
            self.sel = ("s", p.subs.index(obj))
        self.selection_changed.emit()
        self._commit()
        return True

    def move_vclip(self, i, j):
        v = self.project.vclips
        if not (0 <= i < len(v)) or not (0 <= j < len(v)) or i == j:
            return
        self.checkpoint()
        v.insert(j, v.pop(i))
        self.sel = ("v", j)
        self.selection_changed.emit()
        self._commit()

    def trim(self, kind, i, src_in=None, src_out=None, live=False):
        """Change source in/out points. For audio clips, trimming the left edge keeps the
        audio in sync (start moves with it)."""
        lst = self.project.vclips if kind == "v" else self.project.aclips
        c = lst[i]
        d = self._media_dur(c.path)
        a = c.src_in if src_in is None else max(0.0, src_in)
        b = c.src_out if src_out is None else min(d, src_out)
        if b - a < MIN_LEN:
            if src_in is not None:
                a = b - MIN_LEN
            else:
                b = a + MIN_LEN
        if a < 0 or b > d + 1e-6:
            return
        if not live:
            self.checkpoint()
        if kind == "a":
            c.start = max(0.0, c.start + (a - c.src_in) / c.speed)
        c.src_in, c.src_out = a, b
        self._commit()

    def _split_v(self, t):
        """Split the video clip at timeline time t (no undo entry). Returns True if split."""
        p = self.project
        i, s = p.clip_at(t)
        if i < 0:
            return False
        c = p.vclips[i]
        off = t - s
        if not (1e-3 < off < c.dur - 1e-3) or off * c.speed < MIN_LEN or (c.dur - off) * c.speed < MIN_LEN:
            return False
        cut = c.src_in + off * c.speed
        b = VClip(c.path, cut, c.src_out, c.volume, c.mute, 0.0, c.fade_out, c.speed,
                  [list(r) for r in c.cut_audio], [list(r) for r in c.vol_env])
        c.src_out, c.fade_out = cut, 0.0
        b.xfade, c.xfade = c.xfade, 0.0      # the fade into the next video belongs to the second half
        b.bw = c.bw
        p.vclips.insert(i + 1, b)
        return True

    def split(self, t=None):
        """Split the selected audio clip, or else the video clip, at time t (default playhead)."""
        t = self.playhead if t is None else t
        p = self.project
        if self.sel and self.sel[0] == "a" and self.sel[1] < len(p.aclips):
            a = p.aclips[self.sel[1]]
            if a.start + MIN_LEN < t < a.end - MIN_LEN:
                self.checkpoint()
                cut = a.src_in + (t - a.start) * a.speed
                b = AClip(a.path, t, cut, a.src_out, a.volume, 0.0, a.fade_out, a.speed, [list(r) for r in a.vol_env])
                a.src_out, a.fade_out = cut, 0.0
                p.aclips.insert(self.sel[1] + 1, b)
                self._commit()
                return True
            return False
        self.checkpoint()
        if not self._split_v(t):
            self.undo_stack.pop()
            return False
        i, _ = p.clip_at(t)
        self.sel = ("v", i + 1)
        self.selection_changed.emit()
        self._commit()
        return True

    # ------------------------------------------------------------ speed / independent audio cuts
    def set_speed(self, speed, a=None, b=None):
        """Slow/fast motion. With a range (a, b) in timeline seconds, only that part changes:
        the clips are split at the range edges. Without, the selected video clip changes."""
        speed = max(0.1, min(16.0, float(speed)))
        p = self.project
        if a is None and self.range:
            a, b = self.range
        self.checkpoint()
        if a is not None and b is not None and b > a:
            self._split_v(b)
            self._split_v(a)
            starts = p.starts()
            n = 0
            for i, c in enumerate(p.vclips):
                if c.is_gap:
                    continue
                if starts[i] >= a - 1e-3 and starts[i] + c.dur <= b + 1e-3:
                    c.speed = speed
                    n += 1
            if not n:
                self.undo_stack.pop()
                raise ValueError("No video in that range.")
            self.range = None
        elif self.sel and self.sel[0] in "va" and self.sel[1] < len(
                p.vclips if self.sel[0] == "v" else p.aclips):
            (p.vclips if self.sel[0] == "v" else p.aclips)[self.sel[1]].speed = speed
        else:
            self.undo_stack.pop()
            raise ValueError("Select a range (drag on the timeline, or press I and O) or a clip first.")
        self.sel = None
        self.selection_changed.emit()
        self._commit()

    @staticmethod
    def _merge(ranges):
        out = []
        for a, b in sorted(ranges):
            if out and a <= out[-1][1] + 1e-6:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return out

    def _overlaps(self, a, b):
        """(clip, src_a, src_b) for each video clip overlapping timeline range [a, b]."""
        res = []
        for i, c in enumerate(self.project.vclips):
            s = self.project.vstart(i)
            lo, hi = max(a, s), min(b, s + c.dur)
            if hi - lo > 1e-3:
                res.append((c, c.src_in + (lo - s) * c.speed, c.src_in + (hi - s) * c.speed))
        return res

    def cut_audio(self, a=None, b=None):
        """Silence the audio of the video clips in [a, b] WITHOUT touching the picture. If an external
        audio clip is selected, the part of it inside the range is removed instead."""
        if a is None:
            if not self.range:
                raise ValueError("Select a range first (drag on the CLIP AUDIO lane, or press I and O).")
            a, b = self.range
        p = self.project
        if self.sel and self.sel[0] == "a" and self.sel[1] < len(p.aclips):
            clip = p.aclips[self.sel[1]]
            if min(b, clip.end) - max(a, clip.start) <= 1e-3:
                raise ValueError("The range doesn't overlap the selected audio clip.")
            self.checkpoint()
            idx = self.sel[1]
            pieces = [clip]
            for t in (b, a):
                if clip.start + MIN_LEN < t < clip.end - MIN_LEN:
                    cut = clip.src_in + (t - clip.start) * clip.speed
                    nb = AClip(clip.path, t, cut, clip.src_out, clip.volume, 0.0, clip.fade_out, clip.speed, [list(r) for r in clip.vol_env])
                    clip.src_out, clip.fade_out = cut, 0.0
                    p.aclips.insert(idx + 1, nb)
                    pieces.append(nb)
            # pieces are now [.., a) [a, b) [b, ..]; drop the ones inside the range
            drop = [x for x in pieces if x.start >= a - 1e-3 and x.end <= b + 1e-3]
            p.aclips = [x for x in p.aclips if not any(x is d for d in drop)]
            self.sel = None
            self.range = None
            self.selection_changed.emit()
            self._commit()
            return
        hits = self._overlaps(a, b)
        if not hits:
            raise ValueError("No video clip in that range.")
        self.checkpoint()
        for c, sa, sb in hits:
            c.cut_audio = self._merge(c.cut_audio + [[sa, sb]])
        self.range = None
        self.selection_changed.emit()
        self._commit()

    def restore_audio(self, a=None, b=None):
        """Undo audio cuts in the range (or all cuts of the selected clip)."""
        p = self.project
        if a is None and self.range:
            a, b = self.range
        self.checkpoint()
        if a is not None:
            for c, sa, sb in self._overlaps(a, b):
                keep = []
                for x, y in c.cut_audio:
                    if y <= sa or x >= sb:
                        keep.append([x, y])
                    else:
                        if x < sa:
                            keep.append([x, sa])
                        if y > sb:
                            keep.append([sb, y])
                c.cut_audio = keep
            self.range = None
        elif self.sel and self.sel[0] == "v" and self.sel[1] < len(p.vclips):
            p.vclips[self.sel[1]].cut_audio = []
        else:
            self.undo_stack.pop()
            raise ValueError("Select a range or a video clip first.")
        self.selection_changed.emit()
        self._commit()

    def delete(self, kind=None, i=None):
        if kind is None:
            if not self.sel:
                return False
            kind, i = self.sel
        lst = {"v": self.project.vclips, "a": self.project.aclips, "s": self.project.subs}[kind]
        if not (0 <= i < len(lst)):
            return False
        self.checkpoint()
        del lst[i]
        self.sel = None
        self.selection_changed.emit()
        self._commit()
        return True

    def set_props(self, kind, i, **kw):
        lst = self.project.vclips if kind == "v" else self.project.aclips
        c = lst[i]
        self.checkpoint()
        for k, v in kw.items():
            if v is None:
                continue
            if k == "speed":
                v = max(0.1, min(16.0, float(v)))
            elif k == "bw":
                v = max(0.0, min(1.0, float(v)))
            elif k in ("volume", "fade_in", "fade_out", "start", "xfade"):
                if k == "start" and kind == "v":
                    continue
                v = max(0.0, float(v))
            if hasattr(c, k):
                setattr(c, k, v)
        self._commit()

    def set_bw(self, i, strength):
        """Black & white filter on video/picture clip i. strength: 0 (colour) .. 1 (fully black & white)."""
        c = self.project.vclips[i]
        if c.is_gap:
            raise ValueError("A black gap has no picture to filter.")
        self.checkpoint()
        c.bw = max(0.0, min(1.0, float(strength)))
        self._commit()

    def set_xfade(self, i, seconds):
        """Cross-fade the picture (and sound) of video clip i into the next video clip."""
        p = self.project
        if i < 0 or i >= len(p.vclips) - 1:
            raise ValueError("There is no next video clip to fade into.")
        if p.vclips[i].is_gap and p.vclips[i + 1].is_gap:
            raise ValueError("Fading needs at least one real video clip (not two black gaps in a row).")
        self.checkpoint()
        p.vclips[i].xfade = max(0.0, float(seconds))
        self._commit()
        return p.xf(i)

    def detach_audio(self, i):
        c = self.project.vclips[i]
        m = self.project.find_media(c.path)
        if not m or not m.has_audio:
            raise ValueError("This clip has no audio.")
        self.checkpoint()
        start = self.project.vstart(i)
        self.project.aclips.append(AClip(c.path, start, c.src_in, c.src_out, c.volume, c.fade_in, c.fade_out, c.speed, [list(r) for r in c.vol_env]))
        c.mute = True
        self._commit()

    # ------------------------------------------------------------ volume envelope
    def _clip_for(self, kind, i=None, time=None):
        """(clip, timeline_start) for an explicit clip, the selection, or the video clip at `time`."""
        p = self.project
        if i is None and self.sel and self.sel[0] in "va":
            kind, i = self.sel
        if kind == "a" and i is not None and i < len(p.aclips):
            return p.aclips[i], p.aclips[i].start, "a", i
        if i is None:
            i, _ = p.clip_at(self.playhead if time is None else time)
        if i is None or not (0 <= i < len(p.vclips)):
            raise ValueError("Select a clip first.")
        return p.vclips[i], p.vstart(i), "v", i

    def add_volume_change(self, level, time=None, ramp=0.3, kind="v", i=None):
        """From timeline `time`, change the clip's volume to `level` (1.0 = 100 %, relative to the clip
        volume) over `ramp` seconds. Earlier parts keep their level."""
        time = self.playhead if time is None else time
        c, start, kind, i = self._clip_for(kind, i, time)
        if not (start - 1e-3 <= time <= start + c.dur + 1e-3):
            raise ValueError("That time is outside the clip.")
        level = max(0.0, min(4.0, float(level)))
        t0 = c.src_in + max(0.0, time - start) * c.speed
        t1 = min(c.src_out, t0 + max(0.02, ramp) * c.speed)
        self.checkpoint()
        here = env_gain(c.vol_env, t0)
        env = [p for p in c.vol_env if p[0] < t0 - 1e-6 or p[0] > t1 + 1e-6]
        env.append([t0, here])
        env.append([t1, level] if t1 > t0 + 1e-6 else [t0 + 1e-3, level])
        c.vol_env = sorted(env)
        self._commit()
        return kind, i

    def set_env_points(self, kind, i, points):
        """points: [(seconds from clip start on the timeline, gain)] -> replaces the envelope."""
        c, start, kind, i = self._clip_for(kind, i)
        self.checkpoint()
        c.vol_env = sorted([[c.src_in + max(0.0, float(t)) * c.speed, max(0.0, min(4.0, float(g)))] for t, g in points])
        self._commit()

    def clear_env(self, kind=None, i=None):
        c, *_ = self._clip_for(kind or "v", i)
        self.checkpoint()
        c.vol_env = []
        self._commit()

    # ------------------------------------------------------------ external audio
    def add_music(self, path, start=None):
        m = self.project.find_media(path) or self.import_media(path)
        if not m or not m.has_audio:
            raise ValueError("No audio in that file.")
        self.checkpoint()
        start = self.playhead if start is None else max(0.0, start)
        self.project.aclips.append(AClip(m.path, start, 0.0, m.duration))
        self.sel = ("a", len(self.project.aclips) - 1)
        self.selection_changed.emit()
        self._commit()
        return len(self.project.aclips) - 1

    def move_audio(self, i, start, live=False):
        if not live:
            self.checkpoint()
        self.project.aclips[i].start = max(0.0, start)
        self._commit()

    # ------------------------------------------------------------ subtitles
    def add_sub(self, start=None, end=None, text="New subtitle"):
        start = self.playhead if start is None else start
        end = start + 2.0 if end is None else end
        self.checkpoint()
        self.project.subs.append(Sub(max(0.0, start), max(start + 0.1, end), text))
        self.project.subs.sort(key=lambda s: s.start)
        i = next(k for k, s in enumerate(self.project.subs) if s.text == text and s.start == max(0.0, start))
        self.sel = ("s", i)
        self.selection_changed.emit()
        self._commit()
        return i

    def edit_sub(self, i, start=None, end=None, text=None, live=False):
        s = self.project.subs[i]
        if not live:
            self.checkpoint()
        if start is not None:
            s.start = max(0.0, start)
        if end is not None:
            s.end = max(s.start + 0.05, end)
        if text is not None:
            s.text = text
        self._commit()

    def set_sub_style(self, index=None, **kw):
        """Change subtitle style. index=None -> global style; else that subtitle only.
        A value of None removes the override (falls back to global / default)."""
        from model import DEFAULT_STYLE
        bad = [k for k in kw if k not in DEFAULT_STYLE]
        if bad:
            raise ValueError("Unknown style option: " + ", ".join(bad))
        self.checkpoint()
        d = self.project.sub_style if index is None else self.project.subs[index].style
        for k, v in kw.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        self._commit()

    def reset_one_sub_style(self, i):
        self.checkpoint()
        self.project.subs[i].style = {}
        self._commit()

    def reset_sub_styles(self):
        """Drop every per-subtitle override (keeps the global style)."""
        self.checkpoint()
        for s in self.project.subs:
            s.style = {}
        self._commit()

    def shift_subs(self, offset, from_index=0, to_index=None):
        subs = self.project.subs[from_index:to_index]
        if not subs:
            return 0
        self.checkpoint()
        for s in subs:
            s.start = max(0.0, s.start + offset)
            s.end = max(s.start + 0.05, s.end + offset)
        self._commit()
        return len(subs)

    def import_srt(self, path, offset=0.0, replace=True):
        new = parse_srt(read_text(path))
        if not new:
            raise ValueError("No subtitles found in that file.")
        self.checkpoint()
        for s in new:
            s.start += offset
            s.end += offset
        self.project.subs = (new if replace else self.project.subs + new)
        self.project.subs.sort(key=lambda s: s.start)
        self._commit()
        return len(new)

    def export_srt(self, path):
        with open(path, "w", encoding="utf-8-sig") as f:
            f.write(format_srt(self.project.subs))

    def set_subs(self, items):
        self.checkpoint()
        self.project.subs = sorted((Sub(float(a), float(b), str(t)) for a, b, t in items), key=lambda s: s.start)
        self._commit()

    # ------------------------------------------------------------ summary (for Claude)
    def describe(self):
        p = self.project
        starts = p.starts()
        return {
            "playhead": round(self.playhead, 3),
            "total_video_duration": round(p.total(), 3),
            "media": [dict(path=m.path, kind=m.kind, duration=round(m.duration, 3), has_audio=m.has_audio,
                           resolution=f"{m.w}x{m.h}" if m.kind in ("video", "image") else None) for m in p.media],
            "video_clips": [dict(index=i, file=os.path.basename(c.path) or "(black gap, no video)", timeline_start=round(starts[i], 3),
                                 timeline_end=round(starts[i] + c.dur, 3), src_in=round(c.src_in, 3),
                                 src_out=round(c.src_out, 3), speed=c.speed, volume=c.volume, mute=c.mute,
                                 fade_in=c.fade_in, fade_out=c.fade_out,
                                 silenced_audio_source_ranges=[[round(x, 3), round(y, 3)] for x, y in c.cut_audio],
                                 volume_changes=[dict(at_seconds_from_clip_start=round((t - c.src_in) / c.speed, 3), percent=round(g * 100, 1)) for t, g in c.vol_env]) for i, c in enumerate(p.vclips)],
            "audio_clips": [dict(index=i, file=os.path.basename(a.path), timeline_start=round(a.start, 3),
                                 timeline_end=round(a.end, 3), src_in=round(a.src_in, 3), src_out=round(a.src_out, 3),
                                 speed=a.speed, muted=a.mute, volume=a.volume, fade_in=a.fade_in, fade_out=a.fade_out,
                                 volume_changes=[dict(at_seconds_from_clip_start=round((t - a.src_in) / a.speed, 3), percent=round(g * 100, 1)) for t, g in a.vol_env])
                            for i, a in enumerate(p.aclips)],
            "subtitles": [dict(index=i, start=round(s.start, 3), end=round(s.end, 3), text=s.text, **({"style": s.style} if s.style else {}))
                          for i, s in enumerate(p.subs)],
            "subtitle_style": {**__import__("model").DEFAULT_STYLE, **p.sub_style},
        }
