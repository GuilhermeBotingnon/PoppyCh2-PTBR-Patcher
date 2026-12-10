"""Instalador grafico (tkinter) do patcher PT-BR de Poppy Playtime Chapter 2.

    python gui\\app.py                 abre a janela
    PoppyCh2_PTBR_Instalador.exe      o mesmo, empacotado com o PyInstaller (build_exe.ps1)

A janela so coleta as opcoes; o trabalho e o de patcher/installer.py (a mesma logica do
instalar.ps1 / desinstalar.ps1) e roda numa thread, para a janela nunca travar.

Opcoes ocultas, para testar sem abrir a janela (nada disso toca na pasta do jogo):
    --selftest-out PASTA [--game G] [--depot D] [--selftest-expect SHA256]
        gera o pak com e sem legendas dentro de PASTA, rele os dois e grava selftest.log / selftest.json
    --selftest-out PASTA --selftest-target RAIZ --selftest-action install|uninstall
        [--selftest-no-subs] [--selftest-ue4ss] [--selftest-ue4ss-zip ZIP]
        instala / desinstala numa pasta de teste RAIZ (com a estrutura da pasta do jogo)
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import sys
import threading
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# no .exe sem console nao existe stdout/stderr: qualquer print() de biblioteca precisa de um destino
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

from patcher import __version__, installer  # noqa: E402

TITLE = "Poppy Playtime Chapter 2 em PT-BR"

HOWTO = f"""A dublagem em português vem de uma versão de 2024 do Chapter 2, que a própria Steam \
entrega para quem tem o jogo. São cerca de 9 GB.

1. Com a Steam aberta, aperte Win + R, digite

       steam://open/console

   e dê Enter. A Steam abre a aba Console.

2. No console, digite o comando abaixo e dê Enter:

       {installer.DEPOT_COMMAND}

3. Espere. O console não mostra barra de progresso. Quando terminar aparece uma mensagem com \
a pasta de destino, normalmente:

       {installer.DEFAULT_DEPOT}

4. Volte a este instalador e informe essa pasta em "Versão dublada (depot de 2024)". Se o campo \
ficar vazio, o instalador procura a pasta sozinho.

