@echo off
title TradeFlow (Modo Debug)
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
    echo [ERRO] Execute primeiro o arquivo INSTALAR.bat.
    pause
    exit /b 1
)
".\venv\Scripts\python.exe" "interface_robo.py"
pause
