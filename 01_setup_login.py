"""Setup inicial de login para WhatsApp Web e Conecta.

Abre um navegador Chromium isolado e visível com perfil persistente em
`./browser_profile`, carrega o WhatsApp Web em uma aba e deixa uma segunda aba
disponível para o Conecta (em branco ou na URL informada via argumento).
"""

from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

PROFILE_DIR = Path(__file__).resolve().parent / "browser_profile"
WHATSAPP_URL = "https://web.whatsapp.com"


def main() -> None:
    conecta_url = sys.argv[1] if len(sys.argv) > 1 else "about:blank"
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    print("Iniciando navegador Chromium com perfil persistente...")
    print(f"Perfil salvo em: {PROFILE_DIR}")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            no_viewport=True,
            args=["--start-maximized"],
        )

        try:
            whatsapp_page = context.pages[0] if context.pages else context.new_page()
            whatsapp_page.goto(WHATSAPP_URL, wait_until="domcontentloaded")

            conecta_page = context.new_page()
            if conecta_url != "about:blank":
                conecta_page.goto(conecta_url, wait_until="domcontentloaded")

            print("\nNavegador aberto com sucesso!")
            print("1. Na primeira aba, escaneie o QR Code do WhatsApp Web.")
            print("2. Na segunda aba, acesse o Conecta e faça seu login.")
            input("\nPressione ENTER aqui no terminal quando terminar os logins para salvar e fechar...")
        finally:
            context.close()
            print("Navegador encerrado e sessão salva em ./browser_profile.")


if __name__ == "__main__":
    main()
