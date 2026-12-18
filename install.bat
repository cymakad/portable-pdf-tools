@echo off
rem ============================================================
rem  Portable PDF Tools - one-click installer (Windows)
rem
rem  What it does (no admin rights needed, everything stays in
rem  this folder):
rem    1. Finds Python 3.10 or newer (py launcher, python, python3)
rem    2. Creates a .venv beside this script (kept if it exists)
rem    3. Installs requirements.txt into that venv
rem    4. Creates "Portable PDF Tools.bat" launcher plus Desktop
rem       and Start Menu shortcuts
rem  Re-running is safe: it updates dependencies in place and
rem  does not touch your settings files.
rem  Uninstall: run uninstall.bat, or just delete this folder
rem  and the shortcuts.
rem ============================================================
setlocal EnableExtensions
cd /d "%~dp0"
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

echo.
echo  Portable PDF Tools - installer
echo  ==============================
echo  Folder: "%ROOT%"
echo.

rem ---- 1. Find Python 3.10+ -----------------------------------
set "PYCMD="
call :try_python "py -3"
if not defined PYCMD call :try_python "python"
if not defined PYCMD call :try_python "python3"
if not defined PYCMD (
    echo  [ERROR] Python 3.10 or newer was not found.
    echo.
    echo  Please install Python from https://www.python.org/downloads/
    echo  and tick "Add python.exe to PATH" during setup,
    echo  then run install.bat again.
    echo.
    pause
    exit /b 1
)
echo  [OK] Using Python: %PYCMD%
%PYCMD% --version

rem ---- 2. Create venv (idempotent) ----------------------------
if exist "%ROOT%\.venv\Scripts\python.exe" (
    echo  [OK] Existing .venv found - reusing it.
) else (
    echo  Creating virtual environment in .venv ...
    %PYCMD% -m venv "%ROOT%\.venv"
    if errorlevel 1 (
        echo  [ERROR] Could not create the virtual environment.
        pause
        exit /b 1
    )
)
set "VPY=%ROOT%\.venv\Scripts\python.exe"
set "VPYW=%ROOT%\.venv\Scripts\pythonw.exe"
if not exist "%VPYW%" set "VPYW=%VPY%"

rem ---- 3. Install dependencies --------------------------------
echo  Installing dependencies from requirements.txt ...
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r "%ROOT%\requirements.txt"
if errorlevel 1 (
    echo  [ERROR] Dependency installation failed.
    echo  Check your internet connection and run install.bat again.
    pause
    exit /b 1
)

rem ---- 4. Launcher batch file ---------------------------------
> "%ROOT%\Portable PDF Tools.bat" echo @echo off
>>"%ROOT%\Portable PDF Tools.bat" echo rem Portable PDF Tools launcher - created by install.bat
>>"%ROOT%\Portable PDF Tools.bat" echo cd /d "%%~dp0"
>>"%ROOT%\Portable PDF Tools.bat" echo start "" "%%~dp0.venv\Scripts\pythonw.exe" "%%~dp0launcher.pyw"
echo  [OK] Created "Portable PDF Tools.bat"

rem ---- 5. Shortcuts (Desktop + Start Menu, best effort) -------
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) {" ^
  "  $lnk = $ws.CreateShortcut((Join-Path $dir 'Portable PDF Tools.lnk'));" ^
  "  $lnk.TargetPath = '%VPYW%';" ^
  "  $lnk.Arguments = '\"%ROOT%\launcher.pyw\"';" ^
  "  $lnk.WorkingDirectory = '%ROOT%';" ^
  "  $lnk.Description = 'Portable PDF Tools - 100%% local PDF utilities';" ^
  "  $lnk.Save() }"
if errorlevel 1 (
    echo  [WARN] Could not create shortcuts - use "Portable PDF Tools.bat" instead.
) else (
    echo  [OK] Created Desktop and Start Menu shortcuts.
)

echo.
echo  ============================================================
echo   Install complete.
echo   Run it from the Desktop / Start Menu shortcut
echo   "Portable PDF Tools", or double-click
echo   "Portable PDF Tools.bat" in this folder.
echo   Everything runs locally - your files never leave
echo   this computer.
echo  ============================================================
echo.
pause
exit /b 0

rem ---- helper: accept %1 as PYCMD if it is Python 3.10+ -------
:try_python
%~1 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=%~1"
exit /b 0
