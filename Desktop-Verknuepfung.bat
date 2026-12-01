@echo off
rem Legt die Verknuepfung "WSJT-X DX Expedition" mit dem Programmsymbol auf den Desktop.
cd /d "%~dp0"
if not exist "%~dp0dxmonitor.ico" (echo  dxmonitor.ico fehlt im Programmordner. & pause & exit /b 1)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'WSJT-X DX Expedition.lnk')); $s.TargetPath='%~dp0WSJT-X DX Expedition starten.bat'; $s.WorkingDirectory='%~dp0.'; $s.IconLocation='%~dp0dxmonitor.ico,0'; $s.WindowStyle=7; $s.Description='WSJT-X DX Expedition by DN9REH'; $s.Save()"
echo.
echo  Die Verknuepfung "WSJT-X DX Expedition" mit dem Programmsymbol liegt jetzt auf dem Desktop.
echo  Die alte Verknuepfung "WSJT-X DX Expedition starten.bat - Verknuepfung" kannst du loeschen.
echo.
pause
