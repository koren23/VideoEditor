"""Claude chat panel: an agent loop whose tools edit the project through the Editor."""
import json
import os
import subprocess
import threading

from PySide6.QtCore import Qt, QObject, QThread, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTextBrowser, QLineEdit, QPushButton, QLabel,
                               QDialog, QFormLayout, QDialogButtonBox, QMessageBox)

import ffutil
from model import read_text

SETTINGS = os.path.join(ffutil.APPDATA, "settings.json")
DEFAULT_MODEL = "claude-sonnet-5-6"


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(d):
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(d, f)


SYSTEM = """You are the assistant built into a simple Windows video editor. The user edits 4K videos with it.
You can inspect and change the project with your tools. Rules of the editor:
- All times are seconds on the timeline, unless a tool says source time.
- The VIDEO track is sequential: clips butt together; removing/trimming a clip pulls later clips left.
- Each video clip carries its own audio (volume/mute/fades). Extra audio clips (music, voice-over) sit on a separate
  audio track at an absolute timeline start.
- Subtitles are timed in timeline seconds.
- Volume changes over time use volume_change (percent or dB, relative to the clip volume, linear ramp).
- Video clips have a speed (1 = normal); timeline length = source length / speed. Audio can be cut independently
  of the picture with cut_audio (it silences the range; video and clip lengths do not change).
- Call get_project first whenever you need current indexes or times; indexes change after edits.
- Make the edits asked for, then reply with one or two short sentences saying what you did. Every edit is undoable by the user.
- Reply in the user's language. If a request is ambiguous in a way that matters, ask a short question instead of guessing.
- run_ffmpeg is for jobs the tools can't do (e.g. converting a file); the user must approve each command."""

