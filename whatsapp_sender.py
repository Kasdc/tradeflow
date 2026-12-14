import re
import time
import config

WHATS_URL = "https://" + "web.whatsapp.com"


def normalizar_nome_conversa(nome: str) -> str:
    return re.sub(r"\s+", " ", (nome or "")).strip()


def inspecionar_conversa_aberta(page) -> dict:
    if "web.whatsapp.com" not in (page.url or ""):
        return {
            "whatsapp_pronto": False,
            "aberta": False,
            "nome": "",
            "bloqueada": False,
            "motivo_bloqueio": "",
        }

    return page.evaluate("""() => {
        const paneSide = document.querySelector('#pane-side');
        if (!paneSide) {
            return { whatsapp_pronto: false, aberta: false, nome: '', bloqueada: false, motivo_bloqueio: '' };
        }

        const header = document.querySelector('#main header');
        if (!header) {
            return { whatsapp_pronto: true, aberta: false, nome: '', bloqueada: false, motivo_bloqueio: '' };
        }

        function extrairTexto(el) {
            if (!el) return '';
            const clone = el.cloneNode(true);
            clone.querySelectorAll('img[alt]').forEach(img => {
                img.replaceWith(img.getAttribute('alt') || '');
            });
            return (clone.innerText || clone.textContent || '').replace(/\\s+/g, ' ').trim();
        }

        function visivel(el) {
            if (!el) return false;
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
        }

        const hRect = header.getBoundingClientRect();
        const limiteDireita = hRect.left + (hRect.width * 0.72);
        let nome = '';

        const elTestId = header.querySelector('[data-testid="conversation-info-header-chat-title"]');
        if (elTestId && visivel(elTestId)) {
            nome = extrairTexto(elTestId);
        }

        if (!nome) {
            const spansDir = Array.from(header.querySelectorAll('span[dir="auto"]')).filter(el => {
                if (!visivel(el)) return false;
                if (el.parentElement && el.parentElement.closest('span[dir="auto"]')) return false;
                if (el.getBoundingClientRect().left > limiteDireita) return false;
                return extrairTexto(el).length > 0;
            });
            if (spansDir.length > 0) {
                spansDir.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
                nome = extrairTexto(spansDir[0]);
            }
        }

        if (!nome) {
            const spansTitle = Array.from(header.querySelectorAll('span[title]')).filter(el => {
                if (!visivel(el)) return false;
                if (el.getBoundingClientRect().left > limiteDireita) return false;
                return ((el.getAttribute('title') || '').trim().length > 0 || extrairTexto(el).length > 0);
            });
            if (spansTitle.length > 0) {
                spansTitle.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
                nome = extrairTexto(spansTitle[0]) || (spansTitle[0].getAttribute('title') || '').trim();
            }
        }

        let bloqueada = false;
        let motivo_bloqueio = '';
        const main = document.querySelector('#main');
        if (main) {
            const rodape = main.querySelector('footer') || main.lastElementChild;
            const txt = ((rodape ? rodape.innerText : '') || '').toLowerCase();
            if (
                txt.includes('somente admins') ||
                txt.includes('only admins') ||
                txt.includes('não pode enviar mensagens') ||
                txt.includes("can't send messages") ||
                txt.includes('não faz mais parte') ||
                txt.includes('no longer a participant')
            ) {
                bloqueada = true;
                motivo_bloqueio = (rodape.innerText || '').replace(/\\s+/g, ' ').trim();
            }
        }

        return {
            whatsapp_pronto: true,
            aberta: Boolean(nome),
            nome: nome,
            bloqueada: bloqueada,
            motivo_bloqueio: motivo_bloqueio
        };
    }""")


def _localizar_caixa_mensagem(page, timeout_segundos: float = 20.0):
    seletores = [
        '#main footer [contenteditable="true"][data-lexical-editor="true"]',
        '#main footer div[contenteditable="true"][role="textbox"]',
        '#main footer [contenteditable="true"]',
        '#main div[contenteditable="true"][aria-placeholder]',
        '#main div[contenteditable="true"][data-tab]',
        '#main [contenteditable="true"][role="textbox"]',
        '#main [contenteditable="true"]',
    ]
    inicio = time.time()
    while time.time() - inicio < timeout_segundos:
        for sel in seletores:
            loc = page.locator(sel)
            qtd = loc.count()
            for i in range(qtd - 1, -1, -1):
                el = loc.nth(i)
                try:
                    if el.is_visible() and not el.evaluate("el => !!el.closest('header')"):
                        return el
                except Exception:
                    continue

        info = inspecionar_conversa_aberta(page)
        if info.get("bloqueada"):
            raise RuntimeError(
                f"Grupo bloqueado para envio no WhatsApp ('{info.get('motivo_bloqueio', '')[:90]}')."
            )

        time.sleep(0.35)

    raise RuntimeError(
        "Caixa de mensagem não encontrada no WhatsApp Web. "
        "Verifique se há algum pop-up cobrindo a conversa ou se o grupo permite envio de mensagens."
    )


