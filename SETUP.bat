@echo off
chcp 65001 >nul
title MessageLab — Установка
cd /d "%~dp0"

echo.
echo  ========================================
echo    MessageLab — первая установка
echo  ========================================
echo.

:: Проверка Python
where py >nul 2>&1
if %errorlevel%==0 (
    set PYTHON=py
    goto :found_python
)
where python >nul 2>&1
if %errorlevel%==0 (
    set PYTHON=python
    goto :found_python
)

echo  [ОШИБКА] Python не найден!
echo.
echo  Скачайте Python 3.10+ с https://www.python.org/downloads/
echo  При установке отметьте "Add Python to PATH"
echo.
pause
exit /b 1

:found_python
echo  Python найден: %PYTHON%
%PYTHON% --version
echo.

:: Виртуальное окружение
if not exist ".venv\Scripts\python.exe" (
    echo  Создаю виртуальное окружение...
    %PYTHON% -m venv .venv
    if errorlevel 1 (
        echo  [ОШИБКА] Не удалось создать .venv
        pause
        exit /b 1
    )
)

echo  Устанавливаю зависимости...
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt -q
if errorlevel 1 (
    echo  [ОШИБКА] Не удалось установить зависимости
    pause
    exit /b 1
)

if not exist "reports" mkdir reports

echo.
echo  ========================================
echo    Установка завершена!
echo  ========================================
echo.
echo  Дальше запустите START.bat
echo.

:: Мастер настройки API ключей
".venv\Scripts\python.exe" wizard.py
pause
