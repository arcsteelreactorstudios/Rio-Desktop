; RioFlow installer (Inno Setup 6). Build the app first (packaging\rio.spec), then:
;   "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" packaging\rio.iss
; Installs for the current user only (no admin prompt). Silent install: RioSetup.exe /VERYSILENT /NAME="Sam"

#define AppName "RioFlow"
#define AppVersion "1.0.44"
#define Publisher "Arcsteel Reactor Studios"

[Setup]
AppId={{6F2B7C1E-4A3D-4E59-9B1F-52C0A7D3E8B4}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#Publisher}
DefaultDirName={localappdata}\Programs\Rio
DefaultGroupName=RioFlow
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=RioFlowSetup
SetupIconFile=rio.ico
UninstallDisplayIcon={app}\Rio.exe
UninstallDisplayName=RioFlow
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
; Only a wish: RioFlow opens KaliBridge's setup once, where the size is chosen and the download starts
Name: "kalibridge"; Description: "Set up KaliBridge, a Kali Linux computer for RioFlow (needs Docker Desktop, downloads 2 to 15 GB)"; GroupDescription: "Optional extras:"; Flags: unchecked

[Files]
Source: "dist\Rio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; the shortcuts from when it was called Rio. The program file keeps its name, so Windows' firewall and start-up settings go on working.
Type: files; Name: "{userprograms}\Rio.lnk"
Type: files; Name: "{userdesktop}\Rio.lnk"

[Icons]
Name: "{userprograms}\RioFlow"; Filename: "{app}\Rio.exe"
Name: "{userdesktop}\RioFlow"; Filename: "{app}\Rio.exe"; Tasks: desktopicon
Name: "{userdesktop}\RioFlow"; Filename: "{app}\Rio.exe"; Tasks: not desktopicon; Check: HadShortcut

[Registry]
; RioFlow adds this itself when it is told to start with Windows (desktop/startup.py)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Rio"; Flags: dontcreatekey uninsdeletevalue

[Run]
Filename: "{app}\Rio.exe"; Description: "Open RioFlow now"; Flags: nowait postinstall skipifsilent

[Code]
var
  NamePage: TInputQueryWizardPage;
  OldShortcut: Boolean;

function OpenEvent(Access: LongWord; Inherit: BOOL; Name: String): THandle; external 'OpenEventW@kernel32.dll stdcall';
function SetEvent(Event: THandle): BOOL; external 'SetEvent@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): BOOL; external 'CloseHandle@kernel32.dll stdcall';

{ RioFlow keeps running when its window is closed, and holds this mutex while it does. Ask it to quit (desktop/tray.py). }
function RioClosed(Silent: Boolean): Boolean;
var
  Event: THandle;
  I: Integer;
begin
  Result := not CheckForMutexes('Local\RioDesktopSingleInstance');
  if Result then Exit;
  if not Silent then
    if MsgBox('RioFlow is running, maybe in the background. Setup needs to close it, which stops anything RioFlow is working on.', mbConfirmation, MB_OKCANCEL) <> IDOK then Exit;
  Event := OpenEvent(2, False, 'Local\RioDesktopQuit');
  if Event <> 0 then
  begin
    SetEvent(Event);
    CloseHandle(Event);
    for I := 1 to 80 do
      if CheckForMutexes('Local\RioDesktopSingleInstance') then Sleep(250);
  end;
  Result := not CheckForMutexes('Local\RioDesktopSingleInstance');
  if not Result and not Silent then
    MsgBox('RioFlow is still open. Close it, then try again.', mbError, MB_OK);
end;

{ A desktop shortcut from when it was called Rio is replaced, also when the user made it. }
function HadShortcut: Boolean;
begin
  Result := OldShortcut;
end;

{ RioFlow updates itself (desktop/updates.py): /UPDATE=hidden or /UPDATE=window, how it was open. Nothing is asked, and it is opened again. }
function Updating: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|}') <> '';
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := Updating and (PageID = NamePage.ID);
end;

{ Also when the update failed: RioFlow was closed for it. }
procedure DeinitializeSetup;
var
  Flags, App: String;
  Code: Integer;
begin
  if not Updating or CheckForMutexes('Local\RioDesktopSingleInstance') then Exit;
  Flags := '--updated';
  if ExpandConstant('{param:UPDATE|}') = 'hidden' then Flags := Flags + ' --hidden';
  App := ExpandConstant('{localappdata}\Programs\Rio');
  Exec(App + '\Rio.exe', Flags, App, SW_SHOWNORMAL, ewNoWait, Code);
end;

function InitializeSetup: Boolean;
begin
  OldShortcut := FileExists(ExpandConstant('{userdesktop}\Rio.lnk'));
  Result := RioClosed(WizardSilent);
end;

function InitializeUninstall: Boolean;
begin
  Result := RioClosed(UninstallSilent);
end;

procedure InitializeWizard;
begin
  NamePage := CreateInputQueryPage(wpWelcome, 'Welcome to RioFlow',
    'What should RioFlow call you?',
    'RioFlow is an AI assistant made by Arcsteel Reactor Studios. When it opens, you choose the AI model ' +
    'it runs on. Many are free and run on this PC.' + #13#10#13#10 + 'Your name (you can change it later in Settings):');
  NamePage.Add('Name:', False);
  NamePage.Values[0] := ExpandConstant('{param:NAME|}');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = NamePage.ID) and (Trim(NamePage.Values[0]) = '') then
  begin
    MsgBox('Please type a name, so RioFlow knows what to call you.', mbInformation, MB_OK);
    Result := False;
  end;
end;

{ JSON string escaping for the name }
function JsonEscape(const S: String): String;
var
  I: Integer;
  C: Char;
begin
  Result := '';
  for I := 1 to Length(S) do
  begin
    C := S[I];
    if C = '\' then Result := Result + '\\'
    else if C = '"' then Result := Result + '\"'
    else if Ord(C) < 32 then Result := Result + ' '
    else Result := Result + C;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Home, Name, Extra: String;
begin
  if CurStep = ssPostInstall then
  begin
    Name := Trim(NamePage.Values[0]);
    if WizardIsTaskSelected('kalibridge') then Extra := ', "kalibridge": true' else Extra := '';
    if (Name <> '') or (Extra <> '') then
    begin
      { the app reads this once on its first start, saves the name and deletes the file }
      Home := ExpandConstant('{%USERPROFILE}\.rio');
      ForceDirectories(Home);
      SaveStringToFile(Home + '\welcome.json', '{"user_name": "' + JsonEscape(Name) + '"' + Extra + '}', False);
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Home: String;
  Code: Integer;
begin
  Home := ExpandConstant('{%USERPROFILE}\.rio');
  { RioFlow's own KaliBridge would otherwise keep running in Docker. Its files and Kali's data are kept. }
  if (CurUninstallStep = usUninstall) and FileExists(Home + '\kalibridge\.env') and not UninstallSilent then
    if MsgBox('Also remove the KaliBridge containers that RioFlow set up in Docker? This may open Docker Desktop.', mbConfirmation, MB_YESNO) = IDYES then
      Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + Home + '\kalibridge\uninstall.ps1"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if CurUninstallStep = usPostUninstall then
  begin
    if DirExists(Home) and not UninstallSilent then
      if MsgBox('Also delete your RioFlow chats, memory, settings, KaliBridge workspace and the downloaded models?' + #13#10#13#10 +
                'Choose No to keep them for a later install.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Home, True, True, True);
  end;
end;
