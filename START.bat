@echo off
chcp 65001 >nul
title MessageLab
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo  Сначала запустите SETUP.bat
    pause
    exit /b 1
)

".venv\Scripts\python.exe" wizard.py
if errorlevel 1 pause
