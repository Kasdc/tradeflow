import csv
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import webbrowser
from collections import defaultdict
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
import requests
from playwright.sync_api import sync_playwright

import config
import ai_validator
import whatsapp_sender
import updater

HISTORICO_FILE = os.path.join(config.BASE_DIR, "enviados.json")
FILA_ATUAL_FILE = os.path.join(config.BASE_DIR, "fila_atual.json")
PASTAS_ENVIADAS_FILE = os.path.join(config.BASE_DIR, "pastas_enviadas.json")
REGRAS_NOMES_FILE = os.path.join(config.BASE_DIR, "regras_nomes.json")
ATUALIZACAO_FILE = os.path.join(config.BASE_DIR, "atualizacao_config.json")

AI_STUDIO_URL = "https://" + "aistudio.google.com/apikey"
DIAS_RETENCAO_FOTOS = 7
EXTENSOES_IMAGEM = (".jpg", ".jpeg", ".png", ".webp")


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
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"TradeFlow v{updater.ler_versao_local()} - Automação OneTrade -> WhatsApp")
        self.root.geometry("950x810")
        self.root.minsize(880, 720)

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
        self.root.protocol("WM_DELETE_WINDOW", self._ao_fechar)

        threading.Thread(target=self._limpeza_automatica_7_dias, daemon=True).start()
        threading.Thread(target=self._verificar_atualizacao_silenciosa, daemon=True).start()

        if not ai_validator.obter_chave_atual():
            self.root.after(600, self.abrir_config_api)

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
            self._log(f"Limpeza automática (> {DIAS_RETENCAO_FOTOS} dias): {removidos} arquivo(s) antigo(s) removido(s).")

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

        self._log(f"Limpeza manual: {apagadas} pasta(s) de lojas já enviadas removida(s).")
        messagebox.showinfo("Concluído", f"{apagadas} pasta(s) de fotos enviadas apagada(s) com sucesso!")

    # ---------------- Construção da Interface ----------------
    def _construir_ui(self):
        pad = {"padx": 12, "pady": 5}

        frame_cfg = ttk.LabelFrame(self.root, text="1. Navegador, Conversa do WhatsApp e Chave API")
        frame_cfg.pack(fill="x", **pad)

        self.btn_abrir = ttk.Button(frame_cfg, text="1. Abrir OneTrade e WhatsApp", command=self.abrir_navegadores)
        self.btn_abrir.pack(side="left", padx=(8, 10), pady=8)

        ttk.Label(frame_cfg, text="Conversa WhatsApp:").pack(side="left", padx=(2, 4), pady=8)
        self.lbl_grupo_ativo = ttk.Label(
            frame_cfg,
            text="(abra o grupo no WhatsApp Web)",
            foreground="#6c757d",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_grupo_ativo.pack(side="left", padx=(0, 6), pady=8)

        self.btn_ler_grupo = ttk.Button(frame_cfg, text="Ler Conversa", command=self.ler_conversa_aberta_manual)
        self.btn_ler_grupo.pack(side="left", padx=4, pady=8)

        self.lbl_api = ttk.Label(frame_cfg, text="IA: ...", font=("Segoe UI", 8, "bold"))
        self.lbl_api.pack(side="right", padx=(4, 10), pady=8)

        ttk.Button(frame_cfg, text="🔑 Configurar Chave API", command=self.abrir_config_api).pack(
            side="right", padx=4, pady=8
        )

        frame_opcoes = ttk.LabelFrame(self.root, text="2. Regras de Coleta, Rigor da IA e Fluxo")
        frame_opcoes.pack(fill="x", **pad)
        frame_opcoes.columnconfigure(2, weight=1)

        cfg_atual = config.carregar_config_runtime()
        ia_tipos_salvos = cfg_atual.get("IA_TIPOS_ATIVOS")
        if not isinstance(ia_tipos_salvos, list):
            ia_tipos_salvos = ["GIRO", "ANTES", "APOS", "OUTRO"]
        ia_set = {str(x).upper() for x in ia_tipos_salvos}

        ttk.Label(frame_opcoes, text="Coletar / Enviar:").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        self.var_giro = tk.BooleanVar(value=True)
        self.var_antes = tk.BooleanVar(value=True)
        self.var_apos = tk.BooleanVar(value=True)
        self.var_outro = tk.BooleanVar(value=True)

        frame_tipos = ttk.Frame(frame_opcoes)
        frame_tipos.grid(row=0, column=1, columnspan=2, sticky="w", pady=5)
        ttk.Checkbutton(frame_tipos, text="Giro (1º)", variable=self.var_giro).pack(side="left", padx=5)
        ttk.Checkbutton(frame_tipos, text="Antes (2º)", variable=self.var_antes).pack(side="left", padx=5)
        ttk.Checkbutton(frame_tipos, text="Após (3º)", variable=self.var_apos).pack(side="left", padx=5)
        ttk.Checkbutton(frame_tipos, text="Outros", variable=self.var_outro).pack(side="left", padx=5)

        ttk.Button(frame_opcoes, text="🔄 Nomenclatura (De → Para)", command=self.abrir_editor_nomes).grid(
            row=0, column=3, sticky="e", padx=8, pady=5
        )

        self.var_usar_ia = tk.BooleanVar(value=bool(cfg_atual.get("USAR_IA", True)))
        self.var_ia_giro = tk.BooleanVar(value=("GIRO" in ia_set))
        self.var_ia_antes = tk.BooleanVar(value=("ANTES" in ia_set))
        self.var_ia_apos = tk.BooleanVar(value=("APOS" in ia_set))
        self.var_ia_outro = tk.BooleanVar(value=("OUTRO" in ia_set))

        ttk.Checkbutton(
            frame_opcoes,
            text="Validar com IA:",
            variable=self.var_usar_ia,
            command=self._atualizar_estado_checkboxes_ia,
        ).grid(row=1, column=0, sticky="w", padx=8, pady=5)

        frame_tipos_ia = ttk.Frame(frame_opcoes)
        frame_tipos_ia.grid(row=1, column=1, columnspan=3, sticky="w", pady=5)
        self.chk_ia_giro = ttk.Checkbutton(frame_tipos_ia, text="Giro", variable=self.var_ia_giro, command=self._salvar_preferencias_ia)
        self.chk_ia_antes = ttk.Checkbutton(frame_tipos_ia, text="Antes", variable=self.var_ia_antes, command=self._salvar_preferencias_ia)
        self.chk_ia_apos = ttk.Checkbutton(frame_tipos_ia, text="Após / Depois", variable=self.var_ia_apos, command=self._salvar_preferencias_ia)
        self.chk_ia_outro = ttk.Checkbutton(frame_tipos_ia, text="Outros", variable=self.var_ia_outro, command=self._salvar_preferencias_ia)
        self.chk_ia_giro.pack(side="left", padx=5)
        self.chk_ia_antes.pack(side="left", padx=5)
        self.chk_ia_apos.pack(side="left", padx=5)
        self.chk_ia_outro.pack(side="left", padx=5)
        ttk.Label(
            frame_tipos_ia,
            text="(desmarcados são enviados sem passar pela IA)",
            foreground="#6c757d",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=(8, 0))

        ttk.Label(frame_opcoes, text="Rigor da IA:").grid(row=2, column=0, sticky="w", padx=8, pady=5)
        frame_rigor = ttk.Frame(frame_opcoes)
        frame_rigor.grid(row=2, column=1, columnspan=2, sticky="w", padx=4, pady=5)
        nivel_salvo = ai_validator.carregar_criterios_salvos().get("nivel", "Padrão da Equipe")
        self.var_rigor = tk.StringVar(value=nivel_salvo)
        self.combo_rigor = ttk.Combobox(
            frame_rigor,
            textvariable=self.var_rigor,
            values=["Flexível", "Padrão da Equipe", "Rigoroso", "Personalizado"],
            state="readonly",
            width=18,
        )
        self.combo_rigor.pack(side="left", padx=2)
        self.combo_rigor.bind("<<ComboboxSelected>>", self._ao_mudar_rigor)

        ttk.Button(frame_opcoes, text="Configurar Critérios da IA...", command=self.abrir_editor_criterios).grid(
            row=2, column=3, sticky="e", padx=8, pady=5
        )

        self.var_revisar_antes = tk.BooleanVar(value=False)
        self.var_simulacao = tk.BooleanVar(value=False)

        frame_fluxo = ttk.Frame(frame_opcoes)
        frame_fluxo.grid(row=3, column=0, columnspan=4, sticky="w", padx=8, pady=6)

        ttk.Checkbutton(
            frame_fluxo,
            text="Revisar pastas antes de enviar (arrastar reprovadas → aprovadas)",
            variable=self.var_revisar_antes,
        ).pack(side="left", padx=(0, 16))

        ttk.Checkbutton(
            frame_fluxo,
            text="Modo Simulação (Não envia)",
            variable=self.var_simulacao,
        ).pack(side="left", padx=(0, 16))

        ttk.Label(frame_fluxo, text="Pausa (s):").pack(side="left")
        self.var_pausa = tk.IntVar(value=cfg_atual.get("PAUSA_ENTRE_LOJAS_SEGUNDOS", 5))
        ttk.Spinbox(frame_fluxo, from_=1, to=120, textvariable=self.var_pausa, width=4).pack(side="left", padx=(3, 12))

        ttk.Label(frame_fluxo, text="Máx. Págs (0=todas):").pack(side="left")
        self.var_max_pag = tk.IntVar(value=0)
        ttk.Spinbox(frame_fluxo, from_=0, to=500, textvariable=self.var_max_pag, width=4).pack(side="left", padx=3)

        self._atualizar_estado_checkboxes_ia(salvar=False)

        frame_ctrl = ttk.LabelFrame(self.root, text="3. Execução e Ferramentas")
        frame_ctrl.pack(fill="x", **pad)

        linha1 = ttk.Frame(frame_ctrl)
        linha1.pack(fill="x", padx=6, pady=4)

        self.btn_iniciar = ttk.Button(linha1, text="2. Iniciar / Retomar", command=self.iniciar_envio, state="disabled")
        self.btn_iniciar.pack(side="left", padx=4)

        self.btn_pausar = ttk.Button(linha1, text="Pausar", command=self.alternar_pausa, state="disabled")
        self.btn_pausar.pack(side="left", padx=4)

        self.btn_parar = ttk.Button(linha1, text="Parar", command=self.solicitar_parada, state="disabled")
        self.btn_parar.pack(side="left", padx=4)

        self.lbl_status = ttk.Label(linha1, text="Status: Aguardando abertura", foreground="#0a58ca", font=("Segoe UI", 9, "bold"))
        self.lbl_status.pack(side="right", padx=8)

        linha2 = ttk.Frame(frame_ctrl)
        linha2.pack(fill="x", padx=6, pady=(2, 6))

        self.btn_fila = ttk.Button(linha2, text="📋 Fila e Histórico", command=self.abrir_fila_historico)
        self.btn_fila.pack(side="left", padx=3)

        ttk.Button(linha2, text="Pasta Aprovadas", command=lambda: self.abrir_pasta(config.DOWNLOADS_DIR)).pack(side="left", padx=3)
        ttk.Button(linha2, text="Pasta Reprovadas", command=lambda: self.abrir_pasta(config.REPROVADAS_DIR)).pack(side="left", padx=3)
        ttk.Button(linha2, text="Exportar CSV", command=self.exportar_relatorio).pack(side="left", padx=3)
        ttk.Button(linha2, text="Atualizações (GitHub)", command=self.abrir_config_atualizacao).pack(side="left", padx=3)

        self.btn_apagar_enviadas = ttk.Button(linha2, text="Apagar Fotos Enviadas", command=self.apagar_fotos_enviadas)
        self.btn_apagar_enviadas.pack(side="right", padx=3)

        self.btn_limpar_hist = ttk.Button(linha2, text="Limpar Histórico", command=self.limpar_historico)
        self.btn_limpar_hist.pack(side="right", padx=3)

        frame_stats = ttk.LabelFrame(self.root, text="Resumo em Tempo Real")
        frame_stats.pack(fill="x", **pad)

        self.lbl_cards = {}
        definicao_cards = [
            ("paginas", "Páginas Lidas"),
            ("lojas_total", "Lojas Filtradas"),
            ("aprovadas", "Fotos Aprovadas"),
            ("reprovadas", "Fotos Reprovadas"),
            ("enviadas", "Lojas Concluídas"),
        ]
        for idx, (chave, titulo) in enumerate(definicao_cards):
            box = ttk.Frame(frame_stats)
            box.grid(row=0, column=idx, padx=22, pady=6)
            ttk.Label(box, text=titulo, font=("Segoe UI", 9)).pack()
            lbl_val = ttk.Label(box, text="0", font=("Segoe UI", 14, "bold"))
            lbl_val.pack()
            self.lbl_cards[chave] = lbl_val

        frame_log = ttk.LabelFrame(self.root, text="Log de Atividades")
        frame_log.pack(fill="both", expand=True, **pad)

        self.txt_log = scrolledtext.ScrolledText(frame_log, height=13, state="disabled", font=("Consolas", 9))
        self.txt_log.pack(fill="both", expand=True, padx=8, pady=8)

    # ---------------- Painel de Fila e Histórico Persistente ----------------
    @staticmethod
    def _chave_data_ordenacao(data_str: str) -> tuple:
        partes = (data_str or "").strip().split("/")
        if len(partes) == 3 and all(p.isdigit() for p in partes):
            return (int(partes[2]), int(partes[1]), int(partes[0]))
        return (0, 0, 0)

    def abrir_fila_historico(self):
        win = tk.Toplevel(self.root)
        win.title("Fila Atual e Histórico Persistente")
        win.geometry("800x530")
        win.minsize(690, 440)
        win.transient(self.root)

        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=10, pady=10)

        # --- Aba 1: Fila Atual ---
        tab_fila = ttk.Frame(nb)
        nb.add(tab_fila, text="📋 Fila do Último Lote (Persistente)")

        topo_f = ttk.Frame(tab_fila)
        topo_f.pack(fill="x", padx=8, pady=(8, 4))

        lbl_resumo_f = ttk.Label(topo_f, text="", font=("Segoe UI", 9, "bold"))
        lbl_resumo_f.pack(side="left")

        var_filtro_f = tk.StringVar(value="Todas")
        ttk.Label(topo_f, text="Mostrar:").pack(side="right", padx=(8, 4))
        cb_filtro = ttk.Combobox(
            topo_f,
            textvariable=var_filtro_f,
            values=["Todas", "Pendentes", "Enviadas"],
            state="readonly",
            width=12,
        )
        cb_filtro.pack(side="right")

        cols_f = ("status", "loja", "data", "fotos", "grupo")
        titulos_f = {
            "status": "Status",
            "loja": "Loja",
            "data": "Data",
            "fotos": "Fotos",
            "grupo": "Grupo",
        }
        sort_f = {"col": None, "desc": False}

        tree_f = ttk.Treeview(tab_fila, columns=cols_f, show="headings", height=13)
        tree_f.column("status", width=115, anchor="center")
        tree_f.column("loja", width=270)
        tree_f.column("data", width=100, anchor="center")
        tree_f.column("fotos", width=70, anchor="center")
        tree_f.column("grupo", width=180)

        sb_f = ttk.Scrollbar(tab_fila, orient="vertical", command=tree_f.yview)
        tree_f.configure(yscrollcommand=sb_f.set)
        tree_f.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=4)
        sb_f.pack(side="right", fill="y", padx=(0, 8), pady=4)

        barra_f = ttk.Frame(win)
        barra_f.pack(fill="x", padx=12, pady=(0, 10))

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

        cb_filtro.bind("<<ComboboxSelected>>", _render_fila)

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

        ttk.Button(barra_f, text="▶ Retomar Pendentes (Sem Reler OneTrade)", command=_retomar_pendentes).pack(side="left", padx=(0, 6))
        ttk.Button(barra_f, text="🗑 Limpar Fila", command=_limpar_fila).pack(side="left", padx=4)
        ttk.Button(barra_f, text="Atualizar", command=_render_fila).pack(side="left", padx=4)
        ttk.Button(barra_f, text="Fechar", command=win.destroy).pack(side="right")

        # --- Aba 2: Histórico Completo (enviados.json) ---
        tab_hist = ttk.Frame(nb)
        nb.add(tab_hist, text="✅ Histórico Completo (Enviados)")

        topo_h = ttk.Frame(tab_hist)
        topo_h.pack(fill="x", padx=8, pady=(8, 4))
        ttk.Label(topo_h, text="Buscar loja/grupo:").pack(side="left", padx=(0, 6))
        var_busca_h = tk.StringVar()
        ttk.Entry(topo_h, textvariable=var_busca_h, width=34).pack(side="left")
        ttk.Label(topo_h, text="(clique no título da coluna para ordenar)", foreground="#6c757d", font=("Segoe UI", 8)).pack(side="left", padx=10)
        lbl_total_h = ttk.Label(topo_h, text="", font=("Segoe UI", 9, "bold"))
        lbl_total_h.pack(side="right")

        cols_h = ("grupo", "loja", "data")
        titulos_h = {"grupo": "Grupo", "loja": "Loja", "data": "Data"}
        sort_h = {"col": "data", "desc": True}

        tree_h = ttk.Treeview(tab_hist, columns=cols_h, show="headings", height=13)
        tree_h.column("grupo", width=220)
        tree_h.column("loja", width=360)
        tree_h.column("data", width=115, anchor="center")

        sb_h = ttk.Scrollbar(tab_hist, orient="vertical", command=tree_h.yview)
        tree_h.configure(yscrollcommand=sb_h.set)
        tree_h.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=4)
        sb_h.pack(side="right", fill="y", padx=(0, 8), pady=4)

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
        _render_fila()
        _render_hist()

    # ---------------- Leitura e Trava da Conversa WhatsApp ----------------
    def _atualizar_label_grupo(self, nome: str, bloqueado: bool = False):
        self.grupo_ativo_nome = (nome or "").strip()
        if not self.grupo_ativo_nome:
            texto = "(abra o grupo no WhatsApp Web)"
            cor = "#6c757d"
        else:
            curto = self.grupo_ativo_nome if len(self.grupo_ativo_nome) <= 32 else self.grupo_ativo_nome[:31] + "…"
            if bloqueado:
                texto = f"⛔ {curto}"
                cor = "#dc3545"
            else:
                texto = f"📌 {curto}"
                cor = "#198754"
        self._ui_safe(lambda t=texto, c=cor: self.lbl_grupo_ativo.configure(text=t, foreground=c))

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
                    self._log("A aba do WhatsApp Web foi reaberta. Aguarde carregar e selecione o grupo.")
                    return
                info = self.browser.run(lambda: whatsapp_sender.inspecionar_conversa_aberta(self.browser.page_whats))
                if not info.get("whatsapp_pronto"):
                    self._atualizar_label_grupo("")
                    self._log("WhatsApp Web ainda está carregando ou aguardando login.")
                elif not info.get("aberta"):
                    self._atualizar_label_grupo("")
                    self._log("Nenhuma conversa aberta no momento na aba do WhatsApp Web.")
                elif info.get("bloqueada"):
                    self._atualizar_label_grupo(info["nome"], bloqueado=True)
                    self._log(f"[ATENÇÃO] Conversa '{info['nome']}' está bloqueada para envio.")
                else:
                    self._atualizar_label_grupo(info["nome"], bloqueado=False)
                    self._log(f"Conversa ativa detectada no WhatsApp: '{info['nome']}'")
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

            self._set_status("Envio travado: volte para o grupo correto no WhatsApp!", "#dc3545")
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
        if chave:
            self._ui_safe(lambda: self.lbl_api.configure(text="IA: Chave OK", foreground="#198754"))
        else:
            self._ui_safe(lambda: self.lbl_api.configure(text="IA: Sem Chave", foreground="#dc3545"))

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
        estado = "normal" if self.var_usar_ia.get() else "disabled"
        for chk in (self.chk_ia_giro, self.chk_ia_antes, self.chk_ia_apos, self.chk_ia_outro):
            chk.configure(state=estado)
        if salvar:
            self._salvar_preferencias_ia()

    def _ao_mudar_rigor(self, _event=None):
        nivel = self.var_rigor.get()
        ai_validator.salvar_nivel_rigor(nivel)
        self._log(f"Nível de rigor da IA alterado para: {nivel}")

    def abrir_config_api(self):
        win = tk.Toplevel(self.root)
        win.title("Configurar Chave API do Google Gemini")
        win.geometry("610x410")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        frame_tut = ttk.LabelFrame(win, text="Como criar sua chave gratuita em 1 minuto")
        frame_tut.pack(fill="x", padx=14, pady=(12, 8))

        tutorial = (
            "1. Clique no botão abaixo para abrir o Google AI Studio (faça login com seu Gmail).\n"
            "2. Clique no botão azul 'Create API key' (Criar chave de API).\n"
            "3. Selecione qualquer projeto ou clique em 'Create API key in new project'.\n"
            "4. Copie a chave gerada, cole no campo abaixo e clique em 'Testar e Salvar'."
        )
        ttk.Label(frame_tut, text=tutorial, justify="left", font=("Segoe UI", 9)).pack(anchor="w", padx=10, pady=8)

        ttk.Button(
            frame_tut,
            text="🌐 Abrir Google AI Studio (aistudio.google.com/apikey)",
            command=lambda: webbrowser.open(AI_STUDIO_URL),
        ).pack(anchor="w", padx=10, pady=(0, 10))

        frame_key = ttk.LabelFrame(win, text="Sua Chave da API")
        frame_key.pack(fill="x", padx=14, pady=6)

        var_chave = tk.StringVar(value=ai_validator.obter_chave_atual())
        var_mostrar = tk.BooleanVar(value=False)

        entry_key = ttk.Entry(frame_key, textvariable=var_chave, width=68, show="*")
        entry_key.pack(padx=10, pady=(10, 4), fill="x")

        def _toggle_show():
            entry_key.configure(show="" if var_mostrar.get() else "*")

        ttk.Checkbutton(frame_key, text="Mostrar chave digitada", variable=var_mostrar, command=_toggle_show).pack(
            anchor="w", padx=10, pady=(0, 8)
        )

        lbl_feedback = ttk.Label(win, text="", font=("Segoe UI", 9, "bold"), wraplength=570)
        lbl_feedback.pack(anchor="w", padx=16, pady=6)

        barra = ttk.Frame(win)
        barra.pack(fill="x", padx=14, pady=10)

        btn_testar = ttk.Button(barra, text="Testar e Salvar Chave")
        btn_testar.pack(side="right", padx=(6, 0))
        ttk.Button(barra, text="Fechar", command=win.destroy).pack(side="right")

        def _testar_e_salvar():
            chave_digitada = var_chave.get().strip()
            if not chave_digitada:
                lbl_feedback.configure(text="Cole sua chave antes de testar.", foreground="#dc3545")
                return
            btn_testar.configure(state="disabled")
            lbl_feedback.configure(text="Testando conexão com o Google Gemini...", foreground="#0a58ca")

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
                            self._log(f"Chave API atualizada com sucesso ({msg}).")
                            lbl_feedback.configure(text=msg, foreground="#198754")
                            messagebox.showinfo("Chave Validada", msg, parent=win)
                            win.destroy()
                        except Exception as e:
                            lbl_feedback.configure(text=str(e), foreground="#dc3545")
                    else:
                        lbl_feedback.configure(text=msg, foreground="#dc3545")
                self._ui_safe(_fim)

            threading.Thread(target=_worker, daemon=True).start()

        btn_testar.configure(command=_testar_e_salvar)

    def abrir_editor_criterios(self):
        nivel_atual = self.var_rigor.get()
        criterios = ai_validator.carregar_criterios(nivel_atual)

        win = tk.Toplevel(self.root)
        win.title(f"Critérios de Avaliação da IA ({nivel_atual})")
        win.geometry("700x520")
        win.minsize(600, 440)
        win.transient(self.root)
        win.grab_set()

        topo = ttk.Frame(win)
        topo.pack(fill="x", padx=14, pady=(12, 4))
        ttk.Label(topo, text="Carregar modelo pronto:", font=("Segoe UI", 9, "bold")).pack(side="left")

        frame_g = ttk.LabelFrame(win, text="Regras para fotos de GIRO (Relatório / Estoque / Tela)")
        frame_g.pack(fill="both", expand=True, padx=14, pady=6)
        txt_giro = scrolledtext.ScrolledText(frame_g, height=6, wrap="word", font=("Segoe UI", 9))
        txt_giro.pack(fill="both", expand=True, padx=8, pady=8)
        txt_giro.insert("1.0", criterios["giro"])

        frame_e = ttk.LabelFrame(win, text="Regras para fotos de EXECUÇÃO (Antes / Após / Outros)")
        frame_e.pack(fill="both", expand=True, padx=14, pady=6)
        txt_exec = scrolledtext.ScrolledText(frame_e, height=6, wrap="word", font=("Segoe UI", 9))
        txt_exec.pack(fill="both", expand=True, padx=8, pady=8)
        txt_exec.insert("1.0", criterios["execucao"])

        def _carregar_preset(nome: str):
            p = ai_validator.PRESETS_RIGOR[nome]
            txt_giro.delete("1.0", "end")
            txt_giro.insert("1.0", p["giro"])
            txt_exec.delete("1.0", "end")
            txt_exec.insert("1.0", p["execucao"])

        for nome_p in ("Flexível", "Padrão da Equipe", "Rigoroso"):
            ttk.Button(topo, text=nome_p, command=lambda n=nome_p: _carregar_preset(n)).pack(side="left", padx=4)

        barra = ttk.Frame(win)
        barra.pack(fill="x", padx=14, pady=10)

        def _salvar():
            g = txt_giro.get("1.0", "end").strip()
            e = txt_exec.get("1.0", "end").strip()
            ai_validator.salvar_criterios(g, e, nivel="Personalizado")
            self.var_rigor.set("Personalizado")
            self._log("Critérios personalizados da IA salvos!")
            win.destroy()

        ttk.Button(barra, text="Cancelar", command=win.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(barra, text="Salvar Critérios Personalizados", command=_salvar).pack(side="right")

    def abrir_editor_nomes(self):
        win = tk.Toplevel(self.root)
        win.title("Nomenclatura de Lojas (Substituição De → Para)")
        win.geometry("680x480")
        win.minsize(620, 420)
        win.transient(self.root)
        win.grab_set()

        ttk.Label(
            win,
            text="Use esta tabela para trocar códigos/números de loja apenas na legenda do WhatsApp (ex: 615 → R05).\n"
                 "Em 'Grupo', deixe * para valer em qualquer conversa ou digite parte do nome do grupo do cliente.",
            justify="left",
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=14, pady=(10, 6))

        frame_add = ttk.Frame(win)
        frame_add.pack(fill="x", padx=14, pady=4)

        ttk.Label(frame_add, text="Grupo (*=todos):").pack(side="left")
        var_g = tk.StringVar(value=self.grupo_ativo_nome or "*")
        ttk.Entry(frame_add, textvariable=var_g, width=18).pack(side="left", padx=(4, 10))

        ttk.Label(frame_add, text="De:").pack(side="left")
        var_de = tk.StringVar()
        ttk.Entry(frame_add, textvariable=var_de, width=14).pack(side="left", padx=(4, 10))

        ttk.Label(frame_add, text="Para:").pack(side="left")
        var_para = tk.StringVar()
        ttk.Entry(frame_add, textvariable=var_para, width=14).pack(side="left", padx=(4, 10))

        tree = ttk.Treeview(win, columns=("grupo", "de", "para"), show="headings", height=9)
        tree.heading("grupo", text="Grupo / Cliente")
        tree.heading("de", text="Substituir (De)")
        tree.heading("para", text="Por (Para)")
        tree.column("grupo", width=220)
        tree.column("de", width=180)
        tree.column("para", width=180)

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

        ttk.Button(frame_add, text="Adicionar", command=_adicionar).pack(side="left")

        tree.pack(fill="both", expand=True, padx=14, pady=6)
        _render_tree()

        frame_prev = ttk.LabelFrame(win, text="Testar Regra ao Vivo")
        frame_prev.pack(fill="x", padx=14, pady=6)

        var_teste = tk.StringVar(value="615 FORT ATACADISTA - SBC")
        lbl_resultado = ttk.Label(frame_prev, text="", font=("Segoe UI", 9, "bold"), foreground="#198754")

        def _atualizar_preview(*_args):
            grupo_ref = self.grupo_ativo_nome or var_g.get().strip()
            res = self._aplicar_regras_nome(var_teste.get(), grupo_ref)
            lbl_resultado.configure(text=f"Saída no WhatsApp: {res}")

        var_teste.trace_add("write", _atualizar_preview)
        var_g.trace_add("write", _atualizar_preview)
        ttk.Entry(frame_prev, textvariable=var_teste, width=42).pack(side="left", padx=8, pady=8)
        lbl_resultado.pack(side="left", padx=8, pady=8)
        _atualizar_preview()

        barra = ttk.Frame(win)
        barra.pack(fill="x", padx=14, pady=8)
        ttk.Button(barra, text="Remover Regra Selecionada", command=_remover).pack(side="left")
        ttk.Button(barra, text="Fechar", command=win.destroy).pack(side="right")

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
        win = tk.Toplevel(self.root)
        win.title(f"Atualização Disponível - TradeFlow v{info['versao_nova']}")
        win.geometry("540x320")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        ttk.Label(
            win,
            text=f"Nova versão disponível: v{info['versao_nova']}  (sua versão atual: v{info['versao_atual']})",
            font=("Segoe UI", 10, "bold"),
            foreground="#0a58ca",
        ).pack(anchor="w", padx=16, pady=(14, 6))

        ttk.Label(
            win,
            text="Seus dados (Chave API, login do WhatsApp, histórico e regras) serão mantidos intactos.",
            font=("Segoe UI", 8),
            foreground="#198754",
        ).pack(anchor="w", padx=16, pady=(0, 8))

        box = ttk.LabelFrame(win, text="O que há de novo")
        box.pack(fill="both", expand=True, padx=16, pady=4)
        txt_notas = scrolledtext.ScrolledText(box, height=6, wrap="word", font=("Segoe UI", 9))
        txt_notas.pack(fill="both", expand=True, padx=8, pady=8)
        txt_notas.insert("1.0", info.get("notas", ""))
        txt_notas.configure(state="disabled")

        lbl_prog = ttk.Label(win, text="", font=("Segoe UI", 9, "bold"), foreground="#0a58ca")
        lbl_prog.pack(anchor="w", padx=16, pady=(4, 0))

        barra = ttk.Frame(win)
        barra.pack(fill="x", padx=16, pady=12)

        btn_atualizar = ttk.Button(barra, text="Atualizar e Reiniciar Agora")
        btn_depois = ttk.Button(barra, text="Depois", command=win.destroy)
        btn_depois.pack(side="left")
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
                            lbl_prog.configure(text=f"Erro ao atualizar: {err}", foreground="#dc3545")
                    self._ui_safe(_erro)

            threading.Thread(target=_worker, daemon=True).start()

        btn_atualizar.configure(command=_executar_update)

    def abrir_config_atualizacao(self):
        win = tk.Toplevel(self.root)
        win.title("Atualizações Automáticas (GitHub)")
        win.geometry("560x230")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        ttk.Label(
            win,
            text=f"Versão instalada: v{updater.ler_versao_local()}\n\n"
                 "Repositório GitHub (formato usuario/tradeflow):",
            justify="left",
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=14, pady=(12, 4))

        var_repo = tk.StringVar(value=updater.ler_repo_github())
        ttk.Entry(win, textvariable=var_repo, width=65).pack(padx=14, pady=4, fill="x")

        lbl_msg = ttk.Label(win, text="", font=("Segoe UI", 9, "bold"))
        lbl_msg.pack(anchor="w", padx=14, pady=6)

        barra = ttk.Frame(win)
        barra.pack(fill="x", padx=14, pady=10)

        def _salvar():
            repo = updater.salvar_repo_github(var_repo.get())
            self._log(f"Repositório de atualização salvo: {repo or '(vazio)'}")
            lbl_msg.configure(text="Configuração salva!", foreground="#198754")

        def _verificar():
            updater.salvar_repo_github(var_repo.get())
            lbl_msg.configure(text="Verificando no GitHub...", foreground="#0a58ca")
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
                                foreground="#198754",
                            )
                    self._ui_safe(_res)
                except Exception as e:
                    self._ui_safe(lambda err=str(e): win.winfo_exists() and lbl_msg.configure(text=f"Erro: {err}", foreground="#dc3545"))
            threading.Thread(target=_worker, daemon=True).start()

        ttk.Button(barra, text="Verificar Agora", command=_verificar).pack(side="left")
        ttk.Button(barra, text="Fechar", command=win.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(barra, text="Salvar", command=_salvar).pack(side="right")

    def _abrir_janela_revisao(self, qtd_lojas: int, qtd_aprov: int, qtd_reprov: int):
        if self.janela_revisao and self.janela_revisao.winfo_exists():
            self.janela_revisao.destroy()

        win = tk.Toplevel(self.root)
        win.title("Revisão Manual Antes do Envio")
        win.geometry("580x270")
        win.resizable(False, False)
        win.transient(self.root)
        self.janela_revisao = win

        resumo = (
            f"A IA terminou a separação de {qtd_lojas} loja(s): "
            f"{qtd_aprov} aprovada(s) e {qtd_reprov} reprovada(s).\n\n"
            "Como revisar:\n"
            "1. Abra as pastas abaixo (cada loja tem o mesmo nome nas duas pastas).\n"
            "2. Se quiser resgatar alguma foto reprovada, arraste ela para a pasta da loja em APROVADAS.\n"
            "3. Se quiser segurar alguma foto aprovada, apague ou mova para REPROVADAS.\n"
            "4. Quando terminar, clique em 'Confirmar e Enviar no WhatsApp'."
        )
        ttk.Label(win, text=resumo, justify="left", font=("Segoe UI", 9)).pack(anchor="w", padx=16, pady=(12, 10))

        linha_pastas = ttk.Frame(win)
        linha_pastas.pack(fill="x", padx=16, pady=4)
        ttk.Button(linha_pastas, text="📂 Abrir Pasta APROVADAS", command=lambda: self.abrir_pasta(config.DOWNLOADS_DIR)).pack(side="left", padx=(0, 8))
        ttk.Button(linha_pastas, text="📂 Abrir Pasta REPROVADAS", command=lambda: self.abrir_pasta(config.REPROVADAS_DIR)).pack(side="left")

        linha_acoes = ttk.Frame(win)
        linha_acoes.pack(fill="x", padx=16, pady=(16, 10))

        def _confirmar():
            self.revisao_confirmada = True
            self.evento_revisao.set()
            win.destroy()

        def _cancelar():
            self.revisao_confirmada = False
            self.evento_revisao.set()
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _cancelar)
        ttk.Button(linha_acoes, text="❌ Cancelar Envio", command=_cancelar).pack(side="left")
        ttk.Button(linha_acoes, text="✅ Confirmar e Enviar no WhatsApp", command=_confirmar).pack(side="right")

    # ---------------- Ações gerais ----------------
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
            self._log(f"Relatório exportado: {caminho}")
            messagebox.showinfo("Relatório Exportado", f"Arquivo salvo com sucesso em:\n{caminho}")
        except Exception as e:
            messagebox.showerror("Erro ao exportar", str(e))

    def _ui_safe(self, fn):
        if not self.closing:
            try:
                self.root.after(0, fn)
            except Exception:
                pass

    def _log(self, msg: str):
        def _append():
            if self.closing:
                return
            self.txt_log.configure(state="normal")
            ts = time.strftime("%H:%M:%S")
            self.txt_log.insert("end", f"[{ts}] {msg}\n")
            self.txt_log.see("end")
            self.txt_log.configure(state="disabled")
        self._ui_safe(_append)

    def _set_status(self, texto: str, cor: str = "#0a58ca"):
        self._ui_safe(lambda: self.lbl_status.configure(text=f"Status: {texto}", foreground=cor))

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
        self._log("Histórico (enviados.json) limpo.")
        messagebox.showinfo("Histórico", "Histórico de envios limpo com sucesso!")

    def abrir_navegadores(self):
        self.btn_abrir.configure(state="disabled")
        self._set_status("Abrindo navegadores...", "#0a58ca")
        self._log("Abrindo/verificando OneTrade e WhatsApp Web...")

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
                self._set_status("Filtre o OneTrade, abra o grupo no WhatsApp e clique em Iniciar", "#198754")
                self._log(
                    "Navegador pronto! 1) Filtre a Página 1 no OneTrade; "
                    "2) Deixe o grupo desejado aberto no WhatsApp Web; 3) Clique em '2. Iniciar / Retomar'."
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
        self.btn_pausar.configure(state="normal", text="Pausar")
        self.btn_parar.configure(state="normal")
        self._set_status("Simulando..." if opcoes["simulacao"] else f"Executando -> {opcoes['grupo'][:28]}", "#198754")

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
        self._set_status("Verificando conversa aberta no WhatsApp...", "#0a58ca")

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
                        self._set_status("Selecione o grupo na aba do WhatsApp", "#fd7e14")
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
                        self._set_status("Aguardando carregamento do WhatsApp Web", "#fd7e14")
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
                        self._set_status("Abra o grupo desejado no WhatsApp Web", "#fd7e14")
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
                        self._set_status("Envio cancelado na confirmação", "#fd7e14")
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
            self.btn_pausar.configure(text="Continuar")
            self._set_status("Pausado por você", "#fd7e14")
            self._log("Execução PAUSADA. Clique em 'Continuar' para prosseguir.")
        else:
            self.btn_pausar.configure(text="Pausar")
            self._set_status("Executando...", "#198754")
            self._log("Execução RETOMADA.")

    def solicitar_parada(self):
        if self.running:
            self.stop_requested = True
            self.paused = False
            self.revisao_confirmada = False
            self.evento_revisao.set()
            self._set_status("Parando...", "#dc3545")
            self._log("Parada solicitada. Encerrando etapa atual...")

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
                    f"Retomando fila em 2º plano: {len(lojas)} loja(s) pendente(s) -> '{grupo}'. "
                    "Você pode usar outros programas normalmente (apenas não minimize o navegador do robô)."
                )
            else:
                self._log(
                    f"Iniciando coleta (Destino='{grupo}' | Tipos={','.join(sorted(tipos_ativos))} | "
                    f"IA={'ON/' + nivel_rigor if usar_ia else 'OFF'} | Modo={modo_str})..."
                )
                cards = self._coletar_todas_paginas(max_pag)
                if not self._aguardar_se_pausado():
                    return

                if not simulacao:
                    self._focar_aba_whats()
                    self._log("Aba do WhatsApp preparada em 2º plano — você já pode trabalhar em outras janelas (sem minimizar o navegador do robô).")

                self._log(f"Total único coletado: {len(cards)} fotos.")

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
                self._log(f"Lojas válidas após filtro: {len(lojas)}.")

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
                self._log("Nenhuma loja pendente encontrada para os critérios selecionados.")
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
                self._set_status("Aguardando sua revisão nas pastas...", "#fd7e14")
                self._log(
                    f"Separação concluída ({len(fila_pos_revisao)} loja(s)). "
                    "Revise as pastas APROVADAS/REPROVADAS e clique em 'Confirmar e Enviar no WhatsApp'."
                )
                self.evento_revisao.clear()
                self.revisao_confirmada = False
                self._ui_safe(lambda: self._abrir_janela_revisao(len(fila_pos_revisao), total_aprov, total_reprov))
                self.evento_revisao.wait()

                if not self.revisao_confirmada or self.stop_requested or self.closing:
                    self._set_status("Envio cancelado na revisão", "#fd7e14")
                    self._log("Envio cancelado após revisão manual. As fotos continuam separadas nas pastas.")
                    return

                self._focar_aba_whats()
                self._set_status(f"Enviando lojas revisadas -> {grupo[:28]}...", "#198754")
                self._log(f"Revisão confirmada! Enviando em 2º plano para '{grupo}'...")

                for loja, data_curta, pasta_aprov in fila_pos_revisao:
                    if not self._aguardar_se_pausado():
                        break
                    fotos_finais = self._listar_fotos_pasta_ordenadas(pasta_aprov)
                    if not fotos_finais:
                        self._atualizar_item_fila(loja, data_curta, "SEM_FOTOS")
                        self._log(f"[PULADA PÓS-REVISÃO] {loja} ({data_curta}) ficou sem fotos em Aprovadas.")
                        continue
                    self._log(f"Enviando pós-revisão: {loja} ({data_curta}) - {len(fotos_finais)} foto(s)")
                    enviou = self._enviar_uma_loja_whats(grupo, loja, data_curta, pasta_aprov, fotos_finais, pausa_seg, historico)
                    if not enviou:
                        break
                    total_env += 1
                    self._atualizar_stats(enviadas=total_env)
                    self._log(f"   -> Enviada com sucesso ({len(fotos_finais)} foto(s)).")

            if self.stop_requested or self.closing:
                self._set_status("Parado", "#dc3545")
                self._log("Processo interrompido pelo usuário.")
            else:
                self._set_status("Concluído!", "#198754")
                self._log("=== PROCESSO CONCLUÍDO COM SUCESSO! ===")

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
            self._ui_safe(lambda: self.btn_pausar.configure(state="disabled", text="Pausar"))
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
    root = tk.Tk()
    RoboInterface(root)
    root.mainloop()


if __name__ == "__main__":
    main()