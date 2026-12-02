; Kaman AI Translator — Inno Setup 6 script
; Builds a classic installable setup.exe around the PyInstaller one-file build.
;
; Before compiling this script:
;   1. Build the portable exe first (see README), so this file exists:
;        dist\kaman-ai-translator-3.3.0.exe
;   2. Keep this .iss file in the repository root (paths below are relative to it).
;
; Compile: open this file in the Inno Setup Compiler and press F9,
; or from a terminal:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" kaman-ai-translator.iss
;
; Output: installer-output\kaman-ai-translator-3.3.0-setup.exe

#define MyAppName "Kaman AI Translator"
#define MyAppVersion "3.3.0"
#define MyAppPublisher "Mohammad Hasan Kaman"
#define MyAppURL "https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator"
#define MyAppExeName "kaman-ai-translator-3.3.0.exe"

[Setup]
; AppId uniquely identifies this application. Do not change it in later
; versions, or existing installs will not upgrade in place.
AppId={{5B4612D3-5BFF-49C7-BB23-43BC61FF99B5}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=LICENSE
OutputDir=installer-output
OutputBaseFilename=kaman-ai-translator-{#MyAppVersion}-setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Install per-user without admin rights by default; the user may switch
; to a per-machine (Program Files) install from the first wizard page.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
; The packaged app is built with a current Python/PyQt6 stack.
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
