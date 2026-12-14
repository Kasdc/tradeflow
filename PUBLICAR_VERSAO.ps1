param([string]$Mensagem = "")

$ErrorActionPreference = "Stop"
$projeto   = if ($PSScriptRoot) { $PSScriptRoot } else { "C:\@Projetos\tradeflow" }
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
Set-Location $projeto

Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "         PUBLICACAO AUTOMATICA - TRADEFLOW" -ForegroundColor Cyan
Write-Host "=======================================================" -ForegroundColor Cyan

# 1. Testa compilacao e importacao real antes de subir qualquer coisa
Write-Host "[1/3] Validando codigo Python..." -ForegroundColor Cyan
$pyVenv = Join-Path $projeto "venv\Scripts\python.exe"
& $pyVenv -m py_compile config.py ai_validator.py whatsapp_sender.py updater.py interface_robo.py
if ($LASTEXITCODE -ne 0) { throw "Erro de sintaxe detectado. Publicacao cancelada." }

& $pyVenv -c "import config, ai_validator, whatsapp_sender, updater, interface_robo"
if ($LASTEXITCODE -ne 0) { throw "Erro ao importar modulos. Publicacao cancelada." }

# 2. Verifica o que mudou desde a ultima tag
$ultimaTag = ""
try {
    $t = git describe --tags --abbrev=0 2>$null
    if ($LASTEXITCODE -eq 0 -and $t) { $ultimaTag = $t.Trim() }
} catch {}

$arquivosMudados = New-Object System.Collections.Generic.HashSet[string]([System.StringComparer]::OrdinalIgnoreCase)

git status --porcelain | ForEach-Object {
    if ($_.Length -gt 3) {
        $arq = $_.Substring(3).Trim().Trim('"')
        if ($arq -match " -> ") { $arq = ($arq -split " -> ")[-1].Trim('"') }
        [void]$arquivosMudados.Add((Split-Path $arq -Leaf))
    }
}

if ($ultimaTag) {
    git diff --name-only "$ultimaTag..HEAD" 2>$null | ForEach-Object {
        if ($_.Trim()) { [void]$arquivosMudados.Add((Split-Path $_.Trim() -Leaf)) }
    }
}

[void]$arquivosMudados.Remove("versao.txt")
if ($arquivosMudados.Count -eq 0) {
    Write-Host "Nenhuma alteracao pendente desde $ultimaTag. Nada para publicar!" -ForegroundColor Yellow
    exit 0
}

# 3. Calcula automaticamente a proxima versao (+1)
$vLocalStr = if (Test-Path "versao.txt") { (Get-Content "versao.txt" -Raw).Trim().TrimStart("v","V") } else { "1.0.0" }
$vTagStr   = if ($ultimaTag) { $ultimaTag.Trim().TrimStart("v","V") } else { "0.0.0" }

try { $vBase = [version]$vLocalStr } catch { $vBase = [version]"1.0.0" }
try {
    $vTagObj = [version]$vTagStr
    if ($vTagObj -gt $vBase) { $vBase = $vTagObj }
} catch {}

$patchAtual = if ($vBase.Build -ge 0) { $vBase.Build } else { 0 }
$novaVersao = "$($vBase.Major).$($vBase.Minor).$($patchAtual + 1)"

# 4. Monta a descricao automatica em portugues com base nos arquivos alterados
if ($Mensagem.Trim()) {
    $notas = $Mensagem.Trim()
} else {
    $mapaDescricoes = [ordered]@{
        "ai_validator.py"    = "- Ajustes nos critérios de validação de fotos da IA"
        "criterios_ia.json"  = "- Ajustes nos critérios de validação de fotos da IA"
        "whatsapp_sender.py" = "- Melhorias no envio automático pelo WhatsApp"
        "interface_robo.py"  = "- Melhorias no painel do TradeFlow e coleta do OneTrade"
        "updater.py"         = "- Melhorias no sistema de atualização automática"
        "config.py"          = "- Ajustes internos de configuração"
        "INSTALAR.bat"       = "- Melhorias nos scripts de instalação"
        "ATUALIZAR.bat"      = "- Melhorias nos scripts de atualização"
    }
    $topicos = New-Object System.Collections.Generic.List[string]
    foreach ($chave in $mapaDescricoes.Keys) {
        if ($arquivosMudados.Contains($chave) -and -not $topicos.Contains($mapaDescricoes[$chave])) {
            $topicos.Add($mapaDescricoes[$chave])
        }
    }
    if ($topicos.Count -eq 0) {
        $topicos.Add("- Melhorias e correções gerais no sistema")
    }
    $notas = ($topicos -join "`n")
}

Write-Host "[2/3] Publicando v$novaVersao..." -ForegroundColor Cyan
Write-Host "Resumo gerado automaticamente:" -ForegroundColor Gray
Write-Host $notas -ForegroundColor Yellow

[System.IO.File]::WriteAllText((Join-Path $projeto "versao.txt"), $novaVersao, $utf8NoBom)

git add -A
if (git status --porcelain) {
    git commit -m "Release v$novaVersao"
}
git push origin main
git tag -fa "v$novaVersao" -m $notas
git push -f origin "v$novaVersao"

$urlRel = "https://" + "github.com/Kasdc/tradeflow/releases"
Write-Host ""
Write-Host "[3/3] CONCLUIDO! Versao v$novaVersao enviada com sucesso." -ForegroundColor Green
Write-Host "      O GitHub ja esta criando a Release com o ZIP automaticamente (~20s): $urlRel" -ForegroundColor Green