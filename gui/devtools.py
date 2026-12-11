r"""Ferramentas de desenvolvimento da janela do instalador (gui/app.py). SO PARA QUEM MEXE NO CODIGO.

Este modulo NAO vai no .exe: o gui/app.py nao o importa e o build_exe.ps1 o exclui. O .exe so conhece a
conferencia do pak, sem janela (--selftest-out / --selftest-expect, em gui/app.py).

Tudo aqui trabalha numa PASTA DE TESTE (--selftest-target RAIZ, com a estrutura da pasta do jogo), nunca na
pasta do jogo: instalar ou desinstalar fora dela e barrado.

    python gui\devtools.py --selftest-target RAIZ [opcoes]
        abre a janela em modo de teste: INSTALAR DUBLAGEM / DESINSTALAR trabalham em RAIZ
        [--selftest-no-subs] [--selftest-ue4ss] [--selftest-ue4ss-zip ZIP]   opcoes ja marcadas / zip ja baixado
        [--selftest-auto install|uninstall]   comeca sozinho
        [--selftest-show options|howto|log|confirm]
                                              ja abre as opcoes / o guia / os detalhes / a pergunta do DESINSTALAR
        [--selftest-no-detect]                nao procura as pastas sozinho (usa so --game / --depot)
        [--selftest-no-fx]                    sem piscar e sem o chuvisco da troca de tela
        [--selftest-scale 1.5]                simula a escala do Windows (125 %, 150 %...)
        [--selftest-slow MS]                  cada 1 % da barra espera MS ms (para ver a barra andando)
        [--selftest-keys "900,Down,300,@options,Return"]
                                              faz o que cada tecla faria (numero = espera em ms; @nome = escolhe o
                                              item com esse nome, como o mouse faria)
        [--selftest-pos X,Y | off]            onde a janela abre. "off" = teste escondido: o script se reabre numa
                                              area de trabalho do Windows separada, que nunca aparece (nada surge na
                                              tela nem na barra de tarefas, e o foco de quem usa o PC nao muda), a
                                              janela nem e mostrada, tudo roda por dentro, e o processo se encerra
                                              sozinho (com --selftest-auto, assim que termina)
        [--selftest-walk PASTA]               passe de teste da janela: percorre todas as telas e aciona todos os
                                              itens com mouse e teclado simulados por dentro (nada sai da janela:
                                              instalar, copiar, abrir e fechar viram imitacoes); grava
                                              PASTA\walk.json; codigo de saida 0 = nenhum erro
        [--selftest-timeout S]                com "off": tempo maximo ate o processo se encerrar sozinho (padrao 90 s)
        [--selftest-dock ...]                 aceita por compatibilidade; os detalhes abrem dentro da janela
    python gui\devtools.py --selftest-target RAIZ --selftest-out PASTA --selftest-action install|uninstall
        [--selftest-no-subs] [--selftest-ue4ss] [--selftest-ue4ss-zip ZIP] [--game G] [--depot D]
        sem janela: instala / desinstala em RAIZ e grava PASTA\selftest.log / selftest.json
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from tkinter import filedialog

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app as gui  # noqa: E402  (a janela de verdade; ela nao sabe que este modulo existe)

from patcher import __version__, installer  # noqa: E402

px = gui.px


# ============================================================================= teste escondido
TEST_DESKTOP_ENV = "PTBR_TEST_DESKTOP"


def _private_desktop_run(argv: list, timeout: float) -> int:
    """Teste escondido: roda este mesmo script de novo numa area de trabalho do Windows separada, que nunca
    aparece. Uma janela criada la nao existe na area de trabalho de quem esta usando o PC: nao aparece, nao
    recebe mouse nem teclado e nao tira o foco de ninguem (so mostrar ou criar uma janela do Tk na area de
    trabalho normal ja roubaria o foco, mesmo com a janela invisivel). Devolve o codigo de saida do teste."""
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                    ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                    ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                    ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                    ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                    ("dwThreadId", wintypes.DWORD)]

    user32.CreateDesktopW.restype = wintypes.HANDLE
    user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                                      wintypes.DWORD, ctypes.c_void_p]
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    kernel32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                                        wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
    for func in (kernel32.WaitForSingleObject, kernel32.TerminateProcess, kernel32.GetExitCodeProcess, kernel32.CloseHandle):
        func.argtypes = [wintypes.HANDLE] + ([wintypes.DWORD] if func is kernel32.WaitForSingleObject else
                                             [wintypes.UINT] if func is kernel32.TerminateProcess else
                                             [ctypes.POINTER(wintypes.DWORD)] if func is kernel32.GetExitCodeProcess else [])
    name = f"PTBR_teste_{os.getpid()}"
    desktop = user32.CreateDesktopW(name, None, None, 0, 0x10000000, None)              # GENERIC_ALL
    if not desktop:
        raise OSError("nao consegui criar a area de trabalho separada do teste escondido")
    try:
        program = [sys.executable, os.path.abspath(__file__)]
        command = ctypes.create_unicode_buffer(subprocess.list2cmdline(program + list(argv)))
        startup, info = STARTUPINFOW(), PROCESS_INFORMATION()
        startup.cb, startup.lpDesktop = ctypes.sizeof(startup), "WinSta0\\" + name
        os.environ[TEST_DESKTOP_ENV] = name                 # o filho herda: sabe que ja esta na area separada
        if not kernel32.CreateProcessW(None, command, None, None, False, 0x08000000, None, None,      # CREATE_NO_WINDOW
                                       ctypes.byref(startup), ctypes.byref(info)):
            raise OSError("nao consegui iniciar o teste escondido")
        try:
            if kernel32.WaitForSingleObject(info.hProcess, int(timeout * 1000)) != 0:
                kernel32.TerminateProcess(info.hProcess, 3)                 # passou do tempo maximo
                kernel32.WaitForSingleObject(info.hProcess, 5000)
            code = wintypes.DWORD(3)
            kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
            return int(code.value)
        finally:
            kernel32.CloseHandle(info.hThread)
            kernel32.CloseHandle(info.hProcess)
    finally:
        os.environ.pop(TEST_DESKTOP_ENV, None)
        user32.CloseDesktop(desktop)


def _hard_timeout(seconds: float) -> None:
    """Teste escondido: passado o tempo maximo, o processo se encerra, aconteca o que acontecer."""
    def stop():
        time.sleep(seconds)
        os._exit(3)
    threading.Thread(target=stop, daemon=True).start()


# ============================================================================= pasta de teste
def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _lock_installer(root: str) -> None:
    """Trava: a partir daqui, instalar ou desinstalar so funciona com target_root igual a pasta de teste.
    Um engano neste modulo nunca chega a pasta do jogo."""
    root = _norm(root)
    real = {"install": installer.install, "uninstall": installer.uninstall}

    def guard(name):
        def call(*args, **kw):
            target = kw.get("target_root")
            if not target or _norm(target) != root:
                raise RuntimeError(f"modo de teste: {name} fora da pasta de teste foi barrado")
            return real[name](*args, **kw)
        return call

    installer.install, installer.uninstall = guard("install"), guard("uninstall")


class DevApp(gui.App):
    """A janela do instalador em modo de teste: instala e desinstala so dentro de `target_root`."""

    def __init__(self, options):
        self.dev = options
        self.target_root = os.path.abspath(options.selftest_target)
        self.ue4ss_zip = options.selftest_ue4ss_zip
        self.hidden = options.selftest_pos == "off"
        self.exit_code = 0
        self._auto_exit = bool(options.selftest_auto)       # teste escondido: sai ao terminar
        if self.hidden:
            if not os.environ.get(TEST_DESKTOP_ENV):        # trava: na area de trabalho normal o Tk roubaria o foco
                raise RuntimeError("o teste escondido so roda na area de trabalho separada (use --selftest-pos off)")
            _hard_timeout(float(options.selftest_timeout or 90))
        real_fx = gui.animations_enabled
        if options.selftest_no_fx:
            gui.animations_enabled = lambda: False
        try:
            super().__init__(options)
        finally:
            gui.animations_enabled = real_fx
        if options.selftest_no_subs:
            self.var_subs.set(False)
        if options.selftest_ue4ss:
            self.var_ue4ss.set(True)
        show = options.selftest_show
        self.log_visible = show == "log"
        if show == "options":
            self.after(500, lambda: self._open("options"))
        elif show == "howto":
            self.after(500, lambda: self._open("guide"))
        elif show == "log" and not options.selftest_auto:
            self.after(500, lambda: self._open("log"))
        elif show == "confirm":
            self.after(500, lambda: self._confirm_uninstall(None))       # so mostra a pergunta; a resposta nao e usada

    # ------------------------------------------------------------------ o que muda em relacao a janela de verdade
    def _init_scale(self, forced=None):
        super()._init_scale(self.dev.selftest_scale)

    def _present(self):
        if not self.hidden:                 # no teste escondido a janela nunca e mostrada: fica retirada o tempo todo
            super()._present()

    def _keep_on_screen(self):
        """--selftest-pos X,Y poe a janela num ponto da tela."""
        super()._keep_on_screen()
        pos = self.dev.selftest_pos
        if pos and pos != "off":
            with contextlib.suppress(Exception):
                x, y = (int(v) for v in pos.split(","))
                self.geometry(f"+{x}+{y}")

    def _find_folders(self):
        return (None, None) if self.dev.selftest_no_detect else super()._find_folders()

    def _detected(self, game, depot):
        super()._detected(game, depot)
        dev = self.dev
        auto, dev.selftest_auto = dev.selftest_auto, None   # so na primeira vez
        if auto:
            self.after(900, self._install if auto == "install" else lambda: self._uninstall(confirm=False))
        keys, dev.selftest_keys = dev.selftest_keys, None
        if keys:
            self._run_keys([token.strip() for token in keys.split(",") if token.strip()])
        walk, dev.selftest_walk = dev.selftest_walk, None
        if walk:
            self.after(300, lambda: self._run_walk(walk))

    def _start(self, action, func):
        slow = float(self.dev.selftest_slow or 0) / 1000.0
        if not slow:
            return super()._start(action, func)

        def slowed(log, progress, status):                 # da tempo de ver a barra andar
            last = [0.0]

            def step(fraction):
                progress(fraction)
                time.sleep(slow * 100.0 * max(0.0, min(1.0, fraction - last[0])))
                last[0] = max(last[0], fraction)
            return func(log, step, status)
        return super()._start(action, slowed)

    def _finished(self, action, error, result):
        super()._finished(action, error, result)
        if self.hidden and self._auto_exit:                 # a tela final aparece 450 ms depois de dar certo
            code = 1 if error is not None else 0
            self.after(0 if code else 500, lambda: self._hidden_exit(code))

    # ------------------------------------------------------------------ so do modo de teste
    def _hidden_exit(self, code):
        """Teste escondido com --selftest-auto: terminou, o processo se encerra sozinho (0 = deu certo)."""
        self.exit_code = code
        self.after(600, self.destroy)

    def _run_walk(self, out_dir):
        try:
            self.exit_code = _walk(self, out_dir)
        finally:
            self.destroy()

    def _run_keys(self, tokens):
        """Modo de teste: faz o que cada tecla da lista faria, uma a uma (um numero e uma espera em ms).
        Chama direto a acao da tecla: o Tk descarta teclas simuladas quando a janela nao esta em primeiro plano."""
        actions = {"Up": lambda: self._key_nav(-1), "Left": lambda: self._key_nav(-1),
                   "Down": lambda: self._key_nav(1), "Right": lambda: self._key_nav(1),
                   "Tab": lambda: self._key_nav(1, tab=True), "Return": self._key_ok, "space": self._key_ok,
                   "Escape": self._key_esc}
        while tokens:
            token = tokens.pop(0)
            if token.isdigit():
                self.after(int(token), lambda: self._run_keys(tokens))
                return
            if token.startswith("@"):
                item = self._item(token[1:])
                if item is not None and item.enabled:
                    self._select(item)
            elif token in actions:
                actions[token]()


# ============================================================================= passe de teste
def _walk(app, out_dir: str) -> int:
    """Passe de teste da janela (so com --selftest-target). Passa por todas as telas e aciona todos os itens com
    o mouse (eventos sinteticos no canvas) e com o teclado, clica nas areas vazias e nas bordas, repete tudo no
    meio do chuvisco da troca de tela e com um quadro aberto. O que sai da janela (instalar, copiar, abrir pasta,
    site ou Steam, escolher pasta, fechar) e trocado por imitacoes. Grava walk.json; devolve 0 se nada falhou."""
    c, W, H = app.c, app.W, app.H
    os.makedirs(out_dir, exist_ok=True)
    errors, effects, reached = [], [], {}
    count = {"passos": 0, "cliques": 0, "teclas": 0, "mouse_passando": 0, "trabalhos": 0, "itens_acionados_pelo_mouse": 0}
    ctx, fail, started = [""], [None], time.perf_counter()
    real = (gui.copy_text, gui.open_path, filedialog.askdirectory, installer.install, installer.uninstall)
    paths = (app.var_game.get(), app.var_depot.get())
    screens = ("menu", "options", "guide", "installing", "done", "error", "log")

    def problem(text):
        errors.append(f"[{ctx[0]}] {text}")

    user32 = ctypes.windll.user32
    root_hwnd = user32.GetParent(app.winfo_id()) or app.winfo_id()
    app.tk.eval("set ::ptbr_bells 0; rename bell ::ptbr_real_bell; "
                "proc bell args { incr ::ptbr_bells; error {o som de aviso foi chamado} }")
    real_bell = tk.Misc.bell

    def no_bell(*_args, **_kw):
        app.tk.eval("incr ::ptbr_bells")
        raise AssertionError("bell() foi chamado")

    tk.Misc.bell = no_bell

    def input_ok():
        """O que faria um clique so dar o som de erro do Windows, ou nao chegar ao item."""
        if not user32.IsWindowEnabled(root_hwnd):
            problem("a janela ficou desligada: um clique so faria o som de erro do Windows")
        if app.grab_current() is not None:
            problem("ficou um grab preso")
        if int(app.tk.eval("set ::ptbr_bells")):
            app.tk.eval("set ::ptbr_bells 0")
            problem("a janela tocou o som de aviso")
        if any(isinstance(child, tk.Toplevel) for child in app.winfo_children()):
            problem("ha uma janela extra por cima")
        if app.hidden and user32.IsWindowVisible(root_hwnd):
            problem("a janela do teste escondido foi mostrada")

    def fake_job(*_args, progress=None, status=None, **_kw):
        count["trabalhos"] += 1
        for i in range(1, 5):
            if status:
                status(f"Teste {i}/4…")
            if progress:
                progress(i / 4)
        if fail[0] is not None:
            raise fail[0]
        return {"subtitles": True, "warnings": 0, "ue4ss": False}

    gui.copy_text = lambda _widget, _text: effects.append("copiar")
    gui.open_path = lambda _target: effects.append("abrir") or True
    filedialog.askdirectory = lambda **_kw: effects.append("procurar") or ""
    installer.install = installer.uninstall = fake_job
    app.destroy = lambda: effects.append("fechar")          # SAIR e o X nao fecham a janela durante o passe
    app.report_callback_exception = lambda exc, val, tb: problem(
        "excecao: " + "".join(traceback.format_exception(exc, val, tb))[-900:])

    def pump(ms=0):
        end = time.perf_counter() + ms / 1000.0
        while True:
            app.update()
            if time.perf_counter() >= end:
                return
            time.sleep(0.005)

    def do(what, func=None):
        """Uma acao; depois dela a janela tem de continuar coerente."""
        ctx[0] = what
        count["passos"] += 1
        try:
            if func is not None:
                func()
            app.update()
        except Exception:
            problem("excecao: " + traceback.format_exc()[-900:])
        if any(item is None for item in app.items):
            problem("ha um item vazio na lista")
        if app.sel is not None and app.sel not in app.items:
            problem("o item escolhido nao esta mais na tela")
        if app.screen not in screens:
            problem(f"tela desconhecida: {app.screen!r}")
        input_ok()

    def move(x, y):
        count["mouse_passando"] += 1
        c.event_generate("<Motion>", x=x, y=y)

    def click(x, y):
        count["cliques"] += 1
        c.event_generate("<Motion>", x=x, y=y)
        c.event_generate("<Button-1>", x=x, y=y)
        c.event_generate("<ButtonRelease-1>", x=x, y=y)

    def center(item):
        return (item.hit[0] + item.hit[2]) // 2, (item.hit[1] + item.hit[3]) // 2

    def key(step=None, name=None):
        count["teclas"] += 1
        if name == "ok":
            app._key_ok()
        elif name == "esc":
            app._key_esc()
        elif app.sel is not None and app.sel.kind == "entry":
            app._entry_nav(step)                            # dentro de um campo, as setas sao do proprio campo
        else:
            app._key_nav(step, tab=name == "tab")

    def settle(was_busy=False):
        end = time.perf_counter() + 20
        while ((app.busy and not was_busy) or app.detecting) and time.perf_counter() < end:
            app.update()
            time.sleep(0.01)
        if (app.busy and not was_busy) or app.detecting:
            problem("o trabalho de teste nao terminou")
        pump()

    def reset():
        app._close_modal(None, notify=False)
        app.busy, app._ret, app.log_visible, fail[0] = False, None, False, None
        app.var_subs.set(True)
        app.var_ue4ss.set(False)
        if (app.var_game.get(), app.var_depot.get()) != paths:
            app.var_game.set(paths[0])
            app.var_depot.set(paths[1])
        app._refresh_paths()

    def show(name, glitch, **kw):
        app._show(name, glitch=glitch, **kw)

    def working(glitch, action, details):
        app.busy, app.log_visible, app.status_text = True, details, "Teste 2/4…"
        app._set_progress(0.4, instant=True)
        show("installing", glitch, action=action)

    long_error = installer.InstallError("Falha de teste. " + "Um texto comprido de teste. " * 30)
    scenes = [
        ("menu", lambda g: show("menu", g)),
        ("opcoes", lambda g: (show("menu", False), app._open("options", glitch=g))),
        ("guia", lambda g: (show("menu", False), app._open("guide", glitch=g))),
        ("instalando", lambda g: working(g, "install", False)),
        ("instalando+detalhes", lambda g: working(g, "install", True)),
        ("desinstalando", lambda g: working(g, "uninstall", False)),
        ("concluido", lambda g: show("done", g, action="install", result={"subtitles": True, "warnings": 1, "ue4ss": True})),
        ("concluido-sem-legendas", lambda g: show("done", g, action="install",
                                                  result={"subtitles": False, "warnings": 0, "ue4ss": False})),
        ("apagado", lambda g: show("done", g, action="uninstall", result={"warnings": 0})),
        ("erro", lambda g: show("error", g, action="install", error=long_error, result=None)),
        ("erro-inesperado", lambda g: show("error", g, action="uninstall", error=RuntimeError("falha de teste"), result=None)),
        ("erro-jogo-aberto", lambda g: show("error", g, action="install", error=installer.GameRunning(), result=None)),
        ("erro-lanterna", lambda g: show("error", g, action="install", error=installer.UE4SSFailed("Falha de teste."),
                                         result={"subtitles": True, "warnings": 0, "ue4ss": False})),
        ("detalhes", lambda g: (show("done", False, action="install", result={}), app._open("log", glitch=g))),
        ("pergunta", lambda g: (show("menu", g), app._uninstall())),
        ("aviso-ocupado", lambda g: (working(g, "install", False), app._on_close())),
        ("aviso", lambda g: (show("menu", g), app._notice("AVISO DE TESTE", "Texto de teste do quadro de aviso."))),
    ]
    grid = [(x, y) for y in range(px(6), H, px(64)) for x in range(px(6), W, px(88))]
    edges = [(0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1), (W // 2, 0), (W // 2, H - 1), (0, H // 2), (W - 1, H // 2),
             (-5, -5), (W + 20, H + 20), (-200, H // 2), (W // 2, -200)]

    def open_scene(name, setup, glitch):
        do(f"{name}: abrir" + (" (com chuvisco)" if glitch else ""), lambda: (reset(), setup(glitch)))

    def use_entry(item, how):
        widget = item.widget
        if how == "mouse":
            widget.event_generate("<Button-1>", x=6, y=6)
            widget.event_generate("<ButtonRelease-1>", x=6, y=6)
        else:
            app._select(item)
        widget.event_generate("<FocusIn>")
        app._entry_focus(item.key[len("field_"):])
        widget.insert("end", "x")                           # digitar muda o estado da pasta...
        pump(320)
        widget.delete(len(widget.get()) - 1, "end")         # ...e apagar traz de volta
        pump(320)
        app._entry_nav(1)
        app._entry_nav(-1)

    def walk_modal(label):
        """Com um quadro aberto: nada do que esta por baixo responde, e clicar fora nao o fecha."""
        under = [center(item) for item in app._modal["saved"][0] if item.hit]
        do(f"{label}: quadro, mouse passando", lambda: [move(x, y) for x, y in grid + edges])
        for x, y in under + edges + grid[::5]:
            if app._item_at(x, y) is not None:
                continue
            state = (app.screen, len(effects))
            do(f"{label}: quadro, clique fora em ({x}, {y})", lambda: click(x, y))
            if app._modal is None or (app.screen, len(effects)) != state:
                problem("um clique fora do quadro fez alguma coisa")
                return
        for step in (1, 1, 1, -1, -1, -1):
            do(f"{label}: quadro, setas", lambda: key(step))

    for seq in ("<Up>", "<Down>", "<Left>", "<Right>", "<Tab>", "<Shift-Tab>", "<Return>", "<KP_Enter>", "<space>", "<Escape>"):
        if not app.bind(seq):
            errors.append(f"tecla sem acao: {seq}")
    for seq in ("<Motion>", "<Button-1>"):
        if not c.bind(seq):
            errors.append(f"mouse sem acao: {seq}")

    try:
        for name, setup in scenes:
            open_scene(name, setup, False)
            keys = [item.key for item in app.items if item.enabled]
            # 1) teclado: da a volta inteira nos dois sentidos, com as setas e com o Tab
            for step, tab in [(1, None)] * (len(keys) + 2) + [(-1, None)] * (len(keys) + 2) + [(1, "tab"), (-1, "tab")]:
                do(f"{name}: tecla {'para baixo' if step > 0 else 'para cima'}", lambda: key(step, tab))
                if keys and (app.sel is None or not app.sel.enabled):
                    problem("o teclado deixou a tela sem item escolhido")
            # 2) mouse passando por tudo, 3) cliques nas areas vazias e nas bordas: nada pode acontecer
            open_scene(name, setup, False)
            do(f"{name}: mouse passando", lambda: [move(x, y) for x, y in grid + edges])
            for x, y in grid + edges:
                if app._item_at(x, y) is not None:
                    continue
                state = (app.screen, app._modal is None, len(effects))
                do(f"{name}: clique no vazio em ({x}, {y})", lambda: click(x, y))
                if (app.screen, app._modal is None, len(effects)) != state:
                    problem("um clique no vazio fez alguma coisa")
            if app._modal is not None:
                walk_modal(name)
            # 4) cada item, com o mouse e com o teclado, com a tela parada e no meio do chuvisco
            for glitch in (False, True):
                for item_key in keys:
                    for how in ("mouse", "teclado"):
                        open_scene(name, setup, glitch)
                        item = app._item(item_key)
                        label = f"{name}: {item_key} com o {how}" + (" no meio do chuvisco" if glitch else "")
                        if item is None:
                            ctx[0] = label
                            problem("o item nao existe mais")
                            continue
                        was_busy, before, fired = app.busy, len(effects), []
                        if item.kind == "entry":
                            do(label, lambda: use_entry(item, how))
                        elif how == "mouse":
                            command = item.command
                            if command is None:
                                problem("o item nao tem acao")
                                continue
                            item.command = lambda command=command, fired=fired: (fired.append(1), command())[1]
                            other = next((it for it in app.items if it is not item and it.enabled and it.kind != "entry"), None)
                            if other is not None:
                                app._select(other)          # o mouse tem de tirar a escolha daqui...
                            do(label + " (passar o mouse)", lambda: move(*center(item)))
                            if app.sel is not item:
                                problem("passar o mouse nao escolheu o item")          # ...e trazer para o item
                            do(label, lambda: click(*center(item)))
                            if fired != [1]:
                                problem(f"o clique acionou o item {len(fired)} vez(es), esperava 1")
                            count["itens_acionados_pelo_mouse"] += len(fired)
                        else:
                            do(label, lambda: (app._select(item), key(name="ok")))
                        settle(was_busy)
                        reached[(name, item_key, how, glitch)] = (app.screen, app._modal is not None, effects[before:])
                        if app._modal is not None:
                            walk_modal(label)
                        do(label + ", depois Esc", lambda: key(name="esc"))
                        settle(app.busy)
        # o caminho inteiro com o instalador de imitacao: da certo, da erro conhecido, da erro inesperado
        for name, error, want in (("instalar ate o fim", None, "done"), ("instalar com erro", long_error, "error"),
                                  ("instalar com erro inesperado", RuntimeError("falha de teste"), "error")):
            open_scene("menu", scenes[0][1], False)
            fail[0] = error
            if app.game_ok and app.depot_ok:
                do(name, lambda: click(*center(app._item("install"))))
                settle()
                if app.screen != want:
                    problem(f"esperava a tela {want}, veio {app.screen}")
        # para onde cada item principal tem de levar
        ready = app.game_ok and app.depot_ok
        expected = {("menu", "options"): ("options", False), ("menu", "howto"): ("guide", False),
                    ("menu", "uninstall"): ("menu", True), ("opcoes", "back"): ("menu", False),
                    ("guia", "back"): ("menu", False), ("guia", "again"): ("menu", False),
                    ("detalhes", "back"): ("done", False), ("concluido", "details"): ("log", False),
                    ("concluido", "menu"): ("menu", False), ("erro", "retry"): ("menu", False),
                    ("erro", "details"): ("log", False), ("pergunta", "modal_CANCELAR"): ("menu", False),
                    ("pergunta", "modal_DESINSTALAR"): ("done", False), ("aviso", "modal_ENTENDI"): ("menu", False),
                    ("aviso-ocupado", "modal_ENTENDI"): ("installing", False),
                    ("instalando", "details"): ("installing", False)}
        if ready:
            expected[("menu", "install")] = ("done", False)
        for (name, item_key, how, glitch), got in reached.items():
            want = expected.get((name, item_key))
            if want is not None and got[:2] != want:
                errors.append(f"{name}: {item_key} com o {how}{' no chuvisco' if glitch else ''} levou a {got[:2]}, esperava {want}")
        used = {effect for value in reached.values() for effect in value[2]}
        for effect in ("copiar", "abrir", "procurar", "fechar"):
            if effect not in used:
                errors.append(f"nenhum item chegou a acao '{effect}'")
        missing = [key_ for key_ in expected if not any(k[:2] == key_ for k in reached)]
        if missing:
            errors.append(f"itens esperados que nao apareceram: {missing}")
    except Exception:
        problem("o passe parou: " + traceback.format_exc()[-1200:])
    finally:
        gui.copy_text, gui.open_path, filedialog.askdirectory, installer.install, installer.uninstall = real
        del app.destroy, app.report_callback_exception
        tk.Misc.bell = real_bell
        with contextlib.suppress(Exception):
            app.tk.eval("rename bell {}; rename ::ptbr_real_bell bell")
    summary = {"ok": not errors, "version": __version__, "frozen": bool(getattr(sys, "frozen", False)),
               "escondido": bool(app.hidden), "janela_ligada": bool(user32.IsWindowEnabled(root_hwnd)),
               "segundos": round(time.perf_counter() - started, 1),
               "telas": len(scenes), "itens_acionados": len(reached), **count,
               "efeitos_imitados": {effect: sum(value[2].count(effect) for value in reached.values())
                                    for effect in ("copiar", "abrir", "procurar", "fechar")},
               "erros": errors[:40], "total_de_erros": len(errors)}
    with open(os.path.join(out_dir, "walk.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return 0 if not errors else 1


# ============================================================================= sem janela
def _headless_action(args) -> int:
    """--selftest-out + --selftest-action: instala ou desinstala na pasta de teste, sem abrir a janela."""
    out_dir = os.path.abspath(args.selftest_out)
    os.makedirs(out_dir, exist_ok=True)
    summary: dict = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "ok": False,
                     "action": args.selftest_action}
    with open(os.path.join(out_dir, "selftest.log"), "a", encoding="utf-8") as logf:
        def log(kind, text):
            logf.write(f"[{kind}] {text}\n")
            logf.flush()

        try:
            if args.selftest_action == "uninstall":
                summary["result"] = installer.uninstall(target_root=args.selftest_target, log=log)
            else:
                summary["result"] = installer.install(
                    args.game, args.depot, subtitles=not args.selftest_no_subs, ue4ss=args.selftest_ue4ss,
                    ue4ss_zip=args.selftest_ue4ss_zip, target_root=args.selftest_target, log=log)
            summary["ok"] = True
        except Exception as exc:
            summary["error"] = f"{type(exc).__name__}: {exc}"
            logf.write(traceback.format_exc())
        log("ok" if summary["ok"] else "error", json.dumps(summary, ensure_ascii=False))
    with open(os.path.join(out_dir, "selftest.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, ensure_ascii=False)
    return 0 if summary["ok"] else 1


# ============================================================================= entrada
def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    ap = argparse.ArgumentParser(prog="devtools.py", allow_abbrev=False,
                                 description="Modo de teste da janela do instalador. So no codigo-fonte: nao vai no .exe.")
    ap.add_argument("--selftest-target", required=True, metavar="RAIZ", help="pasta de teste (nunca a pasta do jogo)")
    ap.add_argument("--selftest-out", metavar="PASTA")
    ap.add_argument("--selftest-action", choices=("install", "uninstall"), default="install")
    ap.add_argument("--selftest-no-subs", action="store_true")
    ap.add_argument("--selftest-ue4ss", action="store_true")
    ap.add_argument("--selftest-ue4ss-zip")
    ap.add_argument("--selftest-auto", choices=("install", "uninstall"))
    ap.add_argument("--selftest-show", choices=("options", "howto", "log", "confirm"))
    ap.add_argument("--selftest-dock", choices=("bottom", "right"))
    ap.add_argument("--selftest-scale", type=float)
    ap.add_argument("--selftest-no-detect", action="store_true")
    ap.add_argument("--selftest-no-fx", action="store_true")
    ap.add_argument("--selftest-slow", type=float)
    ap.add_argument("--selftest-keys")
    ap.add_argument("--selftest-pos")
    ap.add_argument("--selftest-timeout", type=float)
    ap.add_argument("--selftest-walk")
    ap.add_argument("--game")
    ap.add_argument("--depot")
    args = ap.parse_args(argv)
    root = _norm(args.selftest_target)
    if not os.path.isdir(root):
        ap.error(f"a pasta de teste nao existe: {args.selftest_target}")
    if "\\steamapps\\" in root + "\\":
        ap.error("a pasta de teste nao pode ficar dentro da Steam (steamapps): use uma copia em outro lugar")
    _lock_installer(root)
    if args.selftest_out:
        return _headless_action(args)
    if args.selftest_pos == "off" and not os.environ.get(TEST_DESKTOP_ENV):
        # teste escondido: reabre este script na area de trabalho separada e espera o resultado
        return _private_desktop_run(argv, float(args.selftest_timeout or 90) + 20)
    with contextlib.suppress(Exception):       # texto nitido em telas com escala (125%, 150%...)
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    with contextlib.suppress(Exception):
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(gui.APP_ID)
    app = DevApp(args)
    app.mainloop()
    return int(app.exit_code)


if __name__ == "__main__":
    sys.exit(main())
