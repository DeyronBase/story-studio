; Установщик Story Studio (Inno Setup 6.7): python packaging/build.py собирает всё и вызывает ISCC с этим файлом.
; Современный тёмный мастер Windows 11 с логотипом, выбор языка (UA/RU/EN), «для меня» или «для всех», папка — окном
; проводника, ярлык на рабочем столе — галочкой, запуск после установки, WebView2 докачивается, если его нет.

#define AppName "Story Studio"
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#define Build "..\..\build"

[Setup]
AppId={{6B0F7E3A-4C1D-4E7B-9A51-5D3C2E8F1A47}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Story Studio
AppSupportURL=https://github.com/
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} Setup
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=no
DisableWelcomePage=no
AllowNoIcons=yes
; права: по умолчанию — только для текущего пользователя (без запроса администратора); в диалоге можно выбрать «для всех»
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#Build}\installer
OutputBaseFilename=StoryStudio-Setup-{#AppVersion}
SetupIconFile=..\..\app\src-tauri\icons\icon.ico
UninstallDisplayIcon={app}\storystudio.exe
UninstallDisplayName={#AppName}
LicenseFile=..\..\LICENSE
WizardStyle=modern dark windows11 hidebevels
WizardSizePercent=120
WizardImageFile=art\wizard-100.png,art\wizard-125.png,art\wizard-150.png,art\wizard-200.png,art\wizard-250.png
WizardSmallImageFile=art\small-100.png,art\small-125.png,art\small-150.png,art\small-200.png,art\small-250.png
ShowLanguageDialog=yes
UsePreviousLanguage=no
CloseApplications=yes
RestartApplications=no
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4

[Languages]
Name: "uk"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
uk.WebView2=Компонент Microsoft WebView2 (потрібен для вікна програми)
ru.WebView2=Компонент Microsoft WebView2 (нужен для окна программы)
en.WebView2=Microsoft WebView2 component (required for the app window)
uk.WebView2Fail=Не вдалося встановити Microsoft WebView2. Встановіть його з сайту Microsoft і запустіть Story Studio ще раз.
ru.WebView2Fail=Не удалось установить Microsoft WebView2. Установите его с сайта Microsoft и запустите Story Studio ещё раз.
en.WebView2Fail=Could not install Microsoft WebView2. Install it from Microsoft's website and start Story Studio again.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\app\src-tauri\target\release\storystudio.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Build}\backend\*"; DestDir: "{app}\backend"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Build}\flow-mcp\*"; DestDir: "{app}\flow-mcp"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\storystudio.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\storystudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\storystudio.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; данные пользователя (проекты, база, модели) лежат в %USERPROFILE%\StoryStudio и при удалении программы остаются
Type: filesandordirs; Name: "{app}\backend"
Type: filesandordirs; Name: "{app}\flow-mcp"

[Code]
{ ---------- Выбор папки окном проводника (IFileOpenDialog) вместо старого дерева папок ---------- }
const
  CLSID_FileOpenDialog = '{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}';
  FOS_PICKFOLDERS = $20;
  FOS_FORCEFILESYSTEM = $40;
  FOS_PATHMUSTEXIST = $800;
  SIGDN_FILESYSPATH = $80058000;
  WV2Key = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

type
  IShellItem = interface(IUnknown)
    '{43826D1E-E718-42EE-BC55-A1E261C37BFE}'
    function BindToHandler(pbc: Cardinal; a, b, c: Cardinal): HResult;
    function GetParent(out ppsi: IShellItem): HResult;
    function GetDisplayName(sigdnName: Cardinal; out ppszName: String): HResult;
    function GetAttributes(sfgaoMask: Cardinal; out psfgaoAttribs: Cardinal): HResult;
    function Compare(psi: IShellItem; hint: Cardinal; out piOrder: Integer): HResult;
  end;

  IFileOpenDialog = interface(IUnknown)
    '{D57C7288-D4AD-4768-BE02-9D969532D960}'
    function Show(hwndOwner: HWND): HResult;
    function SetFileTypes(cFileTypes: Cardinal; rgFilterSpec: Cardinal): HResult;
    function SetFileTypeIndex(iFileType: Cardinal): HResult;
    function GetFileTypeIndex(out piFileType: Cardinal): HResult;
    function Advise(pfde: Cardinal; out pdwCookie: Cardinal): HResult;
    function Unadvise(dwCookie: Cardinal): HResult;
    function SetOptions(fos: Cardinal): HResult;
    function GetOptions(out pfos: Cardinal): HResult;
    function SetDefaultFolder(psi: IShellItem): HResult;
    function SetFolder(psi: IShellItem): HResult;
    function GetFolder(out ppsi: IShellItem): HResult;
    function GetCurrentSelection(out ppsi: IShellItem): HResult;
    function SetFileName(pszName: String): HResult;
    function GetFileName(out pszName: String): HResult;
    function SetTitle(pszTitle: String): HResult;
    function SetOkButtonLabel(pszText: String): HResult;
    function SetFileNameLabel(pszLabel: String): HResult;
    function GetResult(out ppsi: IShellItem): HResult;
  end;

function SHCreateItemFromParsingName(pszPath: String; pbc: Cardinal; var riid: TGUID; out ppv: IShellItem): HResult;
  external 'SHCreateItemFromParsingName@shell32.dll stdcall';

var
  WebView2Page: TOutputProgressWizardPage;

function PickFolder(const Start: String; var Path: String): Boolean;
var
  Obj: IUnknown;
  Dlg: IFileOpenDialog;
  Item, StartItem: IShellItem;
  Opts: Cardinal;
  Guid: TGUID;
  Dir: String;
begin
  Result := False;
  Obj := CreateComObject(StringToGuid(CLSID_FileOpenDialog));
  Dlg := IFileOpenDialog(Obj);
  Dlg.GetOptions(Opts);
  Dlg.SetOptions(Opts or FOS_PICKFOLDERS or FOS_FORCEFILESYSTEM or FOS_PATHMUSTEXIST);
  Dlg.SetTitle(SetupMessage(msgBrowseDialogTitle));
  Dir := Start;
  while (Dir <> '') and not DirExists(Dir) do
    Dir := ExtractFileDir(Dir);
  if Dir <> '' then begin
    Guid := StringToGuid('{43826D1E-E718-42EE-BC55-A1E261C37BFE}');
    if SHCreateItemFromParsingName(Dir, 0, Guid, StartItem) = 0 then
      Dlg.SetFolder(StartItem);
  end;
  if Dlg.Show(WizardForm.Handle) <> 0 then
    Exit;  { отмена }
  if (Dlg.GetResult(Item) = 0) and (Item.GetDisplayName(SIGDN_FILESYSPATH, Path) = 0) then
    Result := Path <> '';
end;

procedure BrowseClick(Sender: TObject);
var
  Path: String;
begin
  try
    if PickFolder(WizardForm.DirEdit.Text, Path) then begin
      { как в обычных программах: выбрали «D:\Apps» — ставим в «D:\Apps\Story Studio» }
      if CompareText(ExtractFileName(RemoveBackslash(Path)), '{#AppName}') <> 0 then
        Path := AddBackslash(Path) + '{#AppName}';
      WizardForm.DirEdit.Text := Path;
    end;
  except
    { на очень старой системе — стандартный выбор папки Inno Setup }
    Path := WizardForm.DirEdit.Text;
    if BrowseForFolder(SetupMessage(msgBrowseDialogLabel), Path, True) then
      WizardForm.DirEdit.Text := Path;
  end;
end;

{ ---------- WebView2: в Windows 11 и обновлённой Windows 10 он уже есть; если нет — докачиваем у Microsoft ---------- }
function HasWebView2: Boolean;
var
  V: String;
begin
  Result := (RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', V) and (V <> '') and (V <> '0.0.0.0'))
    or (RegQueryStringValue(HKLM, WV2Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0'))
    or (RegQueryStringValue(HKCU, WV2Key, 'pv', V) and (V <> '') and (V <> '0.0.0.0'));
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  if ProgressMax > 0 then
    WebView2Page.SetProgress(Progress, ProgressMax);
  Result := True;
end;

procedure InitializeWizard;
begin
  WizardForm.DirBrowseButton.OnClick := @BrowseClick;
  WebView2Page := CreateOutputProgressPage(CustomMessage('WebView2'), '');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  if HasWebView2 then
    Exit;
  WebView2Page.Show;
  try
    try
      DownloadTemporaryFile('https://go.microsoft.com/fwlink/p/?LinkId=2124703', 'MicrosoftEdgeWebview2Setup.exe', '', @OnDownloadProgress);
      WebView2Page.SetText(CustomMessage('WebView2'), '');
      WebView2Page.SetProgress(0, 0);
      if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, Code) or not HasWebView2 then
        Result := CustomMessage('WebView2Fail');
    except
      Result := CustomMessage('WebView2Fail');
    end;
  finally
    WebView2Page.Hide;
  end;
end;
