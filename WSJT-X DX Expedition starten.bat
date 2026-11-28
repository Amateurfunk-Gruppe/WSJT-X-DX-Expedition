@echo off
rem WSJT-X DX Expedition ohne Konsolenfenster starten
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 "WSJT-X DX Expedition.pyw" & exit /b)
where pythonw >nul 2>nul && (start "" pythonw "WSJT-X DX Expedition.pyw" & exit /b)
start "" python "WSJT-X DX Expedition.pyw"
