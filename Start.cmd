@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto deps
py -3.13 -c "import struct,sys;sys.exit(struct.calcsize('P') != 8)" >nul 2>nul
if errorlevel 1 goto missing
py -3.13 -m venv .venv
if errorlevel 1 goto failed
:deps
if exist ".venv\panel-v1.ready" goto start
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
type nul > ".venv\panel-v1.ready"
:start
".venv\Scripts\python.exe" panel.py
pause
exit /b
:missing
echo Установите Python 3.13 для Windows x64 вместе с Python Launcher, затем откройте Start.cmd снова.
pause
exit /b 1
:failed
echo Не удалось подготовить бота. Проверьте подключение к интернету и сообщение выше.
pause
exit /b 1