def tem_caixa_mensagem_visivel(page, timeout_segundos: float = 3.0) -> bool:
    try:
        _localizar_caixa_mensagem(page, timeout_segundos=timeout_segundos)
        return True
    except Exception:
        return False


def verificar_conversa_travada(page, grupo_esperado: str, timeout_segundos: float = 4.0) -> tuple[bool, str, str]:
    alvo_norm = normalizar_nome_conversa(grupo_esperado)
    inicio = time.time()
    ultimo_nome = ""

    while time.time() - inicio < timeout_segundos:
        info = inspecionar_conversa_aberta(page)
        if not info.get("whatsapp_pronto"):
            time.sleep(0.4)
            continue

        if not info.get("aberta"):
            return False, f"Nenhuma conversa está aberta no WhatsApp (esperado: '{grupo_esperado}').", ""

        ultimo_nome = info.get("nome", "")
        if normalizar_nome_conversa(ultimo_nome) != alvo_norm:
            return (
                False,
                f"A conversa ativa mudou para '{ultimo_nome}' (esperado: '{grupo_esperado}').",
                ultimo_nome,
            )

        if info.get("bloqueada"):
            return (
                False,
                f"O grupo '{ultimo_nome}' está bloqueado para envio ('{info.get('motivo_bloqueio', '')[:80]}').",
                ultimo_nome,
            )

        if not tem_caixa_mensagem_visivel(page, timeout_segundos=1.5):
            return (
                False,
                f"O campo de mensagem não está visível na conversa '{ultimo_nome}'.",
                ultimo_nome,
            )

        return True, "", ultimo_nome

    return False, "O WhatsApp Web não respondeu a tempo para confirmar o grupo aberto.", ultimo_nome


def _garantir_mesma_conversa_antes_de_agir(page, grupo_esperado: str | None, em_preview: bool = False):
    if not grupo_esperado:
        return
    info = inspecionar_conversa_aberta(page)
    alvo_norm = normalizar_nome_conversa(grupo_esperado)

    if info.get("aberta"):
        atual_norm = normalizar_nome_conversa(info.get("nome", ""))
        if atual_norm != alvo_norm:
            raise RuntimeError(
                f"Envio abortado por segurança: a conversa do WhatsApp mudou para '{info.get('nome')}' "
                f"(esperado: '{grupo_esperado}')."
            )
    elif not em_preview:
        raise RuntimeError(
            f"Envio abortado por segurança: o grupo '{grupo_esperado}' não está mais aberto no WhatsApp Web."
        )


def _localizar_botao_anexar(page, timeout_segundos: float = 15.0):
    seletores = [
        '#main button[aria-label*="Anexar"], #main div[role="button"][aria-label*="Anexar"]',
        '#main button[title*="Anexar"], #main div[role="button"][title*="Anexar"]',
        '#main button[aria-label*="Attach"], #main div[role="button"][aria-label*="Attach"]',
        '#main button[title*="Attach"], #main div[role="button"][title*="Attach"]',
        '#main footer [data-icon="plus-rounded"], #main footer [data-icon="plus"], #main footer [data-icon="clip"]',
        '#main [data-icon="plus-rounded"], #main [data-icon="plus"], #main [data-icon="clip"]',
    ]
    inicio = time.time()
    while time.time() - inicio < timeout_segundos:
        for sel in seletores:
            loc = page.locator(sel)
            qtd = loc.count()
            for i in range(qtd - 1, -1, -1):
                el = loc.nth(i)
                try:
                    valido = el.is_visible() and el.evaluate(
                        "el => !el.closest('header') && !el.closest('[role=\"row\"]') && !el.closest('[data-id]')"
                    )
                    if valido:
                        return el
                except Exception:
                    continue
        time.sleep(0.35)

    raise RuntimeError("Botão de anexar (+) não encontrado na barra inferior do WhatsApp Web.")


