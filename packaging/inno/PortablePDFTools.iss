; Portable PDF Tools - Inno Setup script (Windows installer)
;
; Per-user install (no admin rights): installs to
;   %LOCALAPPDATA%\Programs\PortablePDFTools
; which stays writable so tool settings JSON files can live
; beside the executable, matching the tools' app_dir behaviour.
;
; Build (from the release root, after PyInstaller):
;   ISCC.exe /DAppVersion=0.1.1 /DArch=x64 packaging\inno\PortablePDFTools.iss
;   ISCC.exe /DAppVersion=0.1.1 /DArch=arm64 packaging\inno\PortablePDFTools.iss
; Output: dist\installer\PortablePDFTools-Setup-<version>-<arch>.exe
;
; Unsigned build: Windows SmartScreen will show "unknown
; publisher" on first run (More info -> Run anyway). Documented
; in the README; code signing is a future cost decision.

#ifndef AppVersion
  #define AppVersion "0.1.1"
#endif
#ifndef Arch
  #define Arch "x64"
#endif

#define AppName "Portable PDF Tools"
#define AppExeName "PortablePDFTools.exe"
#define AppPublisher "Victor Mak"
#define AppURL "https://github.com/cymakad/portable-pdf-tools"

[Setup]
AppId={{8F3A2C41-6B7D-4E2A-9C15-505054464649}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
DefaultDirName={localappdata}\Programs\PortablePDFTools
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist\installer
OutputBaseFilename=PortablePDFTools-Setup-{#AppVersion}-{#Arch}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\icons\icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
#if Arch == "arm64"
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#else
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "..\..\dist\PortablePDFTools\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Settings JSON files created beside the exe at runtime
Type: files; Name: "{app}\*_settings.json"
Type: files; Name: "{app}\BatchPdfSyncReader_settings.json"
