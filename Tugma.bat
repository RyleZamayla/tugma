@echo off
rem Windows: double-click to run Tugma (the Paluwagan reconciler) from the source folder (like Tugma.command on a Mac).
rem First run sets everything up (needs internet once). If Python isn't installed, a private copy is
rem downloaded into .python (nothing is installed in Windows, no admin rights needed).
setlocal
cd /d "%~dp0"
if exist .venv-win\Scripts\pythonw.exe if exist .venv-win\Scripts\paluwagan.exe goto run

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

echo First run: installing the app's parts ^(a few minutes^)...
if exist .venv-win rmdir /s /q .venv-win
%PYCMD% -m venv .venv-win && .venv-win\Scripts\python -m pip install -q --upgrade pip && .venv-win\Scripts\python -m pip install -q -e . || (echo Install failed - check the internet connection. & pause & exit /b 1)

:run
if not exist workspace\statements mkdir workspace\statements
start "" .venv-win\Scripts\pythonw.exe -m paluwagan.cli workspace
