; Inno Setup script: builds ModLens-<version>-Setup.exe from dist\ModLens
; Build:  python packaging\build_installer.py   (or: ISCC packaging\windows\modlens.iss)

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6F1C2B7A-4E2D-4C6B-9C3E-5D2A8F0B1E47}
AppName=ModLens
AppVersion={#AppVersion}
AppVerName=ModLens {#AppVersion}
AppPublisher=Energy Tracks
AppCopyright=Copyright (C) 2026 Energy Tracks. Developed by Eng. Mohammad Aldeek
DefaultDirName={autopf}\ModLens
DefaultGroupName=ModLens
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\installers
OutputBaseFilename=ModLens-{#AppVersion}-Setup
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\ModLens.exe
LicenseFile=..\..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "assoc"; Description: "Open .mlpoll and .mlp files with ModLens"; GroupDescription: "File types:"

[Files]
Source: "..\..\dist\ModLens\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ModLens"; Filename: "{app}\ModLens.exe"
Name: "{group}\Uninstall ModLens"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ModLens"; Filename: "{app}\ModLens.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.mlpoll"; ValueType: string; ValueName: ""; ValueData: "ModLens.Poll"; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\.mlp"; ValueType: string; ValueName: ""; ValueData: "ModLens.Workspace"; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\ModLens.Poll"; ValueType: string; ValueName: ""; ValueData: "ModLens poll file"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\ModLens.Poll\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\ModLens.exe,0"; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\ModLens.Poll\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\ModLens.exe"" ""%1"""; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\ModLens.Workspace"; ValueType: string; ValueName: ""; ValueData: "ModLens workspace"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\ModLens.Workspace\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\ModLens.exe,0"; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\ModLens.Workspace\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\ModLens.exe"" ""%1"""; Tasks: assoc

[Run]
Filename: "{app}\ModLens.exe"; Description: "{cm:LaunchProgram,ModLens}"; Flags: nowait postinstall skipifsilent
