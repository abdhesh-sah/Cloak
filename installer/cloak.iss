; Cloak installer (Inno Setup 6). Build it with installer\build-installer.ps1
; Per-user install: no administrator rights needed, nothing outside your own profile is touched.

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
; NEVER change AppId: it is how Windows recognises upgrades and the uninstaller entry.
AppId={{939E7AFF-85DC-4D44-B03B-FFD27F4DE73A}
AppName=Cloak
AppVersion={#MyAppVersion}
AppVerName=Cloak {#MyAppVersion}
; Put your own name / web address here if you like:
AppPublisher=Cloak
DefaultDirName={autopf}\Cloak
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
LicenseFile=..\LICENSE
SetupIconFile=..\assets\cloak.ico
UninstallDisplayIcon={app}\Cloak.exe
OutputBaseFilename=Cloak-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\Cloak\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Cloak"; Filename: "{app}\Cloak.exe"

[Run]
; One place knows how to register the right-click menu and the .locked association:
; the program itself (src/cloak/winshell.py). The installer just asks it to do so.
Filename: "{app}\Cloak.exe"; Parameters: "install-shell --quiet"; Flags: runhidden waituntilterminated; StatusMsg: "Adding Cloak to the right-click menu..."
Filename: "{app}\Cloak.exe"; Description: "Open Cloak"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\Cloak.exe"; Parameters: "uninstall-shell --quiet"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveShellIntegration"

[UninstallDelete]
; only Cloak's own crash log folder; your .locked files and folders are never touched
Type: filesandordirs; Name: "{localappdata}\Cloak"
