; WebStudio Windows installer (per-user).
;
; Built by tools/build.bat (native Windows) from the staged portable
; tree.  The portable.flag file is deliberately excluded: installed copies
; keep their settings in the normal Windows AppData folders.

!include "MUI2.nsh"

!ifndef APP_NAME
  !define APP_NAME "WebStudio"
!endif
!ifndef APP_ID
  !define APP_ID "com.github.allaeddineomc.webstudio"
!endif
!ifndef APP_VERSION
  !define APP_VERSION "0.0.0"
!endif
!ifndef SOURCE_DIR
  !define SOURCE_DIR "stage\WebStudio"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "out\WebStudio-${APP_VERSION}-windows-x64-setup.exe"
!endif
!ifndef ICON_FILE
  !define ICON_FILE "webstudio.ico"
!endif

Name "${APP_NAME} ${APP_VERSION}"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\${APP_NAME}"
InstallDirRegKey HKCU "Software\${APP_ID}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!if /FileExists "${ICON_FILE}"
  !define MUI_ICON "${ICON_FILE}"
!endif

!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Install"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r /x "portable.flag" "${SOURCE_DIR}\*.*"
  WriteUninstaller "$INSTDIR\uninstall.exe"

  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" \
    "$INSTDIR\runtime\ucrt64\bin\pythonw.exe" \
    '"$INSTDIR\webstudio.pyw"' \
    "$INSTDIR\webstudio.ico" 0
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" \
    "$INSTDIR\runtime\ucrt64\bin\pythonw.exe" \
    '"$INSTDIR\webstudio.pyw"' \
    "$INSTDIR\webstudio.ico" 0

  ; Register the project file type for the current user.  The launcher passes
  ; the selected path to GApplication, which opens it in the editor.
  WriteRegStr HKCU "Software\Classes\.webstudio" "" \
    "${APP_ID}.Project"
  WriteRegStr HKCU "Software\Classes\.webstudio" "Content Type" \
    "application/x-webstudio-project"
  WriteRegStr HKCU "Software\Classes\${APP_ID}.Project" "" \
    "${APP_NAME} Project"
  WriteRegStr HKCU "Software\Classes\${APP_ID}.Project\DefaultIcon" "" \
    "$INSTDIR\webstudio.ico,0"
  WriteRegStr HKCU \
    "Software\Classes\${APP_ID}.Project\shell\open\command" "" \
    '"$INSTDIR\runtime\ucrt64\bin\pythonw.exe" "$INSTDIR\webstudio.pyw" "%1"'
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'

  WriteRegStr HKCU "Software\${APP_ID}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "Publisher" "WebStudio"
  WriteRegStr HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "DisplayIcon" "$INSTDIR\webstudio.ico"
  WriteRegStr HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "NoModify" 1
  WriteRegDWORD HKCU \
    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" \
    "NoRepair" 1

SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
  RMDir "$SMPROGRAMS\${APP_NAME}"
  ReadRegStr $0 HKCU "Software\Classes\.webstudio" ""
  StrCmp $0 "${APP_ID}.Project" 0 webstudio_keep_filetype
  DeleteRegValue HKCU "Software\Classes\.webstudio" "Content Type"
  DeleteRegValue HKCU "Software\Classes\.webstudio" ""
  DeleteRegKey /ifempty HKCU "Software\Classes\.webstudio"
webstudio_keep_filetype:
  DeleteRegKey HKCU "Software\Classes\${APP_ID}.Project"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}"
  DeleteRegKey HKCU "Software\${APP_ID}"
SectionEnd
