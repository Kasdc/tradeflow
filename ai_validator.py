import base64
import json
import os
import random
import time
import requests
import config

CRITERIOS_FILE = os.path.join(config.BASE_DIR, "criterios_ia.json")
GEMINI_API_BASE = "https://" + "generativelanguage.googleapis.com"

PRESETS_RIGOR = {
    "Flexível": {
        "giro": (
            "Analise esta foto de RELATÓRIO DE GIRO / ESTOQUE (papel impresso, caderno, etiqueta, coletor ou tela). "
            "Seja MUITO TOLERANTE: aprove mesmo com reflexo, sombra, foco imperfeito, corte parcial ou ângulo torto, "
            "desde que pareça minimamente um relatório, etiqueta ou tela de sistema. "
            "Reprove APENAS se a imagem estiver toda preta/branca, 100% borrada sem nada reconhecível, ou foto acidental (chão/bolso/dedo). "
            "Na dúvida, sempre APROVE."
        ),
        "execucao": (
            "Analise esta foto de execução em supermercado (Antes, Depois/Após, Gôndola, Ilha, Ponta de Gôndola ou Display). "
            "Seja MUITO TOLERANTE: aprove fotos de Antes ou Depois/Após mesmo com iluminação fraca, corredor apertado, "
            "ângulo inclinado, leve desfoque, prateleira parcialmente vazia, reposição em andamento, caixas de apoio ou materiais promocionais/cartazes. "
            "Reprove APENAS se for imagem toda preta/branca, borrão extremo indecifrável ou foto acidental sem relação com loja (chão, teto, bolso, selfie). "
            "Na dúvida, sempre APROVE."
        ),
    },
    "Padrão da Equipe": {
        "giro": (
            "Analise esta foto de RELATÓRIO DE GIRO / ESTOQUE (papel impresso, etiqueta, coletor ou tela de computador/celular). "
            "Seja TOLERANTE: aprove mesmo se houver leve reflexo, sombra, ângulo inclinado ou foco imperfeito, desde que dê para perceber que é um relatório/tela de dados. "
            "Reprove APENAS se for foto totalmente preta/escura, extremamente borrada a ponto de não dar para ver nada, chão/bolso/dedo, ou apenas prateleira de produtos sem nenhum relatório ou tela. "
            "Na dúvida, APROVE."
        ),
        "execucao": (
            "Analise esta foto de execução em supermercado (Antes, Depois/Após, Gôndola, Ilha, Ponta de Gôndola ou Display). "
            "Seja TOLERANTE e ACEITE normalmente fotos de 'Depois / Após' (gôndola abastecida/organizada, ponta de gôndola, "
            "ilha promocional, ponto extra/display, frente de caixa ou precificação) e de 'Antes' (inclusive com gôndola parcialmente vazia). "
            "Aprove também fotos com iluminação fraca, corredor apertado, leve desfoque, ângulo inclinado ou caixas/estoque de apoio. "
            "Reprove APENAS erros grosseiros: imagem toda preta/branca, borrão extremo onde não se distingue produtos, foto acidental (chão, teto, bolso, parede vazia) ou selfie. "
            "Na dúvida, APROVE."
        ),
    },
    "Rigoroso": {
        "giro": (
            "Analise esta foto de RELATÓRIO DE GIRO / ESTOQUE (papel impresso ou tela de sistema). "
            "Aprove APENAS se o relatório estiver nítido e com números/colunas razoavelmente legíveis. "
            "Reprove se houver reflexo forte cobrindo os dados, foto muito tremida/borrada que impeça a leitura, muito escura, ou se não for um relatório de giro/estoque."
        ),
        "execucao": (
            "Analise esta foto de execução em supermercado (Antes, Depois/Após, Gôndola, Ilha, Ponta de Gôndola ou Display). "
            "Aceite fotos de 'Depois / Após' que mostrem claramente os produtos expostos/abastecidos (gôndola, ponta, ilha ou display) "
            "e fotos de 'Antes' da área de exposição, desde que estejam nítidas, bem enquadradas e com iluminação adequada para apresentação ao cliente. "
            "Reprove se estiver borrada, tremida, muito escura, mal enquadrada, com obstruções bloqueando a exposição ou sem mostrar claramente o ponto de venda."
        ),
    },
}

PADRAO_GIRO = PRESETS_RIGOR["Padrão da Equipe"]["giro"]
PADRAO_EXECUCAO = PRESETS_RIGOR["Padrão da Equipe"]["execucao"]

_ENDPOINT_CACHE = None
_INFO_CACHE = ""
_CHAVE_CACHE = ""


def resetar_cache_api():
    global _ENDPOINT_CACHE, _INFO_CACHE, _CHAVE_CACHE
    _ENDPOINT_CACHE = None
    _INFO_CACHE = ""
    _CHAVE_CACHE = ""


