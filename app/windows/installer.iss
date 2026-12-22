; Programma di installazione dell'app Vegl-IO per Windows (Inno Setup 6). (C) CA-RN.COM
; Si compila dalla CI: ISCC /DAppVersion=x.y.z app/windows/installer.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define Src "..\build\windows\x64\runner\Release"

[Setup]
AppId={{B15628BC-3C17-4D9F-8B80-35FED44758B7}
AppName=Vegl-IO
AppVersion={#AppVersion}
AppPublisher=CA-RN.COM
AppPublisherURL=https://github.com/ca-rn/vegl-io
DefaultDirName={localappdata}\Programs\Vegl-IO
DefaultGroupName=Vegl-IO
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\build\installer
OutputBaseFilename=Veglio-Windows-Setup
SetupIconFile=runner\resources\app_icon.ico
UninstallDisplayIcon={app}\veglio.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=force

[Languages]
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktopicon"; Description: "Icona sul desktop"
Name: "autostart"; Description: "Avvia Vegl-IO all'accensione del PC (consigliato: ricevi gli allarmi anche senza aprirla)"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Vegl-IO"; Filename: "{app}\veglio.exe"; AppUserModelID: "CARN.VeglIO.App"
Name: "{autodesktop}\Vegl-IO"; Filename: "{app}\veglio.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Vegl-IO"; ValueData: """{app}\veglio.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\veglio.exe"; Description: "Apri Vegl-IO"; Flags: nowait postinstall skipifsilent
