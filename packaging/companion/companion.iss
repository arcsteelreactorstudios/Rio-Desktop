; Installer of Rio Companion (Inno Setup 6). Run packaging\companion\build.py first. Installs for the current user, without an admin prompt.
[Setup]
AppId={{B0D7E0C4-93B5-4E0A-8C1C-7E6C2F1D5A90}
AppName=Rio Companion
AppVersion=1.0.0
AppPublisher=Arcsteel Reactor Studios
DefaultDirName={localappdata}\Programs\Rio Companion
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\Output
OutputBaseFilename=RioCompanionSetup-1.0.0
SetupIconFile=..\rio.ico
UninstallDisplayIcon={app}\Rio Companion.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\Companion\*"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Rio Companion"; Filename: "{app}\Rio Companion.exe"
Name: "{userdesktop}\Rio Companion"; Filename: "{app}\Rio Companion.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Rio Companion.exe"; Description: "Open Rio Companion now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; its sign-in on this computer
Type: filesandordirs; Name: "{localappdata}\Rio Companion"
