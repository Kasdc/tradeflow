$ErrorActionPreference = "Stop"
$projeto   = Split-Path -Parent $MyInvocation.MyCommand.Path
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
Set-Location $projeto

$versaoAtual = if (Test-Path "versao.txt") { (Get-Content "versao.txt" -Raw).Trim() } else { "1.0.0" }
Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "         PUBLICAR NOVA VERSAO - TRADEFLOW" -ForegroundColor Cyan
Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "Versao atual: v$versaoAtual" -ForegroundColor Yellow

$novaVersao = (Read-Host "Digite o numero da nova versao (ex: 1.1.0)").Trim().TrimStart("v", "V")
if (-not $novaVersao) { throw "Versao invalida." }

$notas = (Read-Host "Resumo do que mudou nesta versao (aparece para a equipe)").Trim()
if (-not $notas) { $notas = "Melhorias e correcoes gerais." }

# 1. Atualiza versao.txt e valida sintaxe
[System.IO.File]::WriteAllText((Join-Path $projeto "versao.txt"), $novaVersao, $utf8NoBom)
$pyVenv = Join-Path $projeto "venv\Scripts\python.exe"
& $pyVenv -m py_compile config.py ai_validator.py whatsapp_sender.py interface_robo.py updater.py

# 2. Gera os pacotes ZIP limpos
& (Join-Path $projeto "GERAR_PACOTE_EQUIPE.ps1")

$distDir = Join-Path $projeto "Distribuicao"
$zipUpd  = Get-ChildItem $distDir -Filter "TradeFlow_Atualizacao_*.zip" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$zipTag  = Join-Path $distDir "TradeFlow_Atualizacao_v$novaVersao.zip"
Copy-Item $zipUpd.FullName $zipTag -Force

# 3. Envia commit e tag para o GitHub (se git estiver configurado)
$repo = ""
if (Test-Path "atualizacao_config.json") {
    try { $repo = (Get-Content "atualizacao_config.json" -Raw | ConvertFrom-Json).github_repo.Trim() } catch {}
}

$temGit = [bool](Get-Command git -ErrorAction SilentlyContinue)
$temGh  = [bool](Get-Command gh -ErrorAction SilentlyContinue)

if ($temGit -and (Test-Path ".git")) {
    git add -A
    $mudancas = git status --porcelain
    if ($mudancas) {
        git commit -m "Release v$novaVersao - $notas"
    }
    git push origin main
    git tag -f "v$novaVersao"
    git push -f origin "v$novaVersao"

    if ($temGh) {
        Write-Host "Publicando Release v$novaVersao no GitHub via gh CLI..." -ForegroundColor Cyan
        gh release create "v$novaVersao" "$zipTag" --title "TradeFlow v$novaVersao" --notes "$notas"
        Write-Host ""
        Write-Host "PUBLICADO! Na proxima vez que a equipe abrir o TradeFlow, o aviso de atualizacao aparecera sozinho." -ForegroundColor Green
        exit 0
    }
}

Write-Host ""
Write-Host "Pacote pronto: $zipTag" -ForegroundColor Green
if ($repo) {
    $urlRel = "https://github.com/$repo/releases/new?tag=v$novaVersao&title=TradeFlow+v$novaVersao"
    Write-Host "Abrindo pagina de Release no GitHub para voce apenas arrastar o arquivo ZIP..." -ForegroundColor Cyan
    Start-Process $urlRel
}