def obter_chave_atual() -> str:
    chave = (config.carregar_config_runtime().get("GEMINI_API_KEY", "") or "").strip()
    if chave == "COLE_SUA_CHAVE_AQUI":
        return ""
    return chave


def salvar_chave_api(nova_chave: str):
    nova_chave = (nova_chave or "").strip()
    config.salvar_config_runtime(GEMINI_API_KEY=nova_chave)
    resetar_cache_api()


def carregar_criterios_salvos() -> dict:
    dados = {
        "nivel": "Padrão da Equipe",
        "giro": PADRAO_GIRO,
        "execucao": PADRAO_EXECUCAO,
    }
    if os.path.exists(CRITERIOS_FILE):
        try:
            with open(CRITERIOS_FILE, "r", encoding="utf-8") as f:
                salvo = json.load(f)
                if salvo.get("nivel") in ("Flexível", "Padrão da Equipe", "Rigoroso", "Personalizado"):
                    dados["nivel"] = salvo["nivel"]
                if salvo.get("giro", "").strip():
                    dados["giro"] = salvo["giro"].strip()
                if salvo.get("execucao", "").strip():
                    dados["execucao"] = salvo["execucao"].strip()
        except Exception:
            pass
    return dados


def carregar_criterios(nivel: str | None = None) -> dict:
    salvos = carregar_criterios_salvos()
    nivel_efetivo = nivel or salvos["nivel"]

    if nivel_efetivo == "Personalizado":
        return {"giro": salvos["giro"], "execucao": salvos["execucao"]}
    if nivel_efetivo in PRESETS_RIGOR:
        return dict(PRESETS_RIGOR[nivel_efetivo])
    return {"giro": salvos["giro"], "execucao": salvos["execucao"]}


def salvar_criterios(giro: str, execucao: str, nivel: str = "Personalizado"):
    dados = {
        "nivel": nivel,
        "giro": giro.strip() or PADRAO_GIRO,
        "execucao": execucao.strip() or PADRAO_EXECUCAO,
    }
    config.salvar_json_atomico(CRITERIOS_FILE, dados)


def salvar_nivel_rigor(nivel: str):
    salvos = carregar_criterios_salvos()
    salvos["nivel"] = nivel
    if nivel in PRESETS_RIGOR:
        salvos["giro"] = PRESETS_RIGOR[nivel]["giro"]
        salvos["execucao"] = PRESETS_RIGOR[nivel]["execucao"]
    config.salvar_json_atomico(CRITERIOS_FILE, salvos)


def _testar_modelo(chave: str, versao: str, modelo: str) -> bool:
    url = f"{GEMINI_API_BASE}/{versao}/models/{modelo}:generateContent"
    headers = {"Content-Type": "application/json", "x-goog-api-key": chave}
    payload = {"contents": [{"parts": [{"text": "Responda apenas: OK"}]}]}
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=15)
        return r.status_code == 200
    except Exception:
        return False


def _resolver_endpoint(chave: str, forcar: bool = False) -> tuple[str | None, str]:
    global _ENDPOINT_CACHE, _INFO_CACHE, _CHAVE_CACHE
    if not forcar and _ENDPOINT_CACHE and _CHAVE_CACHE == chave:
        return _ENDPOINT_CACHE, _INFO_CACHE

    headers = {"x-goog-api-key": chave}
    candidatos = []
    ultimo_status = None
    bloqueados = ("tts", "audio", "image", "imagen", "veo", "lyria", "robotics", "computer-use", "embedding", "aqa")

    for versao in ("v1beta", "v1"):
        try:
            url_lista = f"{GEMINI_API_BASE}/{versao}/models"
            r = requests.get(url_lista, headers=headers, timeout=15)
            ultimo_status = r.status_code
            if r.status_code != 200:
                continue
            modelos = r.json().get("models", [])
            nomes = [
                m.get("name", "").replace("models/", "")
                for m in modelos
                if "generateContent" in m.get("supportedGenerationMethods", [])
            ]
            nomes_validos = [n for n in nomes if not any(b in n.lower() for b in bloqueados)]

            for ordem in ("gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-2.0-flash-lite"):
                if ordem in nomes_validos and (versao, ordem) not in candidatos:
                    candidatos.append((versao, ordem))
            for n in sorted(nomes_validos, reverse=True):
                if "flash-lite" in n.lower() and (versao, n) not in candidatos:
                    candidatos.append((versao, n))

            for ordem in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest", "gemini-1.5-flash"):
                if ordem in nomes_validos and (versao, ordem) not in candidatos:
                    candidatos.append((versao, ordem))
            for n in nomes_validos:
                if ("flash" in n.lower() or "gemini" in n.lower()) and (versao, n) not in candidatos:
                    candidatos.append((versao, n))
        except Exception:
            continue

    for versao, modelo in candidatos:
        if _testar_modelo(chave, versao, modelo):
            _ENDPOINT_CACHE = f"{GEMINI_API_BASE}/{versao}/models/{modelo}:generateContent"
            _INFO_CACHE = f"{versao}/{modelo}"
            _CHAVE_CACHE = chave
            return _ENDPOINT_CACHE, _INFO_CACHE

    if ultimo_status in (401, 403):
        return None, f"Chave recusada pelo Google (HTTP {ultimo_status})"
    return None, f"nenhum modelo funcional entre {len(candidatos)} candidatos"


