@echo off
rem Einmalig: Qt-Bibliothek (PyQt5) und numpy fuer WSJT-X DX Expedition installieren
cd /d "%~dp0"
echo Installiere PyQt5 und numpy ...
echo.
where py >nul 2>nul && (py -3 -m pip install --user --upgrade PyQt5 numpy) || (python -m pip install --user --upgrade PyQt5 numpy)
echo.
if errorlevel 1 (
  echo Die Installation hat nicht geklappt. Bitte die Meldung oben abfotografieren und schicken.
) else (
  echo Fertig. Jetzt "WSJT-X DX Expedition starten" doppelklicken.
)
echo.
pause
