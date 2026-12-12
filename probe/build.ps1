param(
    [string]$GameDir = "D:\Games\SunlessSkies_test",
    [switch]$Install
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$vendor = Join-Path $here "vendor"
$harmony = Join-Path $vendor "harmony\pkg\lib\net472\0Harmony.dll"
$doorstop = Join-Path $vendor "bepinex"
$managed = Join-Path $GameDir "Sunless Skies_Data\Managed"

if (-not (Test-Path $harmony)) {
    throw "Standalone Harmony not found at $harmony. Extract Lib.Harmony 2.4.3 to probe\vendor\harmony\pkg first."
}
if (-not (Test-Path (Join-Path $doorstop "winhttp.dll"))) {
    throw "Doorstop files not found at $doorstop. Extract BepInEx 5.4.23.6 x64 to probe\vendor\bepinex first."
}
if (-not (Test-Path (Join-Path $managed "Unity.TextMeshPro.dll"))) {
    throw "Game managed DLLs not found at $managed"
}

& dotnet build (Join-Path $here "loader\ProbeLoader.csproj") -c Release `
    -p:HarmonyDir="$(Split-Path -Parent $harmony)" -p:ManagedDir="$managed"
if ($LASTEXITCODE -ne 0) {
    throw "dotnet build failed"
}

$dll = Join-Path $here "loader\bin\ProbeLoader.dll"
if (-not (Test-Path $dll)) {
    throw "loader DLL not found at $dll"
}

if ($Install) {
    Copy-Item (Join-Path $doorstop "winhttp.dll") $GameDir -Force
    Copy-Item (Join-Path $doorstop ".doorstop_version") $GameDir -Force

    $probe = Join-Path $GameDir "probe"
    New-Item -ItemType Directory -Force -Path (Join-Path $probe "lib") | Out-Null
    Copy-Item $dll $probe -Force
    Copy-Item $harmony (Join-Path $probe "lib\0Harmony.dll") -Force

    $config = @"
[General]
enabled = true
target_assembly=probe\ProbeLoader.dll
redirect_output_log = false

[UnityMono]
dll_search_path_override=probe;probe\lib;Sunless Skies_Data\Managed
debug_enabled = false
debug_address = 127.0.0.1:10000
debug_suspend = false
"@
    Set-Content -Path (Join-Path $GameDir "doorstop_config.ini") -Value $config -Encoding ASCII

    # Remove the broken BepInEx attempt; the Doorstop loader replaces it.
    if (Test-Path (Join-Path $GameDir "BepInEx")) {
        Remove-Item (Join-Path $GameDir "BepInEx") -Recurse -Force
    }

    Write-Host "Installed the Doorstop probe loader into $GameDir"
}

Write-Host "Built $dll"
