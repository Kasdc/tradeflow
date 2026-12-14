@echo off
title Publicar Nova Versao - TradeFlow
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0PUBLICAR_VERSAO.ps1"
echo.
pause
