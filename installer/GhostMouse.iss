; Ghost Mouse installer (Inno Setup 6). Built by CI after PyInstaller's --onedir build:
;   iscc /DAppVersion=1.0.42 installer\GhostMouse.iss   ->  GhostMouse-Setup.exe in the repo root
; Per-user install (no admin prompt) into %LOCALAPPDATA%\Programs\Ghost Mouse.
;
; One page: two checkboxes and an Install button. When it's done, setup closes and
; Ghost Mouse opens by itself. Running a newer installer updates in place (same AppId).
;
; It installs the --onedir build (HandMouse.exe + _internal\), not the one-file exe: a one-file
; exe unpacks ~400 MB into %TEMP% on every start (slow, and leaves _MEI folders behind if it
; is killed). The onedir build starts straight away and also compresses smaller here.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\HandMouse"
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
; Skip every page that only asks the obvious: no welcome, folder, Start-menu-folder or
; "ready to install" page, and no final page (Ghost Mouse opening is the confirmation).
; The options page that is left gets an Install button instead of Next.
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\HandMouse.exe
UninstallDisplayName=Ghost Mouse
WizardStyle=modern
OutputDir=..
OutputBaseFilename=GhostMouse-Setup
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
; the app is closed by KillApp() below; Restart Manager is the fallback if a file is still in use
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; The options page, in plain words
WizardSelectTasks=Install Ghost Mouse
SelectTasksDesc=No admin rights needed. It takes about a minute.
SelectTasksLabel2=Ghost Mouse will be added to your Start menu. Choose your options, then click Install.

[Tasks]
; Desktop shortcut: on (easy to find again). Start at sign-in: off, since it turns the camera
; on by itself; it can be switched on later in the app ("Start when computer starts").
; Upgrades remember what was picked last time.
Name: "desktopicon"; Description: "Put a Ghost Mouse shortcut on my desktop"
Name: "autostart"; Description: "Start Ghost Mouse when I sign in (it waits in the tray near the clock)"; Flags: unchecked

[InstallDelete]
; An update replaces the whole program folder, so no files from an older version are left over.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Ghost Mouse"; Filename: "{app}\HandMouse.exe"
Name: "{autodesktop}\Ghost Mouse"; Filename: "{app}\HandMouse.exe"; Tasks: desktopicon

[Registry]
; Same value the app writes for "Start when computer starts" (set_autostart in hand_mouse.py),
; so the app's checkbox shows it and can turn it off.
Root: HKCU; Subkey: "{#RunKey}"; ValueType: string; ValueName: "GhostMouse"; ValueData: """{app}\HandMouse.exe"" --minimized"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
; Not a "postinstall" checkbox: there is no final page, Ghost Mouse just opens.
Filename: "{app}\HandMouse.exe"; StatusMsg: "Starting Ghost Mouse..."; Flags: nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Code]
var
  AutostartShown: Boolean;  // the options page was shown, with the sign-in box as it is now

// Ghost Mouse keeps running in the tray, which would lock its files. Close it (/T: also the
// child process that older one-file versions started) before files are replaced or removed.
procedure KillApp();
var
  Code: Integer;
begin
  if Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM HandMouse.exe', '', SW_HIDE,
          ewWaitUntilTerminated, Code) and (Code = 0) then
    Sleep(1000);  // let Windows release the files
end;

// Is "Start when computer starts" on now, for the app in folder Dir?
function AutostartIsOn(Dir: String): Boolean;
var
  Cmd: String;
begin
  Result := RegQueryStringValue(HKCU, '{#RunKey}', 'GhostMouse', Cmd) and
            (Pos(Lowercase(Dir), Lowercase(Cmd)) > 0);
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  // the options page is the last one before installing
  if CurPageID = wpSelectTasks then
  begin
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
    // An update shows the sign-in box as the app's own setting is now (it may have been
    // switched off in the app since the last install), not as it was ticked last time.
    if not AutostartShown then
    begin
      AutostartShown := True;
      // WizardDirValue: {app} can't be used yet on this page
      if AutostartIsOn(WizardDirValue) then
        WizardSelectTasks('autostart')
      else
        WizardSelectTasks('!autostart');
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  // the box was shown as it is now, so unticking it on an update turns it off
  if (CurStep = ssPostInstall) and AutostartShown and not WizardIsTaskSelected('autostart')
     and AutostartIsOn(ExpandConstant('{app}')) then
    RegDeleteValue(HKCU, '{#RunKey}', 'GhostMouse');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  KillApp();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    KillApp();
    // the app's own "Start when computer starts" setting points here too: remove it
    if AutostartIsOn(ExpandConstant('{app}')) then
      RegDeleteValue(HKCU, '{#RunKey}', 'GhostMouse');
  end;
end;
