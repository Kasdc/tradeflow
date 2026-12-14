import json
import os
import re
import shutil
import time
import requests
from collections import defaultdict
from playwright.sync_api import sync_playwright

import config
import ai_validator
import whatsapp_sender

HISTORICO_FILE = os.path.join(config.BASE_DIR, "enviados.json")

def carregar_historico() -> set:
    if os.path.exists(HISTORICO_FILE):
        with open(HISTORICO_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()

def salvar_historico(historico: set):
    with open(HISTORICO_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(historico)), f, ensure_ascii=False, indent=2)

def limpar_nome(texto: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "_", texto).strip()

def classificar_card(formulario: str, pergunta: str) -> tuple[int, str] | None:
    form = formulario.upper()
    perg = pergunta.upper()
    txt = f"{form} {perg}"
    if "FALTA DE ESTOQUE" in txt or "RUPTURA" in txt:
        return None
    if "GIRO" in txt:
        return (1, "GIRO")
    if "APÓS" in perg or "APOS" in perg or "DEPOIS" in perg:
        return (3, "APOS")
    if "ANTES" in perg:
        return (2, "ANTES")
    return (4, "OUTRO")

def extrair_cards_pagina(page) -> list[dict]:
    return page.evaluate("""() => {
        const cards = Array.from(document.querySelectorAll('.gallery-card'));
        return cards.map(card => {
            const img = card.querySelector('.gallery-card__image-scaler img');
            const store = card.querySelector('.gallery-card__store');
            const date = card.querySelector('.gallery-card__date');
            const metaLines = Array.from(card.querySelectorAll('.gallery-card__meta-line'));
            let formulario = '', pergunta = '';
            for (const line of metaLines) {
                const label = (line.querySelector('.gallery-card__label')?.innerText || '').toUpperCase();
                const val = (line.querySelector('.gallery-card__value')?.innerText || '').trim();
                if (label.includes('FORMUL')) formulario = val;
                if (label.includes('PERGUNTA')) pergunta = val;
            }
            return {
                img_url: img ? img.src : '',
                loja: store ? store.innerText.trim() : '',
                formulario,
                pergunta,
                data_completa: date ? date.innerText.trim() : ''
            };
        });
    }""")

def coletar_todas_paginas(page) -> list[dict]:
    todos = []
    pagina = 1
    while True:
        page.wait_for_selector(".gallery-card", timeout=15000)
        time.sleep(1)
        cards = extrair_cards_pagina(page)
        print(f"Pagina {pagina}: {len(cards)} fotos encontradas.")
        todos.extend(cards)

        next_btn = page.locator("li.ant-pagination-next")
        if next_btn.count() == 0:
            break
        classes = next_btn.get_attribute("class") or ""
        disabled = next_btn.get_attribute("aria-disabled") == "true" or "ant-pagination-disabled" in classes
        if disabled:
            break

        next_btn.click()
        pagina += 1
        time.sleep(2.5)
    return todos

def main():
    os.makedirs(config.DOWNLOADS_DIR, exist_ok=True)
    os.makedirs(config.REPROVADAS_DIR, exist_ok=True)

    print("=== ROBO DE ENVIO ONETRADE -> WHATSAPP ===\n")
    grupo = input("Digite o nome EXATO (ou parte) do grupo do WhatsApp: ").strip()
    if not grupo:
        print("Nome do grupo vazio. Encerrando.")
        return

    historico = carregar_historico()

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=config.PROFILE_DIR,
            headless=False,
            no_viewport=True,
            args=["--start-maximized"]
        )

        page_onetrade = context.pages[0] if context.pages else context.new_page()
        page_onetrade.goto(config.ONETRADE_URL)

        page_whats = context.new_page()
        page_whats.goto("https://web.whatsapp.com")
        page_onetrade.bring_to_front()

        print("\n=== PASSO 1 ===")
        print("1. No navegador que abriu, va ao cliente desejado no OneTrade e aplique o filtro.")
        print("2. Confira se o WhatsApp Web na segunda aba esta logado.")
        input("\nQuando as fotos filtradas estiverem na tela, aperte ENTER aqui...")

        print("\nColetando fotos de todas as paginas...")
        cards = coletar_todas_paginas(page_onetrade)
        print(f"Total bruto coletado: {len(cards)} fotos.\n")

        # Agrupa por (loja, data)
        lojas = defaultdict(list)
        for c in cards:
            if not c["loja"] or not c["img_url"]:
                continue
            classif = classificar_card(c["formulario"], c["pergunta"])
            if classif is None:
                continue  # Ignora falta de estoque
            data_curta = c["data_completa"].split(" ")[0] if c["data_completa"] else ""
            c["prioridade"], c["tipo"] = classif
            lojas[(c["loja"], data_curta)].append(c)

        print(f"Lojas com fotos candidatas: {len(lojas)}\n")
        page_whats.bring_to_front()
        whatsapp_sender.abrir_grupo(page_whats, grupo)

        for (loja, data_curta), fotos in lojas.items():
            chave = f"{grupo} | {loja} | {data_curta}"
            if chave in historico:
                print(f"[PULADA - JA ENVIADA] {loja} ({data_curta})")
                continue

            print(f"\nProcessando: {loja} ({data_curta}) - {len(fotos)} fotos")
            # Ordena: 1=GIRO, 2=ANTES, 3=APOS
            fotos.sort(key=lambda x: x["prioridade"])

            pasta_loja = os.path.join(config.DOWNLOADS_DIR, limpar_nome(f"{loja}_{data_curta}"))
            os.makedirs(pasta_loja, exist_ok=True)

            aprovadas = []
            for idx, f_item in enumerate(fotos, start=1):
                arq = os.path.join(pasta_loja, f"{idx:02d}_{f_item['tipo']}.jpg")
                try:
                    r = requests.get(f_item["img_url"], timeout=20)
                    r.raise_for_status()
                    with open(arq, "wb") as img_f:
                        img_f.write(r.content)
                except Exception as e:
                    print(f"   [ERRO DOWNLOAD] {e}")
                    continue

                ok, motivo = ai_validator.analisar_foto(arq, f_item["tipo"])
                if ok:
                    print(f"   [OK - {f_item['tipo']}] {motivo}")
                    aprovadas.append(arq)
                else:
                    print(f"   [REPROVADA - {f_item['tipo']}] {motivo}")
                    destino_rep = os.path.join(config.REPROVADAS_DIR, limpar_nome(f"{loja}_{idx}_{f_item['tipo']}.jpg"))
                    shutil.move(arq, destino_rep)

            if not aprovadas:
                print(f"   -> Nenhuma foto aprovada para {loja}. Pulando loja.")
                continue

            whatsapp_sender.enviar_loja(page_whats, loja, data_curta, aprovadas)
            historico.add(chave)
            salvar_historico(historico)

        print("\n=== PROCESSO CONCLUIDO! ===")
        input("Pressione ENTER para fechar o navegador...")
        context.close()

if __name__ == "__main__":
    main()

