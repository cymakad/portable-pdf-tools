@echo off
rem Portable PDF Tools - uninstaller (Windows)
rem Removes the Desktop / Start Menu shortcuts, the launcher
rem batch file and the .venv created by install.bat.
rem Your tool settings JSON files in tools\ are kept unless you
rem delete this whole folder yourself.
setlocal EnableExtensions
cd /d "%~dp0"
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

echo This removes the Portable PDF Tools shortcuts and .venv in:
echo   "%ROOT%"
set /p "CONFIRM=Continue? [y/N] "
if /i not "%CONFIRM%"=="y" (
    echo Cancelled.
    pause
    exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) {" ^
  "  $lnk = Join-Path $dir 'Portable PDF Tools.lnk';" ^
  "  if (Test-Path $lnk) { Remove-Item $lnk -Force } }"
if exist "%ROOT%\Portable PDF Tools.bat" del /q "%ROOT%\Portable PDF Tools.bat"
if exist "%ROOT%\.venv" rmdir /s /q "%ROOT%\.venv"

echo.
echo Done. Shortcuts, launcher and .venv removed.
echo To remove everything else, delete this folder:
echo   "%ROOT%"
pause
exit /b 0
