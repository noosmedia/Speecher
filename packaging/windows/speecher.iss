; Inno-Setup-Skript für Speecher (Installation ohne Administratorrechte).
;   iscc /DAppVersion=1.6.0 /DQuelle=..\..\dist-win\Speecher /DZiel=..\..\dist packaging\windows\speecher.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Quelle
  #define Quelle "..\..\dist-win\Speecher"
#endif
#ifndef Ziel
  #define Ziel "..\..\dist"
#endif

[Setup]
AppId={{6C1C5F0E-2E7B-4C55-9C11-5B0F3E7A51D2}
AppName=Speecher
AppVersion={#AppVersion}
AppVerName=Speecher {#AppVersion}
AppPublisher=Speecher
AppPublisherURL=https://github.com/noosmedia/Speecher
AppSupportURL=https://github.com/noosmedia/Speecher/issues
DefaultDirName={localappdata}\Programs\Speecher
DefaultGroupName=Speecher
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#Ziel}
OutputBaseFilename=Speecher-{#AppVersion}-windows-x64-setup
SetupIconFile=speecher.ico
UninstallDisplayIcon={app}\Speecher.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
LicenseFile=..\..\LICENSE

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#Quelle}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Speecher"; Filename: "{app}\Speecher.exe"
Name: "{group}\Speecher – Einstellungen"; Filename: "{app}\Speecher.exe"; Parameters: "--einstellungen"
Name: "{autodesktop}\Speecher"; Filename: "{app}\Speecher.exe"; Tasks: desktopicon

[Registry]
; Autostart-Eintrag, den Speecher selbst anlegt, beim Deinstallieren entfernen
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Speecher"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\Speecher.exe"; Description: "{cm:LaunchProgram,Speecher}"; Flags: nowait postinstall skipifsilent
; Update aus der App (/SILENT): danach wieder starten
Filename: "{app}\Speecher.exe"; Parameters: "--einstellungen"; Flags: nowait skipifnotsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Speecher.exe"; Flags: runhidden; RunOnceId: "SpeecherBeenden"
