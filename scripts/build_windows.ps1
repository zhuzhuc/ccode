<#
.SYNOPSIS
  Build and package the native Windows client for ccode.

.DESCRIPTION
  Mirrors scripts/build_macos.sh: compiles win/ (Rust + Edge WebView2), embeds
  the app icon/manifest, bundles the current Python backend and content
  fingerprint (build-id.txt) into build/windows/ccode/, and verifies the output.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
  powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Zip
#>
[CmdletBinding()]
param(
    [ValidateSet("Release", "Debug")]
    [string]$Configuration = "Release",
    [switch]$Zip,
    [switch]$BundlePython,
    [switch]$BundleCli,
    [switch]$Installer,
    [switch]$SkipSmoke,
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$WinDir = Join-Path $Root "win"
$OutDir = Join-Path $Root "build\windows\ccode"
$ServerDir = Join-Path $OutDir "server"
$SrcCode = Join-Path $Root "src\ccode"
$IconPng = Join-Path $Root "mac\Resources\AppIcon-1024.png"
$IconIco = Join-Path $WinDir "Resources\AppIcon.ico"
$ReqSrc = Join-Path $WinDir "Resources\requirements.txt"

function Resolve-Python {
    $candidates = @(
        (Join-Path $Root ".venv\Scripts\python.exe"),
        (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    throw "Python 3 not found. Please install Python 3.10+ or create .venv first."
}

$PythonExe = Resolve-Python

# 1. Ensure multi-resolution Windows .ico is up to date.
if (!(Test-Path $IconIco) -or ((Test-Path $IconPng) -and (Get-Item $IconPng).LastWriteTimeUtc -gt (Get-Item $IconIco).LastWriteTimeUtc)) {
    Write-Host "[1/5] Generating Windows app icon..."
    & $PythonExe (Join-Path $WinDir "scripts\make_ico.py") $IconPng $IconIco
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate AppIcon.ico" }
} else {
    Write-Host "[1/5] Using existing win\Resources\AppIcon.ico"
}

# 2. Build native Windows client executable.
Write-Host "[2/5] Building ccode.exe ($Configuration)..."
$profileDir = if ($Configuration -eq "Release") { "release" } else { "debug" }
Push-Location $WinDir
try {
    $cargoArgs = @("build")
    if ($Configuration -eq "Release") { $cargoArgs += "--release" }
    & cargo @cargoArgs
    if ($LASTEXITCODE -ne 0) { throw "cargo build failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

$BuiltExe = Join-Path $WinDir "target\$profileDir\ccode.exe"
if (!(Test-Path $BuiltExe)) {
    throw "Built executable not found: $BuiltExe"
}

# 3. Assemble self-contained build/windows/ccode directory.
Write-Host "[3/5] Staging build\windows\ccode..."
$DestExe = Join-Path $OutDir "ccode.exe"
$ExeLocked = $false
if (Test-Path $DestExe) {
    try {
        $fs = [System.IO.File]::Open($DestExe, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        $fs.Close()
    } catch {
        $ExeLocked = $true
    }
}
if ($ExeLocked) {
    Write-Warning "build\windows\ccode\ccode.exe is currently running; refreshing server/ bundle in place without removing ccode.exe."
    if (Test-Path $ServerDir) {
        Remove-Item -Recurse -Force $ServerDir
    }
    New-Item -ItemType Directory -Force -Path $ServerDir | Out-Null
} else {
    if (Test-Path $OutDir) {
        Remove-Item -Recurse -Force $OutDir
    }
    New-Item -ItemType Directory -Force -Path $ServerDir | Out-Null
    Copy-Item $BuiltExe $DestExe
}

# WebView2Loader.x64.dll is embedded directly into ccode.exe via win/src/webview2_shim.rs,
# eliminating the external WebView2Loader.dll runtime dependency.
Write-Host "      WebView2Loader embedded in ccode.exe (zero external DLL dependency)"

# Bundle any non-system MinGW runtime DLLs if linked dynamically.
$objdump = Get-Command objdump -ErrorAction SilentlyContinue
if ($objdump) {
    $imports = & $objdump.Source -p (Join-Path $OutDir "ccode.exe") |
        Select-String -Pattern "DLL Name:\s+(\S+)" |
        ForEach-Object { $_.Matches[0].Groups[1].Value }
    $mingwBin = Split-Path -Parent $objdump.Source
    foreach ($dll in $imports) {
        if ($dll -match '^(libgcc|libwinpthread|libstdc\+\+)') {
            $candidate = Join-Path $mingwBin $dll
            if (Test-Path $candidate) {
                Copy-Item $candidate (Join-Path $OutDir $dll)
                Write-Host "      Bundled MinGW runtime $dll"
            }
        }
    }
}

# 4. Bundle Python backend + requirements + build-id.txt.
Write-Host "[4/5] Bundling Python backend..."
$DstCode = Join-Path $ServerDir "ccode"
New-Item -ItemType Directory -Force -Path $DstCode | Out-Null

# Clean copy excluding __pycache__ and *.pyc
Get-ChildItem -Path $SrcCode -Recurse -File | Where-Object {
    $_.FullName -notmatch '\\__pycache__\\' -and $_.Extension -ne '.pyc' -and $_.Extension -ne '.pyo'
} | ForEach-Object {
    $rel = $_.FullName.Substring($SrcCode.Length).TrimStart('\')
    $dest = Join-Path $DstCode $rel
    $destParent = Split-Path -Parent $dest
    if (!(Test-Path $destParent)) {
        New-Item -ItemType Directory -Force -Path $destParent | Out-Null
    }
    Copy-Item $_.FullName $dest
}

Copy-Item $ReqSrc (Join-Path $ServerDir "requirements.txt")
$AgyBinary = $env:CCODE_AGY_BINARY
if (-not $AgyBinary -and $BundleCli) {
    $agyCandidates = @(
        (Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"),
        (Join-Path $env:USERPROFILE ".local\bin\agy.exe"),
        (Get-Command agy.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
    )
    $AgyBinary = $agyCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if ($AgyBinary) {
    $AgyDir = Join-Path $ServerDir "bin"
    New-Item -ItemType Directory -Force -Path $AgyDir | Out-Null
    Copy-Item -LiteralPath $AgyBinary -Destination (Join-Path $AgyDir "agy.exe") -Force
    & (Join-Path $AgyDir "agy.exe") --version
    if ($LASTEXITCODE -ne 0) { throw "Bundled Agy CLI cannot start" }
    Write-Host "      Bundled Antigravity CLI -> server\bin\agy.exe"
}
$CodexBinary = $env:CCODE_CODEX_BINARY
if (-not $CodexBinary -and $BundleCli) {
    # Prefer the official desktop CLI over an older npm copy.
    $codexCandidates = @(Get-Command codex.exe -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -like "*\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe" } |
        Select-Object -ExpandProperty Source)
    $npmPkg = Join-Path $env:APPDATA "npm\node_modules\@openai\codex\node_modules"
    if (Test-Path $npmPkg) {
        $codexCandidates += Get-ChildItem -Path $npmPkg -Recurse -Filter "codex.exe" -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty FullName
    }
    $desktopCodex = Join-Path $env:LOCALAPPDATA "OpenAI\Codex\bin"
    if (Test-Path $desktopCodex) {
        $codexCandidates += Get-ChildItem -Path $desktopCodex -Recurse -Filter "codex.exe" -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTimeUtc -Descending |
            Select-Object -ExpandProperty FullName
    }
    $codexCandidates += @(
        (Join-Path $env:USERPROFILE ".local\bin\codex.exe"),
        (Get-Command codex.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
    )
    $CodexBinary = $codexCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if ($CodexBinary) {
    $CodexDir = Join-Path $ServerDir "bin"
    New-Item -ItemType Directory -Force -Path $CodexDir | Out-Null
    Copy-Item -LiteralPath $CodexBinary -Destination (Join-Path $CodexDir "codex.exe") -Force
    & (Join-Path $CodexDir "codex.exe") --version
    if ($LASTEXITCODE -ne 0) { throw "Bundled Codex CLI cannot start" }
    Write-Host "      Bundled Codex CLI -> server\bin\codex.exe"
}

# Slim staged static CSS (comments & redundant whitespace) for faster WebView2 cold parse
$cssSlimmer = Join-Path $WinDir "scripts\slim_static_css.py"
if (Test-Path $cssSlimmer) {
    $cssReport = & $PythonExe $cssSlimmer (Join-Path $DstCode "static")
    if ($LASTEXITCODE -eq 0 -and $cssReport) {
        Write-Host "      $cssReport"
    }
}

# Include zero-dependency per-user Windows installer script inside staged output & ZIP
Copy-Item $IconIco (Join-Path $OutDir "ccode.ico") -Force
$psInstaller = Join-Path $WinDir "installer\Install-ccode.ps1"
if (Test-Path $psInstaller) {
    Copy-Item $psInstaller (Join-Path $OutDir "Install-ccode.ps1") -Force
}

$prevPyPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = $ServerDir
    $buildId = (& $PythonExe -c "from ccode.build_info import BUILD_ID; print(BUILD_ID)").Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($buildId)) {
        throw "Failed to compute BUILD_ID from bundled backend."
    }
    [System.IO.File]::WriteAllText((Join-Path $ServerDir "build-id.txt"), "$buildId`n", [System.Text.UTF8Encoding]::new($false))
    Write-Host "      Backend build_id: $buildId"
} finally {
    $env:PYTHONPATH = $prevPyPath
}

if ($BundlePython) {
    Write-Host "[4b/5] Bundling standalone Python runtime..."
    $PyOutDir = Join-Path $OutDir "python"
    if (Test-Path $PyOutDir) { Remove-Item -Recurse -Force $PyOutDir }
    $basePrefix = (& $PythonExe -c "import sys; print(sys.base_prefix)").Trim()
    if (!(Test-Path $basePrefix)) { throw "Python base_prefix not found: $basePrefix" }
    New-Item -ItemType Directory -Force -Path $PyOutDir | Out-Null
    foreach ($item in @("python.exe", "pythonw.exe", "vcruntime140.dll", "vcruntime140_1.dll", "python3.dll", "DLLs")) {
        $srcItem = Join-Path $basePrefix $item
        if (Test-Path $srcItem) {
            Copy-Item -Path $srcItem -Destination (Join-Path $PyOutDir $item) -Recurse -Force
        }
    }
    Get-ChildItem -Path $basePrefix -Filter "python3*.dll" -File | ForEach-Object {
        Copy-Item -Path $_.FullName -Destination (Join-Path $PyOutDir $_.Name) -Force
    }
    # Copy clean stdlib only (exclude base site-packages & dev/GUI suites)
    $dstLib = Join-Path $PyOutDir "Lib"
    New-Item -ItemType Directory -Force -Path $dstLib | Out-Null
    $skipLibTop = @("site-packages", "test", "tkinter", "idlelib", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "__pycache__")
    Get-ChildItem -Path (Join-Path $basePrefix "Lib") | Where-Object { $skipLibTop -notcontains $_.Name } | ForEach-Object {
        Copy-Item -Path $_.FullName -Destination (Join-Path $dstLib $_.Name) -Recurse -Force
    }

    # Copy ONLY the exact transitive dependency closure of win\Resources\requirements.txt
    # from the active environment (offline, never pulls unrelated dev packages like frida/pytest).
    $dstSite = Join-Path $dstLib "site-packages"
    New-Item -ItemType Directory -Force -Path $dstSite | Out-Null
    $depSummary = & $PythonExe (Join-Path $WinDir "scripts\bundle_python_deps.py") $ReqSrc $dstSite
    if ($LASTEXITCODE -ne 0) { throw "Failed to resolve/copy Python runtime dependencies." }
    Write-Host "      $depSummary"

    # Strip remaining test suites, Tcl/Tk DLLs, and caches to keep size lean
    $pruneDirs = @(
        "Lib\unittest\test",
        "Lib\distutils\tests",
        "Lib\ctypes\test",
        "Lib\sqlite3\test",
        "tcl"
    )
    foreach ($relDir in $pruneDirs) {
        $targetDir = Join-Path $PyOutDir $relDir
        if (Test-Path $targetDir) {
            Remove-Item -Recurse -Force $targetDir -ErrorAction SilentlyContinue
        }
    }
    $pruneDllPatterns = @("_tkinter.pyd", "tcl*.dll", "tk*.dll", "tix*.dll")
    $dllDir = Join-Path $PyOutDir "DLLs"
    if (Test-Path $dllDir) {
        foreach ($pat in $pruneDllPatterns) {
            Get-ChildItem -Path $dllDir -Filter $pat -File -ErrorAction SilentlyContinue |
                Remove-Item -Force -ErrorAction SilentlyContinue
        }
    }
    Get-ChildItem -Path $PyOutDir -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $PyOutDir -Recurse -File -Include "*.pyc", "*.pyo", "*.pdb" -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
    # Verify the shipped interpreter in isolation before enabling the startup shortcut.
    & (Join-Path $PyOutDir "python.exe") -I -B -c "import fastapi, uvicorn, httpx, pydantic, multipart, pymupdf, openpyxl, docx, pptx, xlrd"
    if ($LASTEXITCODE -ne 0) { throw "Bundled Python failed the runtime and Office import check." }
    [System.IO.File]::WriteAllText((Join-Path $PyOutDir ".ccode-bundled"), "office-v1`n", [System.Text.UTF8Encoding]::new($false))
    $pySizeMB = [math]::Round(((Get-ChildItem -Path $PyOutDir -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum) / 1MB, 1)
    Write-Host "      Bundled standalone Python into $PyOutDir (${pySizeMB} MB after slimming)"
}

# 5. Verify startup window & optional ZIP packaging.
if (-not $SkipSmoke) {
    Write-Host "[5/5] Verifying native startup window..."
    $smokeExe = $DestExe
    $tempSmokeExe = $null
    if ($ExeLocked) {
        $tempSmokeExe = Join-Path $OutDir "ccode.smoke.exe"
        Copy-Item $BuiltExe $tempSmokeExe -Force
        $smokeExe = $tempSmokeExe
    }
    try {
        $proc = Start-Process -FilePath $smokeExe -ArgumentList "--check-startup-window" -PassThru
        $exited = $proc.WaitForExit(15000)
        if (-not $exited) {
            $proc.Kill()
            throw "Startup window smoke check timed out after 15s."
        }
        if ($proc.ExitCode -ne 0) {
            throw "Startup window smoke check failed with exit code $($proc.ExitCode)."
        }
        Write-Host "      Startup window verified (exit 0)."
    } finally {
        if ($tempSmokeExe -and (Test-Path $tempSmokeExe)) {
            Remove-Item -Force $tempSmokeExe -ErrorAction SilentlyContinue
        }
    }
} else {
    Write-Host "[5/5] Skipping startup smoke check (-SkipSmoke)."
}

if ($Zip) {
    $ProgressPreference = "SilentlyContinue"
    $zipPath = Join-Path $Root "build\windows\ccode-windows-x64.zip"
    if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
    Compress-Archive -Path (Join-Path $OutDir "*") -DestinationPath $zipPath -CompressionLevel Optimal
    Write-Host "Packaged portable archive: $zipPath"
}

if ($Installer) {
    $iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    $issPath = Join-Path $WinDir "installer\ccode.iss"
    if ($iscc -and (Test-Path $issPath)) {
        $resolvedVersion = $Version
        if ([string]::IsNullOrWhiteSpace($resolvedVersion) -and $env:TAG) {
            $resolvedVersion = ($env:TAG -replace '^v', '')
        }
        if ([string]::IsNullOrWhiteSpace($resolvedVersion)) {
            $resolvedVersion = (Get-Item -LiteralPath $DestExe).VersionInfo.ProductVersion
        }
        Write-Host "Building Inno Setup installer (version $resolvedVersion)..."
        & $iscc.Source "/DMyAppVersion=$resolvedVersion" $issPath
        if ($LASTEXITCODE -ne 0) { throw "ISCC.exe failed with exit code $LASTEXITCODE" }
    } else {
        Write-Warning "ISCC.exe (Inno Setup) not installed; use scripts\install_windows.ps1 for native zero-dependency Windows installation."
    }
}

$exeSizeMB = [math]::Round((Get-Item (Join-Path $OutDir "ccode.exe")).Length / 1MB, 2)
Write-Host ""
Write-Host "Built $OutDir ($Configuration, ccode.exe = ${exeSizeMB} MB)"
