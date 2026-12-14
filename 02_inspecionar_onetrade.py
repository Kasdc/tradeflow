from playwright.sync_api import sync_playwright
import config

def main():
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=config.PROFILE_DIR,
            headless=False,
            no_viewport=True,
            args=["--start-maximized"]
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(config.ONETRADE_URL)

        print("\n=== INSTRUCOES ===")
        print("1. Faca login no OneTrade (se necessario).")
        print("2. Va ao Book de Fotos e aplique o filtro ate as fotos aparecerem na tela.")
        print("3. Volte aqui e aperte ENTER.")
        input("\nPressione ENTER quando as fotos estiverem visiveis...")

        print(f"\nAbas abertas encontradas: {len(context.pages)}")
        melhor_html = ""
        melhor_origem = ""

        for i, aba in enumerate(context.pages):
            print(f" - Aba {i}: {aba.url}")
            for j, frame in enumerate(aba.frames):
                try:
                    html = frame.content()
                    if "FORMULÁRIO" in html or "PERGUNTA" in html or len(html) > len(melhor_html):
                        melhor_html = html
                        melhor_origem = f"Aba {i} | Frame {j} ({frame.url})"
                except Exception:
                    pass

        with open("onetrade_dump.html", "w", encoding="utf-8") as f:
            f.write(melhor_html)

        print(f"\nHTML salvo em 'onetrade_dump.html'!")
        print(f"Origem capturada: {melhor_origem}")
        context.close()

if __name__ == "__main__":
    main()
