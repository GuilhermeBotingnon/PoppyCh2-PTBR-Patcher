"""Instalador grafico (tkinter) do patcher PT-BR de Poppy Playtime Chapter 2.

    python gui\\app.py                 abre a janela
    PoppyCh2_PTBR_Instalador.exe      o mesmo, empacotado com o PyInstaller (build_exe.ps1)

A janela so coleta as opcoes; o trabalho e o de patcher/installer.py (a mesma logica do
instalar.ps1 / desinstalar.ps1) e roda numa thread, para a janela nunca travar.

O visual usa so o tkinter que ja vem com o Python (nenhuma biblioteca a mais no .exe): tema
escuro, e botoes, cartoes e etiquetas com cantos arredondados desenhados na hora (PhotoImage com
a suavizacao das bordas calculada aqui mesmo).

Opcoes ocultas, para testar (nada disso toca na pasta do jogo):
    --selftest-out PASTA [--game G] [--depot D] [--selftest-expect SHA256]
        sem janela: gera o pak com e sem legendas dentro de PASTA, rele os dois e grava
        selftest.log / selftest.json
    --selftest-out PASTA --selftest-target RAIZ --selftest-action install|uninstall
        [--selftest-no-subs] [--selftest-ue4ss] [--selftest-ue4ss-zip ZIP]
        sem janela: instala / desinstala numa pasta de teste RAIZ (com a estrutura da pasta do jogo)
    --selftest-target RAIZ            (sem --selftest-out)
        abre a janela em modo de teste: Instalar / Desinstalar trabalham em RAIZ, nunca no jogo
        [--selftest-no-subs] [--selftest-ue4ss] [--selftest-ue4ss-zip ZIP]   como acima (opcoes ja marcadas)
        [--selftest-auto install|uninstall]   comeca sozinho
        [--selftest-show howto|log|confirm]   ja abre o guia / os detalhes / a pergunta do Desinstalar
        [--selftest-dock bottom|right]        onde os detalhes abrem
        [--selftest-no-detect]                nao procura as pastas sozinho (usa so --game / --depot)
    --selftest-scale 1.5              simula a escala do Windows (125 %, 150 %...)
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import functools
import json
import math
import os
import queue
import sys
import threading
import tkinter as tk
import traceback
from tkinter import filedialog, ttk
from tkinter import font as tkfont

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# no .exe sem console nao existe stdout/stderr: qualquer print() de biblioteca precisa de um destino
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

from patcher import __version__, installer  # noqa: E402

TITLE = "Poppy Playtime Chapter 2 em PT-BR"
REPO_URL = "https://github.com/GuilhermeBotingnon/PoppyCh2-PTBR-Patcher"
STEAM_CONSOLE_URL = "steam://open/console"
STEAM_RUN_URL = "steam://rungameid/1721470"
APP_ID = "PoppyCh2.PTBR.Instalador"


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


# ============================================================================= tema
BG = "#0f1218"            # fundo da janela
HEADER = "#0b0e13"        # cabecalho e barra de titulo
CARD = "#171c26"
BORDER = "#283040"
INPUT = "#0d1016"
INPUT_BORDER = "#333d4f"
TEXT = "#e9ecf2"
MUTED = "#9aa4b5"
FAINT = "#6c778a"
GREEN = "#1fae68"         # as cores do icone: verde, amarelo e azul-escuro
GREEN_HI = "#2bc57b"
GREEN_LO = "#188f56"
ON_GREEN = "#04140b"
YELLOW = "#ffd23f"
RED = "#f25f6c"
TROUGH = "#242c3a"
DARK = "#0b0e13"          # quadro dos detalhes e dos comandos

CHIP = {  # tipo: (fundo, texto)
    "ok": ("#11301f", "#52dd95"),
    "bad": ("#3a1a21", "#ff8a94"),
    "warn": ("#372d10", "#ffd866"),
    "wait": ("#222a37", MUTED),
}
BUTTON = {  # tipo: cores normal / com o mouse em cima / apertado, texto e borda
    "primary": {"fill": GREEN, "hover": GREEN_HI, "down": GREEN_LO, "fg": ON_GREEN, "edge": None},
    "secondary": {"fill": "#222a37", "hover": "#2c3646", "down": "#1b222d", "fg": TEXT, "edge": "#3a4558"},
    "ghost": {"fill": None, "hover": "#1f2632", "down": "#181e28", "fg": MUTED, "edge": None},
}
DESIGN_W, DESIGN_H = 720, 645        # tamanho da janela principal a 100 %, para saber se cabe na tela

_S = 1.0                  # escala: 1.0 = 96 dpi (100 %)
F: dict[str, tkfont.Font] = {}
_IMAGES: dict[tuple, tk.PhotoImage] = {}


def px(n: float) -> int:
    """Pixels de desenho (a 100 %) -> pixels da tela."""
    return int(round(n * _S))


def _rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


@functools.lru_cache(maxsize=None)
def _corner(r: int, fill: str, outside: str, edge: str, bw: int) -> tuple:
    """As cores (r x r) do canto de cima, a esquerda, de um retangulo arredondado: `fill` por
    dentro, uma borda `edge` de `bw` pixels e `outside` por fora, com a transicao suavizada."""
    fo, fe, ff = _rgb(outside), _rgb(edge), _rgb(fill)
    rows = []
    for y in range(r):
        row = []
        for x in range(r):
            d = math.hypot(r - x - 0.5, r - y - 0.5)
            outer = min(1.0, max(0.0, r - d + 0.5))
            inner = min(1.0, max(0.0, r - bw - d + 0.5)) if bw else outer
            row.append("#%02x%02x%02x" % tuple(
                int(round(o * (1 - outer) + e * (outer - inner) + f * inner)) for o, e, f in zip(fo, fe, ff)))
        rows.append(tuple(row))
    return tuple(rows)


def _block(rows) -> str:
    return " ".join("{" + " ".join(row) + "}" for row in rows)


def _flip(rows, horizontal: bool, vertical: bool):
    if vertical:
        rows = rows[::-1]
    if horizontal:
        rows = [row[::-1] for row in rows]
    return rows


def round_image(w: int, h: int, r: int, fill: str, outside, edge: str | None = None, bw: int = 0,
                cache: bool = True) -> tk.PhotoImage:
    """Imagem w x h de um retangulo arredondado. `outside` e a cor de fundo em volta (ou um par
    (esquerda, direita), para a barra de progresso)."""
    key = (w, h, r, fill, outside, edge, bw)
    if cache and key in _IMAGES:
        return _IMAGES[key]
    w, h = max(1, w), max(1, h)
    r = max(0, min(r, w // 2, h // 2))
    img = tk.PhotoImage(width=w, height=h)
    if edge and bw:
        img.put(edge, to=(0, 0, w, h))
        if w > 2 * bw and h > 2 * bw:
            img.put(fill, to=(bw, bw, w - bw, h - bw))
    else:
        edge, bw = fill, 0
        img.put(fill, to=(0, 0, w, h))
    if r:
        left, right = outside if isinstance(outside, tuple) else (outside, outside)
        for horizontal, vertical in ((False, False), (True, False), (False, True), (True, True)):
            rows = _flip(_corner(r, fill, right if horizontal else left, edge, bw), horizontal, vertical)
            img.put(_block(rows), to=(w - r if horizontal else 0, h - r if vertical else 0))
    if cache:
        _IMAGES[key] = img
    return img


def corner_image(r: int, fill: str, outside: str, edge: str, bw: int, horizontal: bool, vertical: bool) -> tk.PhotoImage:
    key = ("corner", r, fill, outside, edge, bw, horizontal, vertical)
    if key not in _IMAGES:
        img = tk.PhotoImage(width=r, height=r)
        img.put(_block(_flip(_corner(r, fill, outside, edge, bw), horizontal, vertical)), to=(0, 0))
        _IMAGES[key] = img
    return _IMAGES[key]


def gradient_image(w: int, h: int, stops: list[str]) -> tk.PhotoImage:
    """Faixa horizontal que passa pelas cores de `stops`."""
    colors = [_rgb(c) for c in stops]
    row = []
    for x in range(w):
        t = x / max(1, w - 1) * (len(colors) - 1)
        i = min(int(t), len(colors) - 2)
        a, b, k = colors[i], colors[i + 1], t - i
        row.append("#%02x%02x%02x" % tuple(int(round(a[j] + (b[j] - a[j]) * k)) for j in range(3)))
    img = tk.PhotoImage(width=w, height=h)
    img.put("{" + " ".join(row) + "}", to=(0, 0, w, h))
    return img


# ----------------------------------------------------------------------------- Windows
def _work_area(root) -> tuple[int, int, int, int]:
    """(esquerda, topo, direita, base) da area util da tela (sem a barra de tarefas)."""
    with contextlib.suppress(Exception):
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):     # SPI_GETWORKAREA
            return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def dark_titlebar(win) -> None:
    """Barra de titulo escura (Windows 10 20H1+), na cor do cabecalho (Windows 11)."""
    with contextlib.suppress(Exception):
        from ctypes import wintypes
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        ctypes.windll.user32.GetParent.restype = wintypes.HWND
        ctypes.windll.user32.GetParent.argtypes = [wintypes.HWND]
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        on = ctypes.c_int(1)
        if dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4) != 0:       # DWMWA_USE_IMMERSIVE_DARK_MODE
            dwm.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(on), 4)            # o mesmo, antes do 20H1
        r, g, b = _rgb(HEADER)
        caption = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), 4)           # DWMWA_CAPTION_COLOR (Windows 11)
        r, g, b = _rgb(BORDER)
        border = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), 4)            # DWMWA_BORDER_COLOR (Windows 11)


def copy_text(widget, text: str) -> None:
    """Copia para a area de transferencia pelo proprio Windows, para o texto continuar la depois
    que o instalador fechar (com a area de transferencia do Tk ele se perderia)."""
    try:
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
        data = text.encode("utf-16-le") + b"\0\0"
        if not user32.OpenClipboard(None):
            raise OSError("OpenClipboard")
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(0x0002, len(data))                    # GMEM_MOVEABLE
            if not handle:
                raise OSError("GlobalAlloc")
            ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(13, handle):                         # CF_UNICODETEXT
                kernel32.GlobalFree(handle)
                raise OSError("SetClipboardData")
        finally:
            user32.CloseClipboard()
    except Exception:
        widget.clipboard_clear()
        widget.clipboard_append(text)
        widget.update_idletasks()


def open_path(target: str) -> bool:
    """Abre uma pasta no Explorador, ou um endereco (steam://, https://) no programa dele."""
    try:
        os.startfile(target)
        return True
    except OSError:
        return False


# ============================================================================= pecas da janela
def text_label(master, **options) -> tk.Label:
    """Label de texto sem a borda e a folga padrao do Tk, para alinhar com os campos e os botoes."""
    options.setdefault("bg", master.cget("bg"))
    return tk.Label(master, bd=0, padx=0, pady=0, highlightthickness=0, **options)


class Button(tk.Label):
    """Botao de cantos arredondados: um Label com a imagem do fundo e o texto por cima."""

    def __init__(self, master, text, command=None, kind="secondary", height=34, minwidth=0, padx=16, font=None,
                 outside=None):
        self.kind, self.command = kind, command
        self._outside = outside or master.cget("bg")
        self._font = font or F["btn"]
        self._h, self._minw, self._padx = px(height), px(minwidth), px(padx)
        self._enabled, self._hover, self._down, self._focus = True, False, False, False
        super().__init__(master, text=text, compound="center", bd=0, highlightthickness=0, padx=0, pady=0,
                         bg=self._outside, font=self._font, cursor="hand2", takefocus=1)
        self.bind("<Enter>", lambda _e: self._set(hover=True))
        self.bind("<Leave>", lambda _e: self._set(hover=False, down=False))
        self.bind("<ButtonPress-1>", lambda _e: self._set(down=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda _e: self._set(focus=True))
        self.bind("<FocusOut>", lambda _e: self._set(focus=False))
        self.bind("<Return>", lambda _e: self.invoke())
        self.bind("<space>", lambda _e: self.invoke())
        self._render()

    def _set(self, **state):
        for name, value in state.items():
            setattr(self, "_" + name, value)
        self._render()

    def _release(self, _event):
        fire = self._down and self._hover
        self._set(down=False)
        if fire:
            self.invoke()

    def invoke(self):
        if self._enabled and self.command:
            self.command()

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self._render()

    def set_text(self, text: str):
        self.configure(text=text)
        self._render()

    def _render(self):
        look = BUTTON[self.kind]
        base = look["fill"] or self._outside
        fill, fg, edge = base, look["fg"], look["edge"]
        if not self._enabled:
            fill, fg, edge = (self._outside, FAINT, None) if self.kind == "ghost" else ("#1b212b", "#586273", None)
        elif self._down:
            fill = look["down"]
        elif self._hover:
            fill = look["hover"]
            if self.kind == "ghost":
                fg = TEXT
        if self._focus and self._enabled:
            edge = TEXT
        width = max(self._minw, self._font.measure(self.cget("text")) + 2 * self._padx)
        self._image = round_image(width, self._h, px(8), fill, self._outside, edge, px(1) if edge else 0)
        self.configure(image=self._image, fg=fg)


class Chip(tk.Label):
    """Etiqueta em forma de pilula: "✓ Encontrado" / "✕ Não encontrada"."""

    def __init__(self, master, kind="wait", text="", height=22):
        self._outside = master.cget("bg")
        self._h = px(height)
        super().__init__(master, compound="center", bd=0, highlightthickness=0, padx=0, pady=0, bg=self._outside,
                         font=F["small_b"])
        self.set(kind, text)

    def set(self, kind: str, text: str):
        bg, fg = CHIP[kind]
        width = F["small_b"].measure(text) + px(20)
        self._image = round_image(width, self._h, self._h // 2, bg, self._outside)
        self.configure(image=self._image, text=text, fg=fg)


class Dot(tk.Label):
    """Circulo com um numero ou um simbolo: os numeros dos passos e os icones de resultado."""
    LOOK = {  # tipo: (fundo, texto)
        "step": ("#2a3445", TEXT),
        "ok": (GREEN, ON_GREEN),
        "bad": (RED, "#2a070b"),
        "warn": (YELLOW, "#2b2203"),
        "info": ("#2f6fed", "#ffffff"),
    }

    def __init__(self, master, kind="step", text="", size=24, font=None):
        self._outside = master.cget("bg")
        self._size = px(size)
        super().__init__(master, compound="center", bd=0, highlightthickness=0, padx=0, pady=0, bg=self._outside,
                         font=font or F["small_b"])
        self.set(kind, text)

    def set(self, kind: str, text: str):
        bg, fg = self.LOOK[kind]
        self._image = round_image(self._size, self._size, self._size // 2, bg, self._outside)
        self.configure(image=self._image, text=text, fg=fg)


class Card(tk.Frame):
    """Quadro com borda e cantos arredondados; o conteudo vai em `self.body`."""

    def __init__(self, master, bg=CARD, border=BORDER, radius=10, padx=16, pady=12, outside=None):
        self._bg, self._outside, self._r, self._bw = bg, outside or master.cget("bg"), px(radius), max(1, px(1))
        super().__init__(master, bg=bg, bd=0, highlightthickness=self._bw, highlightbackground=border,
                         highlightcolor=border)
        self._corners = []
        for horizontal, vertical in ((False, False), (True, False), (False, True), (True, True)):
            label = tk.Label(self, bd=0, highlightthickness=0, padx=0, pady=0, bg=bg)
            label.place(relx=1.0 if horizontal else 0.0, rely=1.0 if vertical else 0.0,
                        anchor=("s" if vertical else "n") + ("e" if horizontal else "w"), bordermode="outside")
            self._corners.append((label, horizontal, vertical))
        self.body = tk.Frame(self, bg=bg)
        self.body.pack(fill="both", expand=True, padx=px(padx), pady=px(pady))
        self.set_border(border)

    def set_border(self, color: str):
        self.configure(highlightbackground=color, highlightcolor=color)
        for label, horizontal, vertical in self._corners:
            label.configure(image=corner_image(self._r, self._bg, self._outside, color, self._bw, horizontal, vertical))


class Field(Card):
    """Campo de texto escuro (a borda fica verde quando o cursor esta nele)."""

    def __init__(self, master, variable=None, font=None, readonly=False, fg=TEXT, bg=INPUT):
        super().__init__(master, bg=bg, border=INPUT_BORDER, radius=6, padx=10, pady=6)
        self.entry = tk.Entry(self.body, textvariable=variable, bd=0, highlightthickness=0, relief="flat",
                              bg=bg, fg=fg, insertbackground=TEXT, disabledbackground=bg, disabledforeground=FAINT,
                              readonlybackground=bg, selectbackground="#2a5f47", selectforeground=TEXT,
                              font=font or F["ui"])
        self.entry.pack(fill="x")
        if readonly:
            self.entry.configure(state="readonly", cursor="xterm")
        self.entry.bind("<FocusIn>", lambda _e: self.set_border(GREEN))
        self.entry.bind("<FocusOut>", lambda _e: self.set_border(INPUT_BORDER))

    def set_enabled(self, enabled: bool):
        self.entry.configure(state="normal" if enabled else "disabled")


class Check(tk.Frame):
    """Caixa de marcar com titulo e uma explicacao curta na mesma linha."""

    def __init__(self, master, text, variable, description="", locked=False):
        bg = master.cget("bg")
        super().__init__(master, bg=bg)
        self.variable, self.locked, self._enabled, self._hover = variable, locked, True, False
        self._size = px(18)
        self.box = tk.Label(self, compound="center", bd=0, highlightthickness=0, padx=0, pady=0, bg=bg,
                            font=F["glyph"], takefocus=0 if locked else 1)
        self.box.pack(side="left")
        self.title = text_label(self, text=text, font=F["ui_b"], fg=TEXT, bg=bg)
        self.title.pack(side="left", padx=(px(10), 0))
        self.note = text_label(self, text=description, font=F["small"], fg=MUTED, bg=bg)
        self.note.pack(side="left", padx=(px(10), 0))
        for widget in (self, self.box, self.title, self.note):
            widget.bind("<Button-1>", lambda _e: self.toggle())
            widget.bind("<Enter>", lambda _e: self._set_hover(True), add="+")
            widget.bind("<Leave>", lambda _e: self._set_hover(False), add="+")
            if not locked:
                widget.configure(cursor="hand2")
        self.box.bind("<space>", lambda _e: self.toggle())
        self.box.bind("<FocusIn>", lambda _e: self._render(focus=True))
        self.box.bind("<FocusOut>", lambda _e: self._render())
        variable.trace_add("write", lambda *_a: self._render())
        self._render()

    def toggle(self):
        if self._enabled and not self.locked:
            self.variable.set(not self.variable.get())

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        self._render()

    def _set_hover(self, hover: bool):
        self._hover = hover
        self._render()

    def _render(self, focus=False):
        bg = self.cget("bg")
        on = bool(self.variable.get())
        dim = self.locked or not self._enabled
        if on:
            fill, edge, mark = ("#1a7049" if dim else GREEN), None, "✓"
        else:
            fill, edge, mark = INPUT, ("#465166" if self._hover and not dim else INPUT_BORDER), ""
        if focus:
            edge = TEXT
        self._image = round_image(self._size, self._size, px(5), fill, bg, edge, px(1) if edge else 0)
        self.box.configure(image=self._image, text=mark, fg="#a8d8bf" if dim else ON_GREEN)
        self.title.configure(fg=TEXT if self._enabled else MUTED)
        self.note.configure(fg=MUTED if self._enabled else FAINT)


class Progress(tk.Canvas):
    """Barra de progresso arredondada; anda suavemente ate o valor pedido."""

    def __init__(self, master, height=10, on_change=None):
        self._bg = master.cget("bg")
        self._h = px(height)
        self._on_change = on_change          # recebe o valor mostrado (0..1) a cada redesenho
        super().__init__(master, height=self._h, bg=self._bg, bd=0, highlightthickness=0)
        self._value, self._target, self._width, self._job = 0.0, 0.0, 0, None
        self._trough = self._fill = None
        self.bind("<Configure>", self._resized)

    def set(self, fraction: float, instant=False):
        self._target = max(0.0, min(1.0, float(fraction)))
        if instant:
            self._value = self._target
            self._draw()
        elif self._job is None:
            self._job = self.after(16, self._step)

    def _step(self):
        self._job = None
        gap = self._target - self._value
        if abs(gap) < 0.002:
            self._value = self._target
        else:
            self._value += gap * 0.3
            self._job = self.after(16, self._step)
        self._draw()

    def _resized(self, event):
        if event.width != self._width:
            self._width = event.width
            self._trough = round_image(self._width, self._h, self._h // 2, TROUGH, self._bg, cache=False)
            self._draw()

    def _draw(self):
        if self._on_change is not None:
            self._on_change(self._value)
        self.delete("all")
        if not self._width:
            return
        self.create_image(0, 0, anchor="nw", image=self._trough)
        if self._value <= 0:
            return
        width = max(self._h, int(round(self._width * self._value)))
        right = self._bg if width >= self._width else TROUGH
        self._fill = round_image(width, self._h, self._h // 2, GREEN, (self._bg, right), cache=False)
        self.create_image(0, 0, anchor="nw", image=self._fill)


class Tooltip:
    """Dica que aparece quando o mouse para em cima de um controle."""

    def __init__(self, widgets, text: str):
        self.text, self._tip, self._job = text, None, None
        self.widgets = widgets if isinstance(widgets, (list, tuple)) else [widgets]
        for widget in self.widgets:
            widget.bind("<Enter>", self._schedule, add="+")
            widget.bind("<Leave>", self._hide, add="+")
            widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, event):
        self._hide()
        self._job = event.widget.after(450, lambda: self._show(event.widget))

    def _show(self, widget):
        self._job = None
        if self._tip is not None or not widget.winfo_exists():
            return
        tip = self._tip = tk.Toplevel(widget)
        tip.wm_overrideredirect(True)
        tip.configure(bg="#3a4558")
        with contextlib.suppress(tk.TclError):
            tip.attributes("-topmost", True)
        tk.Label(tip, text=self.text, font=F["small"], fg=TEXT, bg="#1c222d", justify="left", wraplength=px(330),
                 bd=0, padx=px(10), pady=px(7)).pack(padx=1, pady=1)
        tip.update_idletasks()
        left, _top, right, bottom = _work_area(widget)
        x = min(widget.winfo_pointerx() + px(14), right - tip.winfo_reqwidth() - px(8))
        y = widget.winfo_pointery() + px(20)
        if y + tip.winfo_reqheight() > bottom - px(8):
            y = widget.winfo_pointery() - tip.winfo_reqheight() - px(12)
        tip.geometry(f"+{max(left, x)}+{y}")

    def _hide(self, _event=None):
        if self._job is not None:
            with contextlib.suppress(Exception):
                self.widgets[0].after_cancel(self._job)
            self._job = None
        if self._tip is not None:
            with contextlib.suppress(tk.TclError):
                self._tip.destroy()
            self._tip = None


class CodeBox(tk.Frame):
    """Um comando em letra de maquina, que da para selecionar, com o botao Copiar."""

    def __init__(self, master, text: str, copy=True):
        bg = master.cget("bg")
        super().__init__(master, bg=bg)
        self.text = text
        if copy:
            self.button = Button(self, "Copiar", self._copy, kind="secondary", height=32, minwidth=96, padx=12)
            self.button.pack(side="right", padx=(px(8), 0))
        self.field = Field(self, font=F["mono"], fg="#bfe8d2", bg=DARK)
        self.field.entry.insert(0, text)
        self.field.entry.configure(state="readonly", cursor="xterm")
        self.field.pack(side="left", fill="x", expand=True)

    def _copy(self):
        copy_text(self, self.text)
        self.button.set_text("Copiado ✓")
        self.after(1500, lambda: self.button.winfo_exists() and self.button.set_text("Copiar"))


class Dialog(tk.Toplevel):
    """Pergunta ou aviso, no mesmo visual da janela. `buttons` = [(texto, tipo, valor), ...]."""

    def __init__(self, parent, title, message, buttons, kind="info", glyph="i"):
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.configure(bg=BG)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        body = tk.Frame(self, bg=BG)
        body.pack(padx=px(22), pady=(px(20), px(16)))
        top = tk.Frame(body, bg=BG)
        top.pack(fill="x")
        Dot(top, kind, glyph, size=34, font=F["h2"]).pack(side="left", anchor="n", padx=(0, px(14)))
        text = tk.Frame(top, bg=BG)
        text.pack(side="left")
        text_label(text, text=title, font=F["h2"], fg=TEXT, bg=BG).pack(anchor="w")
        text_label(text, text=message, font=F["ui"], fg=MUTED, bg=BG, justify="left",
                 wraplength=px(380)).pack(anchor="w", pady=(px(4), 0))
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(px(20), 0))
        for label, style, value in reversed(buttons):
            Button(row, label, lambda v=value: self._done(v), kind=style, minwidth=104).pack(side="right", padx=(px(8), 0))
        self.bind("<Escape>", lambda _e: self._done(None))
        self.protocol("WM_DELETE_WINDOW", lambda: self._done(None))
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        dark_titlebar(self)
        self.deiconify()
        self.grab_set()
        self.focus_set()

    def _done(self, value):
        self.result = value
        with contextlib.suppress(tk.TclError):
            self.grab_release()
        self.destroy()

    @classmethod
    def ask(cls, parent, *args, **kwargs):
        dialog = cls(parent, *args, **kwargs)
        parent.wait_window(dialog)
        return dialog.result


# ============================================================================= textos
HOWTO_INTRO = ("A dublagem vem de uma versão de 2024 do Chapter 2, que a própria Steam entrega para quem tem "
               "o jogo. São cerca de 9 GB.")
HOWTO_STEPS = [
    ("Abra o console da Steam",
     "Com a Steam aberta, aperte Win + R, cole o endereço abaixo e dê Enter (ou clique em “Abrir o console”).",
     STEAM_CONSOLE_URL),
    ("Cole este comando no console e dê Enter", "", installer.DEPOT_COMMAND),
    ("Espere o download terminar",
     "O console não mostra barra de progresso. No fim aparece uma mensagem com a pasta de destino, normalmente:",
     installer.DEFAULT_DEPOT),
    ("Volte para o instalador",
     "Clique em “Já baixei, procurar de novo”. Se a pasta não aparecer sozinha, use Procurar… no passo 1 e "
     "escolha a pasta depot_1817491.", None),
]
HOWTO_NOTE = ("O download é feito pela própria Steam, com a sua conta, e só funciona se a conta tiver o jogo. "
              "Depois de instalar o mod você pode apagar a pasta depot_1817491 para recuperar o espaço.")

TIP_GAME = ("A pasta “Poppy Playtime” da Steam, onde o Chapter 2 está instalado. Normalmente fica em "
            "steamapps\\common. O instalador procura sozinho em todas as bibliotecas da Steam.")
TIP_DEPOT = ("A pasta “depot_1817491”: a versão de 2024 do Chapter 2, que traz a dublagem em português. "
             "Ela é baixada pelo console da Steam (veja “Como baixar a versão dublada”).")
TIP_DUB = ("Sempre instalado: os 82 áudios dublados, os 10 vídeos em português, os menus traduzidos e a fonte "
           "do menu com as letras acentuadas. Nenhum arquivo original do jogo é alterado.")
TIP_SUBS = ("Mostra o texto em português durante as falas, com a fonte VCR do próprio jogo. Para isso o "
            "instalador acrescenta uma linha no Engine.ini do jogo (com backup). Desmarque se preferir jogar "
            "sem legendas.")
TIP_UE4SS = ("Opcional. Baixa o UE4SS v4.0.0 do GitHub oficial (o SHA-256 é conferido) e instala o mod da "
             "lanterna: F liga e desliga a lanterna, F8 limita o FPS e F10 abre o console. Precisa de internet.")
TIP_INSTALL = ("Gera o mod agora, no seu PC, a partir dos seus próprios arquivos do jogo, e instala. "
               "Os vídeos originais ficam guardados num backup.")
TIP_UNINSTALL = ("Remove o mod, devolve os vídeos originais e desfaz o ajuste do Engine.ini. "
                 "Não precisa da versão dublada.")


def explain_error(error: BaseException) -> tuple[str, list[str], bool]:
    """(titulo, o que fazer, mostrar o botao do guia?) para uma falha da instalacao."""
    text = str(error)
    low = text.lower()
    if isinstance(error, installer.GameRunning):
        return ("O jogo está aberto",
                ["Feche o Poppy Playtime. Se ele já parece fechado, confira no Gerenciador de Tarefas "
                 "(Ctrl + Shift + Esc) se não ficou aberto em segundo plano.",
                 "Depois clique em Voltar e tente de novo."], False)
    if isinstance(error, installer.UE4SSFailed):
        return ("A dublagem foi instalada, mas a lanterna não",
                [f"A dublagem já funciona: só falta escrever {installer.CULTURE_OPTION} nas Opções de inicialização "
                 "do jogo na Steam (Propriedades > Geral).",
                 "Para tentar a lanterna de novo, confira a internet e clique em Instalar outra vez.",
                 "Se o antivírus bloqueou o download ou o dwmapi.dll, libere e tente de novo."], False)
    code = (getattr(error, "winerror", None), getattr(error, "errno", None)) if isinstance(error, OSError) else ()
    if 112 in code[:1] or 28 in code[1:] or "winerror 112" in low or "no space" in low or "espaço insuficiente" in low:
        return ("Faltou espaço em disco",
                ["Libere cerca de 1 GB no disco onde o jogo está instalado e tente de novo."], False)
    if (isinstance(error, PermissionError) or "winerror 5" in low or "winerror 32" in low or "permission" in low
            or "acesso negado" in low):
        return ("O Windows bloqueou um arquivo",
                ["Feche o jogo e confira se nenhum programa está usando a pasta dele.",
                 "Se o antivírus bloqueou o instalador, libere-o (é um falso positivo comum) e tente de novo.",
                 "Se o jogo está em “Arquivos de Programas”, feche o instalador e abra de novo com o botão "
                 "direito > Executar como administrador."], False)
    if not isinstance(error, installer.InstallError):
        return ("Aconteceu um erro inesperado",
                ["Clique em Voltar e tente de novo.",
                 "Se o erro continuar, abra os Detalhes, clique em Copiar e peça ajuda na página do projeto."], False)
    if "depot" in low and ("não foi encontrad" in low or "não encontrei" in low):
        return ("Falta a versão dublada",
                ["Baixe a versão dublada pela Steam: o botão “Como baixar a versão dublada” mostra o passo a passo.",
                 "Se você já baixou, clique em Voltar, use Procurar… no passo 1 e escolha a pasta depot_1817491."], True)
    if "pasta do jogo" in low and ("não foi encontrad" in low or "não encontrei" in low):
        return ("Não achei o jogo",
                ["Clique em Voltar, use Procurar… no passo 1 e escolha a pasta “Poppy Playtime” "
                 "(fica dentro de steamapps\\common).",
                 "O Chapter 2 precisa estar instalado pela Steam."], False)
    if "são a mesma" in low:
        return ("As duas pastas são a mesma",
                ["No passo 1, a primeira pasta é a do jogo instalado (Poppy Playtime) e a segunda é a da versão "
                 "dublada (depot_1817491). Corrija e tente de novo."], True)
    if "vídeos em português não encontrados" in low:
        return ("O download da versão dublada parece incompleto",
                ["Rode de novo o comando no console da Steam e espere a mensagem de que terminou.",
                 "Depois clique em Voltar e tente de novo."], True)
    if "geração do mod falhou" in low:
        return ("Não consegui gerar o mod com esses arquivos",
                ["Confira se a versão dublada foi baixada com exatamente o comando do guia "
                 f"({installer.DEPOT_COMMAND}).",
                 "Na Steam, use Propriedades > Arquivos instalados > Verificar integridade no Poppy Playtime "
                 "e tente de novo.",
                 "Se o jogo recebeu uma atualização, pode ser preciso uma versão nova deste instalador."], True)
    return ("Não deu certo desta vez",
            ["Clique em Voltar e tente de novo.",
             "Se o erro continuar, abra os Detalhes, clique em Copiar e peça ajuda na página do projeto."], False)


# ============================================================================= janela
class App(tk.Tk):
    def __init__(self, options=None):
        super().__init__()
        self.withdraw()
        self.options = options or argparse.Namespace()
        self.target_root = getattr(self.options, "selftest_target", None) or None
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.detecting = False
        self.log_visible = False
        self.game_ok = self.depot_ok = False
        self._validate_job = None
        self._toggles: list[Button] = []
        self._howto = None
        self.var_game = tk.StringVar(value=getattr(self.options, "game", None) or "")
        self.var_depot = tk.StringVar(value=getattr(self.options, "depot", None) or "")
        self.var_dub = tk.BooleanVar(value=True)
        self.var_subs = tk.BooleanVar(value=not getattr(self.options, "selftest_no_subs", False))
        self.var_ue4ss = tk.BooleanVar(value=bool(getattr(self.options, "selftest_ue4ss", False)))

        self._init_scale(getattr(self.options, "selftest_scale", None))
        self._init_fonts()
        self.title(TITLE)
        self.configure(bg=BG)
        self._init_icon()
        self._init_style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.resizable(False, False)
        self.update_idletasks()
        self._keep_on_screen(center=True)
        dark_titlebar(self)
        self.deiconify()
        self.after(50, lambda: dark_titlebar(self))

        self.var_game.trace_add("write", self._paths_changed)
        self.var_depot.trace_add("write", self._paths_changed)
        self.after(80, self._poll)
        self._detect()
        show = getattr(self.options, "selftest_show", None)
        if show == "howto":
            self.after(500, self._show_howto)
        elif show == "log":
            self.after(300, lambda: self._toggle_log(True))
        elif show == "confirm":
            self.after(500, self._confirm_uninstall)       # so mostra a pergunta; a resposta nao e usada

    # ------------------------------------------------------------------ preparo
    def _init_scale(self, forced):
        """Escala do Windows (o Tk ja ajusta as fontes); numa tela pequena, encolhe tudo para caber."""
        global _S
        scale = float(forced) if forced else self.winfo_fpixels("1i") / 96.0
        left, top, right, bottom = _work_area(self)
        fit = min(1.0, (bottom - top) / ((DESIGN_H + 40) * scale), (right - left) / ((DESIGN_W + 20) * scale))
        if forced or fit < 1.0:
            scale *= max(fit, 0.7)
            self.tk.call("tk", "scaling", scale * 96.0 / 72.0)
        _S = scale

    def _init_fonts(self):
        base, semi = "Segoe UI", "Segoe UI Semibold"
        F.clear()
        F.update(
            ui=tkfont.Font(family=base, size=10), ui_b=tkfont.Font(family=semi, size=10),
            small=tkfont.Font(family=base, size=9), small_b=tkfont.Font(family=semi, size=9),
            h1=tkfont.Font(family=semi, size=14), h2=tkfont.Font(family=semi, size=11),
            big=tkfont.Font(family=semi, size=18),
            btn=tkfont.Font(family=semi, size=10), btn_big=tkfont.Font(family=semi, size=11),
            mono=tkfont.Font(family="Consolas", size=10), log=tkfont.Font(family="Consolas", size=9),
            glyph=tkfont.Font(family="Segoe UI Symbol", size=9, weight="bold"),
            glyph_big=tkfont.Font(family="Segoe UI Symbol", size=22, weight="bold"),
        )

    def _init_icon(self):
        base = installer.resource_dir()
        with contextlib.suppress(Exception):
            self.iconbitmap(default=str(base / "assets" / "icon.ico"))
        self._logo = None
        want = px(48)
        sizes = [48, 60, 72, 96]
        best = min(sizes, key=lambda s: (abs(s - want), s))
        with contextlib.suppress(Exception):
            self._logo = tk.PhotoImage(file=str(base / "gui" / "img" / f"logo_{best}.png"))

    def _init_style(self):
        style = ttk.Style(self)
        with contextlib.suppress(tk.TclError):
            style.theme_use("clam")
        style.layout("Dark.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("Dark.Vertical.TScrollbar", troughcolor=DARK, background="#2c3545", bordercolor=DARK,
                        lightcolor="#2c3545", darkcolor="#2c3545", gripcount=0, relief="flat", width=px(10),
                        arrowsize=px(10))
        # sem nada para rolar (estado "disabled") a barra some no fundo
        style.map("Dark.Vertical.TScrollbar", background=[("disabled", DARK), ("active", "#3d4759")],
                  lightcolor=[("disabled", DARK)], darkcolor=[("disabled", DARK)], bordercolor=[("disabled", DARK)])

    # ------------------------------------------------------------------ montagem
    def _build(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self._build_header()
        self.content = tk.Frame(self, bg=BG)
        self.content.grid(row=2, column=0, sticky="nsew", padx=px(20), pady=(px(12), px(16)))
        self.view_main = tk.Frame(self.content, bg=BG)
        self.view_main.grid(row=0, column=0, sticky="nsew")
        self.view_result = tk.Frame(self.content, bg=BG)
        self._build_main(self.view_main)
        self._build_log()
        self.update_idletasks()
        # a tela de resultado ocupa o mesmo espaco: a janela nao muda de tamanho ao trocar
        self.content.grid_columnconfigure(0, minsize=self.view_main.winfo_reqwidth())
        self.content.grid_rowconfigure(0, minsize=self.view_main.winfo_reqheight())
        self._refresh_paths()

    def _build_header(self):
        header = tk.Frame(self, bg=HEADER)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        inner = tk.Frame(header, bg=HEADER)
        inner.pack(fill="x", padx=px(20), pady=(px(12), px(14)))
        if self._logo is not None:
            text_label(inner, image=self._logo).pack(side="left", padx=(0, px(14)))
        text = tk.Frame(inner, bg=HEADER)
        text.pack(side="left")
        text_label(text, text=TITLE, font=F["h1"], fg=TEXT, bg=HEADER).pack(anchor="w")
        text_label(text, text="Dublagem, legendas e menus em português  ·  mod de fã, não oficial",
                 font=F["small"], fg=MUTED, bg=HEADER).pack(anchor="w")
        side = tk.Frame(inner, bg=HEADER)
        side.pack(side="right")
        Chip(side, "wait", f"v{__version__}").pack(side="right")
        if self.target_root and not os.environ.get("PTBR_HIDE_TEST_TAG"):
            Chip(side, "warn", "MODO DE TESTE").pack(side="right", padx=(0, px(8)))
        # faixa verde-amarela do icone, de ponta a ponta
        strip = tk.Frame(self, bg=GREEN, height=px(2))
        strip.grid(row=1, column=0, columnspan=2, sticky="ew")
        self._strip = gradient_image(px(DESIGN_W), px(2), [GREEN, YELLOW, GREEN])
        text_label(strip, image=self._strip).place(x=0, y=0)

    def _section(self, parent, number: int, title: str, first=False) -> Dot:
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(0 if first else px(12), px(7)))
        dot = Dot(row, "step", str(number))
        dot.pack(side="left")
        text_label(row, text=title, font=F["h2"], fg=TEXT, bg=BG).pack(side="left", padx=(px(9), 0))
        return dot

    def _path_rows(self, body, row, label, variable, browse, tip):
        head = tk.Frame(body, bg=CARD)
        head.grid(row=row, column=0, columnspan=2, sticky="ew")
        title = text_label(head, text=label, font=F["ui_b"], fg=TEXT, bg=CARD)
        title.pack(side="left")
        chip = Chip(head, "wait", "Procurando…")
        chip.pack(side="right")
        field = Field(body, variable)
        field.grid(row=row + 1, column=0, sticky="ew", pady=(px(5), 0))
        button = Button(body, "Procurar…", browse, kind="secondary", height=32, padx=14)
        button.grid(row=row + 1, column=1, padx=(px(8), 0), pady=(px(5), 0))
        Tooltip([title, field.entry], tip)
        return chip, field, button

    def _build_main(self, view):
        tk.Frame(view, bg=BG, width=px(DESIGN_W - 40), height=0).pack()          # largura fixa do conteudo

        # ---- 1. Pastas
        self.dot_paths = self._section(view, 1, "Pastas", first=True)
        card = Card(view)
        card.pack(fill="x")
        body = card.body
        body.grid_columnconfigure(0, weight=1)
        self.chip_game, self.field_game, self.btn_game = self._path_rows(
            body, 0, "Jogo na Steam", self.var_game, self._browse_game, TIP_GAME)
        tk.Frame(body, bg=CARD, height=px(10)).grid(row=2, column=0)
        self.chip_depot, self.field_depot, self.btn_depot = self._path_rows(
            body, 3, "Versão dublada (depot de 2024)", self.var_depot, self._browse_depot, TIP_DEPOT)
        foot = tk.Frame(body, bg=CARD)
        foot.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(px(12), 0))
        self.btn_howto = Button(foot, "Como baixar a versão dublada", self._show_howto, kind="secondary", height=32,
                                padx=14)
        self.btn_howto.pack(side="right", anchor="n")
        self.lbl_hint = text_label(foot, text="", font=F["small"], fg=MUTED, bg=CARD, justify="left", anchor="nw",
                                 wraplength=px(DESIGN_W - 40 - 32 - 250), height=2)
        self.lbl_hint.pack(side="left", fill="x", expand=True)

        # ---- 2. Opcoes
        self.dot_options = self._section(view, 2, "Opções")
        self.dot_options.set("ok", "✓")
        card = Card(view, pady=12)
        card.pack(fill="x")
        self.chk_dub = Check(card.body, "Dublagem e textos PT-BR", self.var_dub,
                             "vozes, vídeos e menus em português (sempre instalado)", locked=True)
        self.chk_subs = Check(card.body, "Legendas nas falas", self.var_subs,
                              "texto em português durante as falas")
        self.chk_ue4ss = Check(card.body, "Lanterna (UE4SS) — tecla F", self.var_ue4ss,
                               "opcional, baixa o UE4SS do GitHub oficial")
        for check, tip in ((self.chk_dub, TIP_DUB), (self.chk_subs, TIP_SUBS), (self.chk_ue4ss, TIP_UE4SS)):
            check.pack(fill="x", pady=px(4))
            Tooltip([check, check.box, check.title, check.note], tip)

        # ---- 3. Instalar
        self.dot_install = self._section(view, 3, "Instalar")
        card = Card(view)
        card.pack(fill="x")
        body = card.body
        top = tk.Frame(body, bg=CARD)
        top.pack(fill="x")
        self.lbl_percent = text_label(top, text="", font=F["ui_b"], fg=MUTED, bg=CARD)
        self.lbl_percent.pack(side="right")
        self.lbl_status = text_label(top, text="", font=F["ui"], fg=TEXT, bg=CARD, anchor="w")
        self.lbl_status.pack(side="left", fill="x", expand=True)
        self.bar = Progress(body, on_change=lambda value: self.lbl_percent.configure(
            text=f"{int(round(value * 100))}%" if self.busy or value > 0 else ""))
        self.bar.pack(fill="x", pady=(px(8), px(14)))
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x")
        self.btn_install = Button(row, "Instalar", self._install, kind="primary", height=42, minwidth=200,
                                  font=F["btn_big"])
        self.btn_install.pack(side="left")
        self.btn_uninstall = Button(row, "Desinstalar", self._uninstall, kind="secondary", height=42, minwidth=130)
        self.btn_uninstall.pack(side="left", padx=(px(10), 0))
        self._details_button(row).pack(side="right")
        Tooltip(self.btn_install, TIP_INSTALL)
        Tooltip(self.btn_uninstall, TIP_UNINSTALL)

    def _details_button(self, parent) -> Button:
        button = Button(parent, "", self._toggle_log, kind="ghost", height=32, padx=12)
        self._toggles = [b for b in self._toggles if b.winfo_exists()] + [button]
        self._label_toggles()
        return button

    def _label_toggles(self):
        for button in self._toggles:
            if button.winfo_exists():
                button.set_text("Ocultar detalhes  ▴" if self.log_visible else "Detalhes  ▾")

    def _build_log(self):
        self.log_card = Card(self, bg=DARK, padx=4, pady=4)
        body = self.log_card.body
        head = tk.Frame(body, bg=DARK)
        head.pack(fill="x", padx=(px(10), px(4)), pady=(px(4), px(2)))
        text_label(head, text="Detalhes", font=F["small_b"], fg=MUTED, bg=DARK).pack(side="left")
        self.btn_copy_log = Button(head, "Copiar", self._copy_log, kind="ghost", height=26, padx=10, font=F["small_b"])
        self.btn_copy_log.pack(side="right")
        frame = tk.Frame(body, bg=DARK)
        frame.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(frame, orient="vertical", style="Dark.Vertical.TScrollbar")
        scroll.pack(side="right", fill="y", padx=(0, px(2)), pady=px(2))
        self.txt = tk.Text(frame, height=9, width=40, wrap="word", state="disabled", bd=0, highlightthickness=0,
                           bg=DARK, fg="#c5cdd9", insertbackground=TEXT, selectbackground="#2a5f47",
                           selectforeground=TEXT, font=F["log"], padx=px(10), pady=px(4),
                           yscrollcommand=scroll.set, cursor="arrow")
        self.txt.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self.txt.yview)
        self.txt.tag_configure("step", foreground="#52dd95", font=tkfont.Font(family="Consolas", size=9, weight="bold"))
        self.txt.tag_configure("note", foreground="#ffd866")
        self.txt.tag_configure("error", foreground="#ff8a94")
        self.txt.tag_configure("ok", foreground="#52dd95")
        self.txt.bind("<1>", lambda _e: self.txt.focus_set())      # so leitura, mas da para selecionar e copiar

    # ------------------------------------------------------------------ detalhes (log)
    def _toggle_log(self, show=None):
        show = (not self.log_visible) if show is None else bool(show)
        self.log_card.grid_forget()
        self.grid_columnconfigure(1, weight=0)
        if show:
            if self._log_dock() == "bottom":
                self.txt.configure(height=9, width=40)
                self.log_card.grid(row=3, column=0, sticky="nsew", padx=px(20), pady=(0, px(16)))
            else:
                self.txt.configure(height=9, width=60)
                self.log_card.grid(row=2, column=1, sticky="nsew", padx=(0, px(20)), pady=(px(12), px(16)))
        self.log_visible = show
        self._label_toggles()
        self.update_idletasks()
        self._keep_on_screen()
        if show:
            self.txt.see("end")

    def _log_dock(self) -> str:
        """Embaixo, se couber na tela; senao, ao lado."""
        forced = getattr(self.options, "selftest_dock", None)
        if forced:
            return forced
        _left, top, _right, bottom = _work_area(self)
        needed = self.winfo_reqheight() + px(40) + F["log"].metrics("linespace") * 9 + px(70)
        return "bottom" if needed <= bottom - top else "right"

    def _keep_on_screen(self, center=False):
        left, top, right, bottom = _work_area(self)
        width, height = self.winfo_reqwidth(), self.winfo_reqheight() + px(40)        # + barra de titulo
        if center:
            x = left + (right - left - width) // 2
            y = top + max(0, (bottom - top - height) // 2)
        else:
            x = min(self.winfo_x(), right - width - px(8))
            y = min(self.winfo_y(), bottom - height)
        self.geometry(f"+{max(left, x)}+{max(top, y)}")

    def _append(self, text, tag=None):
        self.txt.configure(state="normal")
        self.txt.insert("end", text + "\n", (tag,) if tag else ())
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def _copy_log(self):
        copy_text(self, self.txt.get("1.0", "end-1c"))
        self.btn_copy_log.set_text("Copiado ✓")
        self.after(1500, lambda: self.btn_copy_log.set_text("Copiar"))

    def _log(self, kind, text):
        """Chamado pela thread de trabalho: so enfileira."""
        self.events.put(("log", kind, text))

    # ------------------------------------------------------------------ fila de eventos
    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "log":
                    _, kind, text = event
                    if kind == "step":
                        self._append("\n== " + text, "step")
                    elif kind == "note":
                        self._append("   [aviso] " + text, "note")
                    elif kind == "error":
                        self._append("\nERRO: " + text, "error")
                    elif kind == "ok":
                        self._append("\n" + text, "ok")
                    else:
                        self._append("   " + text if text else "")
                elif event[0] == "progress":
                    self.bar.set(event[1])
                elif event[0] == "status":
                    self.lbl_status.configure(text=event[1], fg=TEXT)
                elif event[0] == "detected":
                    self._detected(event[1], event[2])
                elif event[0] == "finished":
                    self._finished(*event[1:])
        except queue.Empty:
            pass
        self.after(60, self._poll)

    def _set_busy(self, busy):
        self.busy = busy
        for widget in (self.field_game, self.field_depot, self.btn_game, self.btn_depot, self.chk_subs,
                       self.chk_ue4ss, self.btn_install, self.btn_uninstall):
            widget.set_enabled(not busy)

    def _on_close(self):
        if self.busy:
            Dialog.ask(self, "Ainda estou trabalhando", "Espere terminar antes de fechar: interromper agora "
                       "poderia deixar a instalação pela metade.", [("Entendi", "primary", True)], "warn", "!")
            return
        self.destroy()

    def report_callback_exception(self, exc, val, tb):
        self._append("".join(traceback.format_exception(exc, val, tb)), "error")
        with contextlib.suppress(Exception):
            Dialog.ask(self, "Erro inesperado", f"{val}\n\nOs detalhes estão no quadro Detalhes.",
                       [("Fechar", "secondary", True)], "bad", "✕")

    # ------------------------------------------------------------------ pastas
    def _detect(self):
        if self.detecting:
            return
        self.detecting = True
        self._refresh_paths()

        def work():
            game = depot = None
            if not getattr(self.options, "selftest_no_detect", False):
                with contextlib.suppress(Exception):
                    game = installer.detect_game()
                with contextlib.suppress(Exception):
                    depot = installer.detect_depot()
            self.events.put(("detected", game, depot))
        threading.Thread(target=work, daemon=True).start()

    def _detected(self, game, depot):
        self.detecting = False
        if game and not installer.resolve_ch2_dir(self.var_game.get(), installer.STEAM_PAK_REL):
            self.var_game.set(game)
        if depot and not installer.resolve_ch2_dir(self.var_depot.get(), installer.DEPOT_PAK_REL):
            self.var_depot.set(depot)
        self._append("Jogo encontrado: " + game if game else
                     "Não encontrei o jogo sozinho: use \"Procurar…\" e escolha a pasta \"Poppy Playtime\".")
        self._append("Versão dublada encontrada: " + depot if depot else
                     "Não encontrei a versão dublada (depot de 2024): veja \"Como baixar a versão dublada\".")
        if self.target_root:
            self._append(f"MODO DE TESTE: instala e desinstala em {self.target_root}", "note")
        self._refresh_paths()
        auto = getattr(self.options, "selftest_auto", None)
        if auto and self.target_root:
            self.options.selftest_auto = None
            self.after(900, self._install if auto == "install" else lambda: self._uninstall(confirm=False))

    def _paths_changed(self, *_args):
        if self._validate_job is not None:
            self.after_cancel(self._validate_job)
        self._validate_job = self.after(250, self._refresh_paths)

    def _refresh_paths(self):
        """Confere as duas pastas e atualiza as etiquetas, a dica e a frase do passo 3."""
        self._validate_job = None
        game, depot = self.var_game.get().strip(), self.var_depot.get().strip()
        self.game_ok = bool(installer.resolve_ch2_dir(game, installer.STEAM_PAK_REL))
        self.depot_ok = bool(installer.resolve_ch2_dir(depot, installer.DEPOT_PAK_REL))
        searching = self.detecting
        for chip, ok, value, found, missing in (
                (self.chip_game, self.game_ok, game, "✓  Encontrado", "✕  Não encontrado"),
                (self.chip_depot, self.depot_ok, depot, "✓  Encontrada", "✕  Não encontrada")):
            if ok:
                chip.set("ok", found)
            elif searching and not value:
                chip.set("wait", "Procurando…")
            else:
                chip.set("bad", missing if not value else "✕  Pasta incorreta")
        if self.game_ok and self.depot_ok:
            hint, color = "As duas pastas foram encontradas. Pode seguir para o passo 3.", MUTED
        elif searching and not (game and depot):
            hint, color = "Procurando as pastas nas bibliotecas da Steam…", MUTED
        elif not self.game_ok:
            hint, color = (("Não achei o Chapter 2 nessa pasta. Escolha a pasta “Poppy Playtime” "
                            "(dentro de steamapps\\common).") if game else
                           "Não achei o jogo sozinho. Clique em Procurar… e escolha a pasta “Poppy Playtime”."), "#ffb3ba"
        else:
            hint, color = (("Não achei a versão de 2024 nessa pasta. Escolha a pasta “depot_1817491”.") if depot else
                           "Falta a versão dublada: são cerca de 9 GB, baixados pela própria Steam. "
                           "Veja o passo a passo no botão ao lado."), "#ffb3ba"
        self.lbl_hint.configure(text=hint, fg=color)
        both = self.game_ok and self.depot_ok
        self.dot_paths.set("ok", "✓") if both else self.dot_paths.set("step", "1")
        if not self.busy:
            if both:
                status, color = "Tudo pronto. Clique em Instalar.", TEXT
            elif searching:
                status, color = "Procurando as pastas…", MUTED
            elif not self.game_ok:
                status, color = "Falta a pasta do jogo (passo 1).", "#ffd866"
            else:
                status, color = "Falta a versão dublada (passo 1).", "#ffd866"
            self.lbl_status.configure(text=status, fg=color)

    def _browse(self, var, title):
        start = var.get().strip()
        chosen = filedialog.askdirectory(parent=self, title=title, mustexist=True,
                                         initialdir=start if os.path.isdir(start) else None)
        if chosen:
            var.set(os.path.normpath(chosen))
            self._refresh_paths()          # se a pasta nao servir, a etiqueta e a dica ja dizem por que

    def _browse_game(self):
        self._browse(self.var_game, "Escolha a pasta \"Poppy Playtime\" da Steam")

    def _browse_depot(self):
        self._browse(self.var_depot, "Escolha a pasta \"depot_1817491\"")

    # ------------------------------------------------------------------ guia: como baixar
    def _show_howto(self):
        if self._howto is not None and self._howto.winfo_exists():
            self._howto.lift()
            self._howto.focus_set()
            return
        win = self._howto = tk.Toplevel(self)
        win.withdraw()
        win.title("Como baixar a versão dublada")
        win.configure(bg=BG)
        win.transient(self)
        win.resizable(False, False)
        width = px(600)
        body = tk.Frame(win, bg=BG)
        body.pack(padx=px(22), pady=(px(18), px(18)))
        tk.Frame(body, bg=BG, width=width, height=0).pack()
        text_label(body, text="Como baixar a versão dublada", font=F["h1"], fg=TEXT, bg=BG).pack(anchor="w")
        text_label(body, text=HOWTO_INTRO, font=F["ui"], fg=MUTED, bg=BG, justify="left",
                 wraplength=width).pack(anchor="w", pady=(px(4), px(10)))
        for number, (title, text, code) in enumerate(HOWTO_STEPS, 1):
            card = Card(body, padx=14, pady=10)
            card.pack(fill="x", pady=(0, px(8)))
            head = tk.Frame(card.body, bg=CARD)
            head.pack(fill="x")
            Dot(head, "step", str(number), size=22).pack(side="left")
            text_label(head, text=title, font=F["ui_b"], fg=TEXT, bg=CARD).pack(side="left", padx=(px(9), 0))
            if text:
                text_label(card.body, text=text, font=F["small"], fg=MUTED, bg=CARD, justify="left",
                         wraplength=width - px(30)).pack(anchor="w", pady=(px(5), 0))
            if code:
                row = tk.Frame(card.body, bg=CARD)
                row.pack(fill="x", pady=(px(7), 0))
                if code == STEAM_CONSOLE_URL:
                    Button(row, "Abrir o console", lambda: open_path(STEAM_CONSOLE_URL), kind="secondary", height=32,
                           padx=12).pack(side="right", padx=(px(8), 0))
                CodeBox(row, code, copy=code != installer.DEFAULT_DEPOT).pack(side="left", fill="x", expand=True)
        text_label(body, text=HOWTO_NOTE, font=F["small"], fg=FAINT, bg=BG, justify="left",
                 wraplength=width).pack(anchor="w", pady=(px(2), px(12)))
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x")
        Button(row, "Fechar", win.destroy, kind="secondary", height=38, minwidth=110).pack(side="right")
        Button(row, "Já baixei, procurar de novo", lambda: (win.destroy(), self._detect()), kind="primary",
               height=38).pack(side="right", padx=(0, px(10)))
        win.bind("<Escape>", lambda _e: win.destroy())
        win.update_idletasks()
        left, top, right, bottom = _work_area(self)
        x = self.winfo_rootx() + (self.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + px(10)
        x = max(left, min(x, right - win.winfo_reqwidth() - px(8)))
        y = max(top, min(y, bottom - win.winfo_reqheight() - px(48)))
        win.geometry(f"+{x}+{y}")
        dark_titlebar(win)
        win.deiconify()
        win.focus_set()

    # ------------------------------------------------------------------ acoes
    def _start(self, action, func):
        """Roda func(log, progress, status) numa thread; o resultado volta pela fila."""
        self._set_busy(True)
        self.bar.set(0.0, instant=True)
        self.dot_install.set("step", "3")

        def work():
            error = result = None
            try:
                result = func(self._log, lambda fraction: self.events.put(("progress", fraction)),
                              lambda text: self.events.put(("status", text)))
            except installer.InstallError as exc:
                error = exc
            except Exception as exc:
                self._log("info", traceback.format_exc())
                error = exc
            self.events.put(("finished", action, error, result))
        threading.Thread(target=work).start()

    def _install(self):
        if self.busy:
            return
        if not self.target_root and installer.is_game_running():
            self._show_result("install", installer.GameRunning(), None)
            return
        game, depot = self.var_game.get().strip(), self.var_depot.get().strip()
        subtitles, ue4ss = bool(self.var_subs.get()), bool(self.var_ue4ss.get())
        target, ue4ss_zip = self.target_root, getattr(self.options, "selftest_ue4ss_zip", None)
        self._append("\n" + "-" * 60 + "\nInstalar")
        self._start("install", lambda log, progress, status: installer.install(
            game or None, depot or None, subtitles=subtitles, ue4ss=ue4ss, ue4ss_zip=ue4ss_zip if target else None,
            target_root=target, log=log, progress=progress, status=status))

    def _uninstall(self, confirm=True):
        if self.busy:
            return
        if not self.target_root and installer.is_game_running():
            self._show_result("uninstall", installer.GameRunning(), None)
            return
        if confirm and not self._confirm_uninstall():
            return
        game, target = self.var_game.get().strip(), self.target_root
        self._append("\n" + "-" * 60 + "\nDesinstalar")
        self._start("uninstall", lambda log, progress, status: installer.uninstall(
            game or None, target_root=target, log=log, progress=progress, status=status))

    def _confirm_uninstall(self) -> bool:
        return bool(Dialog.ask(self, "Desinstalar o mod?",
                               "O mod PT-BR será removido e os vídeos originais voltam do backup.",
                               [("Cancelar", "secondary", False), ("Desinstalar", "primary", True)], "info", "?"))

    def _finished(self, action, error, result):
        if error is not None:
            self._set_busy(False)
            self._append("\nERRO: " + (str(error) if isinstance(error, installer.InstallError)
                                       else f"Erro inesperado: {type(error).__name__}: {error}"), "error")
            self.lbl_status.configure(text="Não terminou. Veja o que fazer.", fg="#ff8a94")
            self._show_result(action, error, result)
            return
        self.bar.set(1.0)
        if action == "install":
            self.dot_install.set("ok", "✓")

        def done():                 # a barra chega ao fim antes de a tela de resultado aparecer
            self._set_busy(False)
            self._show_result(action, None, result)
        self.after(450, done)

    # ------------------------------------------------------------------ tela de resultado
    def _game_folder(self) -> str | None:
        if self.target_root:
            return self.target_root if os.path.isdir(self.target_root) else None
        resolved = installer.resolve_ch2_dir(self.var_game.get(), installer.STEAM_PAK_REL)
        return installer.root_arg(resolved) if resolved else None

    def _open_game_folder(self):
        folder = self._game_folder()
        if not folder or not open_path(folder):
            Dialog.ask(self, "Não achei a pasta", "A pasta do jogo não está mais no lugar informado no passo 1.",
                       [("Fechar", "secondary", True)], "warn", "!")

    def _play(self):
        if not open_path(STEAM_RUN_URL):
            Dialog.ask(self, "Não consegui abrir a Steam", "Abra a Steam e inicie o Poppy Playtime por lá.",
                       [("Fechar", "secondary", True)], "warn", "!")

    def _show_main(self):
        self.view_result.grid_remove()
        for child in self.view_result.winfo_children():
            child.destroy()
        self.view_main.grid()
        self.bar.set(0.0, instant=True)
        self._refresh_paths()

    def _show_result(self, action, error, result):
        view = self.view_result
        for child in view.winfo_children():
            child.destroy()
        self.view_main.grid_remove()
        view.grid(row=0, column=0, sticky="nsew")
        width = px(DESIGN_W - 40)
        wrap = width - px(34)

        buttons = tk.Frame(view, bg=BG)
        buttons.pack(side="bottom", fill="x")
        top = tk.Frame(view, bg=BG)
        top.pack(side="top", fill="x", pady=(px(14), 0))

        def heading(kind, glyph, title, subtitle, done=()):
            Dot(top, kind, glyph, size=54, font=F["glyph_big"]).pack()
            text_label(top, text=title, font=F["big"], fg=TEXT, bg=BG).pack(pady=(px(8), 0))
            text_label(top, text=subtitle, font=F["ui"], fg=MUTED, bg=BG, justify="center",
                       wraplength=width - px(60)).pack(pady=(px(2), 0))
            if done:
                row = tk.Frame(top, bg=BG)
                row.pack(pady=(px(10), 0))
                for name in done:
                    Chip(row, "ok", "✓  " + name).pack(side="left", padx=px(3))

        def box(title, color=TEXT):
            card = Card(view)
            card.pack(fill="x", pady=(px(14), 0))
            text_label(card.body, text=title, font=F["ui_b"], fg=color, bg=CARD).pack(anchor="w")
            return card.body

        def paragraph(body, text, color=MUTED, top_pad=5):
            text_label(body, text=text, font=F["ui"], fg=color, bg=CARD, justify="left", anchor="w",
                     wraplength=wrap).pack(anchor="w", fill="x", pady=(px(top_pad), 0))

        def bullets(body, lines, color=TEXT, font="ui", gap=6):
            for line in lines:
                row = tk.Frame(body, bg=CARD)
                row.pack(fill="x", pady=(px(gap), 0))
                text_label(row, text="•", font=F["ui_b"], fg=GREEN, bg=CARD).pack(side="left", anchor="n")
                text_label(row, text=line, font=F[font], fg=color, bg=CARD, justify="left", anchor="w",
                           wraplength=wrap - px(18)).pack(side="left", padx=(px(8), 0))

        self._details_button(buttons).pack(side="right")
        if error is None:
            Button(buttons, "Voltar", self._show_main, kind="ghost", height=32, padx=12).pack(side="right")

        if error is None and action == "install":
            result = result or {}
            warnings = int(result.get("warnings", 0))
            done = ["Dublagem", "Vídeos", "Menus"] + (["Legendas"] if result.get("subtitles", True) else []) \
                + (["Lanterna"] if result.get("ue4ss") else [])
            heading("ok", "✓", "Instalação concluída!",
                    "O mod já está no seu jogo." + (" Terminou com um aviso: veja os Detalhes." if warnings else ""),
                    done)
            body = box("Falta um passo (uma vez só)", YELLOW)
            paragraph(body, "Na Steam, clique com o botão direito em Poppy Playtime > Propriedades > Geral > "
                            "Opções de inicialização e escreva:")
            CodeBox(body, installer.CULTURE_OPTION).pack(fill="x", pady=(px(8), 0))
            paragraph(body, "Sem isso os textos ficam em inglês (a dublagem e os vídeos já saem em português).",
                      FAINT, 8)
            notes = ["Os vídeos originais ficaram guardados na pasta PTBR_Backup, dentro da pasta do jogo.",
                     "Para recuperar espaço, você já pode apagar a pasta depot_1817491 (cerca de 9 GB).",
                     "Para desfazer tudo, abra este instalador e clique em Desinstalar."]
            if result.get("ue4ss"):
                notes.insert(0, "Teclas: F = lanterna, F8 = limite de FPS, F10 = console do jogo.")
            bullets(box("Bom saber"), notes, MUTED, "small", 4)
            Button(buttons, "▶  Jogar", self._play, kind="primary", height=42, minwidth=150,
                   font=F["btn_big"]).pack(side="left")
            Button(buttons, "Abrir pasta do jogo", self._open_game_folder, kind="secondary",
                   height=42).pack(side="left", padx=(px(10), 0))
            Button(buttons, "Fechar", self._on_close, kind="secondary", height=42,
                   minwidth=100).pack(side="left", padx=(px(10), 0))
        elif error is None:
            warnings = int((result or {}).get("warnings", 0))
            heading("ok", "✓", "Desinstalação concluída",
                    "O mod foi removido e os vídeos originais voltaram para o lugar."
                    + ("\nTerminou com um aviso: veja os Detalhes." if warnings else ""))
            body = box("Só mais um detalhe", YELLOW)
            paragraph(body, "Na Steam, apague o texto abaixo das Opções de inicialização do jogo "
                            "(botão direito em Poppy Playtime > Propriedades > Geral):")
            CodeBox(body, installer.CULTURE_OPTION, copy=False).pack(fill="x", pady=(px(8), 0))
            Button(buttons, "Fechar", self._on_close, kind="primary", height=42, minwidth=150,
                   font=F["btn_big"]).pack(side="left")
            Button(buttons, "Abrir pasta do jogo", self._open_game_folder, kind="secondary",
                   height=42).pack(side="left", padx=(px(10), 0))
        else:
            title, tips, howto = explain_error(error)
            partial = isinstance(error, installer.UE4SSFailed)
            message = str(error) if isinstance(error, installer.InstallError) else f"{type(error).__name__}: {error}"
            heading("warn" if partial else "bad", "!" if partial else "✕", title,
                    "Nada foi perdido. Veja abaixo o que aconteceu e como resolver." if not partial else
                    "O principal deu certo. Veja abaixo como resolver o que faltou.")
            body = box("O que aconteceu")
            paragraph(body, message if len(message) <= 420 else message[:420] + "… (o texto completo está nos Detalhes)")
            body = box("O que fazer")
            bullets(body, tips)
            Button(buttons, "Voltar e tentar de novo", self._show_main, kind="primary", height=42,
                   font=F["btn_big"]).pack(side="left")
            if howto:
                Button(buttons, "Como baixar a versão dublada", self._show_howto, kind="secondary",
                       height=42).pack(side="left", padx=(px(10), 0))
            else:
                Button(buttons, "Pedir ajuda", lambda: open_path(REPO_URL + "/issues"), kind="secondary",
                       height=42).pack(side="left", padx=(px(10), 0))


def _run_gui(args) -> int:
    with contextlib.suppress(Exception):       # texto nitido em telas com escala (125%, 150%...)
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    with contextlib.suppress(Exception):       # icone proprio na barra de tarefas, mesmo rodando pelo python.exe
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    app = App(args)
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
    ap.add_argument("--selftest-auto", choices=("install", "uninstall"))
    ap.add_argument("--selftest-show", choices=("howto", "log", "confirm"))
    ap.add_argument("--selftest-dock", choices=("bottom", "right"))
    ap.add_argument("--selftest-scale", type=float)
    ap.add_argument("--selftest-no-detect", action="store_true")
    ap.add_argument("--game")
    ap.add_argument("--depot")
    args, _ = ap.parse_known_args(argv)
    if args.selftest_out:
        return _selftest(args)
    return _run_gui(args)


if __name__ == "__main__":
    sys.exit(main())
