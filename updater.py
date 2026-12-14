import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import requests
import config

VERSAO_FILE = os.path.join(config.BASE_DIR, "versao.txt")
ATUALIZACAO_FILE = os.path.join(config.BASE_DIR, "atualizacao_config.json")
API_GITHUB = "https://" + "api.github.com"

EXTENSOES_ATUALIZAVEIS = (".py", ".bat", ".ps1", ".txt")
ARQUIVOS_DEV_IGNORADOS = {
    "PUBLICAR.bat",
    "PUBLICAR_VERSAO.ps1",
    "GERAR_PACOTE_EQUIPE.ps1",
    "01_setup_login.py",
    "02_inspecionar_onetrade.py",
    "robo_envio.py",
    "testar_tudo.py",
}


def ler_versao_local() -> str:
    if os.path.exists(VERSAO_FILE):
        try:
            with open(VERSAO_FILE, "r", encoding="utf-8") as f:
                v = f.read().strip().lstrip("vV")
                if v:
                    return v
        except Exception:
            pass
    return "1.0.0"


def ler_repo_github() -> str:
    if os.path.exists(ATUALIZACAO_FILE):
        try:
            with open(ATUALIZACAO_FILE, "r", encoding="utf-8") as f:
                dados = json.load(f)
                repo = (dados.get("github_repo") or "").strip()
                repo = re.sub(r"^https?://github\.com/", "", repo, flags=re.IGNORECASE).strip("/")
                if repo.endswith(".git"):
                    repo = repo[:-4]
                return repo
        except Exception:
            pass
    return ""


def salvar_repo_github(repo: str) -> str:
    repo = (repo or "").strip()
    repo = re.sub(r"^https?://github\.com/", "", repo, flags=re.IGNORECASE).strip("/")
    if repo.endswith(".git"):
        repo = repo[:-4]

    dados = {"github_repo": repo, "origem_drive": ""}
    if os.path.exists(ATUALIZACAO_FILE):
        try:
            with open(ATUALIZACAO_FILE, "r", encoding="utf-8") as f:
                atual = json.load(f)
                if isinstance(atual, dict):
                    dados.update(atual)
        except Exception:
            pass
    dados["github_repo"] = repo
    config.salvar_json_atomico(ATUALIZACAO_FILE, dados)
    return repo


def _parse_versao(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", (v or "").lstrip("vV"))
    return tuple(int(n) for n in nums) if nums else (0,)


def eh_versao_mais_nova(versao_local: str, versao_remota: str) -> bool:
    a = _parse_versao(versao_local)
    b = _parse_versao(versao_remota)
    tam = max(len(a), len(b))
    a += (0,) * (tam - len(a))
    b += (0,) * (tam - len(b))
    return b > a


def verificar_atualizacao(timeout: float = 8.0) -> dict | None:
    repo = ler_repo_github()
    if not repo or "/" not in repo:
        return None

    url = f"{API_GITHUB}/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "TradeFlow-Updater",
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    rel = resp.json()

    versao_local = ler_versao_local()
    versao_nova = (rel.get("tag_name") or rel.get("name") or "").strip().lstrip("vV")
    if not versao_nova or not eh_versao_mais_nova(versao_local, versao_nova):
        return None

    download_url = ""
    assets = rel.get("assets") or []
    for a in assets:
        nome = (a.get("name") or "").lower()
        if "atualizacao" in nome and nome.endswith(".zip"):
            download_url = a.get("browser_download_url", "")
            break
    if not download_url:
        for a in assets:
            nome = (a.get("name") or "").lower()
            if nome.endswith(".zip") and "instalacao" not in nome:
                download_url = a.get("browser_download_url", "")
                break
    if not download_url:
        download_url = rel.get("zipball_url", "")

    if not download_url:
        return None

    return {
        "repo": repo,
        "versao_atual": versao_local,
        "versao_nova": versao_nova,
        "notas": (rel.get("body") or "Melhorias e correções gerais.").strip(),
        "download_url": download_url,
    }


def baixar_e_aplicar_atualizacao(download_url: str, versao_nova: str) -> int:
    headers = {"User-Agent": "TradeFlow-Updater"}
    temp_dir = tempfile.mkdtemp(prefix="tradeflow_git_upd_")
    try:
        zip_path = os.path.join(temp_dir, "update.zip")
        with requests.get(download_url, headers=headers, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(zip_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)

        if not zipfile.is_zipfile(zip_path):
            raise RuntimeError("O arquivo baixado do GitHub não é um .zip válido.")

        extracao = os.path.join(temp_dir, "src")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extracao)

        raiz_codigo = None
        for raiz, _dirs, arqs in os.walk(extracao):
            if "interface_robo.py" in arqs:
                raiz_codigo = raiz
                break

        if not raiz_codigo:
            raise RuntimeError("Pacote inválido: 'interface_robo.py' não encontrado no download.")

        candidatos = []
        for nome in os.listdir(raiz_codigo):
            src = os.path.join(raiz_codigo, nome)
            if not os.path.isfile(src) or nome in ARQUIVOS_DEV_IGNORADOS:
                continue
            if nome.lower().endswith(EXTENSOES_ATUALIZAVEIS):
                if nome.lower().endswith(".py"):
                    py_compile.compile(src, doraise=True)
                candidatos.append((nome, src))

        if not candidatos:
            raise RuntimeError("Nenhum arquivo atualizável encontrado no pacote.")

        req_antes = ""
        req_local = os.path.join(config.BASE_DIR, "requirements.txt")
        if os.path.exists(req_local):
            with open(req_local, "r", encoding="utf-8") as f:
                req_antes = f.read()

        for nome, src in candidatos:
            shutil.copy2(src, os.path.join(config.BASE_DIR, nome))

        with open(VERSAO_FILE, "w", encoding="utf-8") as f:
            f.write(versao_nova.strip().lstrip("vV"))

        if os.path.exists(req_local):
            with open(req_local, "r", encoding="utf-8") as f:
                req_depois = f.read()
            if req_depois != req_antes:
                py_exe = os.path.join(config.BASE_DIR, "venv", "Scripts", "python.exe")
                if os.path.exists(py_exe):
                    subprocess.run(
                        [py_exe, "-m", "pip", "install", "-r", req_local, "--quiet"],
                        capture_output=True,
                        timeout=120,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )

        return len(candidatos)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def reiniciar_aplicacao():
    pyw = os.path.join(config.BASE_DIR, "venv", "Scripts", "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    script = os.path.join(config.BASE_DIR, "interface_robo.py")
    subprocess.Popen(
        [exe, script],
        cwd=config.BASE_DIR,
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )