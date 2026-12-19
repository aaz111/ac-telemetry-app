; AC 遥测分析 —— Windows 安装程序（Inno Setup 6）
;
; 构建：python build_installer.py
; 该脚本会先调用 build_exe.py --release 生成 dist/AC遥测分析，再把发布文件
; 复制到 build/installer_stage，并用 /DAppVersion=<版本> 调用 ISCC.exe。
;
; 安装位置：按用户安装（PrivilegesRequired=lowest，无需管理员），
; 默认 %LOCALAPPDATA%\Programs\AC-Telemetry。程序把 data/ records/ 写在
; exe 同级目录，所以必须装到用户可写目录（不要改成 Program Files）。

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define MyAppId "AC-Telemetry-7E3B9C4A-2D5F-4E8A-9C6B-1F0D3A7E2B54"
#define MyAppName "AC 遥测分析"
#define MyAppExeName "AC遥测分析.exe"
#define MyAppPublisher "aaz111"
#define MyAppURL "https://github.com/aaz111/ac-telemetry-app"
#define StagingDir "..\build\installer_stage"
#define LangFile AddBackslash(SourcePath) + "ChineseSimplified.isl"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
VersionInfoVersion={#AppVersion}.0
VersionInfoTextVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\AC-Telemetry
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
UsePreviousAppDir=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=AC-Telemetry-Setup-v{#AppVersion}-win64
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0
ArchitecturesAllowed=x64compatible
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no
AllowNoIcons=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "{#LangFile}"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; staging 只含程序文件（exe + _internal + assets），不含 data/ records/ 任何 json
Source: "{#StagingDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
; 程序运行时要往这两个目录写采集数据 / 历史记录；卸载时若里面有用户文件会保留
Name: "{app}\data"
Name: "{app}\records"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Comment: "{#MyAppName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
