@echo off
title Atualizador TradeFlow
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0atualizar_tradeflow.ps1" %*
echo.
pause
