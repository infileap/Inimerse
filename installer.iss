; Inimerse / Infiverse installer
; Build from the repository root with Inno Setup 7 (or 6) ISCC.exe --
; build_installer.ps1 finds either one.
[Setup]
AppId={{A8A1D2C7-4A1B-4E80-9E13-8F2B3A5D6C11}
AppName=Infiverse
AppVersion=0.7.0
AppPublisher=Infiverse
DefaultDirName={autopf}\Infiverse
DefaultGroupName=Infiverse
UninstallDisplayIcon={app}\app.exe
OutputDir=D:\Infiverse_release
OutputBaseFilename=InfiverseSetup-0.7.0
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
SetupIconFile={#SourcePath}\assets\icons\inimerse.ico
ChangesAssociations=yes
ArchitecturesInstallIn64BitMode=x64

[Files]
Source: "{#SourcePath}\Infiverse_standard\src-tauri\target\release\app.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourcePath}\inimerse.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourcePath}\Infiverse_standard\plugins\*"; DestDir: "{app}\plugins"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#SourcePath}\Infiverse_standard\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourcePath}\docs\API.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "{#SourcePath}\assets\icons\*.ico"; DestDir: "{app}\assets\icons"; Flags: ignoreversion
Source: "{#SourcePath}\assets\icons\*.svg"; DestDir: "{app}\assets\icons"; Flags: ignoreversion

[Dirs]
Name: "{app}\userdata"
Name: "{app}\projects"

[Icons]
Name: "{group}\Infiverse"; Filename: "{app}\app.exe"
Name: "{commondesktop}\Infiverse"; Filename: "{app}\app.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\app.exe"; Description: "Launch Infiverse"; Flags: nowait postinstall skipifsilent

[Registry]
; .im source -> Infiverse workbench (edit)
Root: HKA; Subkey: "Software\Classes\.im"; ValueType: string; ValueName: ""; ValueData: "Inimerse.Source"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Inimerse.Source"; ValueType: string; ValueName: ""; ValueData: "Inimerse source file"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Inimerse.Source\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\assets\icons\file-im.ico"
Root: HKA; Subkey: "Software\Classes\Inimerse.Source\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\app.exe"" ""%1"""
; .inim bytecode/package -> engine run
Root: HKA; Subkey: "Software\Classes\.inim"; ValueType: string; ValueName: ""; ValueData: "Inimerse.Bytecode"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Inimerse.Bytecode"; ValueType: string; ValueName: ""; ValueData: "Inimerse bytecode or package"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Inimerse.Bytecode\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\assets\icons\file-inim.ico"
Root: HKA; Subkey: "Software\Classes\Inimerse.Bytecode\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\inimerse.exe"" run ""%1"""
; .imbuild project -> engine build
Root: HKA; Subkey: "Software\Classes\.imbuild"; ValueType: string; ValueName: ""; ValueData: "Inimerse.BuildProject"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Inimerse.BuildProject"; ValueType: string; ValueName: ""; ValueData: "Inimerse build project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Inimerse.BuildProject\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\assets\icons\file-imbuild.ico"
Root: HKA; Subkey: "Software\Classes\Inimerse.BuildProject\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\inimerse.exe"" build ""%1"""
; .vverse container -> workbench
Root: HKA; Subkey: "Software\Classes\.vverse"; ValueType: string; ValueName: ""; ValueData: "Inimerse.Verse"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Inimerse.Verse"; ValueType: string; ValueName: ""; ValueData: "Infiverse verse package"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Inimerse.Verse\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\assets\icons\file-vverse.ico"
Root: HKA; Subkey: "Software\Classes\Inimerse.Verse\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\app.exe"" ""%1"""
; .st mod descriptor -> workbench
Root: HKA; Subkey: "Software\Classes\.st"; ValueType: string; ValueName: ""; ValueData: "Inimerse.ModDescriptor"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Inimerse.ModDescriptor"; ValueType: string; ValueName: ""; ValueData: "Inimerse module descriptor"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Inimerse.ModDescriptor\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\assets\icons\file-st.ico"
Root: HKA; Subkey: "Software\Classes\Inimerse.ModDescriptor\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\app.exe"" ""%1"""

[UninstallDelete]
Type: filesandordirs; Name: "{app}\plugins"
