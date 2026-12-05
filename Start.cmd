@echo off
setlocal
chcp 65001 >nul
title ПКПульт
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto deps
py -3.13 -c "import struct,sys;sys.exit(struct.calcsize('P') != 8)" >nul 2>nul
if errorlevel 1 goto missing
py -3.13 -m venv .venv
if errorlevel 1 goto failed
:deps
if exist ".venv\panel-offline-v1.ready" goto start
if not exist "wheels\*.whl" goto incomplete
".venv\Scripts\python.exe" -m pip --isolated --disable-pip-version-check install --no-index --find-links=wheels --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed
type nul > ".venv\panel-offline-v1.ready"
:start
".venv\Scripts\python.exe" start_panel.py
if errorlevel 1 goto failed
exit /b 0
:missing
echo Установите Python 3.13 для Windows x64 вместе с Python Launcher, затем откройте Start.cmd снова.
pause
exit /b 1
:incomplete
echo В папке wheels отсутствуют компоненты. Полностью распакуйте ПКПульт.zip и откройте Start.cmd снова.
pause
exit /b 1
:failed
echo Не удалось установить компоненты. Проверьте сообщение выше и версию Python 3.13 x64.
pause
exit /b 1
