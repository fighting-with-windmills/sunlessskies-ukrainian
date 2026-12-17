#Requires -Version 5.1
<#
.SYNOPSIS
    Build the self-contained Sunless Skies Ukrainian installer archive.

.DESCRIPTION
    Downloads the CPython embeddable distribution, installs the pinned runtime
    dependencies into it, copies the app and translation, and produces a ZIP in
    dist/ plus a .sha256 file. No original game files are included.

.EXAMPLE
    pwsh build/build-installer.ps1 -Version v0.1.0
#>
param(
    [string]$Version = "",
    [string]$PythonVersion = "3.12.10",
    [string]$HostPython = "",
    [switch]$SkipRuntime,
    [switch]$NoZip
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$BuildDir = $PSScriptRoot
$RepoRoot = Split-Path -Parent $BuildDir
$DistRoot = Join-Path $RepoRoot "dist"
$AppName = "SunlessSkiesUkrainian"
$Stage = Join-Path $DistRoot $AppName
$Cache = Join-Path $DistRoot ".cache"

function Write-Step([string]$Text) {
    Write-Host ""
    Write-Host "==> $Text" -ForegroundColor Cyan
}

function Resolve-HostPython {
    if ($HostPython) {
        return @{ Exe = $HostPython; Args = @() }
    }
    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($command) {
        return @{ Exe = $command.Source; Args = @() }
    }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        return @{ Exe = $py.Source; Args = @("-3") }
    }
    throw "Python not found. Pass -HostPython <path to python.exe>."
}

if (-not $Version) {
    $git = Get-Command git -ErrorAction SilentlyContinue
    if ($git) {
        try {
            $Version = (& git -C $RepoRoot describe --tags --always --dirty 2>$null | Select-Object -First 1)
        } catch {
            $Version = ""
        }
    }
    if (-not $Version) {
        $Version = "dev-" + (Get-Date -Format "yyyyMMdd")
    }
}
$Version = $Version.Trim()

Write-Step "Preparing $AppName $Version"
if (Test-Path $Stage) {
    Remove-Item $Stage -Recurse -Force
}
New-Item -ItemType Directory -Path $Stage -Force | Out-Null
New-Item -ItemType Directory -Path $Cache -Force | Out-Null

# ---------------------------------------------------------------------------
# Runtime

