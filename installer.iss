; Windows installer for the compiled program. build.py runs it after a successful build:
;   ISCC /DAppVersion=x.y.z installer.iss   (reads dist\AntennaTestLab, writes dist\AntennaTestLab-x.y.z-setup.exe)
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{A1D7C5B2-3E68-4F0B-9C4D-72E9B8560F13}
AppName=Antenna Test Lab
AppVersion={#AppVersion}
AppPublisher=sharxbyte
AppPublisherURL=https://github.com/sharxbyte/Antenna-Test-Lab
DefaultDirName={autopf}\Antenna Test Lab
DefaultGroupName=Antenna Test Lab
; Always per-user, so an upgrade can never land in a second (all-users) copy beside the first.
PrivilegesRequired=lowest
; Upgrades: same AppId and folder, the running program is closed, and the old version is uninstalled first (see [Code]).
UsePreviousAppDir=yes
DisableDirPage=auto
CloseApplications=force
RestartApplications=no
LicenseFile=LICENSE
SetupIconFile=data\icon.ico
UninstallDisplayIcon={app}\AntennaTestLab.exe
OutputDir=dist
OutputBaseFilename=AntennaTestLab-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\AntennaTestLab\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Antenna Test Lab"; Filename: "{app}\AntennaTestLab.exe"
Name: "{group}\Uninstall Antenna Test Lab"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Antenna Test Lab"; Filename: "{app}\AntennaTestLab.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AntennaTestLab.exe"; Description: "{cm:LaunchProgram,Antenna Test Lab}"; Flags: nowait postinstall skipifsilent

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
      Result := 'The installed version could not be removed first (code ' + IntToStr(Code) + '). Close Antenna Test Lab and try again.';
end;
