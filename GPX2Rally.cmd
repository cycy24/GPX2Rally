@echo off
title GPX2Rally
cd /d "%~dp0"
tools\python\python.exe src\gpx2rally\app.py
if errorlevel 1 pause