TOOLS = [
    {"name": "get_project", "description": "Current project: media files, video clips, audio clips, subtitles, playhead.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "add_video_clip", "description": "Append/insert a video file on the video track.",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string"}, "index": {"type": "integer", "description": "position in the clip list; omit to append"},
         "src_in": {"type": "number"}, "src_out": {"type": "number"}}, "required": ["path"]}},
    {"name": "split_video_clip", "description": "Cut the video clip under the given timeline time into two.",
     "input_schema": {"type": "object", "properties": {"time": {"type": "number"}}, "required": ["time"]}},
    {"name": "delete_clip", "description": "Delete a clip. kind: video | audio | subtitle.",
     "input_schema": {"type": "object", "properties": {"kind": {"type": "string", "enum": ["video", "audio", "subtitle"]},
                                                       "index": {"type": "integer"}}, "required": ["kind", "index"]}},
    {"name": "move_video_clip", "description": "Reorder: move video clip from_index to to_index.",
     "input_schema": {"type": "object", "properties": {"from_index": {"type": "integer"}, "to_index": {"type": "integer"}},
                      "required": ["from_index", "to_index"]}},
    {"name": "trim_clip", "description": "Set source in/out (seconds into the source file) of a video or audio clip.",
     "input_schema": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["video", "audio"]}, "index": {"type": "integer"},
         "src_in": {"type": "number"}, "src_out": {"type": "number"}}, "required": ["kind", "index"]}},
    {"name": "set_clip_audio", "description": "Volume (1.0 = 100%), mute (video clips only), fade in/out seconds; audio clips can also set start.",
     "input_schema": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["video", "audio"]}, "index": {"type": "integer"},
         "volume": {"type": "number"}, "mute": {"type": "boolean"}, "fade_in": {"type": "number"},
         "fade_out": {"type": "number"}, "start": {"type": "number"}}, "required": ["kind", "index"]}},
    {"name": "detach_audio", "description": "Copy a video clip's audio to the audio track (mutes the clip) so it can be moved independently.",
     "input_schema": {"type": "object", "properties": {"index": {"type": "integer"}}, "required": ["index"]}},
    {"name": "add_audio_file", "description": "Add an external audio file (music/voice-over) at a timeline start time.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "start": {"type": "number"}},
                      "required": ["path"]}},
    {"name": "add_subtitle", "description": "Add one subtitle.",
     "input_schema": {"type": "object", "properties": {"start": {"type": "number"}, "end": {"type": "number"},
                                                       "text": {"type": "string"}}, "required": ["start", "end", "text"]}},
    {"name": "edit_subtitle", "description": "Change a subtitle's timing or text.",
     "input_schema": {"type": "object", "properties": {"index": {"type": "integer"}, "start": {"type": "number"},
                                                       "end": {"type": "number"}, "text": {"type": "string"}}, "required": ["index"]}},
    {"name": "set_subtitle_style", "description": "Change subtitle look. Omit 'index' to style ALL subtitles; give 'index' to override just one. Set a field to null to remove an override. size = % of video height (6 default); colors are #rrggbb; bg_opacity 0-100 (0 = no background box); outline = px at 1080p; pos = top|middle|bottom.",
     "input_schema": {"type": "object", "properties": {
         "index": {"type": "integer"}, "font": {"type": "string"}, "size": {"type": "number"},
         "color": {"type": "string"}, "bg": {"type": "string"}, "bg_opacity": {"type": "number"},
         "outline_color": {"type": "string"}, "outline": {"type": "number"},
         "bold": {"type": "boolean"}, "italic": {"type": "boolean"},
         "pad_x": {"type": "number", "description": "background box padding left/right, px at 1080p"},
         "pad_y": {"type": "number", "description": "background box padding up/down, px at 1080p"},
         "direction": {"type": "string", "enum": ["auto", "rtl", "ltr"]},
         "pos": {"type": "string", "enum": ["top", "middle", "bottom"]}}}},
    {"name": "shift_subtitles", "description": "Shift subtitle timing by offset seconds (negative = earlier), optionally only a range of indexes.",
     "input_schema": {"type": "object", "properties": {"offset": {"type": "number"}, "from_index": {"type": "integer"},
                                                       "to_index": {"type": "integer", "description": "exclusive"}}, "required": ["offset"]}},
    {"name": "set_all_subtitles", "description": "Replace every subtitle with this list (use for bulk text/timing fixes, e.g. after reading an SRT).",
     "input_schema": {"type": "object", "properties": {"subtitles": {"type": "array", "items": {
         "type": "object", "properties": {"start": {"type": "number"}, "end": {"type": "number"}, "text": {"type": "string"}},
         "required": ["start", "end", "text"]}}}, "required": ["subtitles"]}},
    {"name": "import_srt", "description": "Load an .srt file as the subtitles (optional time offset, seconds).",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "number"}},
                      "required": ["path"]}},
    {"name": "read_text_file", "description": "Read a .srt/.txt/.log file (first 60k characters).",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "set_speed", "description": "Slow motion / fast motion. With start+end (timeline seconds) only that part of the video changes (clips are split at the edges); with only 'index' the whole video clip changes. speed 0.5 = half speed, 2 = double. Audio follows the speed.",
     "input_schema": {"type": "object", "properties": {"speed": {"type": "number"}, "start": {"type": "number"},
                                                       "end": {"type": "number"}, "index": {"type": "integer"}}, "required": ["speed"]}},
    {"name": "cut_audio", "description": "Remove (silence) the sound of the video between start and end (timeline seconds) WITHOUT touching the picture or the other clips' timing. Use restore_audio to bring it back.",
     "input_schema": {"type": "object", "properties": {"start": {"type": "number"}, "end": {"type": "number"}},
                      "required": ["start", "end"]}},
    {"name": "restore_audio", "description": "Undo audio cuts between start and end (timeline seconds), or all cuts of video clip 'index'.",
     "input_schema": {"type": "object", "properties": {"start": {"type": "number"}, "end": {"type": "number"},
                                                       "index": {"type": "integer"}}}},
    {"name": "volume_change", "description": "Change a clip's volume from a timeline time onward (until the next change), ramping linearly over 'ramp' seconds. Give the level as percent (100 = unchanged, 70 = quieter, 120 = louder) OR db (0 = unchanged, -3 ~ 70%, +1.6 ~ 120%). Relative to the clip's own volume. Omit kind/index to use the video clip at that time.",
     "input_schema": {"type": "object", "properties": {"time": {"type": "number", "description": "timeline seconds"},
                      "percent": {"type": "number"}, "db": {"type": "number"}, "ramp": {"type": "number", "description": "seconds, default 0.3"},
                      "kind": {"type": "string", "enum": ["video", "audio"]}, "index": {"type": "integer"}}, "required": ["time"]}},
    {"name": "clear_volume_changes", "description": "Remove all volume changes of a clip.",
     "input_schema": {"type": "object", "properties": {"kind": {"type": "string", "enum": ["video", "audio"]},
                                                       "index": {"type": "integer"}}, "required": ["index"]}},
    {"name": "insert_gap", "description": "Insert black 'no video' (silent) time of 'duration' seconds before video clip 'index' (index = number of clips -> at the end). Use it to push later clips back so there is no picture for a while.",
     "input_schema": {"type": "object", "properties": {"index": {"type": "integer"}, "duration": {"type": "number"}},
                      "required": ["index", "duration"]}},
    {"name": "remove_video_keep_audio", "description": "Replace a video clip's picture with black but keep its sound and timing.",
     "input_schema": {"type": "object", "properties": {"index": {"type": "integer"}}, "required": ["index"]}},
    {"name": "mute_clip", "description": "Mute or unmute the whole audio of a video clip or an audio clip.",
     "input_schema": {"type": "object", "properties": {"kind": {"type": "string", "enum": ["video", "audio"]},
                      "index": {"type": "integer"}, "muted": {"type": "boolean"}}, "required": ["kind", "index", "muted"]}},
    {"name": "remove_media", "description": "Remove a file from the media list; also removes its clips from the timeline.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "undo", "description": "Undo the last edit.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "run_ffmpeg", "description": "Run the bundled ffmpeg with these arguments (a list, no shell). The user is asked to approve first.",
     "input_schema": {"type": "object", "properties": {"args": {"type": "array", "items": {"type": "string"}},
                                                       "reason": {"type": "string"}}, "required": ["args", "reason"]}},
]


