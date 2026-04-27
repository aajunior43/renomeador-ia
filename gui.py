"""Interface grafica do Renomeador de Documentos com IA."""

import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
from pathlib import Path
import re
import json

import config
from readers import extract_text, DocumentReadError
from ai_renamer import suggest_filename
from openai import AuthenticationError
import renamer

# Tenta importar tkinterdnd2 para suporte a drag-and-drop
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    HAS_DND = False

# Templates de nomeacao disponiveis
TEMPLATES = {
    "Simples (IA)": "{titulo}",
    "Titulo - Data": "{titulo} - {data}",
    "Tipo - Titulo": "{tipo} - {titulo}",
    "Tipo - Titulo - Data": "{tipo} - {titulo} - {data}",
    "Titulo (original)": "{titulo} ({original})",
}


class App:
    """Aplicacao principal do Renomeador."""

    def __init__(self, root):
        self.root = root
        self.root.title(config.APP_TITLE)
        self.root.minsize(850, 520)
        self.root.geometry("850x580")
        self.root.resizable(True, True)

        # Estado
        self.file_list: list[Path] = []
        self.cancel_event = threading.Event()
        self.is_processing = False

        # Cache de conteudo extraido (index -> texto)
        self.extracted_texts: dict[str, str] = {}

        # Historico de renomeacao para undo: list de (original_path, new_path, ai_suggestion)
        self.rename_history: list[tuple] = []

        # Template selecionado
        self.template_var = tk.StringVar(value="Simples (IA)")

        # Estilo - Tema Dark
        style = ttk.Style()
        style.theme_use("clam")

        # Cores do tema dark
        bg_dark = "#1E1E1E"
        bg_medium = "#2D2D2D"
        bg_light = "#3C3C3C"
        fg_light = "#E0E0E0"
        fg_medium = "#B0B0B0"
        accent = "#4A90D9"

        style.configure(".", background=bg_dark, foreground=fg_light, fieldbackground=bg_medium)
        style.configure("TFrame", background=bg_dark)
        style.configure("TLabelFrame", background=bg_medium, foreground=fg_light, bordercolor=bg_light)
        style.configure("TLabelFrame.Label", background=bg_medium, foreground=accent, font=("Segoe UI", 10, "bold"))
        style.configure("TLabel", background=bg_dark, foreground=fg_light, font=("Segoe UI", 9))
        style.configure("Title.TLabel", font=("Segoe UI", 11, "bold"), foreground=fg_light, background=bg_dark)
        style.configure("Status.TLabel", font=("Segoe UI", 9), foreground=fg_medium, background=bg_dark)
        style.configure("TButton", background=bg_light, foreground=fg_light, bordercolor=bg_light,
                       focuscolor=bg_light, padding=5)
        style.map("TButton",
                  background=[("active", accent), ("pressed", "#357ABD")],
                  foreground=[("active", "#FFFFFF")])
        style.configure("TCombobox", fieldbackground=bg_medium, background=bg_medium, foreground=fg_light,
                       bordercolor=bg_light, arrowcolor=fg_light)
        style.configure("TCombobox.Listbox", background=bg_medium, foreground=fg_light, selectbackground=accent,
                       selectforeground="#FFFFFF")
        style.configure("Treeview", background=bg_medium, foreground=fg_light, fieldbackground=bg_medium,
                       bordercolor=bg_light, rowheight=25)
        style.configure("Treeview.Heading", background=bg_light, foreground=accent, bordercolor=bg_light,
                       font=("Segoe UI", 9, "bold"))
        style.map("Treeview.Heading", background=[("active", accent)])
        style.configure("Horizontal.TProgressbar", background=accent, bordercolor=bg_light,
                       troughcolor=bg_medium, lightcolor=accent)

        self._build_gui()
        self._setup_dnd()
        self._check_api_key()
        self._apply_dark_theme()

    def _apply_dark_theme(self):
        """Aplica cores dark em widgets que nao suportam ttk.Style diretamente."""
        self.root.configure(bg="#1E1E1E")

    def _check_api_key(self):
        """Verifica se a API key esta configurada."""
        if not config.API_KEY:
            messagebox.showwarning(
                "Chave API nao encontrada",
                "A chave API do MiniMax nao foi encontrada.\n\n"
                "Crie um arquivo .env no diretorio do programa com:\n"
                "MINIMAX_API_KEY=sua_chave_aqui\n\n"
                "O programa nao funcionara sem a chave API.",
            )

    def _setup_dnd(self):
        """Configura drag-and-drop se a biblioteca estiver disponivel."""
        if not HAS_DND:
            self.drop_label.configure(
                text="Arraste e solte arquivos aqui\n(instale tkinterdnd2 para ativar)",
                fg="#888888",
            )
            return

        self.drop_frame.drop_target_register(DND_FILES)
        self.drop_frame.dnd_bind("<<DropEnter>>", self._on_drop_enter)
        self.drop_frame.dnd_bind("<<DropLeave>>", self._on_drop_leave)
        self.drop_frame.dnd_bind("<<Drop>>", self._on_drop)

        self.drop_label.drop_target_register(DND_FILES)
        self.drop_label.dnd_bind("<<DropEnter>>", self._on_drop_enter)
        self.drop_label.dnd_bind("<<DropLeave>>", self._on_drop_leave)
        self.drop_label.dnd_bind("<<Drop>>", self._on_drop)

    def _on_drop_enter(self, event):
        """Visual feedback ao arrastar sobre a drop zone."""
        self.drop_frame.configure(bg="#2A3A4A", relief="solid")
        self.drop_label.configure(
            text="Solte para adicionar!",
            fg="#4A90D9",
            bg="#2A3A4A",
            font=("Segoe UI", 10, "bold"),
        )
        return event.action

    def _on_drop_leave(self, event):
        """Restaura visual da drop zone."""
        self.drop_frame.configure(bg="#2D2D2D", relief="solid")
        self.drop_label.configure(
            text="Arraste e solte arquivos ou pastas aqui",
            fg="#888888",
            bg="#2D2D2D",
            font=("Segoe UI", 10),
        )
        return event.action

    def _on_drop(self, event):
        """Processa arquivos soltos na drop zone."""
        self._on_drop_leave(event)

        if self.is_processing:
            return

        raw_data = event.data
        paths = self._parse_drop_data(raw_data)

        new_files = []
        for p in paths:
            path = Path(p)
            if path.is_dir():
                for ext in config.SUPPORTED_EXTENSIONS:
                    new_files.extend(path.rglob(f"*{ext}"))
            elif path.is_file() and path.suffix.lower() in config.SUPPORTED_EXTENSIONS:
                new_files.append(path)

        if new_files:
            new_files.sort(key=lambda p: p.name.lower())
            self._add_files(new_files)
        else:
            self._log("[AVISO] Nenhum documento suportado encontrado nos itens soltos.", "warning")

    def _parse_drop_data(self, data: str) -> list[str]:
        """Parseia dados de drag-and-drop do Windows."""
        paths = []
        brace_pattern = re.compile(r"\{([^}]+)\}")
        remaining = data

        for match in brace_pattern.finditer(data):
            paths.append(match.group(1))

        remaining = brace_pattern.sub("", remaining).strip()

        if remaining:
            for part in remaining.split():
                if part.strip():
                    paths.append(part.strip())

        return paths

    def _build_gui(self):
        """Constroi todos os widgets da interface."""
        main_frame = ttk.Frame(self.root, padding=6)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # === Secao: Selecao de Arquivos ===
        sel_frame = ttk.LabelFrame(main_frame, text=" Arquivos ", padding=5)
        sel_frame.pack(fill=tk.X, pady=(0, 3))

        btn_frame = ttk.Frame(sel_frame)
        btn_frame.pack(fill=tk.X)

        self.btn_select_files = ttk.Button(
            btn_frame, text="Selecionar Arquivos", command=self._on_select_files
        )
        self.btn_select_files.pack(side=tk.LEFT, padx=(0, 5))

        self.btn_select_folder = ttk.Button(
            btn_frame, text="Selecionar Pasta", command=self._on_select_folder
        )
        self.btn_select_folder.pack(side=tk.LEFT, padx=(0, 5))

        self.btn_clear = ttk.Button(
            btn_frame, text="Limpar Lista", command=self._on_clear_list
        )
        self.btn_clear.pack(side=tk.RIGHT)

        self.lbl_count = ttk.Label(sel_frame, text="Arquivos: 0", style="Status.TLabel")
        self.lbl_count.pack(fill=tk.X, pady=(2, 0))

        # === Secao: Zona de Arrastar e Soltar ===
        self.drop_frame = tk.Frame(main_frame, bg="#2D2D2D", bd=1, relief="solid", height=40)
        self.drop_frame.pack(fill=tk.X, pady=3)
        self.drop_frame.pack_propagate(False)

        self.drop_label = tk.Label(
            self.drop_frame,
            text="Arraste arquivos ou pastas aqui",
            font=("Segoe UI", 9),
            fg="#888888",
            bg="#2D2D2D",
            cursor="hand2",
        )
        self.drop_label.pack(expand=True, fill=tk.BOTH)
        self.drop_label.bind("<Button-1>", lambda e: self._on_select_files())

        # === Secao: Template + Lista ===
        template_frame = ttk.Frame(main_frame)
        template_frame.pack(fill=tk.X, pady=(0, 2))

        ttk.Label(template_frame, text="Template:").pack(side=tk.LEFT, padx=(0, 3))
        self.template_combo = ttk.Combobox(
            template_frame,
            values=list(TEMPLATES.keys()),
            state="readonly",
            width=25,
            textvariable=self.template_var,
        )
        self.template_combo.pack(side=tk.LEFT)
        self.template_combo.bind("<<ComboboxSelected>>", self._on_template_change)

        # Tooltip explicativo
        self.lbl_template_desc = ttk.Label(
            template_frame,
            text="Define o padrao de nomeacao aplicado ao nome gerado pela IA",
            style="Status.TLabel",
            foreground="#888888",
        )
        self.lbl_template_desc.pack(side=tk.LEFT, padx=(6, 0))

        # === Secao: Lista de Arquivos ===
        list_frame = ttk.LabelFrame(main_frame, text=" Arquivos ", padding=5)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=3)

        # Treeview com scrollbar
        tree_container = ttk.Frame(list_frame)
        tree_container.pack(fill=tk.BOTH, expand=True)

        columns = ("num", "original", "status", "novo")
        self.tree = ttk.Treeview(
            tree_container, columns=columns, show="headings", selectmode="browse"
        )
        self.tree.heading("num", text="#")
        self.tree.heading("original", text="Nome Original")
        self.tree.heading("status", text="Status")
        self.tree.heading("novo", text="Novo Nome")

        self.tree.column("num", width=40, minwidth=40, stretch=False)
        self.tree.column("original", width=200, minwidth=150)
        self.tree.column("status", width=130, minwidth=100)
        self.tree.column("novo", width=200, minwidth=150)

        scrollbar_y = ttk.Scrollbar(tree_container, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar_y.set)

        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar_y.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.tag_configure("success", foreground="#4CAF50")
        self.tree.tag_configure("error", foreground="#F44336")
        self.tree.tag_configure("processing", foreground="#4A90D9")
        self.tree.tag_configure("pending", foreground="#888888")

        # Evento de selecao para preview
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        # === Secao: Preview do Conteudo ===
        preview_frame = ttk.LabelFrame(main_frame, text=" Preview ", padding=5)
        preview_frame.pack(fill=tk.X, pady=3)

        self.preview_text = tk.Text(
            preview_frame, height=3, state=tk.DISABLED,
            font=("Consolas", 9), wrap=tk.WORD,
            bg="#2D2D2D", fg="#E0E0E0", insertbackground="#E0E0E0",
            selectbackground="#4A90D9",
        )
        preview_scroll = ttk.Scrollbar(
            preview_frame, orient=tk.VERTICAL, command=self.preview_text.yview
        )
        self.preview_text.configure(yscrollcommand=preview_scroll.set)

        self.preview_text.pack(side=tk.LEFT, fill=tk.X, expand=True)
        preview_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.lbl_preview_hint = ttk.Label(
            preview_frame,
            text="Clique em um arquivo para ver o conteudo.",
            style="Status.TLabel",
            foreground="#999999",
        )
        self.lbl_preview_hint.pack(fill=tk.X, pady=(2, 0))

        # === Secao: Progresso ===
        prog_frame = ttk.LabelFrame(main_frame, text=" Progresso ", padding=5)
        prog_frame.pack(fill=tk.X, pady=3)

        self.progress_bar = ttk.Progressbar(prog_frame, mode="determinate")
        self.progress_bar.pack(fill=tk.X)

        self.lbl_progress = ttk.Label(prog_frame, text="Aguardando...", style="Status.TLabel")
        self.lbl_progress.pack(fill=tk.X, pady=(2, 0))

        # === Secao: Acoes ===
        action_frame = ttk.Frame(main_frame)
        action_frame.pack(fill=tk.X, pady=3)

        self.btn_start = ttk.Button(
            action_frame, text="Iniciar Renomeacao", command=self._on_start
        )
        self.btn_start.pack(side=tk.LEFT, padx=(0, 3))

        self.btn_cancel = ttk.Button(
            action_frame, text="Cancelar", command=self._on_cancel, state=tk.DISABLED
        )
        self.btn_cancel.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_undo = ttk.Button(
            action_frame, text="Desfazer Ultimo", command=self._on_undo, state=tk.DISABLED
        )
        self.btn_undo.pack(side=tk.LEFT, padx=(0, 3))

        self.btn_undo_all = ttk.Button(
            action_frame, text="Desfazer Todos", command=self._on_undo_all, state=tk.DISABLED
        )
        self.btn_undo_all.pack(side=tk.LEFT)

        # === Secao: Log ===
        log_frame = ttk.LabelFrame(main_frame, text=" Log ", padding=5)
        log_frame.pack(fill=tk.X, pady=(3, 0))

        self.log_text = scrolledtext.ScrolledText(
            log_frame, height=3, state=tk.DISABLED, font=("Consolas", 9), wrap=tk.WORD,
            bg="#2D2D2D", fg="#E0E0E0", insertbackground="#E0E0E0",
            selectbackground="#4A90D9",
        )
        self.log_text.pack(fill=tk.X)

        self.log_text.tag_configure("info", foreground="#B0B0B0")
        self.log_text.tag_configure("success", foreground="#4CAF50")
        self.log_text.tag_configure("error", foreground="#F44336")
        self.log_text.tag_configure("warning", foreground="#FFC107")

    # === Preview do Conteudo ===

    def _on_tree_select(self, event):
        """Mostra o conteudo extraido do arquivo selecionado."""
        selection = self.tree.selection()
        if not selection:
            return

        row_id = selection[0]
        text = self.extracted_texts.get(row_id)

        self.preview_text.configure(state=tk.NORMAL)
        self.preview_text.delete("1.0", tk.END)

        if text:
            self.preview_text.insert("1.0", text)
            self.lbl_preview_hint.configure(text="Conteudo extraido deste documento.")
        else:
            values = self.tree.item(row_id, "values")
            if len(values) > 2 and values[2] == "Pendente":
                self.preview_text.insert("1.0", "Conteudo ainda nao extraido. Sera lido ao iniciar a renomeacao.")
                self.lbl_preview_hint.configure(text=f"Arquivo: {values[1]}")
            else:
                self.preview_text.insert("1.0", "Nenhum conteudo disponivel para este arquivo.")
                self.lbl_preview_hint.configure(text="")

        self.preview_text.configure(state=tk.DISABLED)

    # === Templates de Nomeacao ===

    def _on_template_change(self, event=None):
        """Atualiza nomes na lista quando o template muda."""
        if self.is_processing:
            return

        template_key = self.template_var.get()
        template = TEMPLATES.get(template_key, "{titulo}")

        for item in self.tree.get_children():
            values = self.tree.item(item, "values")
            status = values[2] if len(values) > 2 else ""

            # So atualiza itens ja renomeados ou com sugestao
            if status in ("Renomeado", "Sugerido"):
                ai_name = values[3] if len(values) > 3 and values[3] else values[1]
                # Sem extensao
                ai_name = ai_name.rsplit(".", 1)[0] if "." in ai_name else ai_name
                formatted = self._apply_template(ai_name, values[1])
                self.tree.item(item, values=(values[0], values[1], status, formatted))

    def _apply_template(self, ai_name: str, original_filename: str) -> str:
        """Aplica o template selecionado ao nome da IA."""
        template_key = self.template_var.get()
        template = TEMPLATES.get(template_key, "{titulo}")

        # Tenta extrair informacoes do nome original
        original_stem = original_filename.rsplit(".", 1)[0] if "." in original_filename else original_filename
        ext = original_filename.rsplit(".", 1)[-1].lower() if "." in original_filename else ""

        # Mapeia tipo pelo formato
        tipo_map = {
            "pdf": "Documento", "docx": "Documento Word", "doc": "Documento Word",
            "pptx": "Apresentacao", "ppt": "Apresentacao",
            "xlsx": "Planilha", "xls": "Planilha",
        }
        tipo = tipo_map.get(ext, "Arquivo")

        # Tenta extrair data do nome original (padroes comuns)
        data_match = re.search(r'(\d{4}[-/_]\d{2}[-/_]\d{2}|\d{2}[-/_]\d{2}[-/_]\d{4}|\d{8})', original_stem)
        data = data_match.group(1) if data_match else ""

        # Substitui variaveis no template
        result = template.replace("{titulo}", ai_name)
        result = result.replace("{original}", original_stem)
        result = result.replace("{tipo}", tipo)
        result = result.replace("{data}", data)

        # Limpa template: remove hifens/espacos soltos no inicio e fim
        result = result.strip(" -")
        # Colapsa espacos e hifens multiplos
        result = re.sub(r'\s+-\s+', ' - ', result)

        return result

    # === Undo ===

    def _on_undo(self):
        """Desfaz a ultima renomeacao."""
        if not self.rename_history:
            return

        last = self.rename_history.pop()
        original_path, new_path = last[0], last[1]

        if not new_path.exists():
            self._log(f"[ERRO] Arquivo renomeado nao encontrado: {new_path.name}", "error")
            return

        try:
            new_path.rename(original_path)
            self._log(f"[UNDO] {new_path.name} -> {original_path.name}", "warning")
            self._update_undo_buttons()
        except Exception as e:
            self._log(f"[ERRO] Falha ao desfazer: {e}", "error")

    def _on_undo_all(self):
        """Desfaz todas as renomeacoes."""
        if not self.rename_history:
            return

        undone = 0
        # Desfaz de tras para frente
        for item in reversed(self.rename_history):
            original_path, new_path = item[0], item[1]
            if new_path.exists():
                try:
                    new_path.rename(original_path)
                    undone += 1
                except Exception as e:
                    self._log(f"[ERRO] Falha ao desfazer {new_path.name}: {e}", "error")

        self.rename_history.clear()
        self._log(f"[UNDO TODAS] {undone} arquivo(s) restaurado(s).", "warning")
        self._update_undo_buttons()
        self._on_clear_list()

    def _update_undo_buttons(self):
        """Atualiza estado dos botoes de undo."""
        state = tk.NORMAL if self.rename_history else tk.DISABLED
        self.btn_undo.configure(state=state)
        self.btn_undo_all.configure(state=state)

    # === Metodos de Log ===

    def _log(self, message: str, tag: str = "info"):
        """Adiciona mensagem ao log (thread-safe via root.after)."""
        def _insert():
            self.log_text.configure(state=tk.NORMAL)
            self.log_text.insert(tk.END, message + "\n", tag)
            self.log_text.see(tk.END)
            self.log_text.configure(state=tk.DISABLED)
        self.root.after(0, _insert)

    # === Handlers de Selecao ===

    def _on_select_files(self):
        """Abre dialogo para selecionar arquivos."""
        if self.is_processing:
            return

        filetypes = [
            ("Documentos suportados", "*.pdf *.docx *.pptx *.xlsx *.xls"),
            ("PDF", "*.pdf"),
            ("Word", "*.docx"),
            ("PowerPoint", "*.pptx"),
            ("Excel", "*.xlsx *.xls"),
            ("Todos", "*.*"),
        ]
        files = filedialog.askopenfilenames(
            title="Selecionar documentos", filetypes=filetypes
        )
        if files:
            new_files = [Path(f) for f in files if Path(f).suffix.lower() in config.SUPPORTED_EXTENSIONS]
            self._add_files(new_files)

    def _on_select_folder(self):
        """Abre dialogo para selecionar pasta e busca documentos recursivamente."""
        if self.is_processing:
            return

        folder = filedialog.askdirectory(title="Selecionar pasta com documentos")
        if folder:
            folder_path = Path(folder)
            new_files = []
            for ext in config.SUPPORTED_EXTENSIONS:
                new_files.extend(folder_path.rglob(f"*{ext}"))
            new_files.sort(key=lambda p: p.name.lower())
            self._add_files(new_files)

    def _add_files(self, new_files: list[Path]):
        """Adiciona arquivos a lista, evitando duplicatas."""
        existing = set(self.file_list)
        added = 0
        for f in new_files:
            if f not in existing:
                self.file_list.append(f)
                idx = len(self.file_list)
                self.tree.insert(
                    "", tk.END,
                    iid=str(idx - 1),
                    values=(idx, f.name, "Pendente", ""),
                    tags=("pending",),
                )
                added += 1
        self.lbl_count.configure(text=f"Arquivos selecionados: {len(self.file_list)}")
        if added > 0:
            self._log(f"[INFO] {added} arquivo(s) adicionado(s) a lista.", "info")

    def _on_clear_list(self):
        """Limpa a lista de arquivos."""
        if self.is_processing:
            return
        self.file_list.clear()
        self.extracted_texts.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.lbl_count.configure(text="Arquivos selecionados: 0")
        self.progress_bar["value"] = 0
        self.lbl_progress.configure(text="Aguardando...")
        self.preview_text.configure(state=tk.NORMAL)
        self.preview_text.delete("1.0", tk.END)
        self.preview_text.configure(state=tk.DISABLED)
        self.lbl_preview_hint.configure(text="Clique em um arquivo para ver o conteudo.")
        self._log("[INFO] Lista limpa.", "info")

    # === Handlers de Processamento ===

    def _on_start(self):
        """Inicia o processamento de renomeacao."""
        if self.is_processing:
            return
        if not self.file_list:
            messagebox.showinfo("Aviso", "Selecione arquivos antes de iniciar.")
            return
        if not config.API_KEY:
            messagebox.showerror(
                "Erro",
                "Chave API nao configurada.\n\n"
                "Crie o arquivo .env com:\nMINIMAX_API_KEY=sua_chave",
            )
            return

        self.is_processing = True
        self.cancel_event.clear()
        self.rename_history.clear()
        self._update_undo_buttons()

        self.btn_start.configure(state=tk.DISABLED)
        self.btn_cancel.configure(state=tk.NORMAL)
        self.btn_select_files.configure(state=tk.DISABLED)
        self.btn_select_folder.configure(state=tk.DISABLED)
        self.btn_clear.configure(state=tk.DISABLED)
        self.btn_undo.configure(state=tk.DISABLED)
        self.btn_undo_all.configure(state=tk.DISABLED)
        self.template_combo.configure(state=tk.DISABLED)

        self.progress_bar["maximum"] = len(self.file_list)
        self.progress_bar["value"] = 0

        self._log("[INFO] Iniciando renomeacao...", "info")

        worker = threading.Thread(target=self._process_files, daemon=True)
        worker.start()

    def _on_cancel(self):
        """Cancela o processamento."""
        self.cancel_event.set()
        self._log("[INFO] Cancelamento solicitado... Aguardando arquivo atual.", "warning")

    def _update_tree_status(self, row_id: str, status: str, tag: str, new_name: str = ""):
        """Atualiza o status de uma linha na Treeview (thread-safe)."""
        def _update():
            values = self.tree.item(row_id, "values")
            self.tree.item(
                row_id,
                values=(values[0], values[1], status, new_name or values[3]),
                tags=(tag,),
            )
        self.root.after(0, _update)

    def _update_progress(self, current: int, total: int, message: str):
        """Atualiza a barra de progresso (thread-safe)."""
        def _update():
            self.progress_bar["value"] = current
            self.lbl_progress.configure(text=f"{current}/{total} - {message}")
        self.root.after(0, _update)

    def _process_files(self):
        """Worker thread: processa cada arquivo da lista."""
        total = len(self.file_list)
        success_count = 0
        error_count = 0

        for i, file_path in enumerate(self.file_list):
            if self.cancel_event.is_set():
                self._log("[INFO] Processamento cancelado pelo usuario.", "warning")
                break

            row_id = str(i)
            original_path = file_path
            self._update_progress(i, total, f"Processando: {file_path.name}")

            # 1. Ler conteudo
            self._update_tree_status(row_id, "Lendo...", "processing")
            try:
                text = extract_text(file_path)
            except DocumentReadError as e:
                self._update_tree_status(row_id, f"Erro: {e.reason}", "error")
                self._log(f"[ERRO] {file_path.name}: {e.reason}", "error")
                error_count += 1
                continue

            if len(text.strip()) < 20:
                self._update_tree_status(row_id, "Conteudo insuficiente", "error")
                self._log(f"[AVISO] {file_path.name}: Conteudo muito curto para analise.", "warning")
                error_count += 1
                continue

            # Cache do conteudo para preview
            self.extracted_texts[row_id] = text

            # 2. Consultar IA
            self._update_tree_status(row_id, "Consultando IA...", "processing")
            try:
                ai_name = suggest_filename(text, file_path.name)
            except AuthenticationError:
                self._update_tree_status(row_id, "Chave API invalida", "error")
                self._log(
                    "[ERRO] Chave API invalida. Verifique o arquivo .env.",
                    "error",
                )
                error_count += 1
                break
            except Exception as e:
                self._update_tree_status(row_id, f"Erro API: {type(e).__name__}", "error")
                self._log(f"[ERRO] {file_path.name}: Erro na API - {e}", "error")
                error_count += 1
                continue

            # 3. Aplicar template ao nome
            final_name = self._apply_template(ai_name, file_path.name)

            # Mostra nome sugerido na lista
            self._update_tree_status(row_id, "Sugerido", "processing", final_name)

            # 4. Renomear arquivo
            self._update_tree_status(row_id, "Renomeando...", "processing")
            try:
                new_path = renamer.rename_file(file_path, final_name)
                # Atualiza o caminho na lista interna
                self.file_list[i] = new_path
                new_name = new_path.name
                self._update_tree_status(row_id, "Renomeado", "success", new_name)

                # Registra no historico de undo
                self.rename_history.append((original_path, new_path, final_name))

                self._log(f"[OK] {original_path.name} -> {new_name}", "success")
                success_count += 1

                # Atualiza botoes de undo
                self.root.after(0, self._update_undo_buttons)

            except PermissionError:
                self._update_tree_status(row_id, "Arquivo em uso", "error")
                self._log(
                    f"[ERRO] {file_path.name}: Sem permissao ou arquivo em uso.",
                    "error",
                )
                error_count += 1
            except OSError as e:
                self._update_tree_status(row_id, f"Erro: {e}", "error")
                self._log(f"[ERRO] {file_path.name}: {e}", "error")
                error_count += 1

        # Finaliza
        self._update_progress(
            total if not self.cancel_event.is_set() else i,
            total,
            "Concluido!" if not self.cancel_event.is_set() else "Cancelado.",
        )
        self._log(
            f"[INFO] Finalizado: {success_count} renomeado(s), {error_count} erro(s).",
            "info",
        )

        # Reabilita botoes na thread principal
        def _reenable():
            self.is_processing = False
            self.btn_start.configure(state=tk.NORMAL)
            self.btn_cancel.configure(state=tk.DISABLED)
            self.btn_select_files.configure(state=tk.NORMAL)
            self.btn_select_folder.configure(state=tk.NORMAL)
            self.btn_clear.configure(state=tk.NORMAL)
            self.template_combo.configure(state="readonly")
            self._update_undo_buttons()
        self.root.after(0, _reenable)


def create_app() -> tk.Tk:
    """Cria e retorna a janela principal da aplicacao."""
    if HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    App(root)
    return root
