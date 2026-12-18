<#
.SYNOPSIS
  Zero-dependency per-user Windows installer & uninstaller for ccode.

.DESCRIPTION
  Installs ccode into %LOCALAPPDATA%\Programs\ccode without admin elevation,
  creates Start Menu and Desktop shortcuts, and registers an entry in
  Windows "Apps & Features" (HKCU Uninstall).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File Install-ccode.ps1
  powershell -ExecutionPolicy Bypass -File Install-ccode.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [switch]$Uninstall,
    [switch]$NoDesktopShortcut
)

$ErrorActionPreference = "Stop"
$AppName = "ccode"
$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\$AppName"
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\$AppName"
$DesktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "$AppName.lnk"
$RegKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$AppName"

function New-Shortcut($LinkPath, $TargetPath, $Arguments, $WorkDir, $IconPath, $Description) {
    $shell = New-Object -ComObject WScript.Shell
    $sc = $shell.CreateShortcut($LinkPath)
    $sc.TargetPath = $TargetPath
    if ($Arguments) { $sc.Arguments = $Arguments }
    if ($WorkDir) { $sc.WorkingDirectory = $WorkDir }
    if ($IconPath) { $sc.IconLocation = $IconPath }
    if ($Description) { $sc.Description = $Description }
    $sc.Save()
}

function Stop-InstalledApp($TargetDir) {
    $prefix = $TargetDir.TrimEnd('\') + '\'
    Get-Process ccode -ErrorAction SilentlyContinue | Where-Object {
        -not $_.Path -or $_.Path.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
    } | Stop-Process -Force -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
    } | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 350
}

if ($Uninstall) {
    Write-Host "正在卸载 $AppName..."
    Stop-InstalledApp $InstallDir
    if (Test-Path $DesktopLnk) { Remove-Item -Force $DesktopLnk -ErrorAction SilentlyContinue }
    if (Test-Path $StartMenuDir) { Remove-Item -Recurse -Force $StartMenuDir -ErrorAction SilentlyContinue }
    if (Test-Path $RegKey) { Remove-Item -Recurse -Force $RegKey -ErrorAction SilentlyContinue }
    Remove-Item -Path "HKCU:\Software\Classes\Directory\shell\ccode" -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -Path "HKCU:\Software\Classes\Directory\Background\shell\ccode" -Recurse -Force -ErrorAction SilentlyContinue
    Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "ccode" -ErrorAction SilentlyContinue
    if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue }
    Write-Host "已完整卸载 $AppName（用户对话数据保留在 %LOCALAPPDATA%\ccode）。"
    exit 0
}

$SourceDir = $PSScriptRoot
$SourceExe = Join-Path $SourceDir "ccode.exe"
if (!(Test-Path $SourceExe)) {
    throw "未在当前目录找到 ccode.exe：$SourceDir"
}

$AppVersion = (Get-Item -LiteralPath $SourceExe).VersionInfo.ProductVersion
Write-Host "正在安装 $AppName $AppVersion 到 $InstallDir..."
Stop-InstalledApp $InstallDir

if (Test-Path $InstallDir) {
    Remove-Item -Recurse -Force $InstallDir
}
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Get-ChildItem -Path $SourceDir -Force | ForEach-Object {
    $dest = Join-Path $InstallDir $_.Name
    Copy-Item -Path $_.FullName -Destination $dest -Recurse -Force
}

$InstalledExe = Join-Path $InstallDir "ccode.exe"
$IconFile = Join-Path $InstallDir "ccode.ico"
$DisplayIcon = if (Test-Path -LiteralPath $IconFile) { "$IconFile,0" } else { "$InstalledExe,0" }
$InstalledScript = Join-Path $InstallDir "Install-ccode.ps1"

New-Item -ItemType Directory -Force -Path $StartMenuDir | Out-Null
New-Shortcut (Join-Path $StartMenuDir "$AppName.lnk") $InstalledExe "" $InstallDir $DisplayIcon "ccode Windows 原生桌面客户端"
New-Shortcut (Join-Path $StartMenuDir "卸载 $AppName.lnk") "powershell.exe" "-ExecutionPolicy Bypass -File `"$InstalledScript`" -Uninstall" $InstallDir $DisplayIcon "卸载 $AppName"

if (-not $NoDesktopShortcut) {
    New-Shortcut $DesktopLnk $InstalledExe "" $InstallDir $DisplayIcon "ccode Windows 原生桌面客户端"
}

$sizeKB = [math]::Round(((Get-ChildItem -Path $InstallDir -Recurse -File | Measure-Object -Property Length -Sum).Sum) / 1KB)
New-Item -Path $RegKey -Force | Out-Null
Set-ItemProperty -Path $RegKey -Name "DisplayName" -Value $AppName
Set-ItemProperty -Path $RegKey -Name "DisplayVersion" -Value $AppVersion
Set-ItemProperty -Path $RegKey -Name "Publisher" -Value $AppName
Set-ItemProperty -Path $RegKey -Name "InstallLocation" -Value $InstallDir
Set-ItemProperty -Path $RegKey -Name "DisplayIcon" -Value $DisplayIcon
Set-ItemProperty -Path $RegKey -Name "EstimatedSize" -Type DWord -Value $sizeKB
Set-ItemProperty -Path $RegKey -Name "NoModify" -Type DWord -Value 1
Set-ItemProperty -Path $RegKey -Name "NoRepair" -Type DWord -Value 1
Set-ItemProperty -Path $RegKey -Name "UninstallString" -Value "powershell.exe -ExecutionPolicy Bypass -File `"$InstalledScript`" -Uninstall"

Write-Host "安装完成！已创建开始菜单与桌面快捷方式，并注册 Windows 应用卸载入口。"