class MainCaller(QObject):
    """Run a callable on the GUI thread from a worker thread and wait for its result."""
    _sig = Signal(object)

    def __init__(self):
        super().__init__()
        self._sig.connect(self._run, Qt.QueuedConnection)

    def _run(self, job):
        try:
            job["r"] = job["fn"]()
        except Exception as e:
            job["e"] = e
        job["ev"].set()

    def call(self, fn):
        job = {"fn": fn, "ev": threading.Event()}
        self._sig.emit(job)
        job["ev"].wait()
        if "e" in job:
            raise job["e"]
        return job.get("r")


class Tools:
    def __init__(self, ed, caller, window):
        self.ed, self.caller, self.window = ed, caller, window

    def run(self, name, a):
        """Execute a tool on the GUI thread; returns (result_text, short_description)."""
        return self.caller.call(lambda: self._run(name, a))

    def _run(self, name, a):
        ed = self.ed
        kind = {"video": "v", "audio": "a", "subtitle": "s"}.get(a.get("kind"))
        if name == "get_project":
            return json.dumps(ed.describe(), ensure_ascii=False), None
        if name == "add_video_clip":
            i = ed.add_clip(a["path"], a.get("index"), a.get("src_in", 0.0), a.get("src_out"))
            return f"Added as video clip {i}.", f"added {os.path.basename(a['path'])}"
        if name == "split_video_clip":
            ed.sel = None
            ok = ed.split(a["time"])
            return ("Split." if ok else "Nothing to split at that time (too close to an edge?)."), f"split at {a['time']}s"
        if name == "delete_clip":
            ok = ed.delete(kind, a["index"])
            return ("Deleted." if ok else "No such clip."), f"deleted {a['kind']} {a['index']}"
        if name == "move_video_clip":
            ed.move_vclip(a["from_index"], a["to_index"])
            return "Moved.", f"moved clip {a['from_index']} → {a['to_index']}"
        if name == "trim_clip":
            ed.trim(kind, a["index"], a.get("src_in"), a.get("src_out"))
            return "Trimmed.", f"trimmed {a['kind']} {a['index']}"
        if name == "set_clip_audio":
            ed.set_props(kind, a["index"], volume=a.get("volume"), mute=a.get("mute"), fade_in=a.get("fade_in"),
                         fade_out=a.get("fade_out"), start=a.get("start"))
            return "Updated.", f"audio settings of {a['kind']} {a['index']}"
        if name == "detach_audio":
            ed.detach_audio(a["index"])
            return "Detached.", f"detached audio of clip {a['index']}"
        if name == "add_audio_file":
            i = ed.add_music(a["path"], a.get("start"))
            return f"Added as audio clip {i}.", f"added audio {os.path.basename(a['path'])}"
        if name == "add_subtitle":
            ed.add_sub(a["start"], a["end"], a["text"])
            return "Added.", "added a subtitle"
        if name == "edit_subtitle":
            ed.edit_sub(a["index"], a.get("start"), a.get("end"), a.get("text"))
            return "Edited.", f"edited subtitle {a['index']}"
        if name == "set_subtitle_style":
            idx = a.pop("index", None)
            ed.set_sub_style(idx, **a)
            return "Styled.", ("styled all subtitles" if idx is None else f"styled subtitle {idx}")
        if name == "shift_subtitles":
            n = ed.shift_subs(a["offset"], a.get("from_index", 0), a.get("to_index"))
            return f"Shifted {n} subtitles.", f"shifted {n} subtitles by {a['offset']}s"
        if name == "set_all_subtitles":
            ed.set_subs([(s["start"], s["end"], s["text"]) for s in a["subtitles"]])
            return "Replaced.", f"set {len(a['subtitles'])} subtitles"
        if name == "import_srt":
            n = ed.import_srt(a["path"], a.get("offset", 0.0))
            return f"Imported {n} subtitles.", f"imported {os.path.basename(a['path'])}"
        if name == "read_text_file":
            if os.path.splitext(a["path"])[1].lower() not in (".srt", ".txt", ".log", ".vtt"):
                return "Only .srt/.txt/.log/.vtt files can be read.", None
            return read_text(a["path"])[:60000], f"read {os.path.basename(a['path'])}"
        if name == "set_speed":
            ed.range = None
            if a.get("start") is not None and a.get("end") is not None:
                ed.set_speed(a["speed"], a["start"], a["end"])
                return "Speed changed.", f"{a['speed']}x from {a['start']}s to {a['end']}s"
            if a.get("index") is None:
                return "Give start+end or index.", None
            ed.sel = ("v", a["index"])
            ed.set_speed(a["speed"])
            return "Speed changed.", f"clip {a['index']} at {a['speed']}x"
        if name == "cut_audio":
            ed.sel = None
            ed.cut_audio(a["start"], a["end"])
            return "Audio removed in that range; picture untouched.", f"cut audio {a['start']}s–{a['end']}s"
        if name == "restore_audio":
            ed.range = None
            if a.get("start") is not None and a.get("end") is not None:
                ed.restore_audio(a["start"], a["end"])
            elif a.get("index") is not None:
                ed.sel = ("v", a["index"])
                ed.restore_audio()
            else:
                return "Give start+end or index.", None
            return "Audio restored.", "restored audio"
        if name == "volume_change":
            if a.get("db") is not None:
                gain = 10 ** (a["db"] / 20.0)
            elif a.get("percent") is not None:
                gain = a["percent"] / 100.0
            else:
                return "Give percent or db.", None
            ed.sel = None
            ed.add_volume_change(gain, a["time"], a.get("ramp", 0.3), kind or "v", a.get("index"))
            return "Volume change added.", f"volume → {gain*100:.0f}% at {a['time']}s"
        if name == "clear_volume_changes":
            ed.clear_env(kind or "v", a["index"])
            return "Cleared.", "cleared volume changes"
        if name == "insert_gap":
            ed.insert_gap(a["index"], a["duration"])
            return "Gap inserted.", f"{a['duration']}s of no video at {a['index']}"
        if name == "remove_video_keep_audio":
            ed.blank_video(a["index"])
            return "Done.", f"video of clip {a['index']} replaced by black"
        if name == "mute_clip":
            ed.set_props(kind, a["index"], mute=a["muted"])
            return "Done.", f"{'muted' if a['muted'] else 'unmuted'} {a['kind']} {a['index']}"
        if name == "remove_media":
            ed.remove_media(a["path"], with_clips=True)
            return "Removed.", f"removed {os.path.basename(a['path'])}"
        if name == "undo":
            return ("Undone." if ed.undo() else "Nothing to undo."), "undo"
        if name == "run_ffmpeg":
            args = [str(x) for x in a["args"]]
            q = QMessageBox.question(self.window, "Claude wants to run ffmpeg",
                                     f"{a.get('reason', '')}\n\nffmpeg {' '.join(args)}")
            if q != QMessageBox.Yes:
                return "The user declined.", "ffmpeg (declined)"
            r = subprocess.run([ffutil.FFMPEG, "-hide_banner", *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=1800, creationflags=ffutil.NOWIN)
            return f"exit code {r.returncode}\n{r.stderr[-3000:]}", "ran ffmpeg"
        return f"Unknown tool {name}", None


class ChatWorker(QThread):
    say = Signal(str)
    note = Signal(str)
    failed = Signal(str)

    def __init__(self, key, model, messages, tools):
        super().__init__()
        self.key, self.model, self.messages, self.tools = key, model, messages, tools

    def run(self):
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=self.key)
            for _ in range(25):
                resp = client.messages.create(model=self.model, max_tokens=4096, system=SYSTEM, tools=TOOLS,
                                              messages=self.messages)
                blocks, results = [], []
                for b in resp.content:
                    if b.type == "text":
                        blocks.append({"type": "text", "text": b.text})
                        if b.text.strip():
                            self.say.emit(b.text)
                    elif b.type == "tool_use":
                        blocks.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
                        try:
                            text, desc = self.tools.run(b.name, b.input)
                            if desc:
                                self.note.emit(desc)
                            results.append({"type": "tool_result", "tool_use_id": b.id, "content": text})
                        except Exception as e:
                            self.note.emit(f"{b.name} failed: {e}")
                            results.append({"type": "tool_result", "tool_use_id": b.id, "content": f"Error: {e}",
                                            "is_error": True})
                self.messages.append({"role": "assistant", "content": blocks})
                if resp.stop_reason != "tool_use" or not results:
                    return
                self.messages.append({"role": "user", "content": results})
            self.note.emit("Stopped after 25 steps.")
        except Exception as e:
            self.failed.emit(str(e))


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Claude settings")
        s = load_settings()
        self.key = QLineEdit(s.get("api_key", ""))
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-ant-…")
        self.model = QLineEdit(s.get("model", DEFAULT_MODEL))
        form = QFormLayout(self)
        form.addRow("Anthropic API key:", self.key)
        form.addRow("Model:", self.model)
        note = QLabel("The key is stored only on this PC (in your local app data).\n"
                      "Create one at console.anthropic.com. API usage is billed separately from a Claude subscription.")
        note.setWordWrap(True)
        form.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        form.addRow(bb)

    def accept(self):
        save_settings({"api_key": self.key.text().strip(), "model": self.model.text().strip() or DEFAULT_MODEL})
        super().accept()


