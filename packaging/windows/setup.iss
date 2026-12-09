[Setup]
AppId=FXMaestroTradingTerminal
AppName=FX-Maestro
AppVersion={#ReleaseVersion}
DefaultDirName={autopf}\FX-Maestro
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputPath}
OutputBaseFilename=FX-Maestro-Setup
SetupIconFile={#AppIcon}
UninstallDisplayIcon={app}\FX-Maestro.exe
Compression=lzma2/fast
SolidCompression=yes

[Tasks]
Name: "autostart"; Description: "Start the FX-Maestro service automatically after Windows boots"; Flags: unchecked

[Dirs]
Name: "{commonappdata}\FX-Maestro"; Flags: uninsneveruninstall
Name: "{commonappdata}\FX-Maestro\logs"; Flags: uninsneveruninstall

[Files]
Source: "{#Stage}\desktop\*"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\payload\*"; DestDir: "{app}\releases\{#BuildId}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\service\*"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{autoprograms}\FX-Maestro"; Filename: "{app}\FX-Maestro.exe"
Name: "{commondesktop}\FX-Maestro"; Filename: "{app}\FX-Maestro.exe"

[Run]
Filename: "{app}\FX-Maestro.exe"; Description: "Open FX-Maestro"; Flags: postinstall nowait skipifsilent runasoriginaluser

[Code]
const
  ServiceKey = 'SYSTEM\CurrentControlSet\Services\FXMaestro';
  WebViewKey = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasMachineWebView: Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(HKLM32, WebViewKey, 'pv', Version) and
    (Version <> '') and (Version <> '0.0.0.0');
end;

function RunChecked(FileName, Arguments: String): Boolean;
var
  ExitCode: Integer;
begin
  ExitCode := -1;
  Result := Exec(FileName, Arguments, '', SW_HIDE, ewWaitUntilTerminated, ExitCode) and (ExitCode = 0);
  if not Result then
    Log(Format('%s %s exited with code %d', [FileName, Arguments, ExitCode]));
end;

function ServiceCommand(Arguments: String): Boolean;
begin
  Result := RunChecked(ExpandConstant('{app}\FXMaestroService.exe'), Arguments);
end;

function StopExistingService: Boolean;
begin
  Result := not RegKeyExists(HKLM, ServiceKey) or ServiceCommand('stop');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not StopExistingService then
    Result := 'Setup could not stop the FX-Maestro service. Stop it in Windows Services and retry.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  StartupMode, DataDir, Sc: String;
begin
  if CurStep <> ssPostInstall then
    Exit;

  DataDir := ExpandConstant('{commonappdata}\FX-Maestro');
  Sc := ExpandConstant('{sys}\sc.exe');
  if not RunChecked(ExpandConstant('{sys}\icacls.exe'),
    '"' + DataDir + '" /inheritance:r /grant:r *S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F *S-1-5-19:(OI)(CI)M') then
    RaiseException('Setup could not set permissions on the FX-Maestro data directory.');

  if not HasMachineWebView then begin
    if not RunChecked(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install') then
      RaiseException('Setup could not install the Microsoft Edge WebView2 Runtime.');
  end;

  if not RegKeyExists(HKLM, ServiceKey) then begin
    if not ServiceCommand('install') then
      RaiseException('Setup could not register the FX-Maestro service.');
    if not RunChecked(Sc, 'config FXMaestro obj= "NT AUTHORITY\LocalService"') then begin
      ServiceCommand('uninstall');
      RaiseException('Setup could not configure the FX-Maestro service account.');
    end;
  end;

  StartupMode := 'demand';
  if WizardIsTaskSelected('autostart') then
    StartupMode := 'delayed-auto';
  if not RunChecked(Sc, 'config FXMaestro start= ' + StartupMode) then
    RaiseException('Setup could not set the service startup mode.');
  if WizardIsTaskSelected('autostart') and not RunChecked(Sc, 'start FXMaestro') then
    RaiseException('Windows could not start the FX-Maestro service. See Windows Services and the service logs.');
end;

function InitializeUninstall: Boolean;
begin
  Result := StopExistingService;
  if Result and RegKeyExists(HKLM, ServiceKey) then
    Result := ServiceCommand('uninstall');
  if not Result then
    MsgBox('Uninstall could not stop or remove the FX-Maestro service.', mbError, MB_OK);
end;