def testar_chave_api(chave: str) -> tuple[bool, str]:
    chave = (chave or "").strip()
    if not chave:
        return False, "A chave está vazia."
    endpoint, info = _resolver_endpoint(chave, forcar=True)
    if endpoint:
        return True, f"Chave válida e funcionando! Modelo ativo: {info}"
    return False, f"Falha na validação: {info}. Confira se copiou a chave inteira no Google AI Studio."


def _extrair_json(texto: str) -> dict:
    limpo = texto.strip()
    limpo = limpo.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        obj = json.loads(limpo)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    decoder = json.JSONDecoder()
    primeiro_dict = None
    pos = 0
    while True:
        idx = limpo.find("{", pos)
        if idx == -1:
            break
        try:
            obj, end = decoder.raw_decode(limpo, idx)
            if isinstance(obj, dict):
                if "aprovada" in obj:
                    return obj
                if primeiro_dict is None:
                    primeiro_dict = obj
            pos = end
        except Exception:
            pos = idx + 1

    if primeiro_dict is not None:
        return primeiro_dict
    raise ValueError("Nenhum objeto JSON válido encontrado na resposta da IA.")


def _calcular_espera_429(resp, tentativa: int) -> float:
    retry_after = (resp.headers.get("Retry-After") or "").strip()
    base = 15.0 * tentativa
    if retry_after:
        try:
            base = float(retry_after)
        except ValueError:
            pass
    base = max(5.0, min(base, 90.0))
    return base + random.uniform(0.5, 2.5)


def analisar_foto(caminho_imagem: str, tipo: str, nivel_rigor: str | None = None, criterios_override: dict | None = None) -> tuple[bool, str]:
    cfg = config.carregar_config_runtime()
    fail_closed = bool(cfg.get("IA_FAIL_CLOSED", False))
    chave = (cfg.get("GEMINI_API_KEY", "") or "").strip()
    if not chave or chave == "COLE_SUA_CHAVE_AQUI":
        return True, "IA desativada (chave nao configurada)"

    endpoint, info_modelo = _resolver_endpoint(chave)
    if not endpoint:
        if fail_closed:
            return False, f"Erro IA: {info_modelo}"
        return True, f"Aviso IA: {info_modelo} (aprovada por seguranca)"

    criterios = criterios_override if criterios_override else carregar_criterios(nivel_rigor)
    regra = criterios["giro"] if tipo == "GIRO" else criterios["execucao"]

    contextos_tipo = {
        "GIRO": "Tipo da foto: RELATÓRIO DE GIRO / ESTOQUE.",
        "ANTES": "Tipo da foto: ANTES da execução na loja.",
        "APOS": "Tipo da foto: DEPOIS / APÓS a execução na loja (deve ser ACEITA se mostrar a exposição, reposição ou ponto de venda realizado).",
        "OUTRO": "Tipo da foto: EXECUÇÃO / PONTO DE VENDA na loja.",
    }
    contexto = contextos_tipo.get(tipo, contextos_tipo["OUTRO"])

    prompt = (
        f"{contexto}\n{regra}\n\n"
        'Responda OBRIGATORIAMENTE apenas em JSON válido neste formato exato: '
        '{"aprovada": true, "motivo": "explicacao curta em portugues"}'
    )

    with open(caminho_imagem, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": chave,
    }
    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                {"text": prompt}
            ]
        }]
    }

    for tentativa in range(1, 4):
        try:
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=30)
            if resp.status_code == 429:
                time.sleep(_calcular_espera_429(resp, tentativa))
                continue
            resp.raise_for_status()
            texto = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            dados = _extrair_json(texto)
            time.sleep(2.2)
            motivo = f"[{info_modelo}] {dados.get('motivo', '')}"
            return bool(dados.get("aprovada", True)), motivo
        except Exception as e:
            if fail_closed:
                return False, f"Erro IA [{info_modelo}]: {e}"
            return True, f"Aviso IA [{info_modelo}] (aprovada por seguranca): {e}"

    if fail_closed:
        return False, "Erro IA: limite excedido apos 3 tentativas"
    return True, "Aviso IA: limite excedido apos 3 tentativas (aprovada por seguranca)"