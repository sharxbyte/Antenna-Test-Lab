; Windows installer for the compiled program. build.py runs it after a successful build:
;   ISCC /DAppVersion=x.y.z installer.iss   (reads dist\RCSTestRange, writes dist\RCSTestRange-x.y.z-setup.exe)
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F4C2E1A-9B7D-4E3F-8A21-5C0D7B3E9F42}
AppName=Open RCS and Aerodynamics SimLab
AppVersion={#AppVersion}
AppPublisher=sharxbyte
AppPublisherURL=https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab
DefaultDirName={autopf}\RCS Test Range
DefaultGroupName=RCS Test Range
; Always per-user, so an upgrade can never land in a second (all-users) copy beside the first.
PrivilegesRequired=lowest
; Upgrades: same AppId and folder, the running program is closed, and the old version is uninstalled first (see [Code]).
UsePreviousAppDir=yes
DisableDirPage=auto
CloseApplications=force
RestartApplications=no
LicenseFile=LICENSE
SetupIconFile=data\icon.ico
UninstallDisplayIcon={app}\RCSTestRange.exe
OutputDir=dist
OutputBaseFilename=RCSTestRange-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\RCSTestRange\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\RCS Test Range"; Filename: "{app}\RCSTestRange.exe"
Name: "{group}\Uninstall RCS Test Range"; Filename: "{uninstallexe}"
Name: "{autodesktop}\RCS Test Range"; Filename: "{app}\RCSTestRange.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\RCSTestRange.exe"; Description: "{cm:LaunchProgram,RCS Test Range}"; Flags: nowait postinstall skipifsilent

[Code]
// Upgrade in place: before copying files, run the installed version's own uninstaller silently. It removes exactly the
// files that version installed, so nothing stale is left behind, while files the user saved in the folder stay.
function OldUninstaller(): String;
var
  Key, S: String;
begin
  Result := '';
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#emit SetupSetting("AppId")}_is1';
  if RegQueryStringValue(HKCU, Key, 'UninstallString', S) or RegQueryStringValue(HKLM, Key, 'UninstallString', S) then
    Result := RemoveQuotes(S);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Exe: String;
  Code: Integer;
begin
  Result := '';
  Exe := OldUninstaller();
  if (Exe <> '') and FileExists(Exe) then
    if not Exec(Exe, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      Result := 'The installed version could not be removed first (code ' + IntToStr(Code) + '). Close RCS Test Range and try again.';
end;