def _aguardar_mensagens_entregues(page, timeout_segundos: float = 45.0):
    """Aguarda o preview fechar e todos os ícones de relógio/upload sumirem das mensagens enviadas."""
    inicio = time.time()
    estavel = 0
    time.sleep(0.6)

    while time.time() - inicio < timeout_segundos:
        try:
            pendente = page.evaluate("""() => {
                const preview = document.querySelector(
                    '[data-testid="media-preview"], [data-testid="attachment-preview"], [data-testid="media-caption-input"]'
                );
                if (preview) {
                    const r = preview.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) return true;
                }

                const main = document.querySelector('#main');
                if (!main) return false;

                const bolhas = Array.from(main.querySelectorAll('.message-out, [data-testid="msg-container"]')).slice(-30);
                const escopo = bolhas.length > 0 ? bolhas : [main];

                for (const container of escopo) {
                    const relogios = container.querySelectorAll(
                        '[data-icon="msg-time"], [data-icon="status-time"], [data-icon="pending"], ' +
                        '[data-testid="msg-time"], [data-testid="media-state-pending"], ' +
                        '[aria-label="Pendente"], [aria-label="Pending"], ' +
                        '[aria-label*="Cancelar upload"], [aria-label*="Cancel upload"], ' +
                        '[role="progressbar"], progress'
                    );
                    for (const el of relogios) {
                        if (el.closest('header') || el.closest('footer')) continue;
                        const r = el.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) return true;
                    }
                }
                return false;
            }""")
            if not pendente:
                estavel += 1
                if estavel >= 2:
                    return
            else:
                estavel = 0
        except Exception:
            pass
        time.sleep(0.45)


def _anexar_e_enviar_lote(page, lote_fotos: list[str], grupo_esperado: str | None = None):
    _garantir_mesma_conversa_antes_de_agir(page, grupo_esperado, em_preview=False)

    btn_anexar = _localizar_botao_anexar(page, timeout_segundos=15.0)
    btn_anexar.click()
    time.sleep(0.6)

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

    time.sleep(0.5)
    preview_selectors = [
        'img[src^="blob:"]',
        '[aria-label="Enviar"]',
        '[aria-label="Send"]',
        'span[data-icon*="send"]',
        '[data-testid="media-preview"]',
        '[data-testid="attachment-preview"]',
        '[data-testid="media-caption-input"]',
    ]
    preview_ok = False
    inicio = time.time()
    while time.time() - inicio < 10.0:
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
        time.sleep(0.2)

    if preview_ok:
        time.sleep(0.6 + min(len(lote_fotos) * 0.05, 1.0))
    else:
        time.sleep(1.5)

    _garantir_mesma_conversa_antes_de_agir(page, grupo_esperado, em_preview=True)

    try:
        btn_enviar = page.locator(
            '[aria-label="Enviar"], [aria-label="Send"], '
            'span[data-icon*="send"], [data-icon="wds-ic-send-filled"]'
        ).last
        btn_enviar.wait_for(state="visible", timeout=2000)
        btn_enviar.click()
    except Exception:
        page.keyboard.press("Enter")


def enviar_loja(
    page,
    loja: str,
    data: str,
    caminhos_fotos: list[str],
    pausa_segundos: int | None = None,
    grupo_esperado: str | None = None,
):
    _garantir_mesma_conversa_antes_de_agir(page, grupo_esperado, em_preview=False)

    caixa_msg = _localizar_caixa_mensagem(page, timeout_segundos=20.0)
    caixa_msg.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")

    page.keyboard.insert_text(loja)
    page.keyboard.down("Shift")
    page.keyboard.press("Enter")
    page.keyboard.up("Shift")
    page.keyboard.insert_text(data)
    page.keyboard.press("Enter")
    _aguardar_mensagens_entregues(page, timeout_segundos=15.0)

    tamanho_lote = 25
    for i in range(0, len(caminhos_fotos), tamanho_lote):
        lote = caminhos_fotos[i:i + tamanho_lote]
        _anexar_e_enviar_lote(page, lote, grupo_esperado=grupo_esperado)
        _aguardar_mensagens_entregues(page, timeout_segundos=45.0)
        time.sleep(0.6)

    pausa = config.PAUSA_ENTRE_LOJAS_SEGUNDOS if pausa_segundos is None else max(1, int(pausa_segundos))
    time.sleep(pausa)