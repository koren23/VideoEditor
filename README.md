# Simple Video Editor

A simple Movie Maker-style video editor for Windows, built for editing 4K footage.
Python + PySide6 for the interface, ffmpeg for all media work.

## Features
- Timeline with video clips, a separate audio lane per clip, music/audio tracks (overlapping audio stacks in rows) and subtitles
- Cut, split, move, copy/paste, trim; right-click menus for almost everything
- Cut a clip's **audio separately** from its picture; mute, detach, volume changes at chosen times (% or dB)
- Slow motion / fast motion for a selected range
- Black gaps ("no video") and **cross-fades** between clips (also to/from black)
- Pictures: JPG, PNG, WebP, TIFF, BMP, **HEIC/HEIF**, AVIF as clips with a chosen length
- Subtitles: SRT import/export, per-subtitle and global style (font, size, colors, box padding, outline, position), right-to-left (Hebrew/Arabic) support
- 4K export (H.264 / H.265, hardware encoder when available), subtitles burned in
- Preview with proxies for smooth 4K editing, recent projects, project save/load, undo/redo

## Run from source
```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```
`ffmpeg.exe` is not included (too large for GitHub). Either put an `ffmpeg.exe` next to `main.py`,
or leave it out and the app uses the one bundled with `imageio-ffmpeg` / your PATH.

## Build the Windows app
`deploy.ps1` builds with PyInstaller into `releases\<version>_<time>\` and points the Desktop /
taskbar shortcuts at the new build (needs `ffmpeg.exe` next to `main.py`):
```
powershell -ExecutionPolicy Bypass -File deploy.ps1
```
Bump `VERSION` in `version.py` for each release; it is shown in the window title.

## Notes
- `chat.py` is an optional, currently unused Claude chat panel (it needs your own Anthropic API key and the
  `anthropic` package). It is not part of the running app.
- `test/` holds the scripts used to check features; they generate their own test media with ffmpeg.
