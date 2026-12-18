; Inno-Setup-Skript für Datenfähre (Installation ohne Adminrechte, pro Benutzer:in)
#define AppVersion GetEnv("DF_VERSION")
#if AppVersion == ""
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{089C6663-5C54-4A34-B8D1-9A9C23AF9343}
AppName=Datenfähre
AppVersion={#AppVersion}
AppPublisher=Honey Balecta
DefaultDirName={localappdata}\Programs\Datenfaehre
DefaultGroupName=Datenfähre
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Datenfaehre-Setup-{#AppVersion}
SetupIconFile=datenfaehre.ico
UninstallDisplayIcon={app}\Datenfaehre.exe
UninstallDisplayName=Datenfähre
Compression=lzma2/normal
SolidCompression=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Symbol auf dem Desktop anlegen"; GroupDescription: "Zusätzlich:"; Flags: unchecked

[Files]
Source: "..\dist\Datenfaehre\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; alte Programmdateien entfernen, damit nichts Veraltetes liegen bleibt
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Datenfähre"; Filename: "{app}\Datenfaehre.exe"; AppUserModelID: "honeybalecta.Datenfaehre"
Name: "{autodesktop}\Datenfähre"; Filename: "{app}\Datenfaehre.exe"; Tasks: desktopicon; AppUserModelID: "honeybalecta.Datenfaehre"

[Run]
; Symbol-Zwischenspeicher von Windows auffrischen, damit Startmenü, Desktop und Taskleiste das Symbol zeigen
Filename: "{sys}\ie4uinit.exe"; Parameters: "-show"; Flags: runhidden skipifdoesntexist
; bei stiller Installation (Honeys Werkstatt) nicht von selbst starten
Filename: "{app}\Datenfaehre.exe"; Description: "Datenfähre jetzt starten"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM Datenfaehre.exe /F"; Flags: runhidden; RunOnceId: "DatenfaehreBeenden"
