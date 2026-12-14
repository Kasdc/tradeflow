@echo off
setlocal EnableDelayedExpansion
title Instalador TradeFlow
cd /d "%~dp0"

echo =======================================================
echo           INSTALADOR AUTOMATICO - TRADEFLOW
echo =======================================================
echo.

REM Bloqueia execucao direta de dentro de um ZIP nao extraido
echo "%~dp0" | findstr /I "\\Temp\\" >nul
if %errorlevel%==0 (
    echo [ATENCAO] Voce abriu o instalador de dentro do arquivo .ZIP!
    echo.
    echo Feche esta janela, clique com o botao direito no arquivo .ZIP,
    echo escolha "Extrair Tudo..." e execute o INSTALAR.bat na pasta extraida.
    echo.
    pause
    exit /b 1
)

set "PY_CMD="
call :FIND_PYTHON

if not defined PY_CMD (
    echo [1/4] Python 3.10+ nao encontrado. Instalando Python 3.12 automaticamente...
    where winget >nul 2>&1
    if %errorlevel%==0 (
        echo       Tentando via winget ^(pode levar 1 a 2 minutos^)...
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements --silent
        call :FIND_PYTHON
    )
)

if not defined PY_CMD (
    echo       Baixando instalador oficial do Python 3.12 ^(sem exigir administrador^)...
    set "PY_INST=%TEMP%\python-3.12.8-amd64.exe"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' -OutFile $env:PY_INST -UseBasicParsing } catch { exit 1 }"
    if not exist "!PY_INST!" (
        echo [ERRO] Nao foi possivel baixar o Python. Verifique a internet ou firewall da empresa.
        pause
        exit /b 1
    )
    echo       Instalando Python em modo silencioso...
    "!PY_INST!" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0
    del /q "!PY_INST!" >nul 2>&1
    call :FIND_PYTHON
)

if not defined PY_CMD (
    echo [ERRO] O Python nao foi detectado apos a instalacao.
    echo Feche esta janela e abra o INSTALAR.bat novamente.
    pause
    exit /b 1
)

echo [1/4] Python detectado: !PY_CMD!
echo.

echo [2/4] Criando ambiente virtual ^(venv^)...
if exist "venv" (
    rmdir /s /q "venv"
)
call !PY_CMD! -m venv venv
if not exist "venv\Scripts\python.exe" (
    echo [ERRO] Falha ao criar ambiente virtual venv.
    pause
    exit /b 1
)

echo [3/4] Instalando bibliotecas e navegador do robo ^(aguarde^)...
"venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
"venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERRO] Falha ao instalar dependencias do Python.
    pause
    exit /b 1
)

"venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 (
    echo [ERRO] Falha ao baixar o navegador Chromium do Playwright.
    pause
    exit /b 1
)

echo [4/4] Criando atalho TradeFlow na Area de Trabalho...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$w = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop'); $s = $w.CreateShortcut((Join-Path $d 'TradeFlow.lnk')); $s.TargetPath = (Join-Path '%CD%' 'TradeFlow.bat'); $s.WorkingDirectory = '%CD%'; $s.Description = 'TradeFlow - Automacao OneTrade para WhatsApp'; $s.Save()"

echo.
echo =======================================================
echo     INSTALACAO CONCLUIDA COM SUCESSO!
echo =======================================================
echo Um atalho "TradeFlow" foi criado na sua Area de Trabalho.
echo Abrindo o TradeFlow agora...
echo.
start "" "venv\Scripts\pythonw.exe" "interface_robo.py"
timeout /t 4 >nul
exit /b 0

:FIND_PYTHON
for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
) do (
    if exist %%~P (
        %%~P -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
        if !errorlevel!==0 (
            set "PY_CMD=%%~P"
            goto :eof
        )
    )
)
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if %errorlevel%==0 (
    set "PY_CMD=py -3"
    goto :eof
)
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if %errorlevel%==0 (
    set "PY_CMD=python"
    goto :eof
)
goto :eof
