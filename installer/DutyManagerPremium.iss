#define MyAppName "برنامج خفارة الأشبال الكتيبة الثالثة"
#define MyAppVersion "1.5.0"
#define MyAppExeName "DutyManagerPremium.exe"

[Setup]
AppId={{A6D7A2D9-52C1-4A3B-8D9E-7D3A1F5C91B2}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher="Duty Manager Premium"
DefaultDirName={autopf}\Duty Manager Premium
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\release
OutputBaseFilename=DutyManagerPremium-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayName={#MyAppName}

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Tasks]
Name: "desktopicon"; Description: "إنشاء اختصار على سطح المكتب"; GroupDescription: "اختصارات إضافية:"; Flags: unchecked

[Files]
Source: "..\dist\DutyManagerPremium.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "تشغيل برنامج خفارة الأشبال الكتيبة الثالثة"; Flags: postinstall nowait skipifsilent

[Messages]
WelcomeLabel1=مرحباً بك في معالج تثبيت
WelcomeLabel2=سيقوم هذا المعالج بتثبيت [name] على جهازك.%n%nيُرجى إغلاق البرنامج إذا كان قيد التشغيل قبل المتابعة.
FinishedHeadingLabel=اكتمل التثبيت
FinishedLabel=تم تثبيت البرنامج بنجاح. يمكنك تشغيله من الاختصار الذي تم إنشاؤه.
SelectDirDesc=اختر المجلد الذي تريد تثبيت البرنامج فيه.
SelectDirLabel3=سيتم تثبيت البرنامج في المجلد التالي.
ReadyLabel1=المعالج جاهز لبدء تثبيت البرنامج.
ReadyLabel2a=انقر على تثبيت للمتابعة، أو رجوع لمراجعة الإعدادات.
InstallingLabel=يرجى الانتظار بينما يتم تثبيت البرنامج...
UninstallAppTitle=إزالة البرنامج
UninstallAppFullTitle=إزالة [name]

