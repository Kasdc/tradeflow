@echo off
title TradeFlow
cd /d "%~dp0"

if not exist "interface_robo.py" (
    echo [ERRO] Arquivo interface_robo.py nao encontrado em: %CD%
    pause
    exit /b 1
)

if not exist "venv\Scripts\pythonw.exe" (
    echo [AVISO] O TradeFlow ainda nao foi instalado neste computador.
    echo Execute primeiro o arquivo INSTALAR.bat.
    pause
    exit /b 1
)

start "" "venv\Scripts\pythonw.exe" "interface_robo.py"
