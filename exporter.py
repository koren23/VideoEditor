"""Export: build one ffmpeg command from the project and run it with progress."""
import os
import shutil
import subprocess
import tempfile

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QComboBox, QLineEdit, QPushButton, QHBoxLayout,
                               QCheckBox, QProgressBar, QLabel, QFileDialog, QMessageBox)

import ffutil
from model import format_ass

PRESETS = {
    "4K H.264 (3840x2160)": (3840, 2160, "h264"),
    "4K H.265 / HEVC (3840x2160)": (3840, 2160, "hevc"),
    "1080p H.264 (1920x1080)": (1920, 1080, "h264"),
    "1080p H.265 / HEVC (1920x1080)": (1920, 1080, "hevc"),
}

_enc_cache = {}


def pick_encoder(codec):
    """Best working encoder: GPU if it really works on this machine, else CPU."""
    if codec in _enc_cache:
        return _enc_cache[codec]
    for name in (f"{codec}_nvenc", f"{codec}_qsv", f"{codec}_amf"):
        r = ffutil.run(["-f", "lavfi", "-i", "nullsrc=s=640x360:d=0.3", "-c:v", name, "-f", "null", "-"])
        if r.returncode == 0:
            _enc_cache[codec] = name
            return name
    _enc_cache[codec] = "libx264" if codec == "h264" else "libx265"
    return _enc_cache[codec]


