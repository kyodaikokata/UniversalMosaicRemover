"""Win64 game discovery and renderer-aware launching."""
import mmap
import os
from pathlib import Path
import re
import subprocess


def log_offsets(root):
    logs = {root / "Saved/Logs", Path(os.environ["LOCALAPPDATA"]) / root.name / "Saved/Logs"}
    if os.environ.get("USERPROFILE"):
        logs.add(Path(os.environ["USERPROFILE"]) / "AppData/Local" / root.name / "Saved/Logs")
    return {p: (p.stat().st_size, p.stat().st_mtime_ns) for folder in logs
            for p in folder.glob(root.name + ".log") if p.is_file()}


def renderer_failed(root, before):
    for p, (size, stamp) in log_offsets(root).items():
        old_size, old_stamp = before.get(p, (0, 0))
        if stamp == old_stamp:
            continue
        with p.open("rb") as f:
            f.seek(max(old_size if size > old_size else 0, size - 131072))
            text = f.read().replace(b"\0", b"").decode("utf-8", errors="ignore")
        if re.search(r"(?i)(?:failed to (?:create|initialize) (?:the )?(?:D3D12|Direct3D 12|RHI)|DirectX 12 is not supported on your system|Unable to use default RHI)", text):
            return True
    return False


def launcher_executable(root, exe):
    launcher = root.parent / (root.name + ".exe")
    if not launcher.is_file():
        wrappers = list(root.parent.glob("*.exe"))
        launcher = wrappers[0] if len(wrappers)==1 else exe
    return launcher


def dx11_shortcut(root, exe):
    launcher = launcher_executable(root, exe)
    base = launcher.with_name(launcher.stem + " (DX11)")
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$shell = New-Object -ComObject WScript.Shell
for ($i = 0; ; $i++) {
    $suffix = if ($i) { " ($i)" } else { "" }
    $path = $env:UMR_LINK_BASE + $suffix + '.lnk'
    $exists = Test-Path -LiteralPath $path
    if ($exists -and !(Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    $link = $shell.CreateShortcut($path)
    if ($exists) {
        if ($link.TargetPath -ne $env:UMR_GAME_EXE -or $link.Arguments -ne '-dx11' -or
            $link.WorkingDirectory -ne $env:UMR_GAME_CWD) { continue }
    } else {
        $link.TargetPath = $env:UMR_GAME_EXE
        $link.Arguments = '-dx11'
        $link.WorkingDirectory = $env:UMR_GAME_CWD
        $link.IconLocation = $env:UMR_ICON + ',0'
        $link.Save()
    }
    [Console]::WriteLine($path)
    break
}
"""
    env = dict(os.environ, UMR_LINK_BASE=str(base), UMR_GAME_EXE=str(exe),
               UMR_GAME_CWD=str(exe.parent), UMR_ICON=str(launcher))
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                            env=env, stdout=subprocess.PIPE, check=True)
    return Path(result.stdout.decode("utf-8").strip())


def launch_default(root, exe):
    before = log_offsets(root)
    launcher = launcher_executable(root, exe)
    with open(os.devnull, "wb") as sink:
        game = subprocess.Popen([str(launcher)], cwd=launcher.parent, stdout=sink, stderr=sink,
                                stdin=subprocess.DEVNULL)
    try:
        code = game.wait(timeout=15)
    except subprocess.TimeoutExpired:
        return False
    return renderer_failed(root, before)


def shader_platforms(root):
    targets = set()
    for manifest in root.parent.glob("Manifest_UFSFiles*.txt"):
        with manifest.open(encoding="utf-8-sig", errors="replace") as stream:
            for line in stream:
                targets.update(re.findall(r"PCD3D_SM[456]\b", line.split("\t",1)[0], re.I))
    return sorted(targets)

def executable(root):
    binary = root / "Binaries/Win64"
    candidates = sorted(binary.glob("*-Shipping.exe"))
    if not candidates:
        candidates = [p for p in binary.glob("*.exe") if p.stem.lower() == root.name.lower()]
    if len(candidates) == 1:
        return candidates[0]
    return next((p for p in candidates if p.stem.lower() == root.name.lower()+"-win64-shipping"), None)


def engine_version(exe):
    if not exe or not exe.stat().st_size:
        return None
    with exe.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        for encoding in ("utf-16le", "ascii"):
            for prefix in ("++UE5+Release-", "++UE4+Release-"):
                marker = prefix.encode(encoding)
                pos = data.find(marker)
                if pos >= 0:
                    tail = data[pos+len(marker):pos+len(marker)+48].decode(encoding, errors="ignore")
                    match = re.match(r"([45]\.\d+(?:\.\d+)?)", tail)
                    if match:
                        return match[1]
    return None