class ChatPanel(QWidget):
    def __init__(self, ed, window):
        super().__init__()
        self.ed = ed
        self.window_ = window
        self.messages = []
        self.worker = None
        self.caller = MainCaller()
        self.tools = Tools(ed, self.caller, window)
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(True)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask Claude to edit or fix something…")
        self.input.returnPressed.connect(self.send)
        self.btn = QPushButton("Send"); self.btn.clicked.connect(self.send)
        gear = QPushButton("⚙"); gear.setFixedWidth(34); gear.setToolTip("API key / model")
        gear.clicked.connect(self.settings)
        clear = QPushButton("New chat"); clear.clicked.connect(self.reset)
        top = QHBoxLayout(); top.addWidget(QLabel("<b>Claude</b>")); top.addStretch(1); top.addWidget(clear); top.addWidget(gear)
        row = QHBoxLayout(); row.addWidget(self.input, 1); row.addWidget(self.btn)
        lay = QVBoxLayout(self)
        lay.addLayout(top); lay.addWidget(self.log, 1); lay.addLayout(row)
        self._add("note", "Hi! Tell me what to do with your project, e.g. “cut the first 10 seconds of clip 2”, "
                          "“make the music quieter”, or “shift all subtitles 1.5 seconds later”.")

    def _add(self, who, text):
        text = (text.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>"))
        if who == "you":
            self.log.append(f"<p style='color:#8ab4f8'><b>You:</b> {text}</p>")
        elif who == "claude":
            self.log.append(f"<p><b>Claude:</b> {text}</p>")
        elif who == "tool":
            self.log.append(f"<p style='color:#8a8f98'>↳ {text}</p>")
        elif who == "err":
            self.log.append(f"<p style='color:#ff7b72'>{text}</p>")
        else:
            self.log.append(f"<p style='color:#8a8f98'><i>{text}</i></p>")

    def reset(self):
        if self.worker and self.worker.isRunning():
            return
        self.messages.clear()
        self.log.clear()
        self._add("note", "New conversation.")

    def settings(self):
        SettingsDialog(self).exec()

    def send(self):
        text = self.input.text().strip()
        if not text or (self.worker and self.worker.isRunning()):
            return
        s = load_settings()
        key = s.get("api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            self._add("err", "Add your Anthropic API key first (⚙ button).")
            self.settings()
            return
        self.input.clear()
        self._add("you", text)
        self.messages.append({"role": "user", "content": text})
        self.btn.setEnabled(False); self.btn.setText("…")
        self.worker = ChatWorker(key, s.get("model", DEFAULT_MODEL), self.messages, self.tools)
        self.worker.say.connect(lambda t: self._add("claude", t))
        self.worker.note.connect(lambda t: self._add("tool", t))
        self.worker.failed.connect(lambda t: self._add("err", "Error: " + t))
        self.worker.finished.connect(self._idle)
        self.worker.start()

    def _idle(self):
        self.btn.setEnabled(True); self.btn.setText("Send")
