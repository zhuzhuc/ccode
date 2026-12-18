<#
.SYNOPSIS
    Native zero-dependency Windows installer / uninstaller for ccode.
    Installs build\windows\ccode to %LOCALAPPDATA%\Programs\ccode, creates
    Start Menu & Desktop shortcuts, and registers a Windows Apps & Features
    uninstall entry.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
    powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$SourceDir = "",
    [string]$InstallDir = "",
    [switch]$NoDesktopShortcut,
    [switch]$RegisterContextMenu,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($SourceDir)) {
    $SourceDir = Join-Path $Root "build\windows\ccode"
}
if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    $InstallDir = Join-Path $env:LOCALAPPDATA "Programs\ccode"
}

$StartMenuLink = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\ccode.lnk"
$DesktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "ccode.lnk"
$RegKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ccode"

function Stop-InstalledApp($TargetDir) {
    $prefix = $TargetDir.TrimEnd('\') + '\'
    Get-Process ccode -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
    } | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 350
}

if ($Uninstall) {
    Write-Host "Uninstalling ccode from $InstallDir ..."
    Stop-InstalledApp $InstallDir
    if (Test-Path $StartMenuLink) { Remove-Item -Force $StartMenuLink }
    if (Test-Path $DesktopLink) { Remove-Item -Force $DesktopLink }
    if (Test-Path $RegKey) { Remove-Item -Recurse -Force $RegKey }
    Remove-Item -Path "HKCU:\Software\Classes\Directory\shell\ccode" -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -Path "HKCU:\Software\Classes\Directory\Background\shell\ccode" -Recurse -Force -ErrorAction SilentlyContinue
    Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "ccode" -ErrorAction SilentlyContinue
    if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
    Write-Host "ccode has been uninstalled cleanly."
    exit 0
}

$ExeSrc = Join-Path $SourceDir "ccode.exe"
if (!(Test-Path $ExeSrc)) {
    throw "Source build not found at $ExeSrc. Run scripts\build_windows.ps1 first."
}

Write-Host "[1/3] Installing ccode to $InstallDir ..."
Stop-InstalledApp $InstallDir
if (Test-Path $InstallDir) {
    Remove-Item -Recurse -Force $InstallDir
}
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Path (Join-Path $SourceDir "*") -Destination $InstallDir -Recurse -Force
Copy-Item -Path $PSCommandPath -Destination (Join-Path $InstallDir "install_windows.ps1") -Force

$TargetExe = Join-Path $InstallDir "ccode.exe"
$UninstallScript = Join-Path $InstallDir "install_windows.ps1"

Write-Host "[2/3] Creating Windows Start Menu & Desktop shortcuts..."
$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($StartMenuLink)
$sc.TargetPath = $TargetExe
$sc.WorkingDirectory = $InstallDir
$sc.IconLocation = "$TargetExe,0"
$sc.Description = "ccode — Windows 智能工作区"
$sc.Save()

if (-not $NoDesktopShortcut) {
    $dc = $wsh.CreateShortcut($DesktopLink)
    $dc.TargetPath = $TargetExe
    $dc.WorkingDirectory = $InstallDir
    $dc.IconLocation = "$TargetExe,0"
    $dc.Description = "ccode — Windows 智能工作区"
    $dc.Save()
}

Write-Host "[3/3] Registering Windows Apps & Features uninstall entry..."
New-Item -Path $RegKey -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "DisplayName" -Value "ccode" -PropertyType String -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "DisplayVersion" -Value (Get-Item -LiteralPath $ExeSrc).VersionInfo.ProductVersion -PropertyType String -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "Publisher" -Value "ccode" -PropertyType String -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "DisplayIcon" -Value $TargetExe -PropertyType String -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "InstallLocation" -Value $InstallDir -PropertyType String -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "UninstallString" -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$UninstallScript`" -Uninstall -InstallDir `"$InstallDir`"" -PropertyType String -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "NoModify" -Value 1 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $RegKey -Name "NoRepair" -Value 1 -PropertyType DWord -Force | Out-Null

if ($RegisterContextMenu) {
    $dirKey = "HKCU:\Software\Classes\Directory\shell\ccode"
    $bgKey = "HKCU:\Software\Classes\Directory\Background\shell\ccode"
    New-Item -Path "$dirKey\command" -Force | Out-Null
    Set-ItemProperty -Path $dirKey -Name "(Default)" -Value "使用 ccode 打开"
    Set-ItemProperty -Path $dirKey -Name "Icon" -Value "`"$TargetExe`",0"
    Set-ItemProperty -Path "$dirKey\command" -Name "(Default)" -Value "`"$TargetExe`" `"%1`""
    New-Item -Path "$bgKey\command" -Force | Out-Null
    Set-ItemProperty -Path $bgKey -Name "(Default)" -Value "在此处打开 ccode"
    Set-ItemProperty -Path $bgKey -Name "Icon" -Value "`"$TargetExe`",0"
    Set-ItemProperty -Path "$bgKey\command" -Name "(Default)" -Value "`"$TargetExe`" `"%V`""
    Write-Host "Registered Explorer right-click menu."
}

Write-Host ""
Write-Host "Installed ccode successfully to: $TargetExe"
