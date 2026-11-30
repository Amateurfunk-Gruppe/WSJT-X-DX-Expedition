@echo off
rem WSJT-X DX Expedition ohne Konsolenfenster starten
cd /d "%~dp0"
pyw -3 --version >nul 2>nul && (start "" pyw -3 "WSJT-X DX Expedition.pyw" & exit /b)
pythonw --version >nul 2>nul && (start "" pythonw "WSJT-X DX Expedition.pyw" & exit /b)
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%D\pythonw.exe" (start "" "%%D\pythonw.exe" "WSJT-X DX Expedition.pyw" & exit /b)
)
python --version >nul 2>nul && (start "" python "WSJT-X DX Expedition.pyw" & exit /b)
echo Python wurde nicht gefunden. Bitte zuerst Installieren.bat starten.
pause
