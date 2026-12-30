; Installs the app for the current user without asking anything, or updates it. Built by make_setup.sh.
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
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
; The app may be updating goggles, so it is never closed from here. packaging/app.py creates this mutex.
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

[Run]
Filename: "{app}\{#Name}.exe"; Flags: nowait skipifsilent

[Code]
const
  BM_CLICK = $00F5;

// Setup stops at this page even if it is disabled, when there is no other page to see.
procedure CurPageChanged(PageID: Integer);
begin
  if (PageID = wpReady) and not WizardSilent then
    PostMessage(WizardForm.NextButton.Handle, BM_CLICK, 0, 0);
end;
