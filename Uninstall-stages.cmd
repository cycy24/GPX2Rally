@echo off
title GPX2Rally - secours
cd /d "%~dp0"
echo Retire toutes vos routes du jeu. Elles restent enregistrees dans le dossier routes.
tools\pwsh\pwsh.exe -NoProfile -ExecutionPolicy Bypass -File build.ps1 -Desinstaller
pause
