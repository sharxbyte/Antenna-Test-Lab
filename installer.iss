; Windows installer for the compiled program. build.py runs it after a successful build:
;   ISCC /DAppVersion=x.y.z installer.iss   (reads dist\RCSTestRange, writes dist\RCSTestRange-x.y.z-setup.exe)
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F4C2E1A-9B7D-4E3F-8A21-5C0D7B3E9F42}
AppName=Radar Cross Section Test Program
AppVersion={#AppVersion}
AppPublisher=sharxbyte
AppPublisherURL=https://github.com/sharxbyte/Open-RCS-and-Aerodynamics-Simlab
DefaultDirName={autopf}\RCS Test Range
DefaultGroupName=RCS Test Range
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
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
