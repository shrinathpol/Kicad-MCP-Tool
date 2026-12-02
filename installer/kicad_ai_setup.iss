#define MyAppName "KiCad AI Assistant"
#define MyAppVersion "0.3.0"
#define MyAppPublisher "KiCad MCP Tool"
#define MyAppURL "https://github.com/shrinathpol/Kicad-MCP-Tool"
#define MyAppExeName "KiCadAI.exe"

[Setup]
AppId={{8E9B7D42-4F5C-46DB-9C09-85DA564B74E1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=KiCadAI-Setup-{#MyAppVersion}
SetupIconFile=..\assets\kicad_ai.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create Desktop shortcut ('KiCad 10 + AI Assistant')"; GroupDescription: "Shortcuts:"
Name: "kicadplugin"; Description: "Install KiCad 10 PCB Editor plugin"; GroupDescription: "KiCad Integration:"

[Files]
Source: "..\dist\KiCadAI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\KiCad 10 + AI Assistant"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--launch-kicad --exit-on-kicad-close"; Comment: "Launch KiCad 10 with floating KiCad AI orb (exits when KiCad closes)"
Name: "{group}\KiCad AI Assistant (Standalone)"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--expanded --no-kicad"; Comment: "Open KiCad AI Assistant drawer directly"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\KiCad 10 + AI Assistant"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--launch-kicad --exit-on-kicad-close"; Tasks: desktopicon; Comment: "Launch KiCad 10 with floating KiCad AI orb"

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--install-plugin"; StatusMsg: "Registering KiCad 10 PCB Editor plugin..."; Tasks: kicadplugin; Flags: runhidden waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Parameters: "--expanded --no-kicad"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
