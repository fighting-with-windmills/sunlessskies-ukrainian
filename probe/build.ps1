param(
    [string]$GameDir = "D:\Games\SunlessSkies_t",
    [switch]$Install
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$bep = Join-Path $here "vendor\bepinex\BepInEx\core"
$managed = Join-Path $GameDir "Sunless Skies_Data\Managed"

if (-not (Test-Path $bep)) {
    throw "BepInEx core not found at $bep. Download BepInEx 5.4.23.6 x64 and extract it to probe\vendor\bepinex first."
}
if (-not (Test-Path (Join-Path $managed "Unity.TextMeshPro.dll"))) {
    throw "Game managed DLLs not found at $managed"
}

& dotnet build (Join-Path $here "SunlessSkies.Probe.csproj") -c Release `
    -p:BepInExDir="$bep" -p:ManagedDir="$managed"
if ($LASTEXITCODE -ne 0) {
    throw "dotnet build failed"
}

$dll = Join-Path $here "bin\SunlessSkies.Probe.dll"
if (-not (Test-Path $dll)) {
    throw "plugin DLL not found at $dll"
}

if ($Install) {
    $vendor = Join-Path $here "vendor\bepinex"
    Copy-Item (Join-Path $vendor "*") $GameDir -Recurse -Force
    $plugins = Join-Path $GameDir "BepInEx\plugins"
    New-Item -ItemType Directory -Force -Path $plugins | Out-Null
    Copy-Item $dll $plugins -Force
    Write-Host "Installed BepInEx and the probe into $GameDir"
}

Write-Host "Built $dll"
