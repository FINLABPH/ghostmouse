; Ghost Mouse installer (Inno Setup 6). Built by CI after PyInstaller:
;   iscc /DAppVersion=1.0.42 installer\GhostMouse.iss   ->  GhostMouse-Setup.exe in the repo root
; Per-user install (no admin prompt) into %LOCALAPPDATA%\Programs\Ghost Mouse.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef SourceExe
  #define SourceExe "..\dist\HandMouse.exe"
#endif
#define RunKey "Software\Microsoft\Windows\CurrentVersion\Run"

[Setup]
; Never change AppId: it is how upgrades and the uninstaller find this app.
AppId={{6B1E2C7A-4F3D-4E8B-9C2A-7D5F1A3B9E41}
AppName=Ghost Mouse
AppVersion={#AppVersion}
AppVerName=Ghost Mouse {#AppVersion}
AppPublisher=Ghost Mouse
AppPublisherURL=https://github.com/FINLABPH/ghostmouse
AppSupportURL=https://github.com/FINLABPH/ghostmouse/issues
AppUpdatesURL=https://github.com/FINLABPH/ghostmouse/releases/latest
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Ghost Mouse
VersionInfoDescription=Ghost Mouse Setup
; per-user: {autopf} = %LOCALAPPDATA%\Programs, shortcuts and registry go to the current user
PrivilegesRequired=lowest
DefaultDirName={autopf}\Ghost Mouse
DefaultGroupName=Ghost Mouse
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\HandMouse.exe
UninstallDisplayName=Ghost Mouse
WizardStyle=modern
OutputDir=..
OutputBaseFilename=GhostMouse-Setup
Compression=lzma2
SolidCompression=yes
; the app is closed by KillApp() below; Restart Manager is the fallback if a file is still in use
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "Start Ghost Mouse when I sign in (in the tray)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "{#SourceExe}"; DestDir: "{app}"; DestName: "HandMouse.exe"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Ghost Mouse"; Filename: "{app}\HandMouse.exe"
Name: "{autodesktop}\Ghost Mouse"; Filename: "{app}\HandMouse.exe"; Tasks: desktopicon

[Registry]
; Same value the app writes for "Start when computer starts" (set_autostart in hand_mouse.py),
; so the app's checkbox shows it and can turn it off.
Root: HKCU; Subkey: "{#RunKey}"; ValueType: string; ValueName: "GhostMouse"; ValueData: """{app}\HandMouse.exe"" --minimized"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\HandMouse.exe"; Description: "{cm:LaunchProgram,Ghost Mouse}"; Flags: nowait postinstall skipifsilent

[Code]
// Ghost Mouse keeps running in the tray, which would lock HandMouse.exe. Close it (and the
// child process a PyInstaller one-file app starts, /T) before files are replaced or removed.
procedure KillApp();
var
  Code: Integer;
begin
  if Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM HandMouse.exe', '', SW_HIDE,
          ewWaitUntilTerminated, Code) and (Code = 0) then
    Sleep(1000);  // let Windows release the file
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  KillApp();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Cmd: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    KillApp();
    // the app's own "Start when computer starts" setting points here too: remove it
    if RegQueryStringValue(HKCU, '{#RunKey}', 'GhostMouse', Cmd) and
       (Pos(Lowercase(ExpandConstant('{app}')), Lowercase(Cmd)) > 0) then
      RegDeleteValue(HKCU, '{#RunKey}', 'GhostMouse');
  end;
end;
