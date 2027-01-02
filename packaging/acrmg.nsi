; The Windows installer: the PyInstaller folder (packaging/acrmg.spec) installed for the current user, no admin rights.
; CI (.github/workflows/release.yml), after packaging/licence.sh has written LICENSE.txt into the folder:
;
;   makensis /DVERSION=0.7.0 /DNUMVER=0.7.0.0 /DDIST=dist\ACRMapGenerator /DOUT=<setup.exe> packaging\acrmg.nsi
;
; VERSION is shown (the app's version, the tag without its v); NUMVER is the setup.exe's file version (four numbers).
; Installed in %LOCALAPPDATA%\Programs\ACR Map Generator. A new version replaces the program files (_internal\ as a
; whole, so nothing of the old version is left in it). The user's things are not in this folder (the projects in the
; work folder, the settings in %LOCALAPPDATA%\ACRMapGenerator, the builder's work folder where the user chose it):
; installing and uninstalling leave them as they are.

Unicode true
!include "MUI2.nsh"

!ifndef VERSION
  !error "VERSION is not defined (/DVERSION=...)"
!endif
!ifndef NUMVER
  !error "NUMVER is not defined (/DNUMVER=a.b.c.d)"
!endif
!ifndef DIST
  !error "DIST is not defined (/DDIST=...: the PyInstaller folder)"
!endif
!ifndef OUT
  !define OUT "ACRMapGenerator-${VERSION}-windows-x64-setup.exe"
!endif

!define NAME "ACR Map Generator"
!define EXE "ACRMapGenerator.exe"
!define PUBLISHER "Yi donghoon & ACR Map Generator contributors"
!define COPYRIGHT "Copyright (c) ${PUBLISHER}"
!define LICENCE "MIT OR Apache-2.0"
!define URL "https://github.com/icq4ever/ACRMapGenerator"
!define EMAIL "icq4ever@gmail.com"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ACRMapGenerator"
; A project file opens in the app with a double click
!define EXT ".acrmg"
!define PROGID "ACRMapGenerator.Project"
!define CLASSES "Software\Classes"

Name "${NAME} ${VERSION}"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\${NAME}"
InstallDirRegKey HKCU "${UNINST_KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${NAME} ${VERSION} - ${URL}"

; The setup.exe's Properties > Details
VIProductVersion "${NUMVER}"
VIFileVersion "${NUMVER}"
VIAddVersionKey /LANG=1033 "ProductName" "${NAME}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "FileDescription" "${NAME} ${VERSION} setup"
VIAddVersionKey /LANG=1033 "CompanyName" "${PUBLISHER}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "${COPYRIGHT}. Licensed under ${LICENCE}."
VIAddVersionKey /LANG=1033 "Comments" "${URL} - ${EMAIL}"

!define MUI_ICON "${DIST}\_internal\acr_map_generator\gui\icon.ico"
!define MUI_UNICON "${DIST}\_internal\acr_map_generator\gui\icon.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${NAME} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "Rally stages for Assetto Corsa Rally from open LiDAR and OpenStreetMap data.$\r$\n$\r$\nVersion ${VERSION}$\r$\nContact: ${EMAIL}$\r$\n$\r$\nIt is installed for you only (no administrator rights needed). Your projects, settings and the builder's work folder are kept when you update or uninstall.$\r$\n$\r$\nClick Next to continue."
!define MUI_LICENSEPAGE_TEXT_TOP "The terms of use for this official build (free to use), then the licences."
!define MUI_LICENSEPAGE_TEXT_BOTTOM "Credit 'Made with ACR Map Generator' with a link, and the open data, wherever you share a stage or a video of it. Click I Agree to accept the terms and continue."
!define MUI_DIRECTORYPAGE_TEXT_TOP "Setup will install ${NAME} in the following folder, for you only.$\r$\n$\r$\nDo not choose a folder in Program Files: Setup runs without administrator rights and cannot write there. The folder below is the right place for most people."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_LINK "${URL}"
!define MUI_FINISHPAGE_LINK_LOCATION "${URL}"

!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeShow
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${DIST}\LICENSE.txt"
Page custom RequirementsPage
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; Explorer reads the file types again: the icon and the double click work at once (SHCNE_ASSOCCHANGED)
!macro FILE_TYPES_CHANGED
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
!macroend

Section "Install"
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\_internal"  ; the old version's files
  File /r "${DIST}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateShortcut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\${EXE}"
  CreateShortcut "$SMPROGRAMS\${NAME} (remote mode).lnk" "$INSTDIR\acr-map-generator.exe" "--remote"

  ; Windows' apps list
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "Contact" "${EMAIL}"
  WriteRegStr HKCU "${UNINST_KEY}" "URLInfoAbout" "${URL}"
  WriteRegStr HKCU "${UNINST_KEY}" "HelpLink" "${URL}/issues"
  WriteRegStr HKCU "${UNINST_KEY}" "URLUpdateInfo" "${URL}/releases"
  WriteRegStr HKCU "${UNINST_KEY}" "Comments" "${COPYRIGHT}. Licensed under ${LICENCE}."
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1

  ; .acrmg files, for this user. One who picked another program for them in Windows keeps it.
  WriteRegStr HKCU "${CLASSES}\${PROGID}" "" "${NAME} project"
  WriteRegStr HKCU "${CLASSES}\${PROGID}\DefaultIcon" "" "$INSTDIR\${EXE},0"
  WriteRegStr HKCU "${CLASSES}\${PROGID}\shell\open\command" "" '"$INSTDIR\${EXE}" "%1"'
  WriteRegStr HKCU "${CLASSES}\${EXT}\OpenWithProgids" "${PROGID}" ""
  WriteRegStr HKCU "${CLASSES}\${EXT}" "" "${PROGID}"
  !insertmacro FILE_TYPES_CHANGED
SectionEnd

Section "Uninstall"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\acr-map-generator.exe"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\LICENSE-MIT"
  Delete "$INSTDIR\LICENSE-APACHE"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.md"
  Delete "$INSTDIR\TERMS.md"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"  ; only when empty
  Delete "$SMPROGRAMS\${NAME}.lnk"
  Delete "$SMPROGRAMS\${NAME} (remote mode).lnk"
  DeleteRegKey HKCU "${UNINST_KEY}"

  DeleteRegKey HKCU "${CLASSES}\${PROGID}"
  DeleteRegValue HKCU "${CLASSES}\${EXT}\OpenWithProgids" "${PROGID}"
  ReadRegStr $0 HKCU "${CLASSES}\${EXT}" ""
  StrCmp $0 "${PROGID}" 0 +2  ; another program's stays
    DeleteRegValue HKCU "${CLASSES}\${EXT}" ""
  DeleteRegKey /ifempty HKCU "${CLASSES}\${EXT}\OpenWithProgids"
  DeleteRegKey /ifempty HKCU "${CLASSES}\${EXT}"
  !insertmacro FILE_TYPES_CHANGED
SectionEnd

; Not in Program Files: setup has no administrator rights and cannot write there. Next is disabled for such a folder; a silent install (/S /D=...) into one stops.
!macro IN_FOLDER root
  StrLen $1 "${root}"
  StrCpy $2 "$INSTDIR" $1
  StrCmp $2 "${root}" 0 +2  ; StrCmp ignores case
    StrCpy $0 1
!macroend

Function InProgramFiles  ; $0: 1 when $INSTDIR is in Program Files
  StrCpy $0 0
  !insertmacro IN_FOLDER "$PROGRAMFILES32"
  !insertmacro IN_FOLDER "$PROGRAMFILES64"
FunctionEnd

Function .onVerifyInstDir
  Call InProgramFiles
  StrCmp $0 1 0 +2
    Abort
FunctionEnd

Function .onInit
  IfSilent 0 done
  Call InProgramFiles
  StrCmp $0 1 0 done
    SetErrorLevel 2
    Quit
  done:
FunctionEnd

; The project's page as a link under the welcome text (the text is a plain label: no link in it).
Function WelcomeShow
  ${NSD_CreateLink} 120u 175u 195u 10u "${URL}"
  Pop $0
  SetCtlColors $0 "0000FF" "FFFFFF"
  ${NSD_OnClick} $0 OpenProjectPage
FunctionEnd

Function OpenProjectPage
  Pop $0
  ExecShell "open" "${URL}"
FunctionEnd

; What 8 · Install needs besides the app (install.requirements checks it and gives the winget command). The builder's
; tools are in the package (packaging/prebuilt.ps1). The line links its download page, by a short text:
; a long address is cut off.
!macro REQUIREMENT y name text url
  ${NSD_CreateLabel} 0u ${y}u 130u 10u "${name}"
  Pop $0
  ${NSD_CreateLink} 135u ${y}u 165u 10u "${text}"
  Pop $0
  nsDialogs::SetUserData $0 "${url}"
  ${NSD_OnClick} $0 OpenLink
!macroend

Function RequirementsPage
  !insertmacro MUI_HEADER_TEXT "What else you need" "Only to put stages in the game (8 · Install)."
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0u 0u 300u 36u "Drawing routes and building stages works with the app alone. To put the stages in the game, 8 · Install needs PowerShell 7, which is free; install it now or later, the app checks it and says when it is missing:"
  Pop $0
  !insertmacro REQUIREMENT 42 "PowerShell 7" "Download page (microsoft.com)" "https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows"
  ${NSD_CreateLabel} 0u 62u 300u 30u "The game itself (Assetto Corsa Rally, from Steam) is found by the app."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function OpenLink
  Pop $0
  nsDialogs::GetUserData $0
  Pop $1
  ExecShell "open" "$1"
FunctionEnd
