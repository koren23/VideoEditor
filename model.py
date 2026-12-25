"""Project data model and SRT parsing. All times are in seconds."""
import re
from dataclasses import dataclass, asdict, field


def env_gain(env, t):
    """Gain of a volume envelope at (source) time t: linear between points, held before/after."""
    if not env:
        return 1.0
    if t <= env[0][0]:
        return env[0][1]
    for (t0, g0), (t1, g1) in zip(env, env[1:]):
        if t < t1:
            return g0 + (g1 - g0) * (t - t0) / max(t1 - t0, 1e-6)
    return env[-1][1]


def db_to_gain(db):
    return 10 ** (db / 20.0)


def gain_to_db(g):
    import math
    return -99.0 if g <= 1e-5 else 20 * math.log10(g)


IMAGE_EXT = {".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".webp", ".tif", ".tiff", ".heic", ".heif", ".avif"}
IMAGE_SECS = 5.0        # default length of a picture on the timeline


@dataclass
class Media:
    path: str
    kind: str = "video"        # video | audio | image
    duration: float = 0.0
    has_audio: bool = False
    w: int = 0
    h: int = 0
    fps: float = 30.0
    proxy: str = ""
    thumb: str = ""

    @property
    def name(self):
        return self.path.replace("\\", "/").rsplit("/", 1)[-1]


@dataclass
class VClip:
    path: str
    src_in: float
    src_out: float
    volume: float = 1.0
    mute: bool = False
    fade_in: float = 0.0
    fade_out: float = 0.0
    speed: float = 1.0
    cut_audio: list = field(default_factory=list)   # [[a, b], ...] silenced ranges, in SOURCE seconds
    vol_env: list = field(default_factory=list)     # [[src_t, gain], ...] volume changes (gain x clip volume)
    xfade: float = 0.0       # seconds this clip cross-fades INTO the next video clip (they overlap)
    bw: float = 0.0          # black & white strength 0..1 (0 = colour, 1 = fully black & white)

    @property
    def is_gap(self):
        """A black, silent placeholder (no video) - path is empty."""
        return not self.path

    @property
    def is_image(self):
        """A still picture (jpg/png/heic...) shown for a chosen time."""
        return bool(self.path) and self.path[self.path.rfind("."):].lower() in IMAGE_EXT

    @property
    def is_still(self):
        """Gap or picture: no moving video, so the preview times it with a clock."""
        return self.is_gap or self.is_image

    @property
    def src_dur(self):
        return max(0.0, self.src_out - self.src_in)

    @property
    def dur(self):
        """Length on the timeline (after speed change)."""
        return self.src_dur / self.speed

    def is_cut(self, src_t):
        return any(a <= src_t < b for a, b in self.cut_audio)


@dataclass
class AClip:
    path: str
    start: float
    src_in: float
    src_out: float
    volume: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    speed: float = 1.0
    vol_env: list = field(default_factory=list)
    mute: bool = False

    @property
    def src_dur(self):
        return max(0.0, self.src_out - self.src_in)

    @property
    def dur(self):
        return self.src_dur / self.speed

    @property
    def end(self):
        return self.start + self.dur


@dataclass
class Sub:
    start: float
    end: float
    text: str
    style: dict = field(default_factory=dict)   # per-subtitle overrides of Project.sub_style


DEFAULT_STYLE = dict(font="Arial", size=6.0, color="#ffffff", bg="#000000", bg_opacity=100,
                     outline_color="#000000", outline=12.0, bold=True, italic=False, pos="bottom",
                     direction="auto", pad_x=20.0, pad_y=7.0)
# pad_x/pad_y = background box padding in px at 1080p; size = % of video height; outline = px at 1080p; bg_opacity = 0..100 (0 = no box); pos = top|middle|bottom


def eff_style(project, sub):
    return {**DEFAULT_STYLE, **project.sub_style, **sub.style}


def is_rtl(text, direction="auto"):
    """True if the subtitle should be laid out right-to-left (Hebrew/Arabic...)."""
    if direction == "rtl":
        return True
    if direction == "ltr":
        return False
    for ch in text:
        o = ord(ch)
        if 0x590 <= o <= 0x8FF or 0xFB1D <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
            return True
        if ch.isalpha():
            return False
    return False


def _ass_color(hex_, opacity=100):
    h = hex_.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    a = round(255 * (100 - opacity) / 100)
    return f"&H{a:02X}{b}{g}{r}".upper()


def _ass_time(t):
    cs = round(max(0.0, t) * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def format_ass(project, W, H):
    """ASS subtitle file with the global style and per-subtitle overrides, sized for a WxH video."""
    styles, names, lines = [], {}, []
    for s in project.subs:
        st = eff_style(project, s)
        key = tuple(sorted(st.items()))
        if key not in names:
            names[key] = f"S{len(names)}"
            box = st["bg_opacity"] > 0
            sc = H / 1080.0
            if box:
                border, oc, bc, outl = 3, _ass_color(st["bg"], st["bg_opacity"]), _ass_color(st["bg"], st["bg_opacity"]), 2
            else:
                border, oc, bc, outl = 1, _ass_color(st["outline_color"]), "&H00000000", round(st["outline"] * sc, 2)
            align = {"top": 8, "middle": 5}.get(st["pos"], 2)
            styles.append(
                f"Style: {names[key]},{st['font']},{round(H * st['size'] / 100)},{_ass_color(st['color'])},"
                f"&H000000FF,{oc},{bc},{-1 if st['bold'] else 0},{-1 if st['italic'] else 0},0,0,100,100,0,0,"
                f"{border},{outl},0,{align},{round(W * 0.05)},{round(W * 0.05)},{round(H * 0.04)},1")
        rtl = is_rtl(s.text, st["direction"])
        raw = [ln.replace("{", "\\{") for ln in s.text.replace("\r", "").split("\n")]
        # direction marks keep ! ? . , etc. on the correct side of Hebrew/Arabic lines
        text = "\\N".join((("\u200f" + ln + "\u200f") if rtl else ("\u200e" + ln + "\u200e")) for ln in raw)
        if st["bg_opacity"] > 0:   # box padding: horizontal / vertical border sizes of the opaque box
            sc = H / 1080.0
            text = f"{{\\xbord{st['pad_x'] * sc:.1f}\\ybord{st['pad_y'] * sc:.1f}}}" + text
        lines.append(f"Dialogue: 0,{_ass_time(s.start)},{_ass_time(s.end)},{names[key]},,0,0,0,,{text}")
    return ("[Script Info]\nScriptType: v4.00+\nWrapStyle: 0\nScaledBorderAndShadow: yes\n"
            f"PlayResX: {W}\nPlayResY: {H}\n\n[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,"
            "Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
            + "\n".join(styles) + "\n\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
            + "\n".join(lines) + "\n")


@dataclass
class Project:
    media: list = field(default_factory=list)
    vclips: list = field(default_factory=list)
    aclips: list = field(default_factory=list)
    subs: list = field(default_factory=list)
    sub_style: dict = field(default_factory=dict)   # global subtitle style (overrides DEFAULT_STYLE)

    def to_dict(self):
        d = {k: [asdict(x) for x in getattr(self, k)] for k in ("media", "vclips", "aclips", "subs")}
        d["sub_style"] = dict(self.sub_style)
        return d

    @staticmethod
    def from_dict(d):
        return Project(
            media=[Media(**x) for x in d.get("media", [])],
            vclips=[VClip(**x) for x in d.get("vclips", [])],
            aclips=[AClip(**x) for x in d.get("aclips", [])],
            subs=[Sub(**x) for x in d.get("subs", [])],
            sub_style=dict(d.get("sub_style", {})),
        )

    def clone(self):
        return Project.from_dict(self.to_dict())

    def find_media(self, path):
        for m in self.media:
            if m.path == path:
                return m
        return None

    def xf(self, i):
        """Effective cross-fade (seconds) between video clip i and i+1 (limited to half of either clip)."""
        if i < 0 or i + 1 >= len(self.vclips):
            return 0.0
        a, b = self.vclips[i], self.vclips[i + 1]
        if a.is_gap and b.is_gap:
            return 0.0
        return max(0.0, min(a.xfade, a.dur / 2, b.dur / 2))

    def starts(self):
        out, t = [], 0.0
        for i, c in enumerate(self.vclips):
            out.append(t)
            t += c.dur - self.xf(i)
        return out

    def vstart(self, i):
        return sum(c.dur - self.xf(k) for k, c in enumerate(self.vclips[:i]))

    def total(self):
        return sum(c.dur - self.xf(k) for k, c in enumerate(self.vclips))

    def clip_at(self, t):
        """(index, start) of the video clip covering t (the outgoing clip while two overlap);
        clamps to the last clip."""
        s = 0.0
        for i, c in enumerate(self.vclips):
            if t < s + c.dur or i == len(self.vclips) - 1:
                return i, s
            s += c.dur - self.xf(i)
        return -1, 0.0

    def end_time(self):
        e = self.total()
        for a in self.aclips:
            e = max(e, a.end)
        for s in self.subs:
            e = max(e, s.end)
        return e


# ---------------------------------------------------------------- SRT
_TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)")


def parse_time(s):
    s = s.strip().replace(",", ".")
    parts = s.split(":")
    try:
        sec = 0.0
        for p in parts:
            sec = sec * 60 + float(p)
        return sec
    except ValueError:
        return None


def fmt_time(t, comma=True):
    t = max(0.0, t)
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{',' if comma else '.'}{ms:03d}"


def read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1255", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def parse_srt(text):
    subs = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n").strip()):
        lines = block.split("\n")
        for i, ln in enumerate(lines):
            if "-->" in ln:
                a, b = ln.split("-->")[:2]
                ta, tb = _TIME.search(a), _TIME.search(b)
                if ta and tb:
                    f = lambda m: int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4].ljust(3, "0")[:3]) / 1000
                    subs.append(Sub(f(ta), f(tb), "\n".join(lines[i + 1:]).strip()))
                break
    return subs


def format_srt(subs):
    out = []
    for i, s in enumerate(sorted(subs, key=lambda x: x.start), 1):
        out.append(f"{i}\n{fmt_time(s.start)} --> {fmt_time(s.end)}\n{s.text}\n")
    return "\n".join(out)
