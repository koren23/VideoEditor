# Build the app into a NEW folder (releases\<version>_<time>) and point the Desktop + taskbar shortcuts at it.
# A new folder each time means a running copy of the app can never block an update.
# Usage:  powershell -ExecutionPolicy Bypass -File deploy.ps1            (build + deploy)
#         powershell -ExecutionPolicy Bypass -File deploy.ps1 -Existing <path-to-built-SimpleVideoEditor-folder>
param([string]$Existing = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$ver = (Select-String -Path version.py -Pattern 'VERSION = "(.+)"').Matches[0].Groups[1].Value
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$dest = Join-Path $root "releases\${ver}_$stamp"

if ($Existing) {
    New-Item -ItemType Directory -Force $dest | Out-Null
    Move-Item $Existing (Join-Path $dest "SimpleVideoEditor")
} else {
    # stamp the build time shown in the window title
    "VERSION = `"$ver`"`nBUILD = `"$(Get-Date -Format 'yyyy-MM-dd HH:mm')`"`n" | Set-Content version.py -Encoding ascii
    # run through cmd so PyInstaller's normal stderr progress text is not treated as an error
    $wk = "$env:TEMP\sve_build"
    cmd /c "`"$root\.venv\Scripts\python.exe`" -m PyInstaller --noconfirm --windowed --name SimpleVideoEditor --distpath `"$dest`" --workpath `"$wk`" --add-binary `"ffmpeg.exe;.`" --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQuick --exclude-module PySide6.Qt3DCore --exclude-module PySide6.QtPdf main.py > build.log 2>&1"
    if ($LASTEXITCODE -ne 0) { throw "Build failed - see build.log" }
}

$exe = Join-Path $dest "SimpleVideoEditor\SimpleVideoEditor.exe"
if (-not (Test-Path $exe)) { throw "Missing $exe" }

# repoint every Simple Video Editor shortcut (Desktop incl. OneDrive, taskbar pin, Start menu)
$sh = New-Object -ComObject WScript.Shell
$places = @([Environment]::GetFolderPath("Desktop"), "$env:USERPROFILE\Desktop",
            "$env:APPDATA\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar",
            "$env:APPDATA\Microsoft\Windows\Start Menu\Programs") | Where-Object { Test-Path $_ } | Select-Object -Unique
foreach ($p in $places) {
    Get-ChildItem $p -Filter "Simple Video Editor*.lnk" -ErrorAction SilentlyContinue | ForEach-Object {
        $l = $sh.CreateShortcut($_.FullName)
        $l.TargetPath = $exe; $l.WorkingDirectory = Split-Path $exe; $l.IconLocation = "$exe,0"; $l.Save()
        "updated $($_.FullName)"
    }
}

# keep the newest 3 releases; folders still in use are skipped silently
# (sort by the build timestamp after the '_', NOT by name: "1.9.0" sorts after "1.10.0" as text)
Get-ChildItem (Join-Path $root "releases") -Directory | Sort-Object { $_.Name.Split('_')[-1] } -Descending | Select-Object -Skip 3 |
    ForEach-Object { try { Remove-Item $_.FullName -Recurse -Force -ErrorAction Stop } catch {} }
"DEPLOYED $ver -> $exe"
