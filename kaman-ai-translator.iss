; Kaman AI Translator — Inno Setup 6 script
; Builds a classic installable setup.exe around the PyInstaller one-file build.
;
; Before compiling this script:
;   1. Build the portable exe first (see README), so this file exists:
;        E:\translator-build\dist\kaman-ai-translator-<version>.exe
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
; Output: installer-output\kaman-ai-translator-<version>-setup.exe

#define MyAppName "Kaman AI Translator"
#define MyAppVersion "3.6.18"
#define MyAppPublisher "Mohammad Hasan Kaman"
#define MyAppURL "https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator"
#define MyAppExeName "kaman-ai-translator-3.6.18.exe"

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
; untouched beside the GPL-3.0-licensed app. The executable also carries
; these files inside itself; the installed copies keep the bundle
; auditable and its licenses readable next to the app.
Source: "vendor\aether\aether.exe"; DestDir: "{app}\vendor\aether"; Flags: ignoreversion; Check: ShouldInstallAetherCore
Source: "vendor\aether\pt\psiphon-tunnel-core.exe"; DestDir: "{app}\vendor\aether\pt"; Flags: ignoreversion; Check: ShouldInstallAetherCore
Source: "vendor\aether\LICENSES\*"; DestDir: "{app}\vendor\aether\LICENSES"; Flags: ignoreversion recursesubdirs
; Signed Psiphon server list (bootstrap): the first Psiphon connection
; does not depend on downloading the list. Verified at runtime
; (RSA signature + minimum entries) before it is handed to Aether.
Source: "vendor\psiphon_servers.dat"; DestDir: "{app}\vendor"; Flags: ignoreversion; Check: ShouldInstallPsiphonList
Source: "vendor\psiphon_servers.stamp"; DestDir: "{app}\vendor"; Flags: ignoreversion; Check: ShouldInstallPsiphonList
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
// Bundled cores ship at the latest official version, but installing
// must never downgrade a newer core the user already updated in-app.
// Aether has no version resource, so the installed binary is asked
// directly; the Psiphon list compares publication stamps. The active
// Psiphon list in the data folder is separate and the app itself only
// replaces it with a newer bundled list.
const
  BundledAetherVersion = '2.5.0';
  BundledPsiphonStamp = 1797164594;

var
  AetherCheckDone: Boolean;
  AetherCheckResult: Boolean;
  PsiphonCheckDone: Boolean;
  PsiphonCheckResult: Boolean;

function VersionPart(const V: String; Index: Integer): Integer;
var
  I, Part, Start: Integer;
  Piece: String;
begin
  Part := 0;
  Start := 1;
  Piece := '';
  for I := 1 to Length(V) + 1 do
  begin
    if (I > Length(V)) or (V[I] = '.') then
    begin
      if Part = Index then
        Piece := Copy(V, Start, I - Start);
      Part := Part + 1;
      Start := I + 1;
    end;
  end;
  Result := StrToIntDef(Piece, 0);
end;

function VersionAtLeast(const V, Minimum: String): Boolean;
var
  I, A, B: Integer;
begin
  Result := True;
  for I := 0 to 2 do
  begin
    A := VersionPart(V, I);
    B := VersionPart(Minimum, I);
    if A > B then
      Exit;
    if A < B then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

function ShouldInstallAetherCore: Boolean;
var
  Existing, OutFile, Ver: String;
  Text: AnsiString;
  ResultCode, P: Integer;
begin
  if AetherCheckDone then
  begin
    Result := AetherCheckResult;
    Exit;
  end;
  AetherCheckDone := True;
  AetherCheckResult := True;
  Existing := ExpandConstant('{app}\vendor\aether\aether.exe');
  if FileExists(Existing) then
  begin
    OutFile := ExpandConstant('{tmp}\aether-version.txt');
    if Exec(ExpandConstant('{cmd}'),
        '/C ""' + Existing + '" --version > "' + OutFile + '""',
        '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    begin
      if LoadStringFromFile(OutFile, Text) then
      begin
        // Output looks like: aether 2.5.0
        P := Pos(' ', String(Text));
        if P > 0 then
        begin
          Ver := Trim(Copy(String(Text), P + 1, Length(Text)));
          if VersionAtLeast(Ver, BundledAetherVersion) then
            AetherCheckResult := False;
        end;
      end;
    end;
  end;
  Result := AetherCheckResult;
end;

function ShouldInstallPsiphonList: Boolean;
var
  StampFile: String;
  Text: AnsiString;
  ExistingStamp: Integer;
begin
  if PsiphonCheckDone then
  begin
    Result := PsiphonCheckResult;
    Exit;
  end;
  PsiphonCheckDone := True;
  PsiphonCheckResult := True;
  StampFile := ExpandConstant('{app}\vendor\psiphon_servers.stamp');
  if LoadStringFromFile(StampFile, Text) then
  begin
    ExistingStamp := StrToIntDef(Trim(String(Text)), 0);
    if ExistingStamp >= BundledPsiphonStamp then
      PsiphonCheckResult := False;
  end;
  Result := PsiphonCheckResult;
end;
