@echo off
rem Builds PatchWindow.exe, GameStart.dll and PatchMaker.exe (32-bit) with Visual Studio's C++ tools:
rem     mod\build.cmd FOLDER
rem They need no other DLLs than Windows' own.
setlocal
if "%~1"=="" (echo Usage: mod\build.cmd FOLDER & exit /b 2)
if not exist "%~1" (mkdir "%~1" || exit /b 1)
set "vs="
set "out=%~f1"
set "vswhere=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%vswhere%" (echo Visual Studio is not installed & exit /b 1)
for /f "usebackq delims=" %%i in (`"%vswhere%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vs=%%i"
if not defined vs (echo Visual Studio's C++ tools are not installed & exit /b 1)
call "%vs%\VC\Auxiliary\Build\vcvars32.bat" >nul || exit /b 1
set "work=%TEMP%\skugmoves-build-%RANDOM%%RANDOM%"
mkdir "%work%" || exit /b 1
set "options=/nologo /std:c11 /O1 /W3 /MT /Brepro /utf-8 /DNDEBUG /DUNICODE /D_UNICODE /D_CRT_SECURE_NO_WARNINGS /D_CRT_NONSTDC_NO_WARNINGS"
set "linking=/link /nologo /DYNAMICBASE /NXCOMPAT /RELEASE /Brepro /INCREMENTAL:NO"
pushd "%~dp0window" || exit /b 1
rc /nologo /fo "%work%\window.res" patch_window.rc || goto failed
cl %options% /Fo"%work%\\" patch_window.c "%work%\window.res" /Fe"%out%\PatchWindow.exe" %linking% /SUBSYSTEM:WINDOWS /MANIFEST:NO /STACK:2097152 comctl32.lib gdi32.lib shell32.lib user32.lib || goto failed
rc /nologo /fo "%work%\start.res" game_start.rc || goto failed
cl %options% /LD /Fo"%work%\\" game_start.c "%work%\start.res" /Fe"%out%\GameStart.dll" %linking% /MANIFEST:NO /IMPLIB:"%work%\start.lib" user32.lib || goto failed
cd ..\maker || goto failed
rc /nologo /fo "%work%\maker.res" patch_maker.rc || goto failed
cl %options% /Fo"%work%\\" patch_maker.c "%work%\maker.res" /Fe"%out%\PatchMaker.exe" %linking% /SUBSYSTEM:WINDOWS /MANIFEST:NO /STACK:2097152 /LARGEADDRESSAWARE comctl32.lib comdlg32.lib gdi32.lib ole32.lib shell32.lib user32.lib || goto failed
popd
rmdir /s /q "%work%"
exit /b 0
:failed
popd
rmdir /s /q "%work%"
exit /b 1
