param()
$ErrorActionPreference = "Stop"
$dist = Join-Path $PSScriptRoot "dist"
$runtime = Join-Path $dist "runtime"
dotnet publish (Join-Path $PSScriptRoot "Gui/Universal Mosaic Remover.csproj") -c Release -o $dist -p:DebugType=None
if ($LASTEXITCODE) { exit $LASTEXITCODE }
dotnet publish (Join-Path $PSScriptRoot "IoStore/UnrealEffectTool.csproj") -c Release -o (Join-Path $runtime "backend/IoStore") -p:DebugType=None
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "src") -Destination $runtime -Recurse -Force
foreach ($name in "RunLocal.ps1","Setup.cmd","requirements.txt") {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $runtime -Force
}
