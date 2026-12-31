; Installer of RioFlow Companion (Inno Setup 6). Run packaging\companion\build.py first. Installs for the current user, without an admin prompt.
[Setup]
AppId={{B0D7E0C4-93B5-4E0A-8C1C-7E6C2F1D5A90}
AppName=RioFlow Companion
AppVersion=1.5.1
AppPublisher=Arcsteel Reactor Studios
DefaultDirName={localappdata}\Programs\Rio Companion
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\Output
OutputBaseFilename=RioFlowCompanionSetup-1.5.1
SetupIconFile=..\rio.ico
UninstallDisplayIcon={app}\RioFlow Companion.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\Companion\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[InstallDelete]
; parts of an earlier version of the helper
Type: filesandordirs; Name: "{app}\helper"
; what it was called before
Type: files; Name: "{app}\Rio Companion.exe"
Type: files; Name: "{userprograms}\Rio Companion.lnk"
Type: files; Name: "{userdesktop}\Rio Companion.lnk"

[Icons]
Name: "{userprograms}\RioFlow Companion"; Filename: "{app}\RioFlow Companion.exe"
Name: "{userdesktop}\RioFlow Companion"; Filename: "{app}\RioFlow Companion.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\RioFlow Companion.exe"; Description: "Open RioFlow Companion now"; Flags: nowait postinstall skipifsilent
; after the Update button in its window
Filename: "{app}\RioFlow Companion.exe"; Flags: nowait; Check: Reopen

[UninstallDelete]
; its sign-in on this computer
Type: filesandordirs; Name: "{localappdata}\Rio Companion"

[Code]
function Reopen: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:REOPEN|}') = '1');
end;

{ The window that started this is still closing: wait until its program can be replaced, for 15 seconds at most. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  App: String;
  I: Integer;
begin
  App := ExpandConstant('{app}\RioFlow Companion.exe');
  for I := 1 to 60 do
  begin
    if not FileExists(App) or SaveStringToFile(App, '', True) then Break;
    Sleep(250);
  end;
  Result := '';
end;
