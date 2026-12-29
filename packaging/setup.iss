; Jot-Setup.exe. Build with: iscc /DVersion=1.1.0 packaging\setup.iss
[Setup]
AppId=Jot.Notepad
AppName=Jot
AppVersion={#Version}
AppVerName=Jot
AppPublisher=codewithasnari
AppPublisherURL=https://github.com/codewithasnari/jot
VersionInfoVersion={#Version}
SourceDir=..
OutputDir=dist
OutputBaseFilename=Jot-Setup
SetupIconFile=jot.ico
UninstallDisplayIcon={app}\jot.ico
; For this user only, so no administrator password. The folder is the one that jot.pyw --install uses too.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Jot
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
MinVersion=10.0
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Jot\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userdesktop}\Jot"; Filename: "{app}\Jot.exe"; IconFilename: "{app}\jot.ico"; AppUserModelID: "Jot.Notepad"
Name: "{userprograms}\Jot"; Filename: "{app}\Jot.exe"; IconFilename: "{app}\jot.ico"; AppUserModelID: "Jot.Notepad"

[Registry]
Root: HKCU; Subkey: "Software\Classes\.jot"; ValueType: string; ValueData: "Jot.Note"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\Jot.Note"; ValueType: string; ValueData: "Jot note"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Jot.Note\DefaultIcon"; ValueType: string; ValueData: "{app}\jot.ico"
Root: HKCU; Subkey: "Software\Classes\Jot.Note\shell\open\command"; ValueType: string; ValueData: """{app}\Jot.exe"" ""%1"""

[Run]
Filename: "{app}\Jot.exe"; Description: "Open Jot"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only the program. Notes, settings and older versions stay.
Type: files; Name: "{app}\jot.pyw"
Type: files; Name: "{app}\jot.pyw.old"
Type: filesandordirs; Name: "{app}\__pycache__"
