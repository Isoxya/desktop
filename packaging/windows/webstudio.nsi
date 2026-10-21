; WebStudio Windows installer (per-user).
;
; Built by tools/windows/build.bat (native Windows) or tools/windows/build.sh
; (Wine fallback) from the staged portable tree.  The portable.flag file is
; deliberately excluded: installed copies keep their settings in the normal
; Windows AppData folders.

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

; IfFileExists does not expand a wildcard in a directory component.  The
; Evergreen runtime registers itself under EdgeUpdate\Clients for both the
; machine and the current user, including the WOW64 view.  Enumerate those
; keys and look for the WebView2 display name instead of guessing a version.
!macro CheckWebView2Clients HIVE KEY SUFFIX
  StrCpy $R2 0
  check_webview2_${SUFFIX}_loop:
    EnumRegKey $3 ${HIVE} "${KEY}" $R2
    StrCmp $3 "" check_webview2_${SUFFIX}_done
    ReadRegStr $4 ${HIVE} "${KEY}\$3" "name"
    StrCmp $4 "Microsoft Edge WebView2 Runtime" check_webview2_${SUFFIX}_found
    IntOp $R2 $R2 + 1
    Goto check_webview2_${SUFFIX}_loop
  check_webview2_${SUFFIX}_found:
    StrCpy $R1 "1"
  check_webview2_${SUFFIX}_done:
!macroend

!macro CheckWebView2Registry SUFFIX
  StrCpy $R1 "0"
  !insertmacro CheckWebView2Clients HKLM "Software\Microsoft\EdgeUpdate\Clients" ${SUFFIX}_hklm64
  StrCmp $R1 "1" check_webview2_${SUFFIX}_done
  !insertmacro CheckWebView2Clients HKLM "Software\WOW6432Node\Microsoft\EdgeUpdate\Clients" ${SUFFIX}_hklm32
  StrCmp $R1 "1" check_webview2_${SUFFIX}_done
  !insertmacro CheckWebView2Clients HKCU "Software\Microsoft\EdgeUpdate\Clients" ${SUFFIX}_hkcu64
  StrCmp $R1 "1" check_webview2_${SUFFIX}_done
  !insertmacro CheckWebView2Clients HKCU "Software\WOW6432Node\Microsoft\EdgeUpdate\Clients" ${SUFFIX}_hkcu32
  check_webview2_${SUFFIX}_done:
!macroend

Function CheckWebView2Runtime
  ; NSIS defaults to the 32-bit registry view.  The normal machine-wide
  ; Evergreen install is registered in the 64-bit view, so inspect that view
  ; first and restore the default before the installer writes its own keys.
  SetRegView 64
  !insertmacro CheckWebView2Registry first
  StrCmp $R1 "1" webview2_ready
  IfFileExists "$INSTDIR\MicrosoftEdgeWebView2Setup.exe" 0 webview2_missing
  DetailPrint "Installing the Microsoft Edge WebView2 Runtime..."
  ExecWait '"$INSTDIR\MicrosoftEdgeWebView2Setup.exe" /silent /install'
  !insertmacro CheckWebView2Registry second
  StrCmp $R1 "1" webview2_ready
  IfSilent webview2_ready
  MessageBox MB_ICONEXCLAMATION \
    "WebStudio could not install the Microsoft Edge WebView2 Runtime. The browser panel will stay unavailable until you install it from Microsoft."
  Goto webview2_ready
webview2_missing:
  IfSilent webview2_ready
  MessageBox MB_YESNO|MB_ICONQUESTION \
    "WebStudio needs the Microsoft Edge WebView2 Runtime for its browser panel, but it is not installed. Open the Microsoft download page now?" \
    IDNO webview2_ready
  ExecShell "open" "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
webview2_ready:
  SetRegView 32
FunctionEnd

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

  Call CheckWebView2Runtime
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
