; Installs the app for the current user, or updates it. Built by make_setup.sh.
#define Name "OpenFpvAssistant"

[Setup]
AppId={{6E0C5B0E-6C0B-4E0E-9C39-6A3D0B6F2C71}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name}
AppPublisher=TfourJ
AppPublisherURL=https://github.com/tfourj/OpenFpvAssistant
VersionInfoVersion={#NumericVersion}
DefaultDirName={autopf}\{#Name}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableWelcomePage=no
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
; packaging/app.py creates this mutex. CloseApp asks first, this stops a silent install.
AppMutex={#Name}
CloseApplications=no
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\{#Name}.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputDir={#OutputFolder}
OutputBaseFilename={#OutputName}

[InstallDelete]
; Files that a new version does not have anymore.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Dist}\{#Name}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"

[UninstallDelete]
Type: files; Name: "{autodesktop}\{#Name}.lnk"

[Messages]
WelcomeLabel2=This will install or update [name/ver] on your computer.%n%nYour settings and downloads are kept.
ClickNext=Click Install to continue, or Cancel to exit Setup.
FinishedLabel=[name] is installed.
ClickFinish=

[Code]
var
  IsUpdate: Boolean;
  DesktopBox, RunBox: TNewCheckBox;

// Asks the app to close like its close button does. It refuses while it updates or activates a device.
function CloseApp: Boolean;
var
  Text: String;
  Code, I: Integer;
begin
  Result := True;
  Text := '{#Name} is open. Choose OK to close it and continue.';
  while CheckForMutexes('{#Name}') do begin
    if MsgBox(Text, mbConfirmation, MB_OKCANCEL) <> IDOK then begin
      Result := False;
      Exit;
    end;
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM "{#Name}.exe"', '', SW_HIDE, ewWaitUntilTerminated, Code);
    for I := 1 to 50 do
      if CheckForMutexes('{#Name}') then
        Sleep(200);
    Text := '{#Name} is still open. It stays open while it updates or activates a device.' + #13#10#13#10 +
      'Wait until that is done, then choose OK to try again.';
  end;
end;

function InitializeSetup: Boolean;
begin
  Result := WizardSilent or CloseApp;
end;

function InitializeUninstall: Boolean;
begin
  Result := UninstallSilent or CloseApp;
end;

function ShortcutPath: String;
begin
  Result := ExpandConstant('{autodesktop}\{#Name}.lnk');
end;

function AddBox(Text: String; Top: Integer): TNewCheckBox;
begin
  Result := TNewCheckBox.Create(WizardForm);
  Result.Parent := WizardForm.FinishedPage;
  Result.Left := WizardForm.FinishedLabel.Left;
  Result.Top := Top;
  Result.Width := WizardForm.FinishedLabel.Width;
  Result.Height := ScaleY(22);
  Result.Caption := Text;
  Result.Checked := True;
end;

procedure CurStepChanged(Step: TSetupStep);
begin
  if Step = ssInstall then
    IsUpdate := FileExists(ExpandConstant('{app}\{#Name}.exe'));
end;

procedure CurPageChanged(PageID: Integer);
var
  Top: Integer;
begin
  if PageID = wpWelcome then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
  if (PageID = wpFinished) and (DesktopBox = nil) then begin
    Top := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height;
    DesktopBox := AddBox('Create a desktop shortcut', Top);
    RunBox := AddBox('Start {#Name}', Top + ScaleY(26));
    // An update does not bring back a shortcut that was deleted.
    DesktopBox.Checked := not IsUpdate or FileExists(ShortcutPath);
  end;
end;

function NextButtonClick(PageID: Integer): Boolean;
var
  App: String;
  Code: Integer;
begin
  Result := True;
  if (PageID <> wpFinished) or WizardSilent then
    Exit;
  App := ExpandConstant('{app}\{#Name}.exe');
  if DesktopBox.Checked then
    CreateShellLink(ShortcutPath, '', App, '', ExtractFileDir(App), '', 0, SW_SHOWNORMAL);
  if RunBox.Checked then
    Exec(App, '', ExtractFileDir(App), SW_SHOWNORMAL, ewNoWait, Code);
end;
