; VU3INI MorseMate - Inno Setup 6 script (GUI setup wizard + uninstaller)
; Compiled by build_release.py:  ISCC.exe /DAppVersion=1.0.0 /DSourceDir=..\dist\VU3INI MorseMate MorseMate.iss
; Created by Sasanka Boruah (VU3INI)

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\VU3INI MorseMate"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist\installer"
#endif
#define AppName "VU3INI MorseMate"
#define AppExe "VU3INI MorseMate.exe"
#define AppPublisher "Sasanka Boruah (VU3INI)"

[Setup]
AppId={{CA1171A3-6064-4D0B-859C-8F1DBAAAE4DB}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL=mailto:hamvu3ini@gmail.com
AppSupportURL=mailto:hamvu3ini@gmail.com
AppCopyright=Copyright (C) 2026 Sasanka Boruah - VU3INI
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Sasanka Boruah (VU3INI)
VersionInfoDescription={#AppName} Setup
DefaultDirName={autopf}\VU3INI MorseMate
DefaultGroupName=VU3INI MorseMate
DisableProgramGroupPage=no
AllowNoIcons=yes
LicenseFile=license_terms.txt
InfoBeforeFile=credits.txt
OutputDir={#OutputDir}
OutputBaseFilename=VU3INI_MorseMate_Setup_v{#AppVersion}
SetupIconFile=..\assets\morsemate.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppVersion}
WizardStyle=modern
WizardImageFile=wizard_large.bmp
WizardSmallImageFile=wizard_small.bmp
WizardImageStretch=no
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=admin
CloseApplications=yes
ShowLanguageDialog=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"
#ifdef WithCP210x
Name: "cp210x"; Description: "Install the Silicon Labs CP210x USB-to-UART VCP driver (Icom / Yaesu USB COM ports)"; GroupDescription: "Drivers:"; Flags: unchecked
#endif

[Files]
; ---- application executable + Python runtime (PyInstaller onedir)
Source: "{#SourceDir}\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion; BeforeInstall: SetStatus('Installing VU3INI MorseMate application...')
Source: "{#SourceDir}\_internal\*"; DestDir: "{app}\_internal"; Excludes: "models\*,bin\*,nvidia\*,onnxruntime\*,PySide6\*"; Flags: ignoreversion recursesubdirs createallsubdirs; BeforeInstall: SetStatus('Extracting offline Python runtime and libraries...')
Source: "{#SourceDir}\_internal\PySide6\*"; DestDir: "{app}\_internal\PySide6"; Flags: ignoreversion recursesubdirs createallsubdirs; BeforeInstall: SetStatus('Extracting Qt / PySide6 user-interface runtime...')
Source: "{#SourceDir}\_internal\onnxruntime\*"; DestDir: "{app}\_internal\onnxruntime"; Flags: ignoreversion recursesubdirs createallsubdirs; BeforeInstall: SetStatus('Extracting ONNX Runtime inference engine...')
#ifdef WithCuda
Source: "{#SourceDir}\_internal\nvidia\*"; DestDir: "{app}\_internal\nvidia"; Flags: ignoreversion recursesubdirs createallsubdirs; BeforeInstall: SetStatus('Extracting NVIDIA CUDA / cuDNN runtime (GPU acceleration)...')
#endif
Source: "{#SourceDir}\_internal\models\*"; DestDir: "{app}\_internal\models"; Flags: ignoreversion recursesubdirs; BeforeInstall: SetStatus('Extracting DeepCW neural ONNX models (e04/deepcw-engine)...')
Source: "{#SourceDir}\_internal\bin\hamlib\*"; DestDir: "{app}\_internal\bin\hamlib"; Flags: ignoreversion recursesubdirs; BeforeInstall: SetStatus('Extracting Hamlib 4.7.2 rigctld binaries...')
Source: "{#SourceDir}\_internal\bin\hamnoise\*"; DestDir: "{app}\_internal\bin\hamnoise"; Flags: ignoreversion recursesubdirs; BeforeInstall: SetStatus('Extracting HamNoise neural noise reduction...')
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion; BeforeInstall: SetStatus('Installing licences and documentation...')
Source: "..\dist\manifest.json"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
#ifdef WithCP210x
Source: "drivers\cp210x\*"; DestDir: "{app}\drivers\cp210x"; Flags: ignoreversion recursesubdirs createallsubdirs; Tasks: cp210x; BeforeInstall: SetStatus('Copying Silicon Labs CP210x driver package...')
#endif

[Icons]
Name: "{group}\VU3INI MorseMate"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "CW decoder, keyer and logger by Sasanka Boruah (VU3INI)"
Name: "{group}\Third-party notices"; Filename: "{app}\THIRD_PARTY_NOTICES.md"
Name: "{group}\Uninstall VU3INI MorseMate"; Filename: "{uninstallexe}"
Name: "{autodesktop}\VU3INI MorseMate"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
#ifdef WithCP210x
Filename: "{sys}\pnputil.exe"; Parameters: "/add-driver ""{app}\drivers\cp210x\silabser.inf"" /install"; StatusMsg: "Installing Silicon Labs CP210x USB-to-UART driver..."; Flags: runhidden waituntilterminated; Tasks: cp210x
#endif
Filename: "{app}\{#AppExe}"; Description: "Launch VU3INI MorseMate"; Flags: nowait postinstall skipifsilent
; silent upgrade started by the in-app updater: start the new version again
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Code]
procedure SetStatus(const Msg: String);
begin
  WizardForm.StatusLabel.Caption := Msg;
  WizardForm.StatusLabel.Update;
end;

procedure InitializeWizard;
begin
  WizardForm.WelcomeLabel2.Caption :=
    'This will install VU3INI MorseMate {#AppVersion} - an offline CW decoder (DeepCW neural models), ' +
    'keyer, waterfall and QSO logger for the Icom IC-7300 / IC-7300MK2 and Yaesu FTDX10 / FT-710.' + #13#10#13#10 +
    'Created by Sasanka Boruah (VU3INI).' + #13#10#13#10 +
    'Everything needed is inside this installer - no internet connection is required.';
end;
