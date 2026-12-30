@echo off
rem scripts\setup.bat            installs Mixdown and adds it to the Start menu
rem scripts\setup.bat --dev      makes .venv here for development and tests
rem scripts\setup.bat --remove   removes it
rem
rem Everything goes into %LOCALAPPDATA%\Mixdown, plus one Start menu entry.
setlocal
rem Stops cmd running a program from this folder instead of the real one.
set "NoDefaultCurrentDirectoryInExePath=1"
cd /d "%~dp0.."

if not defined MIXDOWN_HOME set "MIXDOWN_HOME=%LOCALAPPDATA%\Mixdown"
if not defined MIXDOWN_SHORTCUTS set "MIXDOWN_SHORTCUTS=%APPDATA%\Microsoft\Windows\Start Menu\Programs"
set "VENV=%MIXDOWN_HOME%\venv"
set "SHORTCUT=%MIXDOWN_SHORTCUTS%\Mixdown.lnk"
set "PIP_OPTIONS=--disable-pip-version-check --no-input"
set "MODE=%~1"

if /i "%MODE%"=="--remove" goto remove
if "%MODE%"=="" goto prepare
if /i "%MODE%"=="--dev" goto prepare
goto usage

:prepare
call :find_python
if not defined PYTHON call :offer "Python 3.11 or newer" Python.Python.3.13
if not defined PYTHON call :find_python
if not defined PYTHON goto no_python
echo Using Python: %PYTHON%

ffmpeg -version >nul 2>nul
if errorlevel 1 call :offer "ffmpeg" Gyan.FFmpeg

if /i "%MODE%"=="--dev" goto dev

if not exist "%VENV%" goto install
if exist "%VENV%\pyvenv.cfg" goto install
echo %VENV% isn't a Mixdown install, so it was left alone.
exit /b 1

:install
rem A running Mixdown locks its files. Builds without lifetime.py have no --stop.
if exist "%VENV%\Lib\site-packages\mixdown\lifetime.py" "%VENV%\Scripts\python.exe" -P -m mixdown --stop
"%PYTHON%" -m venv "%VENV%"
if errorlevel 1 exit /b 1
set "APP_PYTHON=%VENV%\Scripts\python.exe"
"%APP_PYTHON%" -m pip install %PIP_OPTIONS% --require-hashes --only-binary :all: -r requirements.txt
if errorlevel 1 exit /b 1
rem A leftover build folder would put old files into the install.
if exist "build\lib\mixdown" rmdir /s /q "build"
"%APP_PYTHON%" -m pip install %PIP_OPTIONS% --no-deps --no-index --no-build-isolation --force-reinstall .
if errorlevel 1 exit /b 1

if not exist "%MIXDOWN_SHORTCUTS%" mkdir "%MIXDOWN_SHORTCUTS%"
set "TARGET=%VENV%\Scripts\mixdown.exe"
set "START_IN=%VENV%\Scripts"
set "ICON=%VENV%\Lib\site-packages\mixdown\web\icon.ico"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SHORTCUT); $s.TargetPath = $env:TARGET; $s.Arguments = ''; $s.WorkingDirectory = $env:START_IN; $s.IconLocation = $env:ICON; $s.Description = 'Turn YouTube and Spotify links into MP3s'; $s.Save()"
if errorlevel 1 exit /b 1
echo.
echo Installed. Open Mixdown from the Start menu.
exit /b 0

:dev
"%PYTHON%" -m venv .venv
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m pip install %PIP_OPTIONS% --require-hashes --only-binary :all: -r requirements-dev.txt
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m pip install %PIP_OPTIONS% --no-deps --no-index --no-build-isolation -e .
if errorlevel 1 exit /b 1
echo.
echo Ready.
echo Tests: .venv\Scripts\python -m pytest
echo Run:   .venv\Scripts\python -m mixdown
exit /b 0

:remove
if exist "%VENV%\Lib\site-packages\mixdown\lifetime.py" "%VENV%\Scripts\python.exe" -P -m mixdown --stop
if exist "%SHORTCUT%" del "%SHORTCUT%"
if exist "%VENV%\pyvenv.cfg" rmdir /s /q "%VENV%"
if exist "%MIXDOWN_HOME%\updates\state.json" rmdir /s /q "%MIXDOWN_HOME%\updates"
if exist "%MIXDOWN_HOME%\mixdown.log" del "%MIXDOWN_HOME%\mixdown.log"
rmdir "%MIXDOWN_HOME%" 2>nul
echo Removed. Your MP3s are still in %USERPROFILE%\Mixdown.
exit /b 0

:usage
echo Usage: scripts\setup.bat [--dev ^| --remove]
exit /b 1

:no_python
echo Mixdown needs Python 3.11 or newer. Install it from python.org, then run this again.
exit /b 1

:find_python
set "PYTHON="
call :try_python py
call :try_python python
for %%V in (314 313 312 311) do (
    call :try_python "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
    call :try_python "%ProgramFiles%\Python%%V\python.exe"
)
exit /b 0

:try_python
if defined PYTHON exit /b 0
%1 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if "%errorlevel%"=="0" set "PYTHON=%~1"
exit /b 0

:offer
echo.
echo %~1 wasn't found.
choice /c YN /m "Install it now with winget"
if errorlevel 2 exit /b 0
winget install --id %2 -e --source winget
if errorlevel 1 echo winget couldn't install %~1. If it's already installed, open a new terminal and run this again.
exit /b 0
