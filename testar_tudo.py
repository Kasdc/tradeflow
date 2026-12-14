import glob
import os
from playwright.sync_api import sync_playwright
import config
import ai_validator
import whatsapp_sender

def main():
    print("=== TESTE AUTOMATIZADO (GEMINI + WHATSAPP) ===\n")

    # 1. Busca fotos já baixadas na pasta downloads
    fotos = glob.glob(os.path.join(config.DOWNLOADS_DIR, "**", "*.jpg"), recursive=True)
    if not fotos:
        print("Nenhuma foto encontrada em ./downloads para testar.")
        return

    fotos_teste = fotos[:3]  # Pega até 3 fotos para testar envio múltiplo
    print(f"1. Testando API do Gemini com a foto: {os.path.basename(fotos_teste[0])}")
    ok, motivo = ai_validator.analisar_foto(fotos_teste[0], "ANTES")
    print(f"   Resultado IA -> Aprovada: {ok} | Motivo: {motivo}\n")

    # 2. Testa envio de múltiplas fotos no grupo 'notas'
    grupo = input("2. Digite o grupo de teste (Enter para usar 'notas'): ").strip() or "notas"
    print(f"   Abrindo WhatsApp Web para enviar {len(fotos_teste)} fotos no grupo '{grupo}'...")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=config.PROFILE_DIR,
            headless=False,
            no_viewport=True,
            args=["--start-maximized"]
        )
        page = context.pages[0] if context.pages else context.new_page()
        whatsapp_sender.abrir_grupo(page, grupo)
        whatsapp_sender.enviar_loja(page, "TESTE AUTOMACAO - LOJA EXEMPLO", "11/12/2026", fotos_teste)
        print("\n=== TESTE CONCLUIDO COM SUCESSO! ===")
        context.close()

if __name__ == "__main__":
    main()