O download é feito pela própria Steam, com a sua conta. Só funciona se a conta tiver o jogo. \
Depois de instalar o mod você pode apagar a pasta depot_1817491 para recuperar o espaço.
"""


# ============================================================================= modo de teste
def _selftest(args) -> int:
    out_dir = os.path.abspath(args.selftest_out)
    os.makedirs(out_dir, exist_ok=True)
    summary: dict = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "ok": False}
    with open(os.path.join(out_dir, "selftest.log"), "a", encoding="utf-8") as logf:
        def log(kind, text):
            logf.write(f"[{kind}] {text}\n")
            logf.flush()

        try:
            if args.selftest_target:
                summary["action"] = args.selftest_action
                if args.selftest_action == "uninstall":
                    summary["result"] = installer.uninstall(target_root=args.selftest_target, log=log)
                else:
                    summary["result"] = installer.install(
                        args.game, args.depot, subtitles=not args.selftest_no_subs, ue4ss=args.selftest_ue4ss,
                        ue4ss_zip=args.selftest_ue4ss_zip, target_root=args.selftest_target, log=log)
                summary["ok"] = True
            else:
                from patcher import pipeline, uepak
                game = args.game or installer.detect_game()
                depot = args.depot or installer.detect_depot()
                if not game or not depot:
                    raise installer.InstallError("jogo ou depot não encontrado; use --game e --depot")
                ok = True
                for label, subs in (("com_legendas", True), ("sem_legendas", False)):
                    target = os.path.join(out_dir, label)
                    log("step", f"pak {label}")
                    report = pipeline.build(game, depot, target, log=lambda m: log("info", str(m)), subtitles=subs)
                    pak_path = os.path.join(target, pipeline.PAK_NAME)
                    pak = uepak.PakFile(pak_path)
                    pak.load_index()
                    with contextlib.redirect_stdout(logf):
                        listed = uepak.main(["list", pak_path])
                    logf.flush()
                    entries = sorted(pak.entries)
                    summary[label] = {
                        "sha256": installer.sha256_file(pak_path), "size": os.path.getsize(pak_path),
                        "entries": len(entries), "list_exit_code": listed, "index_warnings": list(pak.warnings),
                        "subtitle_cues": report["subtitle_cues"],
                        "subtitle_font_entries": [e for e in entries if e.lower().startswith("ptbr/")],
                    }
                    ok = ok and listed == 0 and not pak.warnings
                if args.selftest_expect:
                    summary["expected_sha256"] = args.selftest_expect.lower()
                    summary["matches_expected"] = summary["com_legendas"]["sha256"] == args.selftest_expect.lower()
                    ok = ok and summary["matches_expected"]
                ok = ok and summary["sem_legendas"]["subtitle_cues"] == 0 and not summary["sem_legendas"]["subtitle_font_entries"]
                summary["ok"] = ok
        except Exception as exc:
            summary["error"] = f"{type(exc).__name__}: {exc}"
            logf.write(traceback.format_exc())
        log("ok" if summary["ok"] else "error", json.dumps(summary, ensure_ascii=False))
    with open(os.path.join(out_dir, "selftest.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, ensure_ascii=False)
    return 0 if summary["ok"] else 1


# ============================================================================= janela
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(TITLE)
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.var_game = tk.StringVar()
        self.var_depot = tk.StringVar()
        self.var_dub = tk.BooleanVar(value=True)
        self.var_subs = tk.BooleanVar(value=True)
        self.var_ue4ss = tk.BooleanVar(value=False)
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._poll)
        self._detect()

    # ------------------------------------------------------------------ montagem
    def _build(self):
        pad = {"padx": 10, "pady": 4}
        root = ttk.Frame(self, padding=10)
        root.grid(row=0, column=0, sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)

        ttk.Label(root, text="Mod de fã, não oficial. O mod é gerado agora, no seu PC, a partir dos seus "
                             "próprios arquivos do jogo.", wraplength=640, justify="left").grid(row=0, column=0, sticky="w", **pad)

        paths = ttk.LabelFrame(root, text="Pastas", padding=8)
        paths.grid(row=1, column=0, sticky="ew", **pad)
        paths.columnconfigure(1, weight=1)
        ttk.Label(paths, text="Jogo na Steam:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.ent_game = ttk.Entry(paths, textvariable=self.var_game)
        self.ent_game.grid(row=0, column=1, sticky="ew", padx=4, pady=3)
        self.btn_game = ttk.Button(paths, text="Procurar...", command=self._browse_game)
        self.btn_game.grid(row=0, column=2, padx=4, pady=3)
        ttk.Label(paths, text="Versão dublada (depot de 2024):").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.ent_depot = ttk.Entry(paths, textvariable=self.var_depot)
        self.ent_depot.grid(row=1, column=1, sticky="ew", padx=4, pady=3)
        self.btn_depot = ttk.Button(paths, text="Procurar...", command=self._browse_depot)
        self.btn_depot.grid(row=1, column=2, padx=4, pady=3)
        self.btn_howto = ttk.Button(paths, text="Como baixar a versão dublada", command=self._show_howto)
        self.btn_howto.grid(row=2, column=1, sticky="w", padx=4, pady=3)

        opts = ttk.LabelFrame(root, text="O que instalar", padding=8)
        opts.grid(row=2, column=0, sticky="ew", **pad)
        self.chk_dub = ttk.Checkbutton(opts, text="Dublagem e textos PT-BR", variable=self.var_dub, state="disabled")
        self.chk_dub.grid(row=0, column=0, sticky="w")
        self.chk_subs = ttk.Checkbutton(opts, text="Legendas nas falas", variable=self.var_subs)
        self.chk_subs.grid(row=1, column=0, sticky="w")
        self.chk_ue4ss = ttk.Checkbutton(opts, text="Lanterna (UE4SS) — tecla F", variable=self.var_ue4ss)
        self.chk_ue4ss.grid(row=2, column=0, sticky="w")

        actions = ttk.Frame(root)
        actions.grid(row=3, column=0, sticky="ew", **pad)
        self.btn_install = ttk.Button(actions, text="Instalar", command=self._install)
        self.btn_install.grid(row=0, column=0, padx=(0, 8))
        self.btn_uninstall = ttk.Button(actions, text="Desinstalar", command=self._uninstall)
        self.btn_uninstall.grid(row=0, column=1)

        self.bar = ttk.Progressbar(root, mode="determinate", maximum=1000)
        self.bar.grid(row=4, column=0, sticky="ew", **pad)

        self.txt = ScrolledText(root, height=16, width=96, wrap="word", state="disabled")
        self.txt.grid(row=5, column=0, sticky="nsew", **pad)
        root.rowconfigure(5, weight=1)
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())

    # ------------------------------------------------------------------ log e fila
    def _append(self, text):
        self.txt.configure(state="normal")
        self.txt.insert("end", text + "\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def _log(self, kind, text):
        """Chamado pela thread de trabalho: so enfileira."""
        self.events.put(("log", kind, text))

    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "log":
                    _, kind, text = event
                    if kind == "step":
                        self._append("\n== " + text)
                    elif kind == "note":
                        self._append("   [aviso] " + text)
                    elif kind == "error":
                        self._append("\nERRO: " + text)
                    elif kind == "ok":
                        self._append("\n" + text)
                    else:
                        self._append("   " + text if text else "")
                elif event[0] == "progress":
                    self.bar["value"] = int(event[1] * 1000)
                elif event[0] == "detected":
                    _, game, depot = event
                    if game and not self.var_game.get().strip():
                        self.var_game.set(game)
                    if depot and not self.var_depot.get().strip():
                        self.var_depot.set(depot)
                    self._append("Jogo encontrado: " + game if game else
                                 "Não encontrei o jogo sozinho: use \"Procurar...\" e escolha a pasta \"Poppy Playtime\".")
                    self._append("Versão dublada encontrada: " + depot if depot else
                                 "Não encontrei a versão dublada (depot de 2024): veja \"Como baixar a versão dublada\".")
                elif event[0] == "finished":
                    _, title, error, message = event
                    self._set_busy(False)
                    if error:
                        self._append("\nERRO: " + error)
                        messagebox.showerror(title, error, parent=self)
                    else:
                        messagebox.showinfo(title, message, parent=self)
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for w in (self.ent_game, self.ent_depot, self.btn_game, self.btn_depot, self.chk_subs, self.chk_ue4ss,
                  self.btn_install, self.btn_uninstall):
            w.configure(state=state)

    def _on_close(self):
        if self.busy:
            messagebox.showinfo(TITLE, "Ainda estou trabalhando. Espere terminar antes de fechar.", parent=self)
            return
        self.destroy()

    def report_callback_exception(self, exc, val, tb):
        text = "".join(traceback.format_exception(exc, val, tb))
        self._append(text)
        messagebox.showerror(TITLE, f"Erro inesperado: {val}", parent=self)

    # ------------------------------------------------------------------ acoes
    def _detect(self):
        def work():
            game = depot = None
            with contextlib.suppress(Exception):
                game = installer.detect_game()
            with contextlib.suppress(Exception):
                depot = installer.detect_depot()
            self.events.put(("detected", game, depot))
        threading.Thread(target=work, daemon=True).start()

    def _browse(self, var, title, pak_rel, missing):
        start = var.get().strip()
        chosen = filedialog.askdirectory(parent=self, title=title, mustexist=True,
                                         initialdir=start if os.path.isdir(start) else None)
        if not chosen:
            return
        chosen = os.path.normpath(chosen)
        var.set(chosen)
        if not installer.resolve_ch2_dir(chosen, pak_rel):
            messagebox.showwarning(TITLE, missing, parent=self)

    def _browse_game(self):
        self._browse(self.var_game, "Escolha a pasta \"Poppy Playtime\" da Steam", installer.STEAM_PAK_REL,
                     "Não encontrei o Chapter 2 nessa pasta. Escolha a pasta \"Poppy Playtime\" "
                     "(dentro de steamapps\\common).")

    def _browse_depot(self):
        self._browse(self.var_depot, "Escolha a pasta \"depot_1817491\"", installer.DEPOT_PAK_REL,
                     "Não encontrei a versão de 2024 nessa pasta. Escolha a pasta \"depot_1817491\" "
                     "(veja \"Como baixar a versão dublada\").")

    def _show_howto(self):
        win = tk.Toplevel(self)
        win.title("Como baixar a versão dublada")
        win.transient(self)
        frame = ttk.Frame(win, padding=10)
        frame.grid(row=0, column=0, sticky="nsew")
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        text = ScrolledText(frame, width=84, height=24, wrap="word")
        text.insert("1.0", HOWTO)
        text.configure(state="disabled")        # so leitura; da para selecionar e copiar (Ctrl+C)
        text.bind("<1>", lambda _e: text.focus_set())
        text.grid(row=0, column=0, sticky="nsew")
        ttk.Button(frame, text="Fechar", command=win.destroy).grid(row=1, column=0, sticky="e", pady=(8, 0))

    def _game_open(self) -> bool:
        if installer.is_game_running():
            messagebox.showerror(TITLE, str(installer.GameRunning()), parent=self)
            return True
        return False

    def _start(self, title, func, done_message):
        """Roda func(log, progress) numa thread; o resultado volta pela fila."""
        self._set_busy(True)
        self.bar["value"] = 0

        def work():
            error = None
            try:
                func(self._log, lambda fraction: self.events.put(("progress", fraction)))
            except installer.InstallError as exc:
                error = str(exc)
            except Exception as exc:
                self._log("info", traceback.format_exc())
                error = f"Erro inesperado: {type(exc).__name__}: {exc}"
            self.events.put(("finished", title, error, done_message))
        threading.Thread(target=work).start()

    def _install(self):
        if self.busy or self._game_open():
            return
        game, depot = self.var_game.get().strip(), self.var_depot.get().strip()
        subtitles, ue4ss = bool(self.var_subs.get()), bool(self.var_ue4ss.get())
        self._append("\n" + "-" * 60 + "\nInstalar")
        self._start("Instalar", lambda log, progress: installer.install(
            game or None, depot or None, subtitles=subtitles, ue4ss=ue4ss, log=log, progress=progress),
            "Instalação concluída.\n\nFalta um passo, uma vez só: na Steam, clique com o botão direito em "
            "Poppy Playtime > Propriedades > Geral > Opções de inicialização e escreva:\n\n"
            f"{installer.CULTURE_OPTION}")

    def _uninstall(self):
        if self.busy or self._game_open():
            return
        if not messagebox.askyesno("Desinstalar", "Remover o mod PT-BR e restaurar os vídeos originais?", parent=self):
            return
        game = self.var_game.get().strip()
        self._append("\n" + "-" * 60 + "\nDesinstalar")
        self._start("Desinstalar", lambda log, progress: installer.uninstall(game or None, log=log, progress=progress),
                    "Desinstalação concluída.\n\nLembre de tirar "
                    f"{installer.CULTURE_OPTION} das opções de inicialização do jogo na Steam.")



def _run_gui() -> int:
    with contextlib.suppress(Exception):       # texto nitido em telas com escala (125%, 150%...)
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    app = App()
    app.mainloop()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--selftest-out")
    ap.add_argument("--selftest-expect")
    ap.add_argument("--selftest-target")
    ap.add_argument("--selftest-action", choices=("install", "uninstall"), default="install")
    ap.add_argument("--selftest-no-subs", action="store_true")
    ap.add_argument("--selftest-ue4ss", action="store_true")
    ap.add_argument("--selftest-ue4ss-zip")
    ap.add_argument("--game")
    ap.add_argument("--depot")
    args, _ = ap.parse_known_args(argv)
    if args.selftest_out:
        return _selftest(args)
    return _run_gui()


if __name__ == "__main__":
    sys.exit(main())