$RuntimeDir = Join-Path $Stage "runtime"
if ($SkipRuntime) {
    Write-Step "Skipping runtime (app-only build)"
    New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null
} else {
    Write-Step "Python $PythonVersion (embeddable, win64)"
    $zipName = "python-$PythonVersion-embed-amd64.zip"
    $zipPath = Join-Path $Cache $zipName
    if (-not (Test-Path $zipPath)) {
        $url = "https://www.python.org/ftp/python/$PythonVersion/$zipName"
        Write-Host "Downloading $url"
        Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
    }
    Expand-Archive -Path $zipPath -DestinationPath $RuntimeDir -Force

    $parts = $PythonVersion.Split(".")
    $pyTag = "python" + $parts[0] + $parts[1]
    $pth = Get-ChildItem -Path $RuntimeDir -Filter "python*._pth" | Select-Object -First 1
    if (-not $pth) {
        throw "python*._pth not found in the embeddable distribution."
    }
    $pthLines = @(
        "$pyTag.zip",
        ".",
        "Lib\site-packages"
    )
    Set-Content -Path $pth.FullName -Value $pthLines -Encoding ASCII

    $runtimePython = Join-Path $RuntimeDir "python.exe"
    if (-not (Test-Path $runtimePython)) {
        throw "python.exe not found in the embeddable distribution."
    }

    $site = Join-Path $RuntimeDir "Lib\site-packages"
    New-Item -ItemType Directory -Path $site -Force | Out-Null

    $host_ = Resolve-HostPython
    $majorMinor = "$($parts[0]).$($parts[1])"
    $lockFile = Join-Path $RepoRoot "installer\requirements.lock.txt"
    $lock = Get-Content $lockFile | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("#") } | ForEach-Object { $_.Trim() }

    Write-Step "Installing pinned runtime wheels"
    & $host_.Exe @($host_.Args) -m pip install --quiet --disable-pip-version-check `
        --target $site --only-binary=:all: --python-version $majorMinor `
        --platform win_amd64 --no-deps @lock
    if ($LASTEXITCODE -ne 0) {
        throw "pip failed to install the runtime dependencies."
    }

    Write-Step "Installing tpk_ar (pure Python)"
    & $host_.Exe @($host_.Args) -m pip install --quiet --disable-pip-version-check `
        --target $site --no-deps "tpk_ar==0.2.4"
    if ($LASTEXITCODE -ne 0) {
        throw "pip failed to install tpk_ar."
    }

    Write-Step "Checking the bundled runtime"
    & $runtimePython -c "import UnityPy, TypeTreeGeneratorAPI; print('UnityPy', UnityPy.__version__)"
    if ($LASTEXITCODE -ne 0) {
        throw "The bundled Python cannot import its dependencies."
    }
}

# ---------------------------------------------------------------------------
# Application

Write-Step "Copying the application"
$app = Join-Path $Stage "app"
New-Item -ItemType Directory -Path $app -Force | Out-Null
Copy-Item -Path (Join-Path $RepoRoot "installer") -Destination $app -Recurse
Copy-Item -Path (Join-Path $RepoRoot "tools") -Destination $app -Recurse
Copy-Item -Path (Join-Path $RepoRoot "translations") -Destination $app -Recurse

# The patcher reads canonical names from docs/names.tsv for chart region
# literals (Albion/Eleutheria/Blue Kingdom) and logger-output keys from
# docs/code-logger-keys.txt. Keep both in the installed app so packaged builds
# do not silently fall back to English region names or translated logs.
$appDocs = Join-Path $app "docs"
New-Item -ItemType Directory -Path $appDocs -Force | Out-Null
foreach ($docName in @("names.tsv", "code-logger-keys.txt")) {
    $docSource = Join-Path $RepoRoot "docs\$docName"
    if (-not (Test-Path $docSource)) {
        throw "docs/$docName not found; the installer needs it at patch time."
    }
    Copy-Item -Path $docSource -Destination $appDocs
}

$videoSource = Join-Path $RepoRoot "video"
if (Test-Path $videoSource) {
    Copy-Item -Path $videoSource -Destination $app -Recurse
}
Copy-Item -Path (Join-Path $RepoRoot "skies_tool.py") -Destination $app
Copy-Item -Path (Join-Path $RepoRoot "README.md") -Destination $app
Copy-Item -Path (Join-Path $RepoRoot "LICENSE") -Destination $app -ErrorAction SilentlyContinue
Copy-Item -Path (Join-Path $RepoRoot "NOTICE.md") -Destination $app -ErrorAction SilentlyContinue
Copy-Item -Path (Join-Path $RepoRoot "LICENSE-TRANSLATION") -Destination $app -ErrorAction SilentlyContinue

# Also put the license files next to READ-ME.txt so players see them.
foreach ($doc in @("LICENSE", "NOTICE.md", "LICENSE-TRANSLATION")) {
    $source = Join-Path $RepoRoot $doc
    if (Test-Path $source) {
        Copy-Item -Path $source -Destination $Stage
    }
}

$readme = Join-Path $RepoRoot "docs\install-readme.txt"
if (Test-Path $readme) {
    Copy-Item -Path $readme -Destination (Join-Path $Stage "READ-ME.txt")
}

Set-Content -Path (Join-Path $app "VERSION") -Value $Version -Encoding ASCII
Copy-Item -Path (Join-Path $RepoRoot "install.cmd") -Destination $Stage
Copy-Item -Path (Join-Path $RepoRoot "restore.cmd") -Destination $Stage

# cmd.exe mis-parses batch files with LF-only line endings (symptoms: stray
# fragments like "'ist' is not recognized"). Normalise them in the archive.
foreach ($batch in @("install.cmd", "restore.cmd")) {
    $path = Join-Path $Stage $batch
    $text = [System.IO.File]::ReadAllText($path)
    $text = ($text -replace "`r`n", "`n") -replace "`n", "`r`n"
    [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}

Get-ChildItem -Path $Stage -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force

# ---------------------------------------------------------------------------
# Archive

if ($NoZip) {
    Write-Step "Build complete (no archive): $Stage"
    exit 0
}

Write-Step "Creating the ZIP archive"
$zipOut = Join-Path $DistRoot "$AppName-$Version.zip"
if (Test-Path $zipOut) {
    Remove-Item $zipOut -Force
}
Compress-Archive -Path $Stage -DestinationPath $zipOut -CompressionLevel Optimal

$hash = (Get-FileHash -Path $zipOut -Algorithm SHA256).Hash.ToLowerInvariant()
$sizeMb = [math]::Round((Get-Item $zipOut).Length / 1MB, 1)
Set-Content -Path "$zipOut.sha256" -Value "$hash  $(Split-Path -Leaf $zipOut)" -Encoding ASCII

Write-Host ""
Write-Host "Built $zipOut ($sizeMb MB)" -ForegroundColor Green
Write-Host "SHA256 $hash"
