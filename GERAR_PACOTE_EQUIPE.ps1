$ErrorActionPreference = "Stop"
$projeto   = Split-Path -Parent $MyInvocation.MyCommand.Path
$distDir   = Join-Path $projeto "Distribuicao"
$dataTag   = Get-Date -Format "yyyy-MM-dd"
$utf8NoBom = New-Object System.Text.UTF8Encoding $false

New-Item -ItemType Directory -Path $distDir -Force | Out-Null

# Valida sintaxe antes de empacotar
$pyVenv = Join-Path $projeto "venv\Scripts\python.exe"
if (Test-Path $pyVenv) {
    & $pyVenv -m py_compile (Join-Path $projeto "config.py") (Join-Path $projeto "ai_validator.py") (Join-Path $projeto "whatsapp_sender.py") (Join-Path $projeto "interface_robo.py")
}

$arquivosBase = @(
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
    "ATUALIZAR.bat",
    "atualizar_tradeflow.ps1",
    "LEIA-ME.txt"
)

# --- A) PACOTE COMPLETO DE INSTALACAO PARA A EQUIPE ---
$stageFull = Join-Path $env:TEMP ("tradeflow_pkg_full_" + [Guid]::NewGuid().ToString("N").Substring(0, 6))
$pastaFull = Join-Path $stageFull "TradeFlow"
New-Item -ItemType Directory -Path $pastaFull -Force | Out-Null

foreach ($arq in $arquivosBase) {
    $src = Join-Path $projeto $arq
    if (-not (Test-Path $src)) { throw "Arquivo obrigatorio ausente: $arq" }
    Copy-Item $src (Join-Path $pastaFull $arq) -Force
}

# config.json LIMPO (SEM sua chave API)
$cfgLimpo = [ordered]@{
    GEMINI_API_KEY             = ""
    PAUSA_ENTRE_LOJAS_SEGUNDOS = 5
    ULTIMO_GRUPO               = ""
    IA_FAIL_CLOSED             = $false
}
[System.IO.File]::WriteAllText((Join-Path $pastaFull "config.json"), ($cfgLimpo | ConvertTo-Json -Depth 3), $utf8NoBom)

# Leva os seus criterios da IA como "Padrao da Equipe"
$critSrc = Join-Path $projeto "criterios_ia.json"
if (Test-Path $critSrc) {
    try {
        $critObj = Get-Content $critSrc -Raw -Encoding UTF8 | ConvertFrom-Json
        $critPadrao = [ordered]@{
            nivel    = "Padrão da Equipe"
            giro     = $critObj.giro
            execucao = $critObj.execucao
        }
        [System.IO.File]::WriteAllText((Join-Path $pastaFull "criterios_ia.json"), ($critPadrao | ConvertTo-Json -Depth 3), $utf8NoBom)
    } catch {}
}

# Leva o link/pasta de atualizacao do Drive se voce ja configurou
$updSrc = Join-Path $projeto "atualizacao_config.json"
if (Test-Path $updSrc) {
    Copy-Item $updSrc (Join-Path $pastaFull "atualizacao_config.json") -Force
}

$zipFull = Join-Path $distDir "TradeFlow_Instalacao_Equipe_$dataTag.zip"
if (Test-Path $zipFull) { Remove-Item $zipFull -Force }
Compress-Archive -Path $pastaFull -DestinationPath $zipFull -Force

# --- B) PACOTE LEVE DE ATUALIZACAO (PARA SUBIR NO GOOGLE DRIVE) ---
$stageUpd = Join-Path $env:TEMP ("tradeflow_pkg_upd_" + [Guid]::NewGuid().ToString("N").Substring(0, 6))
New-Item -ItemType Directory -Path $stageUpd -Force | Out-Null

foreach ($arq in $arquivosBase) {
    Copy-Item (Join-Path $projeto $arq) (Join-Path $stageUpd $arq) -Force
}

$zipUpd = Join-Path $distDir "TradeFlow_Atualizacao_$dataTag.zip"
if (Test-Path $zipUpd) { Remove-Item $zipUpd -Force }
Compress-Archive -Path (Join-Path $stageUpd "*") -DestinationPath $zipUpd -Force

# Limpa temporarios
Remove-Item $stageFull, $stageUpd -Recurse -Force -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "Pacotes gerados com sucesso em: $distDir" -ForegroundColor Green
Write-Host "  1. Instalacao (novos colegas): $(Split-Path $zipFull -Leaf)" -ForegroundColor Cyan
Write-Host "  2. Atualizacao (Google Drive): $(Split-Path $zipUpd -Leaf)" -ForegroundColor Cyan
Write-Host ""
Write-Host "Confirmacao de privacidade: NENHUM arquivo pessoal (chave API, browser_profile, enviados.json, downloads ou venv) foi incluido." -ForegroundColor Yellow

Start-Process explorer.exe $distDir