import csv
import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from collections import defaultdict
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import requests
from playwright.sync_api import sync_playwright

import config
import ai_validator
import whatsapp_sender
import updater


def _garantir_customtkinter():
    try:
        import customtkinter  # noqa: F401
        return
    except ImportError:
        pass

    splash = tk.Tk()
    splash.title("TradeFlow - Atualizando Interface")
    splash.geometry("430x135")
    splash.resizable(False, False)
    splash.configure(bg="#131B26")
    tk.Label(
        splash,
        text="Instalando novo visual do TradeFlow...",
        bg="#131B26",
        fg="#EAF1FA",
        font=("Segoe UI", 11, "bold"),
    ).pack(pady=(24, 6))
    tk.Label(
        splash,
        text="Isso acontece apenas uma vez após a atualização. Aguarde...",
        bg="#131B26",
        fg="#8FA3BC",
        font=("Segoe UI", 9),
    ).pack(pady=(0, 10))
    pb = ttk.Progressbar(splash, mode="indeterminate", length=340)
    pb.pack(pady=6)
    pb.start(12)

    erro_box = {"err": None}

    def _instalar():
        try:
            py_dir = os.path.dirname(sys.executable)
            py_cli = os.path.join(py_dir, "python.exe")
            exe = py_cli if os.path.exists(py_cli) else sys.executable
            subprocess.check_call(
                [exe, "-m", "pip", "install", "--quiet", "customtkinter"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as e:
            erro_box["err"] = e
        finally:
            splash.after(0, splash.destroy)

    threading.Thread(target=_instalar, daemon=True).start()
    splash.mainloop()

    if erro_box["err"] is not None:
        raise RuntimeError(f"Não foi possível instalar o tema visual (customtkinter): {erro_box['err']}")


_garantir_customtkinter()
import customtkinter as ctk  # noqa: E402

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

HISTORICO_FILE = os.path.join(config.BASE_DIR, "enviados.json")
FILA_ATUAL_FILE = os.path.join(config.BASE_DIR, "fila_atual.json")
PASTAS_ENVIADAS_FILE = os.path.join(config.BASE_DIR, "pastas_enviadas.json")
REGRAS_NOMES_FILE = os.path.join(config.BASE_DIR, "regras_nomes.json")
ATUALIZACAO_FILE = os.path.join(config.BASE_DIR, "atualizacao_config.json")

AI_STUDIO_URL = "https://" + "aistudio.google.com/apikey"
DIAS_RETENCAO_FOTOS = 7
EXTENSOES_IMAGEM = (".jpg", ".jpeg", ".png", ".webp")

# Paleta do novo design (Dark Slate / Navy)
COR_BG = "#131B26"
COR_CARD = "#1A2433"
COR_CARD_BORDER = "#2A3A4F"
COR_INPUT = "#121A24"
COR_BTN = "#233145"
COR_BTN_HOVER = "#2D3F59"
COR_BTN_BORDER = "#344864"
COR_TXT = "#EAF1FA"
COR_TXT_MUTED = "#8FA3BC"


def _aplicar_barra_escura_windows(janela):
    if os.name != "nt":
        return
    try:
        janela.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(janela.winfo_id())
        val_dark = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val_dark), ctypes.sizeof(val_dark))
        # DWMWA_CAPTION_COLOR (Windows 11): BGR para #131B26 -> 0x00261B13
        cor_bgr = ctypes.c_int(0x00261B13)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cor_bgr), ctypes.sizeof(cor_bgr))
    except Exception:
        pass


def _configurar_estilo_treeview_dark():
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(
        "Dark.Treeview",
        background="#121A24",
        foreground="#EAF1FA",
        fieldbackground="#121A24",
        bordercolor="#2A3A4F",
        borderwidth=0,
        rowheight=26,
        font=("Segoe UI", 9),
    )
    style.map(
        "Dark.Treeview",
        background=[("selected", "#244775")],
        foreground=[("selected", "#FFFFFF")],
    )
    style.configure(
        "Dark.Treeview.Heading",
        background="#1F2C3E",
        foreground="#DCE8F7",
        bordercolor="#2A3A4F",
        relief="flat",
        font=("Segoe UI", 9, "bold"),
        padding=(6, 6),
    )
    style.map(
        "Dark.Treeview.Heading",
        background=[("active", "#2A3C54")],
        foreground=[("active", "#FFFFFF")],
    )


class DarkStepper(ctk.CTkFrame):
    """Controle numérico escuro (- / valor / +) no estilo do design."""

    def __init__(self, master, variable: tk.IntVar, minimo: int = 0, maximo: int = 500, width: int = 86):
        super().__init__(
            master,
            fg_color=COR_INPUT,
            border_width=1,
            border_color=COR_BTN_BORDER,
            corner_radius=8,
            height=28,
        )
        self.var = variable
        self.minimo = minimo
        self.maximo = maximo

        self.entry = ctk.CTkEntry(
            self,
            textvariable=self.var,
            width=width - 42,
            height=24,
            border_width=0,
            fg_color="transparent",
            text_color=COR_TXT,
            justify="center",
            font=("Segoe UI", 11),
        )
        self.entry.pack(side="left", padx=(4, 0), pady=2)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(side="right", padx=(0, 3), pady=1)

        ctk.CTkButton(
            btns,
            text="▲",
            width=18,
            height=11,
            corner_radius=3,
            fg_color="transparent",
            hover_color="#2A3A4F",
            text_color=COR_TXT_MUTED,
            font=("Segoe UI", 7),
            command=self._inc,
        ).pack(side="top", pady=(0, 1))

        ctk.CTkButton(
            btns,
            text="▼",
            width=18,
            height=11,
            corner_radius=3,
            fg_color="transparent",
            hover_color="#2A3A4F",
            text_color=COR_TXT_MUTED,
            font=("Segoe UI", 7),
            command=self._dec,
        ).pack(side="bottom")

    def _ler_valor(self) -> int:
        try:
            return int(self.var.get())
        except Exception:
            return self.minimo

    def _inc(self):
        v = min(self.maximo, self._ler_valor() + 1)
        self.var.set(v)

    def _dec(self):
        v = max(self.minimo, self._ler_valor() - 1)
        self.var.set(v)


class BrowserWorker:
    """Mantém o Playwright confinado em 1 única thread dedicada do início ao fim."""

    def __init__(self):
        self._cmd_queue = queue.Queue()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self.playwright = None
        self.context = None
        self.page_onetrade = None
        self.page_whats = None
        self._closed = False
        self._thread.start()

    def _loop(self):
        while not self._closed:
            item = self._cmd_queue.get()
            if item is None:
                break
            fn, res_q = item
            try:
                res = fn()
                res_q.put(("ok", res))
            except Exception as e:
                res_q.put(("err", e))
        self._cleanup()

    def run(self, fn, timeout: float | None = None):
        if self._closed:
            raise RuntimeError("Navegador encerrado.")
        res_q = queue.Queue(maxsize=1)
        self._cmd_queue.put((fn, res_q))
        status, val = res_q.get(timeout=timeout)
        if status == "err":
            raise val
        return val

    def _limpar_processos_perfil(self):
        if os.name != "nt":
            return
        perfil = os.path.abspath(config.PROFILE_DIR).replace("'", "''")
        ps_cmd = (
            f"Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
            f"Where-Object {{ $_.CommandLine -and $_.CommandLine -like '*{perfil}*' }} | "
            f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                capture_output=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    def _contexto_ativo(self) -> bool:
        if self.context is None:
            return False
        try:
            _ = self.context.pages
            return True
        except Exception:
            return False

    def verificar_navegador_ativo(self) -> bool:
        try:
            return bool(self.run(self._contexto_ativo, timeout=5.0))
        except Exception:
            return False

    def garantir_aba_whats(self) -> bool:
        def _garantir():
            if not self._contexto_ativo():
                raise RuntimeError("O navegador foi fechado. Clique em '1. Abrir OneTrade e WhatsApp' novamente.")
            reabriu = False
            if self.page_whats is None or self.page_whats.is_closed():
                self.page_whats = self.context.new_page()
                self.page_whats.goto(whatsapp_sender.WHATS_URL)
                reabriu = True
            return reabriu
        return bool(self.run(_garantir))

    def abrir_ou_focar(self):
        def _abrir():
            if self.playwright is None:
                self.playwright = sync_playwright().start()

            if not self._contexto_ativo():
                self.context = None
                self.page_onetrade = None
                self.page_whats = None
                self._limpar_processos_perfil()
                self.context = self.playwright.chromium.launch_persistent_context(
                    user_data_dir=config.PROFILE_DIR,
                    headless=False,
                    no_viewport=True,
                    args=[
                        "--start-maximized",
                        "--disable-background-timer-throttling",
                        "--disable-backgrounding-occluded-windows",
                        "--disable-renderer-backgrounding",
                    ],
                )

            if self.page_onetrade is None or self.page_onetrade.is_closed():
                paginas_abertas = [p for p in self.context.pages if not p.is_closed() and p != self.page_whats]
                self.page_onetrade = paginas_abertas[0] if paginas_abertas else self.context.new_page()
                self.page_onetrade.goto(config.ONETRADE_URL)

            if self.page_whats is None or self.page_whats.is_closed():
                self.page_whats = self.context.new_page()
                self.page_whats.goto(whatsapp_sender.WHATS_URL)

            self.page_onetrade.bring_to_front()

        return self.run(_abrir)

    def close(self, wait_timeout: float = 5.0):
        if not self._closed:
            self._closed = True
            self._cmd_queue.put(None)
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=wait_timeout)

    def _cleanup(self):
        try:
            if self.context:
                self.context.close()
        except Exception:
            pass
        try:
            if self.playwright:
                self.playwright.stop()
        except Exception:
            pass


class RoboInterface:
    def __init__(self, root: ctk.CTk):
        self.root = root
        self.versao_local = updater.ler_versao_local()
        self.root.title(f"TradeFlow v{self.versao_local} - Automação OneTrade -> WhatsApp")
        self.root.geometry("1040x780")
        self.root.minsize(960, 710)
        self.root.configure(fg_color=COR_BG)
        _aplicar_barra_escura_windows(self.root)
        _configurar_estilo_treeview_dark()

        self.browser = BrowserWorker()
        self.navegador_aberto = False
        self.running = False
        self.paused = False
        self.stop_requested = False
        self.closing = False

        self.evento_revisao = threading.Event()
        self.revisao_confirmada = False
        self.janela_revisao = None

        self.grupo_ativo_nome = ""
        self.registros_relatorio = []
        self.log_entries = []
        self.regras_nomes = self._carregar_regras_nomes()

        self.stats = {
            "paginas": 0,
            "lojas_total": 0,
            "aprovadas": 0,
            "reprovadas": 0,
            "enviadas": 0,
        }

        self._construir_ui()
        self._atualizar_badge_api()
        self._atualizar_badge_fila()
        self._registrar_logs_iniciais()
        self.root.protocol("WM_DELETE_WINDOW", self._ao_fechar)

        threading.Thread(target=self._limpeza_automatica_7_dias, daemon=True).start()
        threading.Thread(target=self._verificar_atualizacao_silenciosa, daemon=True).start()

        if not ai_validator.obter_chave_atual():
            self.root.after(600, self.abrir_config_api)

    def _registrar_logs_iniciais(self):
        self._log(f"[SISTEMA] TradeFlow iniciado com sucesso (v{self.versao_local})")
        if ai_validator.obter_chave_atual():
            self._log("[IA] Chave da API Gemini configurada (Chave OK)")
        else:
            self._log("[IA] Chave da API Gemini não configurada. Clique em 'Configurar Chave API'.")
        self._log("[STATUS] Aguardando clique em '1. Abrir OneTrade e WhatsApp'...")

    # ---------------- Fila Persistente ----------------
    def _carregar_fila(self) -> dict:
        if os.path.exists(FILA_ATUAL_FILE):
            try:
                with open(FILA_ATUAL_FILE, "r", encoding="utf-8") as f:
                    dados = json.load(f)
                    if isinstance(dados, dict) and isinstance(dados.get("itens"), list):
                        return dados
            except Exception:
                pass
        return {"grupo": "", "atualizado_em": "", "itens": []}

    def _salvar_fila(self, fila: dict):
        fila["atualizado_em"] = time.strftime("%d/%m/%Y %H:%M:%S")
        config.salvar_json_atomico(FILA_ATUAL_FILE, fila)
        self._atualizar_badge_fila()

    def _atualizar_item_fila(self, loja: str, data_curta: str, status: str):
        fila = self._carregar_fila()
        alterou = False
        for item in fila["itens"]:
            if item.get("loja") == loja and item.get("data") == data_curta:
                item["status"] = status
                alterou = True
                break
        if alterou:
            self._salvar_fila(fila)

    def _atualizar_badge_fila(self):
        fila = self._carregar_fila()
        pend = sum(1 for i in fila["itens"] if i.get("status") == "PENDENTE")
        texto = f"📋 Fila ({pend} pend.)" if pend > 0 else "📋 Fila e Histórico"
        self._ui_safe(lambda t=texto: self.btn_fila.configure(text=t))

    # ---------------- Persistência auxiliar ----------------
    def _carregar_regras_nomes(self) -> list[dict]:
        if os.path.exists(REGRAS_NOMES_FILE):
            try:
                with open(REGRAS_NOMES_FILE, "r", encoding="utf-8") as f:
                    dados = json.load(f)
                    if isinstance(dados, list):
                        return dados
            except Exception:
                pass
        return []

    def _salvar_regras_nomes(self):
        config.salvar_json_atomico(REGRAS_NOMES_FILE, self.regras_nomes)

    def _aplicar_regras_nome(self, nome_loja: str, grupo: str) -> str:
        grupo_low = (grupo or "").strip().lower()
        regras_validas = []
        vistos = set()

        for regra in self.regras_nomes:
            alvo_grupo = (regra.get("grupo") or "*").strip().lower()
            de = (regra.get("de") or "").strip()
            para = (regra.get("para") or "").strip()
            if not de:
                continue
            if alvo_grupo not in ("*", "todos", "") and alvo_grupo not in grupo_low:
                continue
            chave_de = de.lower()
            if chave_de in vistos:
                continue
            vistos.add(chave_de)
            regras_validas.append((de, para))

        if not regras_validas:
            return nome_loja

        regras_validas.sort(key=lambda item: len(item[0]), reverse=True)
        mapa = {de.lower(): para for de, para in regras_validas}
        partes = []
        for de, _ in regras_validas:
            if re.match(r"^[A-Za-z0-9_]+$", de):
                partes.append(rf"(?<!\w){re.escape(de)}(?!\w)")
            else:
                partes.append(re.escape(de))

        regex_combinada = re.compile("|".join(partes), re.IGNORECASE)
        return regex_combinada.sub(lambda m: mapa.get(m.group(0).lower(), m.group(0)), nome_loja)

    def _carregar_pastas_enviadas(self) -> set:
        if os.path.exists(PASTAS_ENVIADAS_FILE):
            try:
                with open(PASTAS_ENVIADAS_FILE, "r", encoding="utf-8") as f:
                    return set(json.load(f))
            except Exception:
                return set()
        return set()

    def _registrar_pasta_enviada(self, pasta: str):
        pastas = self._carregar_pastas_enviadas()
        pastas.add(os.path.abspath(pasta))
        config.salvar_json_atomico(PASTAS_ENVIADAS_FILE, sorted(list(pastas)))

    def _limpeza_automatica_7_dias(self):
        limite = time.time() - (DIAS_RETENCAO_FOTOS * 86400)
        removidos = 0
        for base in (config.DOWNLOADS_DIR, config.REPROVADAS_DIR):
            if not os.path.isdir(base):
                continue
            for raiz, dirs, arqs in os.walk(base, topdown=False):
                for arq in arqs:
                    caminho = os.path.join(raiz, arq)
                    try:
                        if os.path.getmtime(caminho) < limite:
                            os.remove(caminho)
                            removidos += 1
                    except Exception:
                        pass
                for d in dirs:
                    sub = os.path.join(raiz, d)
                    try:
                        if not os.listdir(sub):
                            os.rmdir(sub)
                    except Exception:
                        pass
        if removidos > 0:
            self._log(f"[SISTEMA] Limpeza automática (> {DIAS_RETENCAO_FOTOS} dias): {removidos} arquivo(s) antigo(s) removido(s).")

    def apagar_fotos_enviadas(self):
        if self.running:
            messagebox.showwarning("Em execução", "Pause ou pare o envio antes de apagar as fotos enviadas.")
            return

        pastas_registradas = [p for p in self._carregar_pastas_enviadas() if os.path.isdir(p)]
        if not pastas_registradas:
            messagebox.showinfo(
                "Apagar Fotos Enviadas",
                "Não há pastas de fotos enviadas pendentes de limpeza no disco.",
            )
            return

        if not messagebox.askyesno(
            "Confirmar Limpeza",
            f"Deseja apagar {len(pastas_registradas)} pasta(s) de fotos já enviadas com sucesso?\n\n"
            "O histórico (enviados.json) e a pasta Reprovadas serão mantidos.",
        ):
            return

        apagadas = 0
        raiz_downloads = os.path.realpath(config.DOWNLOADS_DIR)
        for pasta in pastas_registradas:
            try:
                pasta_real = os.path.realpath(pasta)
                if os.path.commonpath([raiz_downloads, pasta_real]) == raiz_downloads and pasta_real != raiz_downloads:
                    shutil.rmtree(pasta_real, ignore_errors=True)
                    apagadas += 1
            except Exception:
                pass

        try:
            if os.path.exists(PASTAS_ENVIADAS_FILE):
                os.remove(PASTAS_ENVIADAS_FILE)
        except Exception:
            pass

        self._log(f"[SISTEMA] Limpeza manual: {apagadas} pasta(s) de lojas já enviadas removida(s).")
        messagebox.showinfo("Concluído", f"{apagadas} pasta(s) de fotos enviadas apagada(s) com sucesso!")

    # ---------------- Helpers Visuais ----------------
    def _criar_card(self, parent, titulo: str | None = None, pady=(6, 4)):
        card = ctk.CTkFrame(
            parent,
            fg_color=COR_CARD,
            border_width=1,
            border_color=COR_CARD_BORDER,
            corner_radius=12,
        )
        card.pack(fill="x", padx=14, pady=pady)
        if titulo:
            ctk.CTkLabel(
                card,
                text=titulo,
                text_color=COR_TXT,
                font=("Segoe UI", 12, "bold"),
            ).pack(anchor="w", padx=14, pady=(10, 6))
        return card

    def _criar_pill_checkbox(self, parent, texto: str, variable: tk.BooleanVar, command=None):
        pill = ctk.CTkFrame(
            parent,
            fg_color="#1D2B3D",
            border_width=1,
            border_color="#324966",
            corner_radius=15,
            height=28,
        )
        pill.pack(side="left", padx=(0, 8))
        chk = ctk.CTkCheckBox(
            pill,
            text=texto,
            variable=variable,
            command=command,
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            border_width=1,
            fg_color="#3B82F6",
            hover_color="#2563EB",
            border_color="#537299",
            text_color=COR_TXT,
            font=("Segoe UI", 11),
            width=10,
        )
        chk.pack(padx=(8, 10), pady=4)
        return pill, chk

    def _criar_btn_secundario(self, parent, texto: str, command, width: int = 0, **kwargs):
        return ctk.CTkButton(
            parent,
            text=texto,
            command=command,
            width=width,
            height=30,
            corner_radius=8,
            fg_color=COR_BTN,
            hover_color=COR_BTN_HOVER,
            border_width=1,
            border_color=COR_BTN_BORDER,
            text_color="#DCE7F5",
            font=("Segoe UI", 11),
            **kwargs,
        )

    # ---------------- Construção da Interface ----------------
    def _construir_ui(self):
        # === 1. Conectividade & Chave API ===
        card1 = self._criar_card(self.root, "🗔  1. Conectividade & Chave API", pady=(10, 5))
        row1 = ctk.CTkFrame(card1, fg_color="transparent")
        row1.pack(fill="x", padx=14, pady=(0, 12))

        self.btn_abrir = ctk.CTkButton(
            row1,
            text="🌐  1. Abrir OneTrade e WhatsApp",
            command=self.abrir_navegadores,
            height=34,
            corner_radius=9,
            fg_color="#237EE3",
            hover_color="#1B6BC4",
            text_color="#FFFFFF",
            font=("Segoe UI", 12, "bold"),
        )
        self.btn_abrir.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(
            row1,
            text="Conversa WhatsApp:",
            text_color="#C7D6EA",
            font=("Segoe UI", 11),
        ).pack(side="left", padx=(0, 6))

        self.box_grupo = ctk.CTkFrame(
            row1,
            fg_color=COR_INPUT,
            border_width=1,
            border_color=COR_BTN_BORDER,
            corner_radius=8,
            height=32,
        )
        self.box_grupo.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.box_grupo.pack_propagate(False)

        self.lbl_grupo_ativo = ctk.CTkLabel(
            self.box_grupo,
            text="(abra o grupo no WhatsApp Web)",
            text_color=COR_TXT_MUTED,
            font=("Segoe UI", 11),
            anchor="w",
        )
        self.lbl_grupo_ativo.pack(fill="both", expand=True, padx=10)

        self.btn_ler_grupo = self._criar_btn_secundario(row1, "🔍 Ler Conversa", self.ler_conversa_aberta_manual)
        self.btn_ler_grupo.configure(height=32)
        self.btn_ler_grupo.pack(side="left", padx=(0, 8))

        self.btn_config_api = self._criar_btn_secundario(row1, "🔑 Configurar Chave API", self.abrir_config_api)
        self.btn_config_api.configure(height=32)
        self.btn_config_api.pack(side="left", padx=(0, 8))

        self.badge_api_frame = ctk.CTkFrame(
            row1,
            fg_color="#163A30",
            border_width=1,
            border_color="#246B55",
            corner_radius=15,
            height=30,
        )
        self.badge_api_frame.pack(side="right")
        self.lbl_api = ctk.CTkLabel(
            self.badge_api_frame,
            text="✔ IA: Chave OK",
            text_color="#4ADE80",
            font=("Segoe UI", 11, "bold"),
        )
        self.lbl_api.pack(padx=12, pady=4)

        # === 2. Regras de Coleta, Rigor da IA e Fluxo ===
        card2 = self._criar_card(self.root, "⚙  2. Regras de Coleta, Rigor da IA e Fluxo", pady=5)
        cfg_atual = config.carregar_config_runtime()
        ia_tipos_salvos = cfg_atual.get("IA_TIPOS_ATIVOS")
        if not isinstance(ia_tipos_salvos, list):
            ia_tipos_salvos = ["GIRO", "ANTES", "APOS", "OUTRO"]
        ia_set = {str(x).upper() for x in ia_tipos_salvos}

        # Linha 2.1: Coletar / Enviar + Nomenclatura
        r21 = ctk.CTkFrame(card2, fg_color="transparent")
        r21.pack(fill="x", padx=14, pady=(0, 7))

        ctk.CTkLabel(r21, text="Coletar / Enviar:", width=115, anchor="w", text_color="#C7D6EA", font=("Segoe UI", 11)).pack(side="left")

        self.var_giro = tk.BooleanVar(value=True)
        self.var_antes = tk.BooleanVar(value=True)
        self.var_apos = tk.BooleanVar(value=True)
        self.var_outro = tk.BooleanVar(value=True)

        self._criar_pill_checkbox(r21, "Giro (1º)", self.var_giro)
        self._criar_pill_checkbox(r21, "Antes (2º)", self.var_antes)
        self._criar_pill_checkbox(r21, "Após (3º)", self.var_apos)
        self._criar_pill_checkbox(r21, "Outros", self.var_outro)

        ctk.CTkButton(
            r21,
            text="⇄  Nomenclatura (De → Para)",
            command=self.abrir_editor_nomes,
            height=30,
            corner_radius=8,
            fg_color="#1A3446",
            hover_color="#23455C",
            border_width=1,
            border_color="#2B5673",
            text_color="#67D8EE",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="right")

        # Linha 2.2: Validar com IA + tipos da IA
        r22 = ctk.CTkFrame(card2, fg_color="transparent")
        r22.pack(fill="x", padx=14, pady=(0, 7))

        self.var_usar_ia = tk.BooleanVar(value=bool(cfg_atual.get("USAR_IA", True)))
        self.var_ia_giro = tk.BooleanVar(value=("GIRO" in ia_set))
        self.var_ia_antes = tk.BooleanVar(value=("ANTES" in ia_set))
        self.var_ia_apos = tk.BooleanVar(value=("APOS" in ia_set))
        self.var_ia_outro = tk.BooleanVar(value=("OUTRO" in ia_set))

        ctk.CTkCheckBox(
            r22,
            text="Validar com IA:",
            variable=self.var_usar_ia,
            command=self._atualizar_estado_checkboxes_ia,
            width=115,
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            fg_color="#3B82F6",
            hover_color="#2563EB",
            border_color="#537299",
            text_color="#C7D6EA",
            font=("Segoe UI", 11),
        ).pack(side="left")

        self.pill_ia_giro, self.chk_ia_giro = self._criar_pill_checkbox(r22, "Giro", self.var_ia_giro, self._salvar_preferencias_ia)
        self.pill_ia_antes, self.chk_ia_antes = self._criar_pill_checkbox(r22, "Antes", self.var_ia_antes, self._salvar_preferencias_ia)
        self.pill_ia_apos, self.chk_ia_apos = self._criar_pill_checkbox(r22, "Após / Depois", self.var_ia_apos, self._salvar_preferencias_ia)
        self.pill_ia_outro, self.chk_ia_outro = self._criar_pill_checkbox(r22, "Outros", self.var_ia_outro, self._salvar_preferencias_ia)

        ctk.CTkLabel(
            r22,
            text="(desmarcados são enviados sem passar pela IA)",
            text_color=COR_TXT_MUTED,
            font=("Segoe UI", 10),
        ).pack(side="left", padx=(4, 0))

        # Linha 2.3: Rigor da IA + Configurar Critérios
        r23 = ctk.CTkFrame(card2, fg_color="transparent")
        r23.pack(fill="x", padx=14, pady=(0, 7))

        ctk.CTkLabel(r23, text="Rigor da IA:", width=115, anchor="w", text_color="#C7D6EA", font=("Segoe UI", 11)).pack(side="left")
        nivel_salvo = ai_validator.carregar_criterios_salvos().get("nivel", "Padrão da Equipe")
        self.var_rigor = tk.StringVar(value=nivel_salvo)
        self.combo_rigor = ctk.CTkOptionMenu(
            r23,
            variable=self.var_rigor,
            values=["Flexível", "Padrão da Equipe", "Rigoroso", "Personalizado"],
            command=self._ao_mudar_rigor,
            width=185,
            height=30,
            corner_radius=8,
            fg_color="#233145",
            button_color="#2A3B54",
            button_hover_color="#354B6B",
            dropdown_fg_color="#1A2433",
            dropdown_hover_color="#2A3B54",
            text_color=COR_TXT,
            font=("Segoe UI", 11),
        )
        self.combo_rigor.pack(side="left")

        self._criar_btn_secundario(r23, "⚙  Configurar Critérios da IA...", self.abrir_editor_criterios).pack(side="right")

        # Linha 2.4: Revisar pastas + Simulação + Pausa + Máx Págs
        r24 = ctk.CTkFrame(card2, fg_color="transparent")
        r24.pack(fill="x", padx=14, pady=(2, 11))

        self.var_revisar_antes = tk.BooleanVar(value=False)
        self.var_simulacao = tk.BooleanVar(value=False)

        ctk.CTkCheckBox(
            r24,
            text="Revisar pastas antes de enviar (arrastar reprovadas → aprovadas)",
            variable=self.var_revisar_antes,
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            fg_color="#3B82F6",
            border_color="#537299",
            text_color="#C7D6EA",
            font=("Segoe UI", 11),
        ).pack(side="left", padx=(0, 16))

        ctk.CTkCheckBox(
            r24,
            text="Modo Simulação (Não envia)",
            variable=self.var_simulacao,
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            fg_color="#3B82F6",
            border_color="#537299",
            text_color="#C7D6EA",
            font=("Segoe UI", 11),
        ).pack(side="left", padx=(0, 16))

        ctk.CTkLabel(r24, text="Pausa:", text_color="#C7D6EA", font=("Segoe UI", 11)).pack(side="left", padx=(0, 5))
        self.var_pausa = tk.IntVar(value=cfg_atual.get("PAUSA_ENTRE_LOJAS_SEGUNDOS", 5))
        DarkStepper(r24, self.var_pausa, minimo=1, maximo=120, width=74).pack(side="left")
        ctk.CTkLabel(r24, text="s", text_color=COR_TXT_MUTED, font=("Segoe UI", 11)).pack(side="left", padx=(4, 14))

        ctk.CTkLabel(r24, text="Máx. Págs (0=todas):", text_color="#C7D6EA", font=("Segoe UI", 11)).pack(side="left", padx=(0, 5))
        self.var_max_pag = tk.IntVar(value=0)
        DarkStepper(r24, self.var_max_pag, minimo=0, maximo=500, width=74).pack(side="left")

        self._atualizar_estado_checkboxes_ia(salvar=False)

        # === 3. Execução e Ferramentas ===
        card3 = self._criar_card(self.root, "▷  3. Execução e Ferramentas", pady=5)

        r31 = ctk.CTkFrame(card3, fg_color="transparent")
        r31.pack(fill="x", padx=14, pady=(0, 8))

        self.btn_iniciar = ctk.CTkButton(
            r31,
            text="▶  2. Iniciar / Retomar",
            command=self.iniciar_envio,
            state="disabled",
            height=34,
            corner_radius=9,
            fg_color="#1A9C6E",
            hover_color="#14805A",
            text_color="#FFFFFF",
            text_color_disabled="#8BB9A8",
            font=("Segoe UI", 12, "bold"),
        )
        self.btn_iniciar.pack(side="left", padx=(0, 8))

        self.btn_pausar = ctk.CTkButton(
            r31,
            text="⏸  Pausar",
            command=self.alternar_pausa,
            state="disabled",
            width=96,
            height=34,
            corner_radius=9,
            fg_color="#4B4026",
            hover_color="#5E5030",
            border_width=1,
            border_color="#736034",
            text_color="#F2C14E",
            text_color_disabled="#9E8B5C",
            font=("Segoe UI", 11, "bold"),
        )
        self.btn_pausar.pack(side="left", padx=(0, 8))

        self.btn_parar = ctk.CTkButton(
            r31,
            text="■  Parar",
            command=self.solicitar_parada,
            state="disabled",
            width=92,
            height=34,
            corner_radius=9,
            fg_color="#4E252D",
            hover_color="#632E38",
            border_width=1,
            border_color="#7A3643",
            text_color="#F87171",
            text_color_disabled="#9E626B",
            font=("Segoe UI", 11, "bold"),
        )
        self.btn_parar.pack(side="left")

        self.badge_status_frame = ctk.CTkFrame(
            r31,
            fg_color="#18304B",
            border_width=1,
            border_color="#28517D",
            corner_radius=15,
            height=30,
        )
        self.badge_status_frame.pack(side="right")
        self.lbl_status = ctk.CTkLabel(
            self.badge_status_frame,
            text="●  Status: Aguardando abertura",
            text_color="#60A5FA",
            font=("Segoe UI", 11, "bold"),
        )
        self.lbl_status.pack(padx=12, pady=4)

        r32 = ctk.CTkFrame(card3, fg_color="transparent")
        r32.pack(fill="x", padx=14, pady=(0, 12))

        self.btn_fila = self._criar_btn_secundario(r32, "📋 Fila e Histórico", self.abrir_fila_historico)
        self.btn_fila.pack(side="left", padx=(0, 6))

        self._criar_btn_secundario(r32, "📂 Pasta Aprovadas", lambda: self.abrir_pasta(config.DOWNLOADS_DIR)).pack(side="left", padx=(0, 6))
        self._criar_btn_secundario(r32, "📂 Pasta Reprovadas", lambda: self.abrir_pasta(config.REPROVADAS_DIR)).pack(side="left", padx=(0, 6))
        self._criar_btn_secundario(r32, "⬇ Exportar CSV", self.exportar_relatorio).pack(side="left", padx=(0, 6))
        self._criar_btn_secundario(r32, "🌐 Atualizações (GitHub)", self.abrir_config_atualizacao).pack(side="left", padx=(0, 6))

        self.btn_apagar_enviadas = self._criar_btn_secundario(r32, "✕ Apagar Fotos Enviadas", self.apagar_fotos_enviadas)
        self.btn_apagar_enviadas.pack(side="right")

        self.btn_limpar_hist = self._criar_btn_secundario(r32, "🗑 Limpar Histórico", self.limpar_historico)
        self.btn_limpar_hist.pack(side="right", padx=(0, 6))

        # === 4. Resumo em Tempo Real (5 KPI Cards coloridos) ===
        ctk.CTkLabel(
            self.root,
            text="Resumo em Tempo Real",
            text_color=COR_TXT,
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=16, pady=(6, 4))

        frame_stats = ctk.CTkFrame(self.root, fg_color="transparent")
        frame_stats.pack(fill="x", padx=14, pady=(0, 6))

        self.lbl_cards = {}
        definicao_cards = [
            ("paginas", "📄  Páginas Lidas", "#1A273B", "#2C476F", "#5BA4F5"),
            ("lojas_total", "🏪  Lojas Filtradas", "#23213D", "#453C7A", "#C084FC"),
            ("aprovadas", "🖼  Fotos Aprovadas", "#152E2A", "#225B4E", "#34D399"),
            ("reprovadas", "⚠  Fotos Reprovadas", "#311E24", "#63303B", "#F59E0B"),
            ("enviadas", "🏆  Lojas Concluídas", "#162C36", "#235466", "#38BDF8"),
        ]
        for idx, (chave, titulo, bg_c, bd_c, num_c) in enumerate(definicao_cards):
            frame_stats.columnconfigure(idx, weight=1, uniform="kpi")
            kpi = ctk.CTkFrame(
                frame_stats,
                fg_color=bg_c,
                border_width=1,
                border_color=bd_c,
                corner_radius=12,
                height=78,
            )
            kpi.grid(row=0, column=idx, sticky="ew", padx=(0 if idx == 0 else 6, 0))
            kpi.pack_propagate(False)

            ctk.CTkLabel(
                kpi,
                text=titulo,
                text_color="#C8D6E8",
                font=("Segoe UI", 11),
                anchor="w",
            ).pack(anchor="w", padx=14, pady=(11, 2))

            lbl_val = ctk.CTkLabel(
                kpi,
                text="0",
                text_color=num_c,
                font=("Segoe UI", 22, "bold"),
                anchor="w",
            )
            lbl_val.pack(anchor="w", padx=14, pady=(0, 8))
            self.lbl_cards[chave] = lbl_val

        # === 5. Log de Atividades ===
        ctk.CTkLabel(
            self.root,
            text="Log de Atividades",
            text_color=COR_TXT,
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=16, pady=(4, 4))

        card_log = ctk.CTkFrame(
            self.root,
            fg_color=COR_CARD,
            border_width=1,
            border_color=COR_CARD_BORDER,
            corner_radius=12,
        )
        card_log.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        topo_log = ctk.CTkFrame(card_log, fg_color="transparent")
        topo_log.pack(fill="x", padx=12, pady=(8, 6))

        ctk.CTkLabel(
            topo_log,
            text="●  Log do Sistema",
            text_color="#34D399",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left")

        self.var_filtro_log = tk.StringVar(value="Todos")
        ctk.CTkOptionMenu(
            topo_log,
            variable=self.var_filtro_log,
            values=["Todos", "Sistema / Status", "IA / Fotos", "WhatsApp", "Erros / Alertas"],
            command=lambda _v: self._reconstruir_log_filtrado(),
            width=140,
            height=26,
            corner_radius=7,
            fg_color="#233145",
            button_color="#2A3B54",
            button_hover_color="#354B6B",
            dropdown_fg_color="#1A2433",
            dropdown_hover_color="#2A3B54",
            text_color=COR_TXT,
            font=("Segoe UI", 10),
        ).pack(side="right")

        ctk.CTkLabel(
            topo_log,
            text="Filtro:",
            text_color=COR_TXT_MUTED,
            font=("Segoe UI", 10),
        ).pack(side="right", padx=(0, 6))

        self.txt_log = ctk.CTkTextbox(
            card_log,
            fg_color="#101720",
            border_width=1,
            border_color="#233245",
            corner_radius=8,
            text_color="#D3E0F0",
            font=("Consolas", 11),
            wrap="word",
            state="disabled",
        )
        self.txt_log.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        self.txt_log.tag_config("time", foreground="#6E84A1")
        self.txt_log.tag_config("sistema", foreground="#60A5FA")
        self.txt_log.tag_config("ia", foreground="#C084FC")
        self.txt_log.tag_config("ok", foreground="#34D399")
        self.txt_log.tag_config("warn", foreground="#FBBF24")
        self.txt_log.tag_config("err", foreground="#F87171")
        self.txt_log.tag_config("normal", foreground="#D3E0F0")

    # ---------------- Painel de Fila e Histórico Persistente ----------------
    @staticmethod
    def _chave_data_ordenacao(data_str: str) -> tuple:
        partes = (data_str or "").strip().split("/")
        if len(partes) == 3 and all(p.isdigit() for p in partes):
            return (int(partes[2]), int(partes[1]), int(partes[0]))
        return (0, 0, 0)

    def abrir_fila_historico(self):
        win = ctk.CTkToplevel(self.root)
        win.title("Fila Atual e Histórico Persistente")
        win.geometry("840x560")
        win.minsize(720, 460)
        win.configure(fg_color=COR_BG)
        win.transient(self.root)
        _aplicar_barra_escura_windows(win)

        tabs = ctk.CTkTabview(
            win,
            fg_color=COR_CARD,
            border_width=1,
            border_color=COR_CARD_BORDER,
            corner_radius=12,
            segmented_button_fg_color="#121A24",
            segmented_button_selected_color="#237EE3",
            segmented_button_selected_hover_color="#1B6BC4",
            segmented_button_unselected_color="#1A2433",
            segmented_button_unselected_hover_color="#253449",
        )
        tabs.pack(fill="both", expand=True, padx=12, pady=(10, 8))

        tab_fila = tabs.add("📋 Fila do Último Lote (Persistente)")
        tab_hist = tabs.add("✅ Histórico Completo (Enviados)")

        # --- Aba 1: Fila Atual ---
        topo_f = ctk.CTkFrame(tab_fila, fg_color="transparent")
        topo_f.pack(fill="x", padx=8, pady=(4, 8))

        lbl_resumo_f = ctk.CTkLabel(topo_f, text="", text_color=COR_TXT, font=("Segoe UI", 11, "bold"))
        lbl_resumo_f.pack(side="left")

        var_filtro_f = tk.StringVar(value="Todas")
        cb_filtro = ctk.CTkOptionMenu(
            topo_f,
            variable=var_filtro_f,
            values=["Todas", "Pendentes", "Enviadas"],
            width=125,
            height=28,
            fg_color=COR_BTN,
            button_color="#2D3F59",
            dropdown_fg_color=COR_CARD,
        )
        cb_filtro.pack(side="right")
        ctk.CTkLabel(topo_f, text="Mostrar:", text_color=COR_TXT_MUTED, font=("Segoe UI", 11)).pack(side="right", padx=(8, 6))

        frame_tf = ctk.CTkFrame(tab_fila, fg_color="#121A24", border_width=1, border_color=COR_CARD_BORDER, corner_radius=8)
        frame_tf.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        cols_f = ("status", "loja", "data", "fotos", "grupo")
        titulos_f = {"status": "Status", "loja": "Loja", "data": "Data", "fotos": "Fotos", "grupo": "Grupo"}
        sort_f = {"col": None, "desc": False}

        tree_f = ttk.Treeview(frame_tf, columns=cols_f, show="headings", style="Dark.Treeview")
        tree_f.column("status", width=115, anchor="center")
        tree_f.column("loja", width=285)
        tree_f.column("data", width=100, anchor="center")
        tree_f.column("fotos", width=70, anchor="center")
        tree_f.column("grupo", width=185)

        sb_f = ttk.Scrollbar(frame_tf, orient="vertical", command=tree_f.yview)
        tree_f.configure(yscrollcommand=sb_f.set)
        tree_f.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=2)
        sb_f.pack(side="right", fill="y", pady=2)

        def _atualizar_headers_f():
            for c in cols_f:
                seta = (" ▼" if sort_f["desc"] else " ▲") if sort_f["col"] == c else ""
                tree_f.heading(c, text=f"{titulos_f[c]}{seta}", command=lambda col=c: _ordenar_f(col))

        def _ordenar_f(col: str):
            if sort_f["col"] == col:
                sort_f["desc"] = not sort_f["desc"]
            else:
                sort_f["col"] = col
                sort_f["desc"] = (col in ("data", "fotos"))
            _render_fila()

        def _render_fila(*_args):
            _atualizar_headers_f()
            for it in tree_f.get_children():
                tree_f.delete(it)
            fila = self._carregar_fila()
            itens = fila.get("itens", [])
            filtro = var_filtro_f.get()
            pend = sum(1 for i in itens if i.get("status") == "PENDENTE")
            env = sum(1 for i in itens if i.get("status") == "ENVIADA")
            lbl_resumo_f.configure(
                text=f"Total: {len(itens)}  |  ⏳ Pendentes: {pend}  |  ✅ Enviadas: {env}"
                + (f"   (Salvo em {fila.get('atualizado_em', '')})" if fila.get("atualizado_em") else "")
            )

            linhas = []
            for item in itens:
                st = item.get("status", "PENDENTE")
                if filtro == "Pendentes" and st != "PENDENTE":
                    continue
                if filtro == "Enviadas" and st != "ENVIADA":
                    continue
                st_label = "✅ Enviada" if st == "ENVIADA" else ("⚠️ Sem Fotos" if st == "SEM_FOTOS" else "⏳ Pendente")
                linhas.append({
                    "status": st_label,
                    "loja": item.get("loja", ""),
                    "data": item.get("data", ""),
                    "fotos": len(item.get("fotos", [])),
                    "grupo": item.get("grupo", ""),
                })

            col = sort_f["col"]
            if col:
                if col == "data":
                    linhas.sort(key=lambda x: (self._chave_data_ordenacao(x["data"]), x["loja"].lower()), reverse=sort_f["desc"])
                elif col == "fotos":
                    linhas.sort(key=lambda x: (x["fotos"], x["loja"].lower()), reverse=sort_f["desc"])
                else:
                    linhas.sort(key=lambda x: str(x[col]).lower(), reverse=sort_f["desc"])

            for r in linhas:
                tree_f.insert("", "end", values=(r["status"], r["loja"], r["data"], r["fotos"], r["grupo"]))

        cb_filtro.configure(command=_render_fila)

        # --- Aba 2: Histórico Completo ---
        topo_h = ctk.CTkFrame(tab_hist, fg_color="transparent")
        topo_h.pack(fill="x", padx=8, pady=(4, 8))

        ctk.CTkLabel(topo_h, text="Buscar loja/grupo:", text_color=COR_TXT_MUTED, font=("Segoe UI", 11)).pack(side="left", padx=(0, 6))
        var_busca_h = tk.StringVar()
        ctk.CTkEntry(
            topo_h,
            textvariable=var_busca_h,
            width=260,
            height=28,
            fg_color=COR_INPUT,
            border_color=COR_BTN_BORDER,
            text_color=COR_TXT,
        ).pack(side="left")
        ctk.CTkLabel(topo_h, text="(clique no título para ordenar)", text_color=COR_TXT_MUTED, font=("Segoe UI", 10)).pack(side="left", padx=10)
        lbl_total_h = ctk.CTkLabel(topo_h, text="", text_color="#60A5FA", font=("Segoe UI", 11, "bold"))
        lbl_total_h.pack(side="right")

        frame_th = ctk.CTkFrame(tab_hist, fg_color="#121A24", border_width=1, border_color=COR_CARD_BORDER, corner_radius=8)
        frame_th.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        cols_h = ("grupo", "loja", "data")
        titulos_h = {"grupo": "Grupo", "loja": "Loja", "data": "Data"}
        sort_h = {"col": "data", "desc": True}

        tree_h = ttk.Treeview(frame_th, columns=cols_h, show="headings", style="Dark.Treeview")
        tree_h.column("grupo", width=230)
        tree_h.column("loja", width=380)
        tree_h.column("data", width=115, anchor="center")

        sb_h = ttk.Scrollbar(frame_th, orient="vertical", command=tree_h.yview)
        tree_h.configure(yscrollcommand=sb_h.set)
        tree_h.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=2)
        sb_h.pack(side="right", fill="y", pady=2)

        def _atualizar_headers_h():
            for c in cols_h:
                seta = (" ▼" if sort_h["desc"] else " ▲") if sort_h["col"] == c else ""
                tree_h.heading(c, text=f"{titulos_h[c]}{seta}", command=lambda col=c: _ordenar_h(col))

        def _ordenar_h(col: str):
            if sort_h["col"] == col:
                sort_h["desc"] = not sort_h["desc"]
            else:
                sort_h["col"] = col
                sort_h["desc"] = (col == "data")
            _render_hist()

        def _render_hist(*_args):
            _atualizar_headers_h()
            for it in tree_h.get_children():
                tree_h.delete(it)
            termo = var_busca_h.get().strip().lower()
            linhas = []
            for linha in self._carregar_historico():
                if termo and termo not in linha.lower():
                    continue
                partes = [p.strip() for p in linha.split("|")]
                linhas.append({
                    "grupo": partes[0] if len(partes) > 0 else "",
                    "loja": partes[1] if len(partes) > 1 else linha,
                    "data": partes[2] if len(partes) > 2 else "",
                })

            col = sort_h["col"]
            if col == "data":
                linhas.sort(
                    key=lambda x: (self._chave_data_ordenacao(x["data"]), x["loja"].lower(), x["grupo"].lower()),
                    reverse=sort_h["desc"],
                )
            else:
                linhas.sort(
                    key=lambda x: (x[col].lower(), self._chave_data_ordenacao(x["data"])),
                    reverse=sort_h["desc"],
                )

            for r in linhas:
                tree_h.insert("", "end", values=(r["grupo"], r["loja"], r["data"]))
            lbl_total_h.configure(text=f"{len(linhas)} registro(s)")

        var_busca_h.trace_add("write", _render_hist)

        barra_f = ctk.CTkFrame(win, fg_color="transparent")
        barra_f.pack(fill="x", padx=12, pady=(0, 12))

        def _retomar_pendentes():
            if self.running:
                messagebox.showwarning("Em execução", "Já existe um envio em andamento.", parent=win)
                return
            fila = self._carregar_fila()
            pendentes = [i for i in fila.get("itens", []) if i.get("status") == "PENDENTE"]
            if not pendentes:
                messagebox.showinfo("Fila Concluída", "Não há lojas pendentes na fila salva.", parent=win)
                return
            win.destroy()
            self.iniciar_envio(retomar_fila=True)

        def _limpar_fila():
            if self.running:
                messagebox.showwarning("Em execução", "Pause ou pare o envio antes de limpar a fila.", parent=win)
                return
            if not messagebox.askyesno("Limpar Fila", "Deseja limpar a lista de lojas salvas da fila atual?", parent=win):
                return
            self._salvar_fila({"grupo": "", "atualizado_em": "", "itens": []})
            _render_fila()

        ctk.CTkButton(
            barra_f,
            text="▶  Retomar Pendentes (Sem Reler OneTrade)",
            command=_retomar_pendentes,
            height=32,
            corner_radius=8,
            fg_color="#1A9C6E",
            hover_color="#14805A",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left", padx=(0, 8))
        self._criar_btn_secundario(barra_f, "🗑 Limpar Fila", _limpar_fila).pack(side="left", padx=(0, 6))
        self._criar_btn_secundario(barra_f, "↻ Atualizar", lambda: (_render_fila(), _render_hist())).pack(side="left")
        self._criar_btn_secundario(barra_f, "Fechar", win.destroy, width=90).pack(side="right")

        _render_fila()
        _render_hist()

    # ---------------- Leitura e Trava da Conversa WhatsApp ----------------
    def _atualizar_label_grupo(self, nome: str, bloqueado: bool = False):
        self.grupo_ativo_nome = (nome or "").strip()
        if not self.grupo_ativo_nome:
            texto = "(abra o grupo no WhatsApp Web)"
            cor = COR_TXT_MUTED
            borda = COR_BTN_BORDER
        else:
            curto = self.grupo_ativo_nome if len(self.grupo_ativo_nome) <= 34 else self.grupo_ativo_nome[:33] + "…"
            if bloqueado:
                texto = f"⛔ {curto}"
                cor = "#F87171"
                borda = "#7A3643"
            else:
                texto = f"📌 {curto}"
                cor = "#4ADE80"
                borda = "#246B55"

        def _upd():
            self.lbl_grupo_ativo.configure(text=texto, text_color=cor)
            self.box_grupo.configure(border_color=borda)

        self._ui_safe(_upd)

    def ler_conversa_aberta_manual(self):
        if not self.navegador_aberto or not self.browser.verificar_navegador_ativo():
            messagebox.showinfo(
                "Navegador Fechado",
                "Clique primeiro em '1. Abrir OneTrade e WhatsApp' e abra o grupo desejado no WhatsApp Web.",
            )
            return

        def _worker():
            try:
                reabriu = self.browser.garantir_aba_whats()
                if reabriu:
                    self._atualizar_label_grupo("")
                    self._log("[WHATSAPP] A aba do WhatsApp Web foi reaberta. Aguarde carregar e selecione o grupo.")
                    return
                info = self.browser.run(lambda: whatsapp_sender.inspecionar_conversa_aberta(self.browser.page_whats))
                if not info.get("whatsapp_pronto"):
                    self._atualizar_label_grupo("")
                    self._log("[WHATSAPP] WhatsApp Web ainda está carregando ou aguardando login.")
                elif not info.get("aberta"):
                    self._atualizar_label_grupo("")
                    self._log("[WHATSAPP] Nenhuma conversa aberta no momento na aba do WhatsApp Web.")
                elif info.get("bloqueada"):
                    self._atualizar_label_grupo(info["nome"], bloqueado=True)
                    self._log(f"[ATENÇÃO] Conversa '{info['nome']}' está bloqueada para envio.")
                else:
                    self._atualizar_label_grupo(info["nome"], bloqueado=False)
                    self._log(f"[WHATSAPP] Conversa ativa detectada: '{info['nome']}'")
            except Exception as e:
                self._log(f"[ERRO] Não foi possível ler a conversa do WhatsApp: {e}")

        threading.Thread(target=_worker, daemon=True).start()

    def _garantir_conversa_correta_whats(self, grupo_esperado: str) -> bool:
        while not (self.stop_requested or self.closing):
            def _checar():
                if not self.browser._contexto_ativo():
                    raise RuntimeError("O navegador foi fechado durante a execução.")
                if self.browser.page_whats is None or self.browser.page_whats.is_closed():
                    self.browser.page_whats = self.browser.context.new_page()
                    self.browser.page_whats.goto(whatsapp_sender.WHATS_URL)
                    self.browser.page_whats.bring_to_front()
                    return False, "A aba do WhatsApp Web foi fechada e precisou ser reaberta.", ""
                return whatsapp_sender.verificar_conversa_travada(self.browser.page_whats, grupo_esperado)

            ok, motivo, nome_atual = self.browser.run(_checar)
            if ok:
                return True

            self._set_status("Envio travado: volte para o grupo correto!", "#dc3545")
            self._log(f"[TRAVA DE SEGURANÇA] {motivo}")

            if self.closing:
                return False

            ev = threading.Event()
            decisao = {"repetir": False}

            def _perguntar(atual=nome_atual):
                atual_txt = f"'{atual}'" if atual else "(nenhuma conversa aberta)"
                decisao["repetir"] = messagebox.askretrycancel(
                    "Trava de Segurança - Conversa do WhatsApp",
                    f"O envio foi pausado automaticamente porque a conversa aberta no WhatsApp mudou.\n\n"
                    f"Grupo confirmado:  {grupo_esperado}\n"
                    f"Conversa atual:    {atual_txt}\n\n"
                    f"Clique novamente no grupo '{grupo_esperado}' lá no WhatsApp Web e clique em 'Repetir' para continuar "
                    f"(ou em 'Cancelar' para interromper o envio).",
                    parent=self.root,
                )
                ev.set()

            self._ui_safe(_perguntar)
            ev.wait()

            if not decisao["repetir"] or self.stop_requested or self.closing:
                self.stop_requested = True
                return False

            self._set_status("Retomando envio...", "#198754")

        return False

    # ---------------- Janelas de Configuração e Atualização ----------------
    def _atualizar_badge_api(self):
        chave = ai_validator.obter_chave_atual()

        def _upd():
            if chave:
                self.badge_api_frame.configure(fg_color="#163A30", border_color="#246B55")
                self.lbl_api.configure(text="✔ IA: Chave OK", text_color="#4ADE80")
            else:
                self.badge_api_frame.configure(fg_color="#451E26", border_color="#7A3643")
                self.lbl_api.configure(text="✕ IA: Sem Chave", text_color="#F87171")

        self._ui_safe(_upd)

    def _obter_tipos_ia_selecionados(self) -> set[str]:
        tipos = set()
        if self.var_ia_giro.get():
            tipos.add("GIRO")
        if self.var_ia_antes.get():
            tipos.add("ANTES")
        if self.var_ia_apos.get():
            tipos.add("APOS")
        if self.var_ia_outro.get():
            tipos.add("OUTRO")
        return tipos

    def _salvar_preferencias_ia(self):
        try:
            config.salvar_config_runtime(
                USAR_IA=bool(self.var_usar_ia.get()),
                IA_TIPOS_ATIVOS=sorted(list(self._obter_tipos_ia_selecionados())),
            )
        except Exception:
            pass

    def _atualizar_estado_checkboxes_ia(self, salvar: bool = True):
        ativo = bool(self.var_usar_ia.get())
        estado = "normal" if ativo else "disabled"
        cor_borda = "#324966" if ativo else "#243142"
        cor_bg = "#1D2B3D" if ativo else "#16202D"
        for pill, chk in (
            (self.pill_ia_giro, self.chk_ia_giro),
            (self.pill_ia_antes, self.chk_ia_antes),
            (self.pill_ia_apos, self.chk_ia_apos),
            (self.pill_ia_outro, self.chk_ia_outro),
        ):
            chk.configure(state=estado)
            pill.configure(fg_color=cor_bg, border_color=cor_borda)
        if salvar:
            self._salvar_preferencias_ia()

    def _ao_mudar_rigor(self, _valor=None):
        nivel = self.var_rigor.get()
        ai_validator.salvar_nivel_rigor(nivel)
        self._log(f"[IA] Nível de rigor alterado para: {nivel}")

    def abrir_config_api(self):
        win = ctk.CTkToplevel(self.root)
        win.title("Configurar Chave API do Google Gemini")
        win.geometry("630x420")
        win.resizable(False, False)
        win.configure(fg_color=COR_BG)
        win.transient(self.root)
        win.grab_set()
        _aplicar_barra_escura_windows(win)

        c_tut = self._criar_card(win, "Como criar sua chave gratuita em 1 minuto", pady=(12, 8))
        tutorial = (
            "1. Clique no botão abaixo para abrir o Google AI Studio (faça login com seu Gmail).\n"
            "2. Clique no botão azul 'Create API key' (Criar chave de API).\n"
            "3. Selecione qualquer projeto ou clique em 'Create API key in new project'.\n"
            "4. Copie a chave gerada, cole no campo abaixo e clique em 'Testar e Salvar'."
        )
        ctk.CTkLabel(c_tut, text=tutorial, justify="left", text_color="#C7D6EA", font=("Segoe UI", 11)).pack(
            anchor="w", padx=14, pady=(0, 8)
        )
        ctk.CTkButton(
            c_tut,
            text="🌐  Abrir Google AI Studio (aistudio.google.com/apikey)",
            command=lambda: webbrowser.open(AI_STUDIO_URL),
            height=30,
            fg_color="#237EE3",
            hover_color="#1B6BC4",
        ).pack(anchor="w", padx=14, pady=(0, 12))

        c_key = self._criar_card(win, "Sua Chave da API", pady=(0, 8))
        var_chave = tk.StringVar(value=ai_validator.obter_chave_atual())
        var_mostrar = tk.BooleanVar(value=False)

        entry_key = ctk.CTkEntry(
            c_key,
            textvariable=var_chave,
            show="*",
            height=34,
            fg_color=COR_INPUT,
            border_color=COR_BTN_BORDER,
            text_color=COR_TXT,
            font=("Consolas", 11),
        )
        entry_key.pack(fill="x", padx=14, pady=(0, 8))

        def _toggle_show():
            entry_key.configure(show="" if var_mostrar.get() else "*")

        ctk.CTkCheckBox(
            c_key,
            text="Mostrar chave digitada",
            variable=var_mostrar,
            command=_toggle_show,
            checkbox_width=16,
            checkbox_height=16,
            text_color=COR_TXT_MUTED,
        ).pack(anchor="w", padx=14, pady=(0, 10))

        lbl_feedback = ctk.CTkLabel(win, text="", font=("Segoe UI", 11, "bold"), wraplength=590)
        lbl_feedback.pack(anchor="w", padx=18, pady=4)

        barra = ctk.CTkFrame(win, fg_color="transparent")
        barra.pack(fill="x", padx=14, pady=10)

        btn_testar = ctk.CTkButton(
            barra,
            text="Testar e Salvar Chave",
            height=34,
            fg_color="#1A9C6E",
            hover_color="#14805A",
            font=("Segoe UI", 11, "bold"),
        )
        btn_testar.pack(side="right", padx=(8, 0))
        self._criar_btn_secundario(barra, "Fechar", win.destroy, width=90).pack(side="right")

        def _testar_e_salvar():
            chave_digitada = var_chave.get().strip()
            if not chave_digitada:
                lbl_feedback.configure(text="Cole sua chave antes de testar.", text_color="#F87171")
                return
            btn_testar.configure(state="disabled")
            lbl_feedback.configure(text="Testando conexão com o Google Gemini...", text_color="#60A5FA")

            def _worker():
                ok, msg = ai_validator.testar_chave_api(chave_digitada)

                def _fim():
                    if not win.winfo_exists():
                        return
                    btn_testar.configure(state="normal")
                    if ok:
                        try:
                            ai_validator.salvar_chave_api(chave_digitada)
                            self._atualizar_badge_api()
                            self._log(f"[IA] Chave API atualizada com sucesso ({msg}).")
                            lbl_feedback.configure(text=msg, text_color="#4ADE80")
                            messagebox.showinfo("Chave Validada", msg, parent=win)
                            win.destroy()
                        except Exception as e:
                            lbl_feedback.configure(text=str(e), text_color="#F87171")
                    else:
                        lbl_feedback.configure(text=msg, text_color="#F87171")

                self._ui_safe(_fim)

            threading.Thread(target=_worker, daemon=True).start()

        btn_testar.configure(command=_testar_e_salvar)

    def abrir_editor_criterios(self):
        nivel_atual = self.var_rigor.get()
        criterios = ai_validator.carregar_criterios(nivel_atual)

        win = ctk.CTkToplevel(self.root)
        win.title(f"Critérios de Avaliação da IA ({nivel_atual})")
        win.geometry("740x560")
        win.minsize(620, 460)
        win.configure(fg_color=COR_BG)
        win.transient(self.root)
        win.grab_set()
        _aplicar_barra_escura_windows(win)

        topo = ctk.CTkFrame(win, fg_color="transparent")
        topo.pack(fill="x", padx=14, pady=(12, 6))
        ctk.CTkLabel(topo, text="Carregar modelo pronto:", text_color=COR_TXT, font=("Segoe UI", 11, "bold")).pack(side="left", padx=(0, 8))

        c_g = ctk.CTkFrame(win, fg_color=COR_CARD, border_width=1, border_color=COR_CARD_BORDER, corner_radius=12)
        c_g.pack(fill="both", expand=True, padx=14, pady=5)
        ctk.CTkLabel(c_g, text="Regras para fotos de GIRO (Relatório / Estoque / Tela)", text_color=COR_TXT, font=("Segoe UI", 11, "bold")).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        txt_giro = ctk.CTkTextbox(c_g, fg_color=COR_INPUT, border_width=1, border_color=COR_BTN_BORDER, text_color=COR_TXT, font=("Segoe UI", 11))
        txt_giro.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        txt_giro.insert("1.0", criterios["giro"])

        c_e = ctk.CTkFrame(win, fg_color=COR_CARD, border_width=1, border_color=COR_CARD_BORDER, corner_radius=12)
        c_e.pack(fill="both", expand=True, padx=14, pady=5)
        ctk.CTkLabel(c_e, text="Regras para fotos de EXECUÇÃO (Antes / Após / Outros)", text_color=COR_TXT, font=("Segoe UI", 11, "bold")).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        txt_exec = ctk.CTkTextbox(c_e, fg_color=COR_INPUT, border_width=1, border_color=COR_BTN_BORDER, text_color=COR_TXT, font=("Segoe UI", 11))
        txt_exec.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        txt_exec.insert("1.0", criterios["execucao"])

        def _carregar_preset(nome: str):
            p = ai_validator.PRESETS_RIGOR[nome]
            txt_giro.delete("1.0", "end")
            txt_giro.insert("1.0", p["giro"])
            txt_exec.delete("1.0", "end")
            txt_exec.insert("1.0", p["execucao"])

        for nome_p in ("Flexível", "Padrão da Equipe", "Rigoroso"):
            self._criar_btn_secundario(topo, nome_p, lambda n=nome_p: _carregar_preset(n)).pack(side="left", padx=4)

        barra = ctk.CTkFrame(win, fg_color="transparent")
        barra.pack(fill="x", padx=14, pady=12)

        def _salvar():
            g = txt_giro.get("1.0", "end").strip()
            e = txt_exec.get("1.0", "end").strip()
            ai_validator.salvar_criterios(g, e, nivel="Personalizado")
            self.var_rigor.set("Personalizado")
            self._log("[IA] Critérios personalizados salvos!")
            win.destroy()

        self._criar_btn_secundario(barra, "Cancelar", win.destroy, width=90).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            barra,
            text="Salvar Critérios Personalizados",
            command=_salvar,
            height=32,
            fg_color="#1A9C6E",
            hover_color="#14805A",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="right")

    def abrir_editor_nomes(self):
        win = ctk.CTkToplevel(self.root)
        win.title("Nomenclatura de Lojas (Substituição De → Para)")
        win.geometry("720x520")
        win.minsize(640, 440)
        win.configure(fg_color=COR_BG)
        win.transient(self.root)
        win.grab_set()
        _aplicar_barra_escura_windows(win)

        ctk.CTkLabel(
            win,
            text="Troque códigos/números de loja apenas na legenda do WhatsApp (ex: 615 → R05).\n"
                 "Em 'Grupo', deixe * para valer em qualquer conversa ou digite parte do nome do grupo.",
            justify="left",
            text_color="#C7D6EA",
            font=("Segoe UI", 11),
        ).pack(anchor="w", padx=16, pady=(12, 8))

        frame_add = ctk.CTkFrame(win, fg_color=COR_CARD, border_width=1, border_color=COR_CARD_BORDER, corner_radius=10)
        frame_add.pack(fill="x", padx=14, pady=4)
        inner_add = ctk.CTkFrame(frame_add, fg_color="transparent")
        inner_add.pack(fill="x", padx=10, pady=10)

        ctk.CTkLabel(inner_add, text="Grupo (*=todos):", text_color=COR_TXT_MUTED).pack(side="left")
        var_g = tk.StringVar(value=self.grupo_ativo_nome or "*")
        ctk.CTkEntry(inner_add, textvariable=var_g, width=140, fg_color=COR_INPUT, border_color=COR_BTN_BORDER).pack(side="left", padx=(6, 10))

        ctk.CTkLabel(inner_add, text="De:", text_color=COR_TXT_MUTED).pack(side="left")
        var_de = tk.StringVar()
        ctk.CTkEntry(inner_add, textvariable=var_de, width=105, fg_color=COR_INPUT, border_color=COR_BTN_BORDER).pack(side="left", padx=(6, 10))

        ctk.CTkLabel(inner_add, text="Para:", text_color=COR_TXT_MUTED).pack(side="left")
        var_para = tk.StringVar()
        ctk.CTkEntry(inner_add, textvariable=var_para, width=105, fg_color=COR_INPUT, border_color=COR_BTN_BORDER).pack(side="left", padx=(6, 10))

        frame_t = ctk.CTkFrame(win, fg_color="#121A24", border_width=1, border_color=COR_CARD_BORDER, corner_radius=10)
        frame_t.pack(fill="both", expand=True, padx=14, pady=8)

        tree = ttk.Treeview(frame_t, columns=("grupo", "de", "para"), show="headings", style="Dark.Treeview")
        tree.heading("grupo", text="Grupo / Cliente")
        tree.heading("de", text="Substituir (De)")
        tree.heading("para", text="Por (Para)")
        tree.column("grupo", width=240)
        tree.column("de", width=190)
        tree.column("para", width=190)
        tree.pack(fill="both", expand=True, padx=2, pady=2)

        def _render_tree():
            for item in tree.get_children():
                tree.delete(item)
            for idx, r in enumerate(self.regras_nomes):
                tree.insert("", "end", iid=str(idx), values=(r.get("grupo", "*"), r.get("de", ""), r.get("para", "")))

        def _adicionar():
            g = var_g.get().strip() or "*"
            d = var_de.get().strip()
            p = var_para.get().strip()
            if not d:
                messagebox.showwarning("Atenção", "Preencha o campo 'De' (ex: 615).", parent=win)
                return
            self.regras_nomes.append({"grupo": g, "de": d, "para": p})
            self._salvar_regras_nomes()
            var_de.set("")
            var_para.set("")
            _render_tree()
            _atualizar_preview()

        def _remover():
            sel = tree.selection()
            if not sel:
                return
            for iid in sorted([int(i) for i in sel], reverse=True):
                if 0 <= iid < len(self.regras_nomes):
                    self.regras_nomes.pop(iid)
            self._salvar_regras_nomes()
            _render_tree()
            _atualizar_preview()

        ctk.CTkButton(inner_add, text="+ Adicionar", command=_adicionar, width=96, height=28, fg_color="#237EE3", hover_color="#1B6BC4").pack(side="right")

        _render_tree()

        c_prev = self._criar_card(win, "Testar Regra ao Vivo", pady=4)
        row_prev = ctk.CTkFrame(c_prev, fg_color="transparent")
        row_prev.pack(fill="x", padx=12, pady=(0, 10))

        var_teste = tk.StringVar(value="615 FORT ATACADISTA - SBC")
        lbl_resultado = ctk.CTkLabel(row_prev, text="", text_color="#4ADE80", font=("Segoe UI", 11, "bold"))

        def _atualizar_preview(*_args):
            grupo_ref = self.grupo_ativo_nome or var_g.get().strip()
            res = self._aplicar_regras_nome(var_teste.get(), grupo_ref)
            lbl_resultado.configure(text=f"Saída no WhatsApp: {res}")

        var_teste.trace_add("write", _atualizar_preview)
        var_g.trace_add("write", _atualizar_preview)
        ctk.CTkEntry(row_prev, textvariable=var_teste, width=280, fg_color=COR_INPUT, border_color=COR_BTN_BORDER).pack(side="left", padx=(0, 12))
        lbl_resultado.pack(side="left")
        _atualizar_preview()

        barra = ctk.CTkFrame(win, fg_color="transparent")
        barra.pack(fill="x", padx=14, pady=10)
        self._criar_btn_secundario(barra, "🗑 Remover Regra Selecionada", _remover).pack(side="left")
        self._criar_btn_secundario(barra, "Fechar", win.destroy, width=90).pack(side="right")

    def _verificar_atualizacao_silenciosa(self):
        try:
            info = updater.verificar_atualizacao(timeout=6.0)
            if info and not self.closing:
                self._ui_safe(lambda i=info: self._abrir_popup_atualizacao(i))
        except Exception:
            pass

    def _abrir_popup_atualizacao(self, info: dict):
        if self.closing:
            return
        win = ctk.CTkToplevel(self.root)
        win.title(f"Atualização Disponível - TradeFlow v{info['versao_nova']}")
        win.geometry("560x350")
        win.resizable(False, False)
        win.configure(fg_color=COR_BG)
        win.transient(self.root)
        win.grab_set()
        _aplicar_barra_escura_windows(win)

        ctk.CTkLabel(
            win,
            text=f"Nova versão disponível: v{info['versao_nova']}  (atual: v{info['versao_atual']})",
            font=("Segoe UI", 13, "bold"),
            text_color="#60A5FA",
        ).pack(anchor="w", padx=16, pady=(14, 4))

        ctk.CTkLabel(
            win,
            text="Seus dados (Chave API, login do WhatsApp, histórico e regras) serão mantidos intactos.",
            font=("Segoe UI", 10),
            text_color="#4ADE80",
        ).pack(anchor="w", padx=16, pady=(0, 8))

        box = ctk.CTkFrame(win, fg_color=COR_CARD, border_width=1, border_color=COR_CARD_BORDER, corner_radius=10)
        box.pack(fill="both", expand=True, padx=16, pady=4)
        ctk.CTkLabel(box, text="O que há de novo", text_color=COR_TXT, font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=12, pady=(8, 4))
        txt_notas = ctk.CTkTextbox(box, fg_color=COR_INPUT, text_color=COR_TXT, font=("Segoe UI", 11))
        txt_notas.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        txt_notas.insert("1.0", info.get("notas", ""))
        txt_notas.configure(state="disabled")

        lbl_prog = ctk.CTkLabel(win, text="", font=("Segoe UI", 11, "bold"), text_color="#60A5FA")
        lbl_prog.pack(anchor="w", padx=16, pady=(4, 0))

        barra = ctk.CTkFrame(win, fg_color="transparent")
        barra.pack(fill="x", padx=16, pady=12)

        btn_depois = self._criar_btn_secundario(barra, "Depois", win.destroy, width=90)
        btn_depois.pack(side="left")
        btn_atualizar = ctk.CTkButton(
            barra,
            text="Atualizar e Reiniciar Agora",
            height=34,
            fg_color="#1A9C6E",
            hover_color="#14805A",
            font=("Segoe UI", 11, "bold"),
        )
        btn_atualizar.pack(side="right")

        def _executar_update():
            if self.running:
                messagebox.showwarning("Em execução", "Pare o envio atual antes de atualizar.", parent=win)
                return
            btn_atualizar.configure(state="disabled")
            btn_depois.configure(state="disabled")
            lbl_prog.configure(text="Baixando e instalando atualização... aguarde.")

            def _worker():
                try:
                    updater.baixar_e_aplicar_atualizacao(info["download_url"], info["versao_nova"])

                    def _concluir():
                        messagebox.showinfo(
                            "Atualização Concluída",
                            f"TradeFlow atualizado para v{info['versao_nova']}!\nO programa será reiniciado agora.",
                            parent=win,
                        )
                        updater.reiniciar_aplicacao()
                        self._ao_fechar()

                    self._ui_safe(_concluir)
                except Exception as e:
                    def _erro(err=str(e)):
                        if win.winfo_exists():
                            btn_atualizar.configure(state="normal")
                            btn_depois.configure(state="normal")
                            lbl_prog.configure(text=f"Erro ao atualizar: {err}", text_color="#F87171")
                    self._ui_safe(_erro)

            threading.Thread(target=_worker, daemon=True).start()

        btn_atualizar.configure(command=_executar_update)

    def abrir_config_atualizacao(self):
        win = ctk.CTkToplevel(self.root)
        win.title("Atualizações Automáticas (GitHub)")
        win.geometry("560x240")
        win.resizable(False, False)
        win.configure(fg_color=COR_BG)
        win.transient(self.root)
        win.grab_set()
        _aplicar_barra_escura_windows(win)

        c = self._criar_card(win, f"Versão instalada: v{updater.ler_versao_local()}", pady=(14, 6))
        ctk.CTkLabel(c, text="Repositório GitHub (formato usuario/tradeflow):", text_color=COR_TXT_MUTED, font=("Segoe UI", 11)).pack(
            anchor="w", padx=14, pady=(0, 4)
        )
        var_repo = tk.StringVar(value=updater.ler_repo_github())
        ctk.CTkEntry(c, textvariable=var_repo, fg_color=COR_INPUT, border_color=COR_BTN_BORDER, text_color=COR_TXT).pack(
            fill="x", padx=14, pady=(0, 12)
        )

        lbl_msg = ctk.CTkLabel(win, text="", font=("Segoe UI", 11, "bold"))
        lbl_msg.pack(anchor="w", padx=18, pady=4)

        barra = ctk.CTkFrame(win, fg_color="transparent")
        barra.pack(fill="x", padx=14, pady=10)

        def _salvar():
            repo = updater.salvar_repo_github(var_repo.get())
            self._log(f"[SISTEMA] Repositório de atualização salvo: {repo or '(vazio)'}")
            lbl_msg.configure(text="Configuração salva!", text_color="#4ADE80")

        def _verificar():
            updater.salvar_repo_github(var_repo.get())
            lbl_msg.configure(text="Verificando no GitHub...", text_color="#60A5FA")

            def _worker():
                try:
                    info = updater.verificar_atualizacao(timeout=10.0)

                    def _res():
                        if not win.winfo_exists():
                            return
                        if info:
                            win.destroy()
                            self._abrir_popup_atualizacao(info)
                        else:
                            lbl_msg.configure(
                                text=f"Você já está na versão mais recente (v{updater.ler_versao_local()}).",
                                text_color="#4ADE80",
                            )

                    self._ui_safe(_res)
                except Exception as e:
                    self._ui_safe(lambda err=str(e): win.winfo_exists() and lbl_msg.configure(text=f"Erro: {err}", text_color="#F87171"))

            threading.Thread(target=_worker, daemon=True).start()

        ctk.CTkButton(barra, text="Verificar Agora", command=_verificar, height=32, fg_color="#237EE3", hover_color="#1B6BC4").pack(side="left")
        self._criar_btn_secundario(barra, "Fechar", win.destroy, width=90).pack(side="right", padx=(8, 0))
        self._criar_btn_secundario(barra, "Salvar", _salvar, width=90).pack(side="right")

    def _abrir_janela_revisao(self, qtd_lojas: int, qtd_aprov: int, qtd_reprov: int):
        if self.janela_revisao and self.janela_revisao.winfo_exists():
            self.janela_revisao.destroy()

        win = ctk.CTkToplevel(self.root)
        win.title("Revisão Manual Antes do Envio")
        win.geometry("600x290")
        win.resizable(False, False)
        win.configure(fg_color=COR_BG)
        win.transient(self.root)
        _aplicar_barra_escura_windows(win)
        self.janela_revisao = win

        c = self._criar_card(win, "Separação concluída — revise antes de disparar", pady=(14, 10))
        resumo = (
            f"A IA terminou a separação de {qtd_lojas} loja(s): "
            f"{qtd_aprov} aprovada(s) e {qtd_reprov} reprovada(s).\n\n"
            "1. Abra as pastas abaixo (cada loja tem o mesmo nome nas duas pastas).\n"
            "2. Para resgatar uma foto reprovada, arraste ela para a pasta da loja em APROVADAS.\n"
            "3. Para segurar uma foto aprovada, apague ou mova para REPROVADAS.\n"
            "4. Quando terminar, clique em 'Confirmar e Enviar no WhatsApp'."
        )
        ctk.CTkLabel(c, text=resumo, justify="left", text_color="#C7D6EA", font=("Segoe UI", 11)).pack(anchor="w", padx=14, pady=(0, 10))

        linha_pastas = ctk.CTkFrame(c, fg_color="transparent")
        linha_pastas.pack(fill="x", padx=14, pady=(0, 12))
        self._criar_btn_secundario(linha_pastas, "📂 Abrir Pasta APROVADAS", lambda: self.abrir_pasta(config.DOWNLOADS_DIR)).pack(side="left", padx=(0, 8))
        self._criar_btn_secundario(linha_pastas, "📂 Abrir Pasta REPROVADAS", lambda: self.abrir_pasta(config.REPROVADAS_DIR)).pack(side="left")

        linha_acoes = ctk.CTkFrame(win, fg_color="transparent")
        linha_acoes.pack(fill="x", padx=14, pady=6)

        def _confirmar():
            self.revisao_confirmada = True
            self.evento_revisao.set()
            win.destroy()

        def _cancelar():
            self.revisao_confirmada = False
            self.evento_revisao.set()
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _cancelar)
        ctk.CTkButton(
            linha_acoes,
            text="✕ Cancelar Envio",
            command=_cancelar,
            height=34,
            fg_color="#4E252D",
            hover_color="#632E38",
            border_width=1,
            border_color="#7A3643",
            text_color="#F87171",
        ).pack(side="left")
        ctk.CTkButton(
            linha_acoes,
            text="✔  Confirmar e Enviar no WhatsApp",
            command=_confirmar,
            height=34,
            fg_color="#1A9C6E",
            hover_color="#14805A",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="right")

    # ---------------- Ações gerais & Log colorido/filtrável ----------------
    def abrir_pasta(self, caminho: str):
        os.makedirs(caminho, exist_ok=True)
        try:
            os.startfile(caminho)
        except Exception as e:
            messagebox.showerror("Erro", f"Não foi possível abrir a pasta:\n{e}")

    def exportar_relatorio(self):
        if not self.registros_relatorio:
            messagebox.showinfo("Relatório", "Ainda não há registros processados nesta sessão para exportar.")
            return

        nome_sugerido = f"relatorio_tradeflow_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        caminho = filedialog.asksaveasfilename(
            title="Salvar Relatório",
            initialdir=config.BASE_DIR,
            initialfile=nome_sugerido,
            defaultextension=".csv",
            filetypes=[("Planilha CSV (Excel)", "*.csv")],
        )
        if not caminho:
            return

        try:
            with open(caminho, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=["horario", "grupo", "loja", "loja_enviada", "data", "tipo", "status", "modo", "motivo"],
                    delimiter=";",
                )
                writer.writeheader()
                writer.writerows(self.registros_relatorio)
            self._log(f"[SISTEMA] Relatório exportado: {caminho}")
            messagebox.showinfo("Relatório Exportado", f"Arquivo salvo com sucesso em:\n{caminho}")
        except Exception as e:
            messagebox.showerror("Erro ao exportar", str(e))

    def _ui_safe(self, fn):
        if not self.closing:
            try:
                self.root.after(0, fn)
            except Exception:
                pass

    @staticmethod
    def _classificar_log(msg: str) -> tuple[str, str]:
        up = msg.upper()
        if "[ERRO" in up or "[TRAVA" in up or "[ATENÇÃO" in up:
            return "Erros / Alertas", "err"
        if "[REPROVADA" in up or "[PULADA" in up:
            return "IA / Fotos", "warn"
        if "[OK -" in up or "[IA]" in up or "ANALISANDO:" in up:
            return "IA / Fotos", "ok" if "[OK -" in up else "ia"
        if "WHATSAPP" in up or "[DE -> PARA]" in up or "ENVIADA" in up:
            return "WhatsApp", "ok" if "ENVIADA" in up else "sistema"
        return "Sistema / Status", "sistema"

    def _inserir_linha_log_widget(self, ts: str, msg: str, tag: str):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", f"[{ts}] ", "time")
        self.txt_log.insert("end", f"{msg}\n", tag)
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _reconstruir_log_filtrado(self):
        filtro = self.var_filtro_log.get()
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        for ts, cat, tag, msg in self.log_entries:
            if filtro == "Todos" or filtro == cat:
                self.txt_log.insert("end", f"[{ts}] ", "time")
                self.txt_log.insert("end", f"{msg}\n", tag)
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        cat, tag = self._classificar_log(msg)

        def _append():
            if self.closing:
                return
            self.log_entries.append((ts, cat, tag, msg))
            if len(self.log_entries) > 1500:
                self.log_entries = self.log_entries[-1000:]
            filtro = self.var_filtro_log.get()
            if filtro == "Todos" or filtro == cat:
                self._inserir_linha_log_widget(ts, msg, tag)

        self._ui_safe(_append)

    def _set_status(self, texto: str, cor: str = "#0a58ca"):
        mapa_cores = {
            "#0a58ca": ("#18304B", "#28517D", "#60A5FA"),
            "#198754": ("#15362B", "#22654F", "#4ADE80"),
            "#fd7e14": ("#3D2F18", "#6B5226", "#FBBF24"),
            "#dc3545": ("#451E26", "#7A3643", "#F87171"),
        }
        bg, bd, fg = mapa_cores.get(cor, ("#18304B", "#28517D", "#60A5FA"))

        def _upd():
            self.badge_status_frame.configure(fg_color=bg, border_color=bd)
            self.lbl_status.configure(text=f"●  Status: {texto}", text_color=fg)

        self._ui_safe(_upd)

    def _atualizar_stats(self, **kwargs):
        for k, v in kwargs.items():
            if k in self.stats:
                self.stats[k] = v

        def _render():
            if self.closing:
                return
            for k, lbl in self.lbl_cards.items():
                lbl.configure(text=str(self.stats[k]))

        self._ui_safe(_render)

    def _salvar_config_basica(self, grupo: str, pausa: int):
        try:
            config.salvar_config_runtime(ULTIMO_GRUPO=grupo, PAUSA_ENTRE_LOJAS_SEGUNDOS=pausa)
        except Exception:
            pass

    def limpar_historico(self):
        if self.running:
            messagebox.showwarning("Em execução", "Pause ou pare o envio antes de limpar o histórico.")
            return
        if not messagebox.askyesno("Confirmar", "Deseja apagar o histórico de lojas já enviadas (enviados.json)?"):
            return
        if os.path.exists(HISTORICO_FILE):
            os.remove(HISTORICO_FILE)
        self._log("[SISTEMA] Histórico (enviados.json) limpo.")
        messagebox.showinfo("Histórico", "Histórico de envios limpo com sucesso!")

    def abrir_navegadores(self):
        self.btn_abrir.configure(state="disabled")
        self._set_status("Abrindo navegadores...", "#0a58ca")
        self._log("[SISTEMA] Abrindo/verificando OneTrade e WhatsApp Web...")

        def _task():
            try:
                self.browser.abrir_ou_focar()
                self.navegador_aberto = True
                try:
                    info = self.browser.run(lambda: whatsapp_sender.inspecionar_conversa_aberta(self.browser.page_whats))
                    if info.get("aberta"):
                        self._atualizar_label_grupo(info["nome"], bloqueado=bool(info.get("bloqueada")))
                except Exception:
                    pass
                self._ui_safe(lambda: self.btn_iniciar.configure(state="normal"))
                self._set_status("Pronto — filtre o OneTrade e abra o grupo", "#198754")
                self._log(
                    "[STATUS] Navegador pronto! 1) Filtre a Página 1 no OneTrade; "
                    "2) Deixe o grupo aberto no WhatsApp Web; 3) Clique em '2. Iniciar / Retomar'."
                )
            except Exception as e:
                self._set_status("Erro ao abrir navegador", "#dc3545")
                self._log(f"[ERRO] Falha ao abrir navegador: {e}")
            finally:
                if not self.running:
                    self._ui_safe(lambda: self.btn_abrir.configure(state="normal"))

        threading.Thread(target=_task, daemon=True).start()

    def _disparar_execucao(self, opcoes: dict):
        self.running = True
        self.paused = False
        self.stop_requested = False

        self.btn_abrir.configure(state="disabled")
        self.btn_iniciar.configure(state="disabled")
        self.btn_ler_grupo.configure(state="disabled")
        self.btn_limpar_hist.configure(state="disabled")
        self.btn_apagar_enviadas.configure(state="disabled")
        self.btn_pausar.configure(state="normal", text="⏸  Pausar")
        self.btn_parar.configure(state="normal")
        self._set_status("Simulando..." if opcoes["simulacao"] else f"Executando → {opcoes['grupo'][:24]}", "#198754")

        threading.Thread(target=self._fluxo_envio, args=(opcoes,), daemon=True).start()

    def iniciar_envio(self, retomar_fila: bool = False):
        if self.running:
            return

        if not self.navegador_aberto or not self.browser.verificar_navegador_ativo():
            self.navegador_aberto = False
            self.btn_iniciar.configure(state="disabled")
            self._atualizar_label_grupo("")
            self._set_status("Navegador fechado — clique em 1. Abrir", "#fd7e14")
            messagebox.showwarning(
                "Navegador Fechado",
                "A janela do navegador do TradeFlow foi fechada.\n\n"
                "Clique em '1. Abrir OneTrade e WhatsApp', abra o grupo no WhatsApp e tente novamente.",
            )
            return

        tipos_ativos = set()
        if self.var_giro.get():
            tipos_ativos.add("GIRO")
        if self.var_antes.get():
            tipos_ativos.add("ANTES")
        if self.var_apos.get():
            tipos_ativos.add("APOS")
        if self.var_outro.get():
            tipos_ativos.add("OUTRO")

        if not tipos_ativos and not retomar_fila:
            messagebox.showwarning("Atenção", "Marque pelo menos 1 tipo de foto (Giro, Antes, Após ou Outros).")
            return

        try:
            pausa_seg = max(1, int(self.var_pausa.get()))
        except Exception:
            pausa_seg = 5
            self.var_pausa.set(5)

        try:
            max_pag = max(0, int(self.var_max_pag.get()))
        except Exception:
            max_pag = 0
            self.var_max_pag.set(0)

        simulacao = bool(self.var_simulacao.get())
        usar_ia = bool(self.var_usar_ia.get())
        tipos_ia = self._obter_tipos_ia_selecionados()
        if usar_ia and not tipos_ia:
            messagebox.showwarning(
                "Tipos da IA",
                "Marque pelo menos 1 tipo de foto na linha 'Validar com IA' (Giro, Antes, Após ou Outros) ou desmarque 'Validar com IA'.",
            )
            return
        self._salvar_preferencias_ia()
        revisar_antes = bool(self.var_revisar_antes.get()) and not simulacao
        nivel_rigor = self.var_rigor.get()

        opcoes_base = {
            "grupo": "SIMULACAO",
            "simulacao": simulacao,
            "revisar_antes": revisar_antes,
            "usar_ia": usar_ia,
            "tipos_ia": tipos_ia,
            "nivel_rigor": nivel_rigor,
            "tipos_ativos": tipos_ativos,
            "pausa_seg": pausa_seg,
            "max_pag": max_pag,
            "retomar_fila": retomar_fila,
        }

        self.btn_iniciar.configure(state="disabled")
        self.btn_abrir.configure(state="disabled")
        self._set_status("Verificando conversa no WhatsApp...", "#0a58ca")

        def _validar_conversa_worker():
            try:
                if simulacao:
                    nome_sim = "SIMULACAO"
                    try:
                        if self.browser.page_whats and not self.browser.page_whats.is_closed():
                            info_s = self.browser.run(
                                lambda: whatsapp_sender.inspecionar_conversa_aberta(self.browser.page_whats),
                                timeout=4.0,
                            )
                            if info_s.get("aberta"):
                                nome_sim = info_s["nome"]
                                self._atualizar_label_grupo(nome_sim)
                    except Exception:
                        pass
                    opcoes_base["grupo"] = nome_sim
                    self._ui_safe(lambda: self._disparar_execucao(opcoes_base))
                    return

                reabriu = self.browser.garantir_aba_whats()
                if reabriu:
                    self.browser.run(lambda: self.browser.page_whats.bring_to_front())

                    def _aviso_reabriu():
                        self._atualizar_label_grupo("")
                        self.btn_iniciar.configure(state="normal")
                        self.btn_abrir.configure(state="normal")
                        self._set_status("Selecione o grupo no WhatsApp", "#fd7e14")
                        messagebox.showinfo(
                            "Aba do WhatsApp Reaberta",
                            "A aba do WhatsApp Web estava fechada e foi reaberta agora.\n\n"
                            "Aguarde ela carregar, clique no grupo desejado e tente novamente.",
                        )

                    self._ui_safe(_aviso_reabriu)
                    return

                def _inspecionar():
                    info_w = whatsapp_sender.inspecionar_conversa_aberta(self.browser.page_whats)
                    caixa_w = False
                    if info_w.get("aberta") and not info_w.get("bloqueada"):
                        caixa_w = whatsapp_sender.tem_caixa_mensagem_visivel(self.browser.page_whats, timeout_segundos=3.5)
                    else:
                        self.browser.page_whats.bring_to_front()
                    return info_w, caixa_w

                info, caixa_ok = self.browser.run(_inspecionar)

                def _confirmar_na_ui():
                    if not info.get("whatsapp_pronto"):
                        self._atualizar_label_grupo("")
                        self.btn_iniciar.configure(state="normal")
                        self.btn_abrir.configure(state="normal")
                        self._set_status("Aguardando WhatsApp Web", "#fd7e14")
                        messagebox.showwarning(
                            "WhatsApp Web Carregando",
                            "O WhatsApp Web ainda não terminou de carregar (ou aguarda leitura do QR Code).\n\n"
                            "Conclua o login, clique no grupo desejado e tente novamente.",
                        )
                        return

                    if not info.get("aberta"):
                        self._atualizar_label_grupo("")
                        self.btn_iniciar.configure(state="normal")
                        self.btn_abrir.configure(state="normal")
                        self._set_status("Abra o grupo no WhatsApp Web", "#fd7e14")
                        messagebox.showwarning(
                            "Selecione o Grupo no WhatsApp",
                            "Nenhuma conversa está aberta na aba do WhatsApp Web.\n\n"
                            "Clique no grupo desejado lá no WhatsApp Web e depois tente novamente.",
                        )
                        return

                    nome_grupo = info["nome"]
                    if info.get("bloqueada"):
                        self._atualizar_label_grupo(nome_grupo, bloqueado=True)
                        self.btn_iniciar.configure(state="normal")
                        self.btn_abrir.configure(state="normal")
                        self._set_status("Grupo bloqueado para envio", "#dc3545")
                        messagebox.showerror(
                            "Grupo Bloqueado para Envio",
                            f"A conversa aberta ('{nome_grupo}') não permite envio de mensagens:\n\n"
                            f"\"{info.get('motivo_bloqueio', '')}\"\n\n"
                            "Selecione o grupo correto no WhatsApp Web e tente novamente.",
                        )
                        return

                    if not caixa_ok:
                        self._atualizar_label_grupo(nome_grupo, bloqueado=True)
                        self.btn_iniciar.configure(state="normal")
                        self.btn_abrir.configure(state="normal")
                        self._set_status("Caixa de mensagem indisponível", "#dc3545")
                        messagebox.showwarning(
                            "Caixa de Mensagem Indisponível",
                            f"A conversa '{nome_grupo}' está aberta, mas o campo de digitar mensagem não foi encontrado.\n\n"
                            "Feche eventuais pop-ups no WhatsApp Web e tente novamente.",
                        )
                        return

                    self._atualizar_label_grupo(nome_grupo, bloqueado=False)
                    acao_txt = "Retomar as lojas PENDENTES da fila salva" if retomar_fila else "Enviar as lojas filtradas do OneTrade"
                    confirmado = messagebox.askyesno(
                        "Confirmar Grupo de Destino",
                        f"{acao_txt} para esta conversa aberta no WhatsApp?\n\n"
                        f"📌  {nome_grupo}\n\n"
                        "(Mantenha essa conversa aberta no WhatsApp até o fim do envio.)",
                    )
                    if not confirmado:
                        self.btn_iniciar.configure(state="normal")
                        self.btn_abrir.configure(state="normal")
                        self._set_status("Cancelado na confirmação", "#fd7e14")
                        return

                    self._salvar_config_basica(nome_grupo, pausa_seg)
                    opcoes_base["grupo"] = nome_grupo
                    self._disparar_execucao(opcoes_base)

                self._ui_safe(_confirmar_na_ui)

            except Exception as e:
                def _erro_ini(err=str(e)):
                    self.btn_iniciar.configure(state="normal")
                    self.btn_abrir.configure(state="normal")
                    self._set_status("Erro ao validar WhatsApp", "#dc3545")
                    messagebox.showerror("Erro ao Validar WhatsApp", err)
                self._ui_safe(_erro_ini)

        threading.Thread(target=_validar_conversa_worker, daemon=True).start()

    def alternar_pausa(self):
        if not self.running:
            return
        self.paused = not self.paused
        if self.paused:
            self.btn_pausar.configure(text="▶  Continuar")
            self._set_status("Pausado por você", "#fd7e14")
            self._log("[STATUS] Execução PAUSADA. Clique em 'Continuar' para prosseguir.")
        else:
            self.btn_pausar.configure(text="⏸  Pausar")
            self._set_status("Executando...", "#198754")
            self._log("[STATUS] Execução RETOMADA.")

    def solicitar_parada(self):
        if self.running:
            self.stop_requested = True
            self.paused = False
            self.revisao_confirmada = False
            self.evento_revisao.set()
            self._set_status("Parando...", "#dc3545")
            self._log("[STATUS] Parada solicitada. Encerrando etapa atual...")

    def _aguardar_se_pausado(self) -> bool:
        while self.paused and not self.stop_requested and not self.closing:
            time.sleep(0.25)
        return not (self.stop_requested or self.closing)

    def _carregar_historico(self) -> set:
        if os.path.exists(HISTORICO_FILE):
            try:
                with open(HISTORICO_FILE, "r", encoding="utf-8") as f:
                    return set(json.load(f))
            except Exception:
                return set()
        return set()

    def _salvar_historico(self, historico: set):
        config.salvar_json_atomico(HISTORICO_FILE, sorted(list(historico)))

    @staticmethod
    def _limpar_nome(texto: str, max_len: int = 55) -> str:
        limpo = re.sub(r'[\\/*?:"<>|\r\n]+', "_", texto).strip(" ._")
        limpo = re.sub(r"\s+", " ", limpo)
        return limpo[:max_len].strip(" ._") if limpo else "item"

    @staticmethod
    def _classificar_card(formulario: str, pergunta: str):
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

    @staticmethod
    def _chave_ordenacao_arquivo(nome_arq: str) -> tuple[int, str]:
        up = nome_arq.upper()
        if "GIRO" in up:
            prio = 1
        elif "ANTES" in up:
            prio = 2
        elif "APOS" in up or "APÓS" in up or "DEPOIS" in up:
            prio = 3
        else:
            prio = 4
        return (prio, nome_arq.lower())

    def _listar_fotos_pasta_ordenadas(self, pasta: str) -> list[str]:
        if not os.path.isdir(pasta):
            return []
        arquivos = [
            f for f in os.listdir(pasta)
            if os.path.isfile(os.path.join(pasta, f)) and f.lower().endswith(EXTENSOES_IMAGEM)
        ]
        arquivos.sort(key=self._chave_ordenacao_arquivo)
        return [os.path.join(pasta, f) for f in arquivos]

    # ---------------- Extração OneTrade ----------------
    def _focar_aba_onetrade(self):
        def _focus():
            if self.browser.page_onetrade is None or self.browser.page_onetrade.is_closed():
                raise RuntimeError("A aba do OneTrade foi fechada. Clique em '1. Abrir OneTrade e WhatsApp' novamente.")
            self.browser.page_onetrade.bring_to_front()
        self.browser.run(_focus)

    def _focar_aba_whats(self):
        def _focus():
            if self.browser.page_whats is None or self.browser.page_whats.is_closed():
                self.browser.page_whats = self.browser.context.new_page()
                self.browser.page_whats.goto(whatsapp_sender.WHATS_URL)
            self.browser.page_whats.bring_to_front()
        self.browser.run(_focus)

    def _extrair_cards_pagina(self) -> list[dict]:
        def _eval():
            page = self.browser.page_onetrade
            inicio = time.time()
            while time.time() - inicio < 15:
                estado = page.evaluate("""() => {
                    const txt = (document.body.innerText || '').toUpperCase();
                    if (txt.includes('NENHUMA FOTO ENCONTRADA')) return 'VAZIO';
                    const cards = document.querySelectorAll('.gallery-card');
                    if (cards.length > 0) {
                        const img = cards[0].querySelector('.gallery-card__image-scaler img');
                        if (img && img.src) return 'CARDS';
                    }
                    return 'CARREGANDO';
                }""")
                if estado == "VAZIO":
                    return []
                if estado == "CARDS":
                    time.sleep(0.3)
                    break
                time.sleep(0.4)
            else:
                return []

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
        return self.browser.run(_eval)

    def _avancar_pagina(self, primeira_img_anterior: str) -> bool:
        def _next():
            page = self.browser.page_onetrade
            next_btn = page.locator("li.ant-pagination-next").first
            if next_btn.count() == 0:
                return False
            classes = next_btn.get_attribute("class") or ""
            disabled = next_btn.get_attribute("aria-disabled") == "true" or "ant-pagination-disabled" in classes
            if disabled:
                return False

            pagina_ativa_antes = page.evaluate("""() => {
                const el = document.querySelector('li.ant-pagination-item-active');
                return el ? (el.innerText || '').trim() : '';
            }""")

            next_btn.scroll_into_view_if_needed()
            next_btn.click()

            inicio = time.time()
            while time.time() - inicio < 12:
                time.sleep(0.4)
                estado = page.evaluate("""([antigaImg, antigaPag]) => {
                    const txt = (document.body.innerText || '').toUpperCase();
                    if (txt.includes('NENHUMA FOTO ENCONTRADA')) return 'VAZIO';
                    const pagEl = document.querySelector('li.ant-pagination-item-active');
                    const pagAtual = pagEl ? (pagEl.innerText || '').trim() : '';
                    const img = document.querySelector('.gallery-card .gallery-card__image-scaler img');
                    const src = img ? img.src : '';
                    if (antigaPag && pagAtual && pagAtual !== antigaPag && src) return 'MUDOU';
                    if (src && src !== antigaImg) return 'MUDOU';
                    return 'AGUARDANDO';
                }""", [primeira_img_anterior, pagina_ativa_antes])
                if estado in ("VAZIO", "MUDOU"):
                    time.sleep(0.5)
                    return True
            return True

        return self.browser.run(_next)

    def _coletar_todas_paginas(self, max_pag: int) -> list[dict]:
        self._focar_aba_onetrade()
        todos = []
        urls_vistas = set()
        pagina = 1

        while True:
            if not self._aguardar_se_pausado():
                break

            cards = self._extrair_cards_pagina()
            if not cards:
                self._log(f"Página {pagina}: Nenhuma foto encontrada. Fim das páginas!")
                break

            novos = 0
            for c in cards:
                chave_card = (c.get("img_url"), c.get("loja"), c.get("pergunta"))
                if c.get("img_url") and chave_card not in urls_vistas:
                    urls_vistas.add(chave_card)
                    todos.append(c)
                    novos += 1

            self._atualizar_stats(paginas=pagina)
            self._log(f"Página {pagina}: {len(cards)} cards lidos ({novos} novos).")

            if max_pag > 0 and pagina >= max_pag:
                self._log(f"Limite configurado de {max_pag} página(s) atingido.")
                break

            primeira_img = cards[0]["img_url"] if cards else ""
            if not self._avancar_pagina(primeira_img):
                break
            pagina += 1

        return todos

    # ---------------- Fluxo Principal ----------------
    def _enviar_uma_loja_whats(self, grupo: str, loja: str, data_curta: str, pasta_loja: str, fotos: list[str], pausa_seg: int, historico: set) -> bool:
        if not self._garantir_conversa_correta_whats(grupo):
            return False

        nome_legenda = self._aplicar_regras_nome(loja, grupo)
        if nome_legenda != loja:
            self._log(f"   [DE -> PARA] '{loja}' => '{nome_legenda}'")

        self.browser.run(
            lambda l=nome_legenda, d=data_curta, imgs=list(fotos), p=pausa_seg, g=grupo: whatsapp_sender.enviar_loja(
                self.browser.page_whats, l, d, imgs, pausa_segundos=p, grupo_esperado=g
            )
        )
        chave = f"{grupo} | {loja} | {data_curta}"
        historico.add(chave)
        self._salvar_historico(historico)
        self._registrar_pasta_enviada(pasta_loja)
        self._atualizar_item_fila(loja, data_curta, "ENVIADA")
        return True

    def _fluxo_envio(self, opcoes: dict):
        grupo = opcoes["grupo"]
        simulacao = opcoes["simulacao"]
        revisar_antes = opcoes["revisar_antes"]
        usar_ia = opcoes["usar_ia"]
        tipos_ia = opcoes.get("tipos_ia", {"GIRO", "ANTES", "APOS", "OUTRO"})
        nivel_rigor = opcoes["nivel_rigor"]
        tipos_ativos = opcoes["tipos_ativos"]
        pausa_seg = opcoes["pausa_seg"]
        max_pag = opcoes["max_pag"]
        retomar_fila = bool(opcoes.get("retomar_fila", False))
        modo_str = "SIMULACAO" if simulacao else ("REVISAO+WHATSAPP" if revisar_antes else "WHATSAPP")

        sessao_http = requests.Session()
        try:
            os.makedirs(config.DOWNLOADS_DIR, exist_ok=True)
            os.makedirs(config.REPROVADAS_DIR, exist_ok=True)
            self._atualizar_stats(paginas=0, lojas_total=0, aprovadas=0, reprovadas=0, enviadas=0)

            historico = self._carregar_historico()
            lojas = defaultdict(list)

            if retomar_fila:
                fila_salva = self._carregar_fila()
                for item in fila_salva.get("itens", []):
                    if item.get("status") == "PENDENTE":
                        lojas[(item["loja"], item["data"])] = list(item.get("fotos", []))
                self._atualizar_stats(lojas_total=len(lojas))
                if not simulacao and lojas:
                    self._focar_aba_whats()
                self._log(
                    f"[WHATSAPP] Retomando fila em 2º plano: {len(lojas)} loja(s) pendente(s) -> '{grupo}'. "
                    "Você pode usar outros programas normalmente (apenas não minimize o navegador do robô)."
                )
            else:
                self._log(
                    f"[SISTEMA] Iniciando coleta (Destino='{grupo}' | Tipos={','.join(sorted(tipos_ativos))} | "
                    f"IA={'ON/' + nivel_rigor if usar_ia else 'OFF'} | Modo={modo_str})..."
                )
                cards = self._coletar_todas_paginas(max_pag)
                if not self._aguardar_se_pausado():
                    return

                if not simulacao:
                    self._focar_aba_whats()
                    self._log("[WHATSAPP] Aba preparada em 2º plano — você já pode trabalhar em outras janelas (sem minimizar o navegador do robô).")

                self._log(f"[SISTEMA] Total único coletado: {len(cards)} fotos.")

                for c in cards:
                    if not c["loja"] or not c["img_url"]:
                        continue
                    classif = self._classificar_card(c["formulario"], c["pergunta"])
                    if classif is None:
                        continue
                    prioridade, tipo = classif
                    if tipo not in tipos_ativos:
                        continue
                    data_curta = c["data_completa"].split(" ")[0] if c["data_completa"] else "SEM_DATA"
                    lojas[(c["loja"], data_curta)].append({
                        "img_url": c["img_url"],
                        "prioridade": prioridade,
                        "tipo": tipo,
                    })

                self._atualizar_stats(lojas_total=len(lojas))
                self._log(f"[SISTEMA] Lojas válidas após filtro: {len(lojas)}.")

                if not simulacao and lojas:
                    itens_fila = []
                    for (lj, dt), fts in lojas.items():
                        ch = f"{grupo} | {lj} | {dt}"
                        itens_fila.append({
                            "grupo": grupo,
                            "loja": lj,
                            "data": dt,
                            "status": "ENVIADA" if ch in historico else "PENDENTE",
                            "fotos": fts,
                        })
                    self._salvar_fila({"grupo": grupo, "atualizado_em": "", "itens": itens_fila})

            if not lojas:
                self._log("[SISTEMA] Nenhuma loja pendente encontrada para os critérios selecionados.")
                return

            total_aprov = 0
            total_reprov = 0
            total_env = 0
            fila_pos_revisao = []

            for (loja, data_curta), fotos in lojas.items():
                if not self._aguardar_se_pausado():
                    break

                chave = f"{grupo} | {loja} | {data_curta}"
                if not simulacao and chave in historico:
                    self._atualizar_item_fila(loja, data_curta, "ENVIADA")
                    self._log(f"[PULADA - JÁ ENVIADA] {loja} ({data_curta})")
                    continue

                nome_pasta = self._limpar_nome(f"{loja}_{data_curta}")
                pasta_aprov = os.path.join(config.DOWNLOADS_DIR, nome_pasta)
                pasta_reprov = os.path.join(config.REPROVADAS_DIR, nome_pasta)
                os.makedirs(pasta_aprov, exist_ok=True)

                nome_legenda_prev = self._aplicar_regras_nome(loja, grupo)
                self._log(f"Analisando: {loja} ({data_curta}) - {len(fotos)} foto(s)")
                fotos.sort(key=lambda x: x["prioridade"])

                aprovadas_loja = []
                for idx, f_item in enumerate(fotos, start=1):
                    if not self._aguardar_se_pausado():
                        break

                    nome_arq = f"{idx:02d}_{f_item['tipo']}.jpg"
                    arq = os.path.join(pasta_aprov, nome_arq)
                    try:
                        r = sessao_http.get(f_item["img_url"], timeout=25)
                        r.raise_for_status()
                        with open(arq, "wb") as img_f:
                            img_f.write(r.content)
                    except Exception as e:
                        self._log(f"   [ERRO DOWNLOAD] Foto {idx}: {e}")
                        continue

                    if usar_ia and f_item["tipo"] in tipos_ia:
                        ok, motivo = ai_validator.analisar_foto(arq, f_item["tipo"], nivel_rigor=nivel_rigor)
                    elif usar_ia:
                        ok, motivo = True, f"Aprovada direto ({f_item['tipo']} fora da análise IA)"
                    else:
                        ok, motivo = True, "IA desativada pelo usuário"

                    self.registros_relatorio.append({
                        "horario": time.strftime("%d/%m/%Y %H:%M:%S"),
                        "grupo": grupo,
                        "loja": loja,
                        "loja_enviada": nome_legenda_prev,
                        "data": data_curta,
                        "tipo": f_item["tipo"],
                        "status": "APROVADA" if ok else "REPROVADA",
                        "modo": modo_str,
                        "motivo": motivo,
                    })

                    if ok:
                        total_aprov += 1
                        self._atualizar_stats(aprovadas=total_aprov)
                        self._log(f"   [OK - {f_item['tipo']}] {motivo}")
                        aprovadas_loja.append(arq)
                    else:
                        total_reprov += 1
                        self._atualizar_stats(reprovadas=total_reprov)
                        self._log(f"   [REPROVADA - {f_item['tipo']}] {motivo}")
                        os.makedirs(pasta_reprov, exist_ok=True)
                        destino_rep = os.path.join(pasta_reprov, nome_arq)
                        if os.path.exists(destino_rep):
                            os.remove(destino_rep)
                        shutil.move(arq, destino_rep)

                if not self._aguardar_se_pausado():
                    break

                if revisar_antes:
                    fila_pos_revisao.append((loja, data_curta, pasta_aprov))
                elif simulacao:
                    if aprovadas_loja:
                        total_env += 1
                        self._atualizar_stats(enviadas=total_env)
                        self._log(f"   -> [SIMULAÇÃO] {len(aprovadas_loja)} foto(s) pronta(s) em Aprovadas.")
                    else:
                        self._log(f"   -> [SIMULAÇÃO] Nenhuma foto aprovada para {loja}.")
                else:
                    if not aprovadas_loja:
                        self._atualizar_item_fila(loja, data_curta, "SEM_FOTOS")
                        self._log(f"   -> Nenhuma foto aprovada para {loja}. Pulando envio.")
                        continue
                    enviou = self._enviar_uma_loja_whats(grupo, loja, data_curta, pasta_aprov, aprovadas_loja, pausa_seg, historico)
                    if not enviou:
                        break
                    total_env += 1
                    self._atualizar_stats(enviadas=total_env)
                    self._log(f"   -> Enviada no WhatsApp ({len(aprovadas_loja)} foto(s)).")

            if revisar_antes and fila_pos_revisao and not (self.stop_requested or self.closing):
                self._set_status("Aguardando revisão nas pastas...", "#fd7e14")
                self._log(
                    f"[STATUS] Separação concluída ({len(fila_pos_revisao)} loja(s)). "
                    "Revise as pastas APROVADAS/REPROVADAS e clique em 'Confirmar e Enviar no WhatsApp'."
                )
                self.evento_revisao.clear()
                self.revisao_confirmada = False
                self._ui_safe(lambda: self._abrir_janela_revisao(len(fila_pos_revisao), total_aprov, total_reprov))
                self.evento_revisao.wait()

                if not self.revisao_confirmada or self.stop_requested or self.closing:
                    self._set_status("Cancelado na revisão", "#fd7e14")
                    self._log("[STATUS] Envio cancelado após revisão manual. As fotos continuam separadas nas pastas.")
                    return

                self._focar_aba_whats()
                self._set_status(f"Enviando revisadas → {grupo[:22]}", "#198754")
                self._log(f"[WHATSAPP] Revisão confirmada! Enviando em 2º plano para '{grupo}'...")

                for loja, data_curta, pasta_aprov in fila_pos_revisao:
                    if not self._aguardar_se_pausado():
                        break
                    fotos_finais = self._listar_fotos_pasta_ordenadas(pasta_aprov)
                    if not fotos_finais:
                        self._atualizar_item_fila(loja, data_curta, "SEM_FOTOS")
                        self._log(f"[PULADA PÓS-REVISÃO] {loja} ({data_curta}) ficou sem fotos em Aprovadas.")
                        continue
                    self._log(f"[WHATSAPP] Enviando pós-revisão: {loja} ({data_curta}) - {len(fotos_finais)} foto(s)")
                    enviou = self._enviar_uma_loja_whats(grupo, loja, data_curta, pasta_aprov, fotos_finais, pausa_seg, historico)
                    if not enviou:
                        break
                    total_env += 1
                    self._atualizar_stats(enviadas=total_env)
                    self._log(f"   -> Enviada com sucesso ({len(fotos_finais)} foto(s)).")

            if self.stop_requested or self.closing:
                self._set_status("Parado", "#dc3545")
                self._log("[STATUS] Processo interrompido pelo usuário.")
            else:
                self._set_status("Concluído!", "#198754")
                self._log("[STATUS] === PROCESSO CONCLUÍDO COM SUCESSO! ===")

        except Exception as e:
            self._set_status("Erro na execução", "#dc3545")
            self._log(f"[ERRO] {e}")
        finally:
            sessao_http.close()
            self.running = False
            self.paused = False
            self._atualizar_badge_fila()
            self._ui_safe(lambda: self.btn_abrir.configure(state="normal"))
            self._ui_safe(lambda: self.btn_iniciar.configure(state="normal"))
            self._ui_safe(lambda: self.btn_ler_grupo.configure(state="normal"))
            self._ui_safe(lambda: self.btn_limpar_hist.configure(state="normal"))
            self._ui_safe(lambda: self.btn_apagar_enviadas.configure(state="normal"))
            self._ui_safe(lambda: self.btn_pausar.configure(state="disabled", text="⏸  Pausar"))
            self._ui_safe(lambda: self.btn_parar.configure(state="disabled"))

    def _ao_fechar(self):
        self.closing = True
        self.stop_requested = True
        self.paused = False
        self.revisao_confirmada = False
        self.evento_revisao.set()
        self.browser.close(wait_timeout=5.0)
        self.root.destroy()


def main():
    root = ctk.CTk()
    RoboInterface(root)
    root.mainloop()


if __name__ == "__main__":
    main()