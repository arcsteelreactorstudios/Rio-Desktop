; Installer of RioFlow Companion (Inno Setup 6). Run packaging\companion\build.py first. Installs for the current user, without an admin prompt.
[Setup]
AppId={{B0D7E0C4-93B5-4E0A-8C1C-7E6C2F1D5A90}
AppName=RioFlow Companion
AppVersion=1.4.0
AppPublisher=Arcsteel Reactor Studios
DefaultDirName={localappdata}\Programs\Rio Companion
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\Output
OutputBaseFilename=RioFlowCompanionSetup-1.4.0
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

[UninstallDelete]
; its sign-in on this computer
Type: filesandordirs; Name: "{localappdata}\Rio Companion"
