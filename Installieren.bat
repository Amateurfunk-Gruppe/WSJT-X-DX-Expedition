@echo off
rem Einmalig: Python (falls noetig), Qt-Bibliothek (PyQt5) und numpy fuer WSJT-X DX Expedition installieren
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title WSJT-X DX Expedition - Installation
echo.
echo  WSJT-X DX Expedition - Installation
echo  ===================================
echo.

rem ---- 1. Ein echtes Python suchen -------------------------------------------
rem  Achtung: Windows hat oft einen Platzhalter "python", der nur den Microsoft Store
rem  oeffnet ("Python wurde nicht gefunden ..."). Der zaehlt nicht.
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY (
  python --version >nul 2>nul && set "PY=python"
)
if not defined PY (
  for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%D\python.exe" set "PY="%%D\python.exe""
  )
)
if not defined PY (
  for /d %%D in ("%ProgramFiles%\Python3*") do (
    if exist "%%D\python.exe" set "PY="%%D\python.exe""
  )
)
if defined PY goto :python_da

rem ---- 2. Kein Python: automatisch von python.org holen und mit installieren ---
echo  Auf diesem Rechner ist noch kein Python installiert - es wird jetzt mit installiert.
echo  Python 3.12 von python.org, nur fuer diesen Benutzer, ohne Administratorrechte (ca. 27 MB).
echo.
set "PYEXE=%TEMP%\python-3.12.10-amd64.exe"
echo.
echo  Lade Python herunter ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile '%PYEXE%'"
if not exist "%PYEXE%" (
  echo.
  echo  Der Download hat nicht geklappt ^(Internet?^). Bitte Python selbst installieren:
  echo  https://www.python.org/downloads/  - Haken "Add python.exe to PATH" setzen.
  echo.
  pause
  exit /b 1
)
echo  Installiere Python ^(dauert ein bis zwei Minuten^) ...
"%PYEXE%" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_pip=1 Include_test=0
del "%PYEXE%" >nul 2>nul
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
  set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
) else (
  echo.
  echo  Python liess sich nicht installieren. Bitte selbst installieren:
  echo  https://www.python.org/downloads/  - Haken "Add python.exe to PATH" setzen.
  echo.
  pause
  exit /b 1
)
echo  Python ist installiert.
echo.

:python_da
rem ---- 3. PyQt5 und numpy ------------------------------------------------------
echo  Python gefunden:
%PY% --version
echo.
echo  Installiere PyQt5 und numpy ...
echo.
%PY% -m pip install --user --upgrade --disable-pip-version-check PyQt5 numpy
if errorlevel 1 (
  echo.
  echo  Die Installation hat nicht geklappt. Bitte die Meldung oben abfotografieren und schicken.
  echo.
  pause
  exit /b 1
)

rem ---- 4. Sprachausgabe: Piper mit der Stimme Thorsten -------------------------
rem  Gibt es schon (eigener Ordner piper oder der vom Amateurfunk-Trainer): nichts tun.
if exist "%~dp0piper\piper.exe" goto :piper_da
if exist "%USERPROFILE%\Desktop\Amateurfunk-Trainer\piper\piper.exe" goto :piper_da
if exist "%USERPROFILE%\OneDrive\Desktop\Amateurfunk-Trainer\piper\piper.exe" goto :piper_da
echo.
echo  Lade die Sprachausgabe Piper mit der Stimme Thorsten (ca. 85 MB) ...
set "PZIP=%TEMP%\piper_windows_amd64.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip' -OutFile '%PZIP%'; Expand-Archive -Force '%PZIP%' '%~dp0.'; $v='https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/de/de_DE/thorsten/medium/de_DE-thorsten-medium.onnx'; Invoke-WebRequest -UseBasicParsing $v -OutFile '%~dp0piper\de_DE-thorsten-medium.onnx'; Invoke-WebRequest -UseBasicParsing ($v + '.json') -OutFile '%~dp0piper\de_DE-thorsten-medium.onnx.json'"
del "%PZIP%" >nul 2>nul
if exist "%~dp0piper\de_DE-thorsten-medium.onnx.json" (
  echo  Piper-Stimme Thorsten ist installiert.
) else (
  echo  Die Piper-Stimme konnte nicht geladen werden - das Programm spricht dann mit der Windows-Stimme.
)
:piper_da

rem ---- 5. Verknuepfung mit eigenem Symbol auf dem Desktop -----------------------
if exist "%~dp0dxmonitor.ico" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'WSJT-X DX Expedition.lnk')); $s.TargetPath='%~dp0WSJT-X DX Expedition starten.bat'; $s.WorkingDirectory='%~dp0.'; $s.IconLocation='%~dp0dxmonitor.ico,0'; $s.WindowStyle=7; $s.Description='WSJT-X DX Expedition by DN9REH'; $s.Save()" && echo  Verknuepfung "WSJT-X DX Expedition" mit Symbol liegt auf dem Desktop.
)

echo.
echo  Fertig. Jetzt "WSJT-X DX Expedition" auf dem Desktop doppelklicken.
echo.
pause