def enc_args(enc):
    if enc.endswith("_nvenc"):
        a = ["-c:v", enc, "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
    elif enc.endswith("_qsv"):
        a = ["-c:v", enc, "-global_quality", "21", "-preset", "medium"]
    elif enc.endswith("_amf"):
        a = ["-c:v", enc, "-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22", "-qp_b", "24"]
    elif enc == "libx265":
        a = ["-c:v", enc, "-crf", "22", "-preset", "medium"]
    else:
        a = ["-c:v", enc, "-crf", "18", "-preset", "medium"]
    if "265" in enc or "hevc" in enc:
        a += ["-tag:v", "hvc1"]
    return a + ["-pix_fmt", "yuv420p"]


def atempo(speed):
    """atempo only accepts 0.5..100 per instance, so chain for slower speeds."""
    parts = []
    while speed < 0.5:
        parts.append("atempo=0.5")
        speed /= 0.5
    parts.append(f"atempo={speed:.5f}")
    return ",".join(parts)


def audio_expr(env, ranges, src_in, speed):
    """Sample-accurate aeval filter: volume envelope (linear ramps) x silenced source ranges.
    Times in the expression are output (timeline-local) seconds."""
    terms = []
    for a, b in ranges:
        lo, hi = (a - src_in) / speed, (b - src_in) / speed
        if hi > 0:
            terms.append(f"between(t,{max(lo, 0):.4f},{hi:.4f})")
    gain = "1"
    if env:
        pts = [((t - src_in) / speed, g) for t, g in env]
        gain = f"{pts[-1][1]:.4f}"
        for (o0, g0), (o1, g1) in reversed(list(zip(pts, pts[1:]))):
            gain = (f"if(lt(t,{o1:.4f}),{g0:.4f}+({g1 - g0:.4f})*(t-({o0:.4f}))/{max(o1 - o0, 0.001):.4f},{gain})")
        gain = f"if(lt(t,{pts[0][0]:.4f}),{pts[0][1]:.4f},{gain})"
    if not terms and not env:
        return ""
    cut = f"*if({'+'.join(terms)},0,1)" if terms else ""
    return f",aeval='val(ch)*({gain}){cut}':c=same"


def build_command(project, preset, out_path, burn_subs, workdir):
    W, H, codec = PRESETS[preset]
    vs = project.vclips
    if not vs:
        raise ValueError("The timeline is empty.")
    first = next((project.find_media(c.path) for c in vs if c.path), None)
    fps = first.fps if first and 20 <= first.fps <= 61 else 30.0
    fps_s = f"{fps:.3f}"

    cmd, filt, labels = [], [], []
    n = 0
    for i, c in enumerate(vs):
        if c.is_gap:       # black picture, silence
            cmd += ["-f", "lavfi", "-t", f"{c.dur:.3f}", "-i", f"color=c=black:s={W}x{H}:r={fps_s}"]
            filt.append(f"[{n}:v]setsar=1,format=yuv420p,settb=AVTB[v{i}]")
            filt.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={c.dur:.3f},asetpts=PTS-STARTPTS[a{i}]")
            labels.append(f"[v{i}][a{i}]")
            n += 1
            continue
        m = project.find_media(c.path)
        if c.is_image:     # a still picture shown for src_dur seconds
            cmd += ["-loop", "1", "-framerate", fps_s, "-t", f"{c.src_dur:.3f}", "-i", (m.proxy if m and m.proxy else c.path)]
        else:
            cmd += ["-ss", f"{c.src_in:.3f}", "-t", f"{c.src_dur:.3f}", "-i", c.path]
        filt.append(f"[{n}:v]setpts=(PTS-STARTPTS)/{c.speed:.5f},scale={W}:{H}:force_original_aspect_ratio=decrease,"
                    f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps_s},format=yuv420p"
                    + (f",hue=s={1 - c.bw:.3f}" if c.bw > 0 else "") + f",settb=AVTB[v{i}]")
        if m and m.has_audio and not c.mute:
            f = f"[{n}:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo"
            if abs(c.speed - 1) > 1e-6:
                f += "," + atempo(c.speed)
            f += f",volume={c.volume:.3f}" + audio_expr(c.vol_env, c.cut_audio, c.src_in, c.speed)
            if c.fade_in > 0:
                f += f",afade=t=in:st=0:d={c.fade_in:.3f}"
            if c.fade_out > 0:
                f += f",afade=t=out:st={max(0, c.dur - c.fade_out):.3f}:d={c.fade_out:.3f}"
            filt.append(f + f",apad,atrim=duration={c.dur:.3f}[a{i}]")
        else:
            filt.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={c.dur:.3f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
        n += 1
    if any(project.xf(i) > 0 for i in range(len(vs) - 1)):
        # cross-fades: join the clips one by one (picture: xfade, sound: acrossfade)
        cv, ca, acc = "v0", "a0", vs[0].dur
        for i in range(1, len(vs)):
            xd = project.xf(i - 1)
            if xd > 0:
                filt.append(f"[{cv}][v{i}]xfade=transition=fade:duration={xd:.3f}:offset={acc - xd:.3f}[xv{i}]")
                filt.append(f"[{ca}][a{i}]acrossfade=d={xd:.3f}:c1=tri:c2=tri[xa{i}]")
            else:
                filt.append(f"[{cv}][v{i}]concat=n=2:v=1:a=0[xv{i}]")
                filt.append(f"[{ca}][a{i}]concat=n=2:v=0:a=1[xa{i}]")
            cv, ca, acc = f"xv{i}", f"xa{i}", acc + vs[i].dur - xd
        filt.append(f"[{cv}]null[vc]")
        filt.append(f"[{ca}]anull[ac]")
    else:
        filt.append("".join(labels) + f"concat=n={len(vs)}:v=1:a=1[vc][ac]")
    total = project.total()

    mix = ["[ac]"]
    for k, a in enumerate(project.aclips):
        if a.start >= total or a.mute:
            continue
        cmd += ["-ss", f"{a.src_in:.3f}", "-t", f"{a.src_dur:.3f}", "-i", a.path]
        f = f"[{n}:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo"
        if abs(a.speed - 1) > 1e-6:
            f += "," + atempo(a.speed)
        f += f",volume={a.volume:.3f}" + audio_expr(a.vol_env, [], a.src_in, a.speed)
        if a.fade_in > 0:
            f += f",afade=t=in:st=0:d={a.fade_in:.3f}"
        if a.fade_out > 0:
            f += f",afade=t=out:st={max(0, a.dur - a.fade_out):.3f}:d={a.fade_out:.3f}"
        ms = int(a.start * 1000)
        filt.append(f + f",adelay={ms}|{ms}[m{k}]")
        mix.append(f"[m{k}]")
        n += 1
    if len(mix) > 1:
        filt.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.95[aout]")
        amap = "[aout]"
    else:
        amap = "[ac]"

    vmap = "[vc]"
    if burn_subs and project.subs:
        with open(os.path.join(workdir, "subs.ass"), "w", encoding="utf-8") as f:
            f.write(format_ass(project, W, H))
        filt.append(f"[vc]subtitles=subs.ass:original_size={W}x{H}[vout]")
        vmap = "[vout]"

    enc = pick_encoder(codec)
    full = [ffutil.FFMPEG, "-hide_banner", "-y", "-loglevel", "error", "-progress", "pipe:1", "-nostats", *cmd,
            "-filter_complex", ";".join(filt), "-map", vmap, "-map", amap,
            *enc_args(enc), "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}",
            "-movflags", "+faststart", out_path]
    return full, total, enc


class ExportWorker(QThread):
    progress = Signal(float)
    done = Signal(bool, str)

    def __init__(self, project, preset, out, burn):
        super().__init__()
        self.project, self.preset, self.out, self.burn = project, preset, out, burn
        self.proc = None
        self.cancelled = False

    def run(self):
        wd = tempfile.mkdtemp(prefix="ve_export_")
        try:
            cmd, total, enc = build_command(self.project, self.preset, self.out, self.burn, wd)
            self.proc = subprocess.Popen(cmd, cwd=wd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                         encoding="utf-8", errors="replace", creationflags=ffutil.NOWIN)
            log = []
            for line in self.proc.stdout:
                line = line.strip()
                if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                    try:
                        self.progress.emit(min(1.0, max(0.0, int(line.split("=")[1]) / 1e6 / total)))
                    except ValueError:
                        pass
                elif "=" not in line and line:
                    log.append(line)
            rc = self.proc.wait()
            if self.cancelled:
                self.done.emit(False, "Cancelled.")
                if os.path.exists(self.out):
                    os.remove(self.out)
            elif rc == 0:
                self.done.emit(True, f"Saved ({enc}).")
            else:
                self.done.emit(False, "\n".join(log[-8:]) or f"ffmpeg failed (code {rc})")
        except Exception as e:
            self.done.emit(False, str(e))
        finally:
            shutil.rmtree(wd, ignore_errors=True)

    def cancel(self):
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            self.proc.kill()


class ExportDialog(QDialog):
    def __init__(self, ed, parent=None):
        super().__init__(parent)
        self.ed = ed
        self.worker = None
        self.setWindowTitle("Export video")
        self.setMinimumWidth(520)
        self.preset = QComboBox(); self.preset.addItems(PRESETS)
        self.out = QLineEdit()
        browse = QPushButton("Browse…"); browse.clicked.connect(self._browse)
        row = QHBoxLayout(); row.addWidget(self.out, 1); row.addWidget(browse)
        self.burn = QCheckBox("Burn subtitles into the video")
        self.burn.setChecked(bool(ed.project.subs))
        self.burn.setEnabled(bool(ed.project.subs))
        self.bar = QProgressBar(); self.bar.setRange(0, 1000)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.go = QPushButton("Export"); self.go.clicked.connect(self._start)
        self.cancel = QPushButton("Close"); self.cancel.clicked.connect(self._cancel)
        btns = QHBoxLayout(); btns.addStretch(1); btns.addWidget(self.go); btns.addWidget(self.cancel)
        form = QFormLayout()
        form.addRow("Quality:", self.preset)
        form.addRow("Save to:", row)
        lay = QVBoxLayout(self)
        lay.addLayout(form); lay.addWidget(self.burn); lay.addWidget(self.bar); lay.addWidget(self.status)
        lay.addLayout(btns)

    def _browse(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export to", self.out.text() or "video.mp4", "MP4 video (*.mp4)")
        if p:
            self.out.setText(p if p.lower().endswith(".mp4") else p + ".mp4")

    def _start(self):
        if not self.out.text():
            self._browse()
            if not self.out.text():
                return
        self.go.setEnabled(False)
        self.cancel.setText("Cancel")
        self.status.setText("Exporting… (checking hardware encoder first)")
        self.bar.setValue(0)
        self.worker = ExportWorker(self.ed.project.clone() if hasattr(self.ed.project, "clone") else self.ed.project,
                                   self.preset.currentText(), self.out.text(), self.burn.isChecked())
        self.worker.progress.connect(lambda f: (self.bar.setValue(int(f * 1000)),
                                                self.status.setText(f"Exporting… {f*100:.0f}%")))
        self.worker.done.connect(self._finished)
        self.worker.start()

    def _finished(self, ok, msg):
        self.go.setEnabled(True)
        self.cancel.setText("Close")
        self.status.setText(("✔ " if ok else "✖ ") + msg)
        if ok:
            self.bar.setValue(1000)
            if QMessageBox.question(self, "Export finished", "Show the file in its folder?") == QMessageBox.Yes:
                subprocess.Popen(["explorer", "/select,", os.path.normpath(self.out.text())])

    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        else:
            self.accept()

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(e)
