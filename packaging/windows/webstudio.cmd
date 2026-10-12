@echo off
setlocal
set RUNTIME=%~dp0runtime
set PATH=%RUNTIME%\bin;%PATH%
set PYTHONPATH=%RUNTIME%\lib\webstudio;%PYTHONPATH%
set GSETTINGS_SCHEMA_DIR=%RUNTIME%\share\glib-2.0\schemas
set GI_TYPELIB_PATH=%RUNTIME%\lib\girepository-1.0
set GDK_PIXBUF_MODULE_FILE=%RUNTIME%\lib\gdk-pixbuf-2.0\loaders.cache
set FONTCONFIG_FILE=%RUNTIME%\etc\fonts\fonts.conf
start "" "%RUNTIME%\pythonw.exe" -m webstudio.main %*
endlocal
