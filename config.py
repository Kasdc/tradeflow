import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(BASE_DIR, "browser_profile")
DOWNLOADS_DIR = os.path.join(BASE_DIR, "downloads")
REPROVADAS_DIR = os.path.join(BASE_DIR, "reprovadas")
CONFIG_JSON_FILE = os.path.join(BASE_DIR, "config.json")

ONETRADE_URL = "https://app.onetrade.com.br/"

_DEFAULTS = {
    "GEMINI_API_KEY": "",
    "PAUSA_ENTRE_LOJAS_SEGUNDOS": 5,
    "ULTIMO_GRUPO": "notas",
    "IA_FAIL_CLOSED": False,
}

GEMINI_API_KEY = _DEFAULTS["GEMINI_API_KEY"]
PAUSA_ENTRE_LOJAS_SEGUNDOS = _DEFAULTS["PAUSA_ENTRE_LOJAS_SEGUNDOS"]
ULTIMO_GRUPO = _DEFAULTS["ULTIMO_GRUPO"]
IA_FAIL_CLOSED = _DEFAULTS["IA_FAIL_CLOSED"]


def salvar_json_atomico(caminho: str, dados) -> None:
    tmp_path = caminho + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, caminho)


def _sincronizar_globais(dados: dict) -> None:
    global GEMINI_API_KEY, PAUSA_ENTRE_LOJAS_SEGUNDOS, ULTIMO_GRUPO, IA_FAIL_CLOSED
    GEMINI_API_KEY = str(dados.get("GEMINI_API_KEY", "") or "").strip()
    try:
        PAUSA_ENTRE_LOJAS_SEGUNDOS = max(1, int(dados.get("PAUSA_ENTRE_LOJAS_SEGUNDOS", 5)))
    except Exception:
        PAUSA_ENTRE_LOJAS_SEGUNDOS = 5
    ULTIMO_GRUPO = str(dados.get("ULTIMO_GRUPO", "notas") or "notas").strip()
    IA_FAIL_CLOSED = bool(dados.get("IA_FAIL_CLOSED", False))


def carregar_config_runtime() -> dict:
    dados = dict(_DEFAULTS)
    if os.path.exists(CONFIG_JSON_FILE):
        try:
            with open(CONFIG_JSON_FILE, "r", encoding="utf-8") as f:
                salvo = json.load(f)
                if isinstance(salvo, dict):
                    for k in _DEFAULTS:
                        if k in salvo:
                            dados[k] = salvo[k]
        except Exception:
            pass
    if dados.get("GEMINI_API_KEY") == "COLE_SUA_CHAVE_AQUI":
        dados["GEMINI_API_KEY"] = ""
    _sincronizar_globais(dados)
    return dados


def salvar_config_runtime(**updates) -> dict:
    dados = carregar_config_runtime()
    for k, v in updates.items():
        if k in _DEFAULTS:
            dados[k] = v
    salvar_json_atomico(CONFIG_JSON_FILE, dados)
    _sincronizar_globais(dados)
    return dados


carregar_config_runtime()