param(
    [string]$Origem = ""
)

$ErrorActionPreference = "Stop"
$baseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $baseDir

Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "             ATUALIZADOR DO TRADEFLOW" -ForegroundColor Cyan
Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "Seus dados pessoais serao preservados (Chave API, login do WhatsApp," -ForegroundColor Gray
Write-Host "historico enviados.json, grupos favoritos, De->Para e criterios)." -ForegroundColor Gray
Write-Host ""

# 1. Descobre a origem (parametro -> atualizacao_config.json -> escolha manual)
if (-not $Origem) {
    $cfgPath = Join-Path $baseDir "atualizacao_config.json"
    if (Test-Path $cfgPath) {
        try {
            $cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($cfg.origem_drive) { $Origem = $cfg.origem_drive.Trim() }
        } catch {}
    }
}

if (-not $Origem) {
    Write-Host "Nenhuma origem configurada em 'Config. Atualizacao (Drive)'." -ForegroundColor Yellow
    Write-Host "Cole o link do Google Drive / caminho da pasta ou aperte ENTER para escolher um .ZIP:"
    $digitado = Read-Host "Origem"
    if ($digitado.Trim()) {
        $Origem = $digitado.Trim().Trim('"')
    } else {
        Add-Type -AssemblyName System.Windows.Forms
        $dlg = New-Object System.Windows.Forms.OpenFileDialog
        $dlg.Title = "Selecione o arquivo .ZIP de atualizacao do TradeFlow"
        $dlg.Filter = "Arquivos ZIP (*.zip)|*.zip"
        if ($dlg.ShowDialog() -eq "OK") {
            $Origem = $dlg.FileName
        } else {
            Write-Host "Atualizacao cancelada." -ForegroundColor Yellow
            exit 0
        }
    }
}

Write-Host "Origem da atualizacao: $Origem" -ForegroundColor Cyan

# Fecha o TradeFlow caso esteja aberto
Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force

$tempRoot = Join-Path $env:TEMP ("tradeflow_upd_" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null

try {
    $pastaFonte = $null

    if ($Origem -match '^https?://') {
        $urlDownload = $Origem
        # Converte link padrao de arquivo do Google Drive para download direto
        if ($Origem -match 'drive\.google\.com/file/d/([^/]+)') {
            $urlDownload = "https://drive.google.com/uc?export=download&id=$($Matches[1])"
        } elseif ($Origem -match 'drive\.google\.com/open\?id=([^&]+)') {
            $urlDownload = "https://drive.google.com/uc?export=download&id=$($Matches[1])"
        } elseif ($Origem -match 'drive\.google\.com/drive/folders/') {
            Write-Host ""
            Write-Host "[AVISO] Links de PASTA do Google Drive nao permitem download automatico direto." -ForegroundColor Yellow
            Write-Host "Abrindo a pasta no seu navegador para voce baixar o .ZIP mais recente..." -ForegroundColor Yellow
            Start-Process $Origem
            Write-Host "Depois de baixar o .ZIP, arraste ele em cima do ATUALIZAR.bat (ou execute ATUALIZAR.bat e selecione o .ZIP)." -ForegroundColor Cyan
            exit 0
        }

        $zipBaixado = Join-Path $tempRoot "update.zip"
        Write-Host "Baixando pacote de atualizacao..." -ForegroundColor Cyan
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $urlDownload -OutFile $zipBaixado -UseBasicParsing

        # Verifica se o arquivo baixado e mesmo um ZIP (assinatura PK)
        $head = [System.IO.File]::ReadAllBytes($zipBaixado) | Select-Object -First 2
        if ($head.Count -lt 2 -or $head[0] -ne 0x50 -or $head[1] -ne 0x4B) {
            throw "O link nao retornou um arquivo .ZIP valido. Verifique se o link do Drive esta como 'Qualquer pessoa com o link'."
        }

        $extraido = Join-Path $tempRoot "extracted"
        Expand-Archive -Path $zipBaixado -DestinationPath $extraido -Force
        $pastaFonte = $extraido
    }
    elseif (Test-Path $Origem -PathType Leaf) {
        if ([IO.Path]::GetExtension($Origem).ToLower() -ne ".zip") {
            throw "Selecione um arquivo .ZIP ou uma pasta valida."
        }
        $extraido = Join-Path $tempRoot "extracted"
        Expand-Archive -Path $Origem -DestinationPath $extraido -Force
        $pastaFonte = $extraido
    }
    elseif (Test-Path $Origem -PathType Container) {
        # Se a pasta sincronizada tiver ZIPs de atualizacao, pega o mais recente
        $zipMaisRecente = Get-ChildItem $Origem -Filter "TradeFlow_*.zip" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($zipMaisRecente -and -not (Test-Path (Join-Path $Origem "interface_robo.py"))) {
            Write-Host "Usando pacote mais recente encontrado: $($zipMaisRecente.Name)" -ForegroundColor Cyan
            $extraido = Join-Path $tempRoot "extracted"
            Expand-Archive -Path $zipMaisRecente.FullName -DestinationPath $extraido -Force
            $pastaFonte = $extraido
        } else {
            $pastaFonte = $Origem
        }
    }
    else {
        throw "Origem nao encontrada: $Origem"
    }

    # Localiza a raiz real contendo interface_robo.py dentro do pacote extraido
    $marcador = Get-ChildItem -Path $pastaFonte -Filter "interface_robo.py" -Recurse | Select-Object -First 1
    if (-not $marcador) {
        throw "O pacote selecionado nao contem 'interface_robo.py'."
    }
    $raizCodigo = $marcador.DirectoryName

    # Lista branca de arquivos atualizaveis (NUNCA sobrescreve config.json, browser_profile, enviados.json, etc.)
    $arquivosPermitidos = @(
        "config.py",
        "ai_validator.py",
        "whatsapp_sender.py",
        "interface_robo.py",
        "updater.py",
        "versao.txt",
        "requirements.txt",
        "TradeFlow.bat",
        "TradeFlow_Debug.bat",
        "INSTALAR.bat",
        "LEIA-ME.txt",
        "atualizar_tradeflow.ps1"
    )

    $copiados = 0
    foreach ($nome in $arquivosPermitidos) {
        $src = Join-Path $raizCodigo $nome
        if (Test-Path $src) {
            Copy-Item -Path $src -Destination (Join-Path $baseDir $nome) -Force
            Write-Host "  [ATUALIZADO] $nome" -ForegroundColor Green
            $copiados++
        }
    }

    if ($copiados -eq 0) {
        throw "Nenhum arquivo valido encontrado para atualizar."
    }

    $pyVenv = Join-Path $baseDir "venv\Scripts\python.exe"
    if (Test-Path $pyVenv) {
        Write-Host ""
        Write-Host "Verificando bibliotecas e sintaxe..." -ForegroundColor Cyan
        & $pyVenv -m pip install -r (Join-Path $baseDir "requirements.txt") --quiet
        & $pyVenv -m py_compile (Join-Path $baseDir "config.py") (Join-Path $baseDir "ai_validator.py") (Join-Path $baseDir "whatsapp_sender.py") (Join-Path $baseDir "interface_robo.py")
    }

    Write-Host ""
    Write-Host "TradeFlow atualizado com sucesso ($copiados arquivo(s))!" -ForegroundColor Green
    Write-Host "Todos os seus dados pessoais e logins foram mantidos intactos." -ForegroundColor Green
}
finally {
    if (Test-Path $tempRoot) {
        Remove-Item $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}