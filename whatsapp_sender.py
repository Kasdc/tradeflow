import re
import time
import config


def abrir_grupo(page, nome_grupo: str):
    if "web.whatsapp.com" not in page.url:
        page.goto("https://web.whatsapp.com")
    page.wait_for_selector("#pane-side", timeout=120000)
    time.sleep(1.5)

    busca = page.locator('#side [contenteditable="true"], #side input, #side [role="textbox"]').first
    busca.wait_for(state="visible", timeout=15000)
    busca.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.insert_text(nome_grupo)
    time.sleep(2.0)

    padrao = re.compile(re.escape(nome_grupo), re.IGNORECASE)
    grupo_el = page.locator("#pane-side span[title]").filter(has_text=padrao).first
    if grupo_el.count() == 0:
        grupo_el = page.locator("#pane-side").get_by_text(padrao).first

    grupo_el.wait_for(state="visible", timeout=15000)
    grupo_el.click()

    header_selectors = [
        "#main header span[title]",
        '#main header span[dir="auto"]',
        '#main header [data-testid="conversation-info-header"]',
        "#main header",
    ]
    confirmado = False
    ultimo_header = ""
    inicio = time.time()
    while time.time() - inicio < 6.0 and not confirmado:
        for sel in header_selectors:
            loc = page.locator(sel)
            qtd = min(loc.count(), 4)
            for i in range(qtd):
                el = loc.nth(i)
                try:
                    txt = (el.get_attribute("title") or el.inner_text() or "").strip()
                except Exception:
                    continue
                if txt:
                    ultimo_header = txt
                if txt and padrao.search(txt):
                    confirmado = True
                    break
            if confirmado:
                break
        if not confirmado:
            time.sleep(0.3)

    if not confirmado:
        raise RuntimeError(
            f"Grupo aberto ('{ultimo_header[:60]}') não confere com '{nome_grupo}'. Envio abortado por segurança."
        )

    try:
        btn_limpar = page.locator(
            '#side button[aria-label*="Limpar"], #side button[aria-label*="Cancel"], #side span[data-icon="x-alt"]'
        ).first
        if btn_limpar.is_visible():
            btn_limpar.click()
    except Exception:
        pass


def _anexar_e_enviar_lote(page, lote_fotos: list[str]):
    btn_anexar = page.locator(
        'footer button[title="Anexar"], footer button[aria-label="Anexar"], '
        'footer button[aria-label="Attach"], footer [data-icon="plus"], '
        'footer [data-icon="plus-rounded"], footer [data-icon="clip"]'
    ).first
    btn_anexar.wait_for(state="visible", timeout=15000)
    btn_anexar.click()
    time.sleep(0.8)

    item_menu = page.locator('li, div[role="button"]').filter(
        has_text=re.compile(r"Fotos e vídeos|Photos & videos", re.IGNORECASE)
    ).last
    if item_menu.count() == 0:
        item_menu = page.locator("span").filter(
            has_text=re.compile(r"Fotos e vídeos|Photos & videos", re.IGNORECASE)
        ).last

    with page.expect_file_chooser(timeout=15000) as fc_info:
        item_menu.click()
    fc_info.value.set_files(lote_fotos)

    time.sleep(0.8)
    preview_selectors = [
        '[data-testid="media-preview"]',
        '[data-testid="attachment-preview"]',
        'div[role="listbox"] img',
        '[data-testid="media-caption-input"]',
        'div[aria-label="Enviar"][role="button"]',
        'div[aria-label="Send"][role="button"]',
        '[data-icon="wds-ic-send-filled"]',
    ]
    preview_ok = False
    inicio = time.time()
    while time.time() - inicio < 20.0:
        for sel in preview_selectors:
            el = page.locator(sel).last
            try:
                if el.count() > 0 and el.is_visible():
                    preview_ok = True
                    break
            except Exception:
                continue
        if preview_ok:
            break
        time.sleep(0.35)

    if preview_ok:
        time.sleep(0.8 + min(len(lote_fotos) * 0.08, 1.5))
    else:
        time.sleep(2.5 + min(len(lote_fotos) * 0.25, 4.0))

    try:
        btn_enviar = page.locator(
            '[data-icon="send"], [data-icon="wds-ic-send-filled"], '
            'div[aria-label="Enviar"][role="button"], button[aria-label="Enviar"], '
            'div[aria-label="Send"][role="button"], button[aria-label="Send"]'
        ).last
        btn_enviar.wait_for(state="visible", timeout=6000)
        btn_enviar.click()
    except Exception:
        page.keyboard.press("Enter")


def enviar_loja(page, loja: str, data: str, caminhos_fotos: list[str], pausa_segundos: int | None = None):
    caixa_msg = page.locator('footer [contenteditable="true"], footer [role="textbox"]').last
    caixa_msg.wait_for(state="visible", timeout=15000)
    caixa_msg.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")

    page.keyboard.insert_text(loja)
    page.keyboard.down("Shift")
    page.keyboard.press("Enter")
    page.keyboard.up("Shift")
    page.keyboard.insert_text(data)
    page.keyboard.press("Enter")
    time.sleep(1.2)

    tamanho_lote = 25
    for i in range(0, len(caminhos_fotos), tamanho_lote):
        lote = caminhos_fotos[i:i + tamanho_lote]
        _anexar_e_enviar_lote(page, lote)
        time.sleep(2.0)

    pausa = config.PAUSA_ENTRE_LOJAS_SEGUNDOS if pausa_segundos is None else max(1, int(pausa_segundos))
    time.sleep(pausa)