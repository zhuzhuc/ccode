; Inno Setup script for ccode Windows x64 Desktop Installer
; Build with: ISCC.exe /DMyAppVersion=0.1.0-beta.3 win\installer\ccode.iss (after running scripts\build_windows.ps1)

#define MyAppName "ccode"
#ifndef MyAppVersion
  #define MyAppVersion GetFileVersion("..\..\build\windows\ccode\ccode.exe")
#endif
#define MyAppPublisher "ccode"
#define MyAppExeName "ccode.exe"

[Setup]
AppId={{8E9B7D61-3F52-4A44-9E7C-CC0DE0001000}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
UsePreviousAppDir=yes
DirExistsWarning=no
AllowNoIcons=yes
PrivilegesRequired=lowest
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll
RestartApplications=no
OutputDir=..\..\build\windows
OutputBaseFilename=ccode-Setup-x64
SetupIconFile=..\Resources\AppIcon.ico
UninstallDisplayIcon={app}\ccode.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; GroupDescription: "附加任务:"

[InstallDelete]
; Clean out previous program files & runtime caches (__pycache__) before installing the new version.
; User conversations and settings live in %LOCALAPPDATA%\ccode (and %LOCALAPPDATA%\CyberFox) and are preserved.
Type: filesandordirs; Name: "{app}\server"
Type: filesandordirs; Name: "{app}\python"
Type: files; Name: "{app}\ccode.exe"
Type: files; Name: "{app}\WebView2Loader.dll"
Type: files; Name: "{app}\Install-ccode.ps1"
Type: files; Name: "{app}\install_windows.ps1"

[Files]
Source: "..\..\build\windows\ccode\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\ccode.ico"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"; IconFilename: "{app}\ccode.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; IconFilename: "{app}\ccode.ico"

[UninstallDelete]
; Remove runtime-generated caches (__pycache__, *.pyc, etc.) so the install directory is removed cleanly on uninstall.
Type: filesandordirs; Name: "{app}\server"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
procedure StopRunningApp(const AppDir: String);
var
  ResultCode: Integer;
  CleanDir: String;
  EscapedDir: String;
  PsCmd: String;
begin
  CleanDir := RemoveBackslashUnlessRoot(AppDir);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM ccode.exe /T', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  if CleanDir <> '' then
  begin
    EscapedDir := CleanDir + '\';
    StringChangeEx(EscapedDir, '''', '''''', True);
    PsCmd := '-NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith(''' + EscapedDir + ''', ''OrdinalIgnoreCase'') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"';
    Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), PsCmd, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
  Sleep(350);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningApp(ExpandConstant('{app}'));
  // Remove legacy PowerShell installer uninstall registration so Windows Apps & Features does not show duplicates.
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\ccode');
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    StopRunningApp(ExpandConstant('{app}'));
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'ccode');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Directory\shell\ccode');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Directory\Background\shell\ccode');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\ccode');
  end;
end;
