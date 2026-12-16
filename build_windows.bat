@echo off
rem Builds the portable Windows app:  dist\Tugma\Tugma.exe
rem and a zip of it:                  dist\Tugma (Windows).zip
rem Run this ON WINDOWS (double-click it) from the project folder.
rem Needs internet the first time. If Python isn't installed, a private copy is downloaded
rem into .python (nothing is installed in Windows, no admin rights needed).
setlocal
cd /d "%~dp0"

rem --- find or download Python (see packaging\get_python.ps1) ---
set "PYSEL="
for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\get_python.ps1"`) do set "PYSEL=%%P"
if not defined PYSEL (
  echo.
  echo Couldn't get Python ^(see the message above^).
  pause & exit /b 1
)
if "%PYSEL%"=="local" (set PYCMD="%~dp0.python\python.exe") else (set "PYCMD=%PYSEL%")
echo Using Python: %PYSEL%

if exist .build-venv\Scripts\python.exe (
  .build-venv\Scripts\python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>&1 || rmdir /s /q .build-venv
)
if not exist .build-venv\Scripts\python.exe (
  echo Setting up the build tools ^(first time only, a few minutes^)...
  %PYCMD% -m venv .build-venv || (echo Could not create the build environment. & pause & exit /b 1)
)
.build-venv\Scripts\python -m pip install -q --upgrade pip
.build-venv\Scripts\python -m pip install -q pyinstaller . || (echo Installing the app's parts failed - check the internet connection. & pause & exit /b 1)

.build-venv\Scripts\pyinstaller packaging\paluwagan.spec --noconfirm --clean || (echo Build failed. & pause & exit /b 1)

rem the portable app keeps its data in a "workspace" folder beside the .exe
if not exist "dist\Tugma\workspace\statements" mkdir "dist\Tugma\workspace\statements"
copy /y "packaging\READ ME FIRST.txt" "dist\Tugma\" >nul

powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\Tugma' -DestinationPath 'dist\Tugma (Windows).zip'"
echo.
echo Done:
echo   dist\Tugma\Tugma.exe
echo   dist\Tugma (Windows).zip   ^(the empty app, no data - safe to copy to another PC^)
pause
