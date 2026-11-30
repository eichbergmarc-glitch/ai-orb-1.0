@echo off
REM ===========================================================================
REM  Synapse-Modell auf den Oracle-Server hochladen (23.11.2026)
REM  Voraussetzung: Server mit oracle-synapse-einrichten.sh eingerichtet,
REM  Tailscale laeuft auf diesem PC. Die GGUF-Datei liegt in Downloads.
REM ===========================================================================
setlocal
title Synapse-Modell zum Oracle-Server
set "SERVER=ubuntu@synapse-cloud"
set "DATEI="
for %%F in ("%USERPROFILE%\Downloads\synapse-v4-Q4_K_M.gguf" "%USERPROFILE%\Downloads\synapse-v2-Q4_K_M.gguf") do (
  if not defined DATEI if exist %%F set "DATEI=%%~F"
)
if not defined DATEI (
  echo   Keine synapse-v4- oder v2-GGUF-Datei in Downloads gefunden.
  pause & exit /b 1
)
set "BAUPLAN=%~dp0training\Modelfile-v4"
echo %DATEI% | find "v2" >nul && set "BAUPLAN=%~dp0training\Modelfile-v2"
echo   [1/3] Ordner auf dem Server anlegen ...
ssh %SERVER% "mkdir -p ~/synapse" || (echo Verbindung zu synapse-cloud fehlgeschlagen - laeuft Tailscale? & pause & exit /b 1)
echo   [2/3] Lade %DATEI% hoch (2-3 GB, je nach Leitung 5-30 Minuten) ...
scp "%DATEI%" "%BAUPLAN%" "%~dp0training\synapse-modell-anlegen.sh" %SERVER%:~/synapse/ || (pause & exit /b 1)
echo   [3/3] Modell auf dem Server anlegen ...
ssh %SERVER% "bash ~/synapse/synapse-modell-anlegen.sh"
echo.
echo   Fertig. Synapse nutzt den Server automatisch, sobald der Orb neu gestartet ist.
pause
