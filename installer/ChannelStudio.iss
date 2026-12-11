; 채널 스튜디오 설치 파일(배포판). 깃허브 액션(윈도우)에서 Inno Setup 6 으로 만든다.
; 관리자 권한 없이 이 사용자 폴더(%LOCALAPPDATA%\ChannelStudio)에 깔고, 파이썬·부품은 scripts\setup.ps1 이 깐다.
#ifndef AppVer
  #define AppVer "0.0.0"
#endif
#define AppName "채널 스튜디오"
#define AppSrc "..\app"

[Setup]
AppId={{6F1C2B7E-3A41-4D7B-9E25-5C0D8A1F7B42}
AppName={#AppName}
AppVersion={#AppVer}
AppVerName={#AppName} {#AppVer}
AppPublisher=Channel Studio
DefaultDirName={localappdata}\ChannelStudio
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=ChannelStudio-Setup-{#AppVer}
SetupIconFile={#AppSrc}\assets\channel-studio.ico
UninstallDisplayIcon={app}\assets\channel-studio.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=no

[Languages]
#if FileExists(AddBackslash(CompilerPath) + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "바탕 화면에 '채널 스튜디오' 아이콘 만들기"

[Files]
Source: "{#AppSrc}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\studio.bat"; WorkingDir: "{app}"; IconFilename: "{app}\assets\channel-studio.ico"; Flags: runminimized
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\studio.bat"; WorkingDir: "{app}"; IconFilename: "{app}\assets\channel-studio.ico"; Flags: runminimized; Tasks: desktopicon

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\setup.ps1"" -Release"; WorkingDir: "{app}"; StatusMsg: "파이썬과 필요한 부품을 설치하는 중이에요(처음에는 5~10분 걸릴 수 있어요)..."; Flags: runhidden waituntilterminated
Filename: "{app}\studio.bat"; WorkingDir: "{app}"; Description: "채널 스튜디오 열기"; Flags: postinstall nowait skipifsilent runminimized

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\quit.ps1"" -Root ""{app}"""; Flags: runhidden; RunOnceId: "QuitStudio"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\firstcall"
