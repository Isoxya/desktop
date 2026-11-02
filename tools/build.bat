@echo off
setlocal
rem Native Windows build: installer + portable ZIP.
rem Requires MSYS2 UCRT64 and NSIS in C:\msys64 (or set MSYS2_ROOT).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-windows.ps1" %*
exit /b %ERRORLEVEL%
