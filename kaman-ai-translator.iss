; Kaman AI Translator — Inno Setup 6 script
; Builds a classic installable setup.exe around the PyInstaller one-file build.
;
; Before compiling this script:
;   1. Build the portable exe first (see README), so this file exists:
;        dist\kaman-ai-translator-3.4.3.exe
;   2. Fetch the tunnel core first (see README), so these files exist:
;        vendor\aether\aether.exe
;        vendor\aether\pt\psiphon-tunnel-core.exe
;        vendor\aether\LICENSES\*
;   3. Keep this .iss file in the repository root (paths below are relative to it).
;
; Compile: open this file in the Inno Setup Compiler and press F9,
; or from a terminal:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" kaman-ai-translator.iss
;
; Output: installer-output\kaman-ai-translator-3.4.3-setup.exe

#define MyAppName "Kaman AI Translator"
#define MyAppVersion "3.5.3"
#define MyAppPublisher "Mohammad Hasan Kaman"
#define MyAppURL "https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator"
#define MyAppExeName "kaman-ai-translator-3.5.3.exe"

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
OutputDir=E:\translator-build\installer-output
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
Source: "E:\translator-build\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
; Secure-connection tunnel (Aether core v2.5.0 + Psiphon), shipped
; untouched beside the MIT-licensed app. The executable also carries
; these files inside itself; the installed copies keep the bundle
; auditable and its licenses readable next to the app.
Source: "vendor\aether\aether.exe"; DestDir: "{app}\vendor\aether"; Flags: ignoreversion
Source: "vendor\aether\pt\psiphon-tunnel-core.exe"; DestDir: "{app}\vendor\aether\pt"; Flags: ignoreversion
Source: "vendor\aether\LICENSES\*"; DestDir: "{app}\vendor\aether\LICENSES"; Flags: ignoreversion recursesubdirs
; Signed Psiphon server list (bootstrap): the first Psiphon connection
; does not depend on downloading the list. Verified at runtime
; (RSA signature + minimum entries) before it is handed to Aether.
Source: "vendor\psiphon_servers.dat"; DestDir: "{app}\vendor"; Flags: ignoreversion
Source: "vendor\psiphon_servers.stamp"; DestDir: "{app}\vendor"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
