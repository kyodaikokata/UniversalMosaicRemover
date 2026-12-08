param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Arguments)
$ErrorActionPreference="Stop"
$engineDir = Join-Path $PSScriptRoot "UnityRuntime"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$env:PYTHONIOENCODING = "utf-8"
if (!(Test-Path -LiteralPath (Join-Path $engineDir "python313.dll"))) {
    $pointer = Join-Path $PSScriptRoot "local-runtime.txt"
    if (Test-Path -LiteralPath $pointer) {
        $other = (Get-Content -LiteralPath $pointer -Raw -Encoding UTF8).Trim()
        if (Test-Path -LiteralPath (Join-Path $other "python313.dll")) { $engineDir = $other }
    }
}
if (!(Test-Path -LiteralPath (Join-Path $engineDir "python313.dll"))) {
    $venv = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
    if (!(Test-Path -LiteralPath $venv)) {
        throw "请先运行 Setup.cmd 安装 Python 依赖。"
    }
    & $venv (Join-Path $PSScriptRoot "src\game_effect.py") @Arguments
    exit $LASTEXITCODE
}
$env:PYTHONHOME = $engineDir
$env:PYTHONPATH = "$engineDir;$engineDir\python313.zip"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PATH = "$engineDir;$env:PATH"
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class EffectPython {
 [DllImport("kernel32", CharSet=CharSet.Unicode, SetLastError=true)] public static extern IntPtr LoadLibrary(string file);
 [DllImport("python313", CallingConvention=CallingConvention.Cdecl)] public static extern int Py_Main(int argc, IntPtr argv);
}
"@
if ([EffectPython]::LoadLibrary((Join-Path $engineDir "python313.dll")) -eq [IntPtr]::Zero) {throw "Local UnityPy runtime unavailable"}
$argvList = @((Join-Path $engineDir 'python.exe'),'-B','-S',(Join-Path $PSScriptRoot 'src\game_effect.py')) + $Arguments
$pointers = foreach($value in $argvList){[Runtime.InteropServices.Marshal]::StringToHGlobalUni($value)}
$argvPtr = [Runtime.InteropServices.Marshal]::AllocHGlobal([IntPtr]::Size * ($pointers.Count+1))
for($i=0;$i -lt $pointers.Count;$i++){[Runtime.InteropServices.Marshal]::WriteIntPtr($argvPtr,$i*[IntPtr]::Size,$pointers[$i])}
[Runtime.InteropServices.Marshal]::WriteIntPtr($argvPtr,$pointers.Count*[IntPtr]::Size,[IntPtr]::Zero)
exit [EffectPython]::Py_Main($pointers.Count,$argvPtr)


