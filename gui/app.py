"""Instalador grafico (tkinter) do patcher PT-BR de Poppy Playtime Chapter 2.

    python gui\\app.py                 abre a janela
    PoppyCh2_PTBR_Instalador.exe      o mesmo, empacotado com o PyInstaller (build_exe.ps1)

A janela so coleta as opcoes; o trabalho e o de patcher/installer.py (a mesma logica do
instalar.ps1 / desinstalar.ps1) e roda numa thread, para a janela nunca travar.

O visual e o de uma fita VHS: tela preta com linhas de varredura, letras de videocassete
(fonte VT323, licenca OFL, que vai junto em assets/fonts e e carregada so para este processo),
"REC" piscando, contador de fita e um menu que funciona com o mouse e com o teclado
(setas, Enter, Esc). Tudo e desenhado num Canvas do tkinter que ja vem com o Python: nenhuma
biblioteca a mais no .exe.

Opcao oculta, para conferir o .exe sem abrir a janela (nao toca na pasta do jogo):
    --selftest-out PASTA [--game G] [--depot D] [--selftest-expect SHA256]
        gera o pak com e sem legendas dentro de PASTA, rele os dois e grava selftest.log / selftest.json

As outras opcoes de teste (a janela numa pasta de teste, o passe por todas as telas...) ficam num modulo
de desenvolvimento do repositorio, que nao vai no .exe: veja docs/AVANCADO.md.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import datetime
import json
import os
import queue
import random
import sys
import textwrap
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


# ============================================================================= conferencia do pak (sem janela)
def _selftest(args) -> int:
    """--selftest-out: gera o pak com e sem legendas numa pasta, rele os dois e grava o resultado. Nao instala nada."""
    out_dir = os.path.abspath(args.selftest_out)
    os.makedirs(out_dir, exist_ok=True)
    summary: dict = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "ok": False}
    with open(os.path.join(out_dir, "selftest.log"), "a", encoding="utf-8") as logf:
        def log(kind, text):
            logf.write(f"[{kind}] {text}\n")
            logf.flush()

        try:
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


# ============================================================================= tema: fita VHS
BLACK = "#050505"         # a tela
SCAN = "#0f0f0f"          # linhas de varredura
FIELD = "#0b0b0b"         # fundo dos campos de texto e do quadro dos detalhes
WHITE = "#f2f2f2"         # letras do videocassete
GRAY = "#adadad"          # texto de apoio
MID = "#9a9a9a"           # texto de apoio (rodape, notas, itens desligados): ainda facil de ler
DIM = "#6e6e6e"           # so desenho: molduras, linhas, blocos vazios da barra
FAINT = "#303030"         # molduras e blocos vazios
BAR_SCAN = "#d4d4d4"      # linhas de varredura por cima da faixa branca do item escolhido
RED = "#ff3b3b"           # REC e erros
RED_OFF = "#5c1717"       # o ponto do REC "apagado"
RED_SOFT = "#ff9a9a"      # avisos em texto corrido
GREEN = "#43e08a"         # OK
GHOST_R = "#a31f1f"       # "fantasmas" de cor do titulo (fita desalinhada)
GHOST_B = "#14607a"

DESIGN_W, DESIGN_H = 960, 720          # a tela a 100 % (4:3, como uma TV de tubo)
SIZES = {"title": 100, "h1": 50, "menu": 38, "act": 30, "osd": 30, "body": 22, "small": 20}   # px a 100 %
PITCH = {"h1": 56, "menu": 46, "act": 36, "body": 26, "small": 23}                              # entrelinha
BLOCKS = 32                            # blocos da barra de progresso
TAPE_SECONDS = 2 * 60 * 60             # contador de fita: 100 % = 2:00:00 (uma fita T-120 em SP)
MONTHS = ("JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ")

_S = 1.0                  # escala: 1.0 = 96 dpi (100 %)
F: dict[str, tkfont.Font] = {}
M: dict[str, "Metrics"] = {}


class Metrics:
    """Medidas de uma fonte, em pixels da tela: largura da letra, descida e altura das maiusculas."""
    __slots__ = ("cell", "descent", "cap")

    def __init__(self, cell, descent, cap):
        self.cell, self.descent, self.cap = cell, descent, cap


def px(n: float) -> int:
    """Pixels de desenho (a 100 %) -> pixels da tela."""
    return int(round(n * _S))


def _rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def wrap_text(text: str, font: str, width: int) -> list[str]:
    """Quebra o texto em linhas que cabem em `width` pixels (as fontes sao de largura fixa)."""
    cols = max(8, int(width // max(1, M[font].cell)))
    lines: list[str] = []
    for part in str(text).split("\n"):
        lines.extend(textwrap.wrap(part, cols, break_on_hyphens=False) or [""])
    return lines


# ----------------------------------------------------------------------------- Windows
def load_font() -> bool:
    """Registra a VT323 (assets/fonts, licenca OFL) so para este processo: nada e instalado no Windows."""
    path = installer.resource_dir() / "assets" / "fonts" / "VT323-Regular.ttf"
    with contextlib.suppress(Exception):
        if path.is_file():
            return ctypes.windll.gdi32.AddFontResourceExW(str(path), 0x10, 0) > 0      # FR_PRIVATE
    return False


def animations_enabled() -> bool:
    """Respeita "Mostrar animacoes no Windows" (Configuracoes > Acessibilidade > Efeitos visuais)."""
    with contextlib.suppress(Exception):
        on = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0):   # SPI_GETCLIENTAREAANIMATION
            return bool(on.value)
    return True


def _work_area(root) -> tuple[int, int, int, int]:
    """(esquerda, topo, direita, base) da area util da tela (sem a barra de tarefas)."""
    with contextlib.suppress(Exception):
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):     # SPI_GETWORKAREA
            return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def dark_titlebar(win) -> None:
    """Barra de titulo escura (Windows 10 20H1+), na cor da tela (Windows 11)."""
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
        r, g, b = _rgb(BLACK)
        caption = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), 4)           # DWMWA_CAPTION_COLOR (Windows 11)
        r, g, b = _rgb(FAINT)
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


# ============================================================================= textos
HOWTO_INTRO = ("A dublagem vem de uma versão de 2024 do Chapter 2, que a própria Steam entrega para quem tem "
               "o jogo. São cerca de 9 GB.")
HOWTO_STEPS = [
    ("Abra o console da Steam",
     "Com a Steam aberta, aperte Win + R, cole o endereço abaixo e dê Enter.",
     STEAM_CONSOLE_URL),
    ("Cole este comando no console e dê Enter", "", installer.DEPOT_COMMAND),
    ("Espere o download terminar",
     "O console não mostra barra de progresso. No fim aparece a pasta de destino, normalmente:",
     installer.DEFAULT_DEPOT),
    ("Volte para o instalador",
     "Escolha JÁ BAIXEI, PROCURAR DE NOVO. Se a pasta não aparecer, indique-a em OPÇÕES.", None),
]
HOWTO_NOTE = ("O download é feito pela própria Steam, com a sua conta, e só funciona se a conta tiver o jogo. "
              "Depois de instalar o mod você pode apagar a pasta depot_1817491 para recuperar o espaço.")

TIP_GAME = ("A pasta “Poppy Playtime” da Steam, onde o Chapter 2 está instalado. Normalmente fica em "
            "steamapps\\common. O instalador procura sozinho em todas as bibliotecas da Steam.")
TIP_DEPOT = ("A pasta “depot_1817491”: a versão de 2024 do Chapter 2, que traz a dublagem em português. "
             "Ela é baixada pelo console da Steam (veja COMO BAIXAR A VERSÃO DUBLADA).")
TIP_DUB = ("Sempre instalado: os 82 áudios dublados, os 10 vídeos em português, os menus traduzidos e a fonte "
           "do menu com as letras acentuadas. Nenhum arquivo original do jogo é alterado.")
TIP_SUBS = ("Mostra o texto em português durante as falas, com a fonte VCR do próprio jogo. Para isso o "
            "instalador acrescenta uma linha no Engine.ini do jogo (com backup). Desligue se preferir jogar "
            "sem legendas.")
TIP_UE4SS = ("Opcional. Baixa o UE4SS v4.0.0 do GitHub oficial (o SHA-256 é conferido) e instala o mod da "
             "lanterna: F liga e desliga a lanterna, F8 limita o FPS e F10 abre o console. Precisa de internet.")
TIP_INSTALL = ("Gera o mod agora, no seu PC, a partir dos seus próprios arquivos do jogo, e instala. "
               "Os vídeos originais ficam guardados num backup.")
TIP_UNINSTALL = ("Remove o mod, devolve os vídeos originais e desfaz o ajuste do Engine.ini. "
                 "Não precisa da versão dublada.")
TIP_OPTIONS = "Legendas, lanterna (UE4SS) e as pastas do jogo e da versão dublada."
TIP_HOWTO = "O passo a passo para baixar, pela própria Steam, a versão de 2024 que traz a dublagem (cerca de 9 GB)."
TIP_QUIT = "Fecha o instalador."
TIP_BROWSE_GAME = "Abre uma janela para você escolher a pasta “Poppy Playtime” (fica dentro de steamapps\\common)."
TIP_BROWSE_DEPOT = "Abre uma janela para você escolher a pasta “depot_1817491” da versão dublada."

HINT_MENU = "↑↓ ESCOLHER   ENTER CONFIRMAR"
HINT_SUB = "↑↓ ESCOLHER   ENTER CONFIRMAR   ESC VOLTAR"


def explain_error(error: BaseException) -> tuple[str, list[str], bool]:
    """(titulo, o que fazer, mostrar o atalho do guia?) para uma falha da instalacao."""
    text = str(error)
    low = text.lower()
    if isinstance(error, installer.GameRunning):
        return ("O jogo está aberto",
                ["Feche o Poppy Playtime. Se ele já parece fechado, confira no Gerenciador de Tarefas "
                 "(Ctrl + Shift + Esc) se não ficou aberto em segundo plano.",
                 "Depois escolha VOLTAR E TENTAR DE NOVO."], False)
    if isinstance(error, installer.UE4SSFailed):
        return ("A dublagem foi instalada, mas a lanterna não",
                [f"A dublagem já funciona: só falta escrever {installer.CULTURE_OPTION} nas Opções de inicialização "
                 "do jogo na Steam (Propriedades > Geral).",
                 "Para tentar a lanterna de novo, confira a internet e escolha INSTALAR DUBLAGEM outra vez.",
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
                ["Escolha VOLTAR E TENTAR DE NOVO.",
                 "Se o erro continuar, abra DETALHES, escolha COPIAR e peça ajuda na página do projeto."], False)
    if "depot" in low and ("não foi encontrad" in low or "não encontrei" in low):
        return ("Falta a versão dublada",
                ["Baixe a versão dublada pela Steam: COMO BAIXAR A VERSÃO DUBLADA mostra o passo a passo.",
                 "Se você já baixou, volte ao menu, entre em OPÇÕES, use PROCURAR e escolha a pasta "
                 "depot_1817491."], True)
    if "pasta do jogo" in low and ("não foi encontrad" in low or "não encontrei" in low):
        return ("Não achei o jogo",
                ["Volte ao menu, entre em OPÇÕES, use PROCURAR e escolha a pasta “Poppy Playtime” "
                 "(fica dentro de steamapps\\common).",
                 "O Chapter 2 precisa estar instalado pela Steam."], False)
    if "são a mesma" in low:
        return ("As duas pastas são a mesma",
                ["Em OPÇÕES, a primeira pasta é a do jogo instalado (Poppy Playtime) e a segunda é a da versão "
                 "dublada (depot_1817491). Corrija e tente de novo."], True)
    if "vídeos em português não encontrados" in low:
        return ("O download da versão dublada parece incompleto",
                ["Rode de novo o comando no console da Steam e espere a mensagem de que terminou.",
                 "Depois escolha VOLTAR E TENTAR DE NOVO."], True)
    if "geração do mod falhou" in low:
        return ("Não consegui gerar o mod com esses arquivos",
                ["Confira se a versão dublada foi baixada com exatamente o comando do guia "
                 f"({installer.DEPOT_COMMAND}).",
                 "Na Steam, use Propriedades > Arquivos instalados > Verificar integridade no Poppy Playtime "
                 "e tente de novo.",
                 "Se o jogo recebeu uma atualização, pode ser preciso uma versão nova deste instalador."], True)
    return ("Não deu certo desta vez",
            ["Escolha VOLTAR E TENTAR DE NOVO.",
             "Se o erro continuar, abra DETALHES, escolha COPIAR e peça ajuda na página do projeto."], False)


# ============================================================================= janela
class Item:
    """Um item que da para escolher com o teclado ou com o mouse: "> TEXTO", com a faixa invertida
    quando esta escolhido. `kind`: 'action' (faz algo) ou 'entry' (campo de texto de verdade)."""

    def __init__(self, key, text, command, font, x, yb, help="", kind="action", fill=WHITE):
        self.key, self.text, self.command, self.font, self.x, self.yb = key, text, command, font, x, yb
        self.help, self.kind, self.fill = help, kind, fill
        self.enabled = True
        self.fixed = 0              # largura fixa da faixa (menu); 0 = do tamanho do texto
        self.rect = self.cur = self.txt = None      # ids no canvas
        self.box = (0, 0, 0, 0)     # faixa invertida
        self.hit = None             # area do mouse
        self.widget = self.frame = None             # campo de texto ('entry')
        self.tags = ("scr",)


class App(tk.Tk):
    # Pasta de teste. Aqui e sempre None (instalar e desinstalar trabalham no jogo): so o modulo de
    # desenvolvimento do repositorio, que nao vai no .exe, troca estes dois valores.
    target_root = None
    ue4ss_zip = None            # zip do UE4SS ja baixado (so vale com a pasta de teste)

    def __init__(self, options=None):
        self._vt323 = load_font()
        self.options = options or argparse.Namespace()
        super().__init__()
        self.withdraw()
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.detecting = False
        self.game_ok = self.depot_ok = False
        self.log_visible = False
        self.fx = animations_enabled()
        self._validate_job = None
        self.items: list[Item] = []
        self.sel: Item | None = None
        self.ids: dict = {}
        self.back = None                    # o que o Esc faz na tela atual
        self.screen, self.screen_kw = "", {}
        self._ret = None                    # para onde o VOLTAR de uma subtela leva
        self._modal = None
        self._dialog_open = False           # o "Procurar pasta" do Windows esta aberto
        self._jobs: list = []               # "after" que so valem para a tela atual
        self._blink = True
        self._fx_job, self._fx_dx = None, 0
        self._anim_job = None
        self.progress_value = self.progress_target = 0.0
        self.status_text = ""
        self.var_game = tk.StringVar(value=getattr(self.options, "game", None) or "")
        self.var_depot = tk.StringVar(value=getattr(self.options, "depot", None) or "")
        self.var_subs = tk.BooleanVar(value=True)
        self.var_ue4ss = tk.BooleanVar(value=False)

        self._init_scale()
        self._init_fonts()
        self.title(TITLE)
        self.configure(bg=BLACK)
        with contextlib.suppress(Exception):
            self.iconbitmap(default=str(installer.resource_dir() / "assets" / "icon.ico"))
        self._init_style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.resizable(False, False)
        self._show("menu", glitch=False)
        self.update_idletasks()
        self._present()
        self.c.focus_set()

        self.var_game.trace_add("write", self._paths_changed)
        self.var_depot.trace_add("write", self._paths_changed)
        self._poll_job = self.after(80, self._poll)
        self._tick_job = self.after(500, self._tick)
        self._detect()

    # ------------------------------------------------------------------ preparo
    def _present(self):
        """Poe a janela na tela (ate aqui ela estava retirada, para nao piscar enquanto e montada)."""
        self._keep_on_screen()
        dark_titlebar(self)
        self.deiconify()
        self.after(50, lambda: dark_titlebar(self))

    def _init_scale(self, forced=None):
        """Escala do Windows; numa tela pequena, encolhe tudo para caber."""
        global _S
        scale = float(forced) if forced else self.winfo_fpixels("1i") / 96.0
        left, top, right, bottom = _work_area(self)
        fit = min(1.0, (bottom - top) / ((DESIGN_H + 40) * scale), (right - left) / ((DESIGN_W + 20) * scale))
        if forced or fit < 1.0:
            scale *= max(fit, 0.7)
            self.tk.call("tk", "scaling", scale * 96.0 / 72.0)
        _S = scale
        self.W, self.H = px(DESIGN_W), px(DESIGN_H)

    def _init_fonts(self):
        """VT323 em tamanhos fixos de pixel; sem ela, Consolas (mais larga: entra menor para caber igual)."""
        vt = self._vt323 and "VT323" in tkfont.families(self)
        family, shrink, cap = ("VT323", 1.0, 0.56) if vt else ("Consolas", 0.73, 0.47)
        self.font_family = family
        F.clear()
        M.clear()
        for key, size in SIZES.items():
            font = tkfont.Font(family=family, size=-max(8, int(round(px(size) * shrink))))
            F[key] = font
            M[key] = Metrics(max(1, font.measure("0")), font.metrics("descent"), max(1, int(round(px(size) * cap))))

    def _init_style(self):
        style = ttk.Style(self)
        with contextlib.suppress(tk.TclError):
            style.theme_use("clam")
        style.layout("VHS.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("VHS.Vertical.TScrollbar", troughcolor=FIELD, background=DIM, bordercolor=FIELD,
                        lightcolor=DIM, darkcolor=DIM, gripcount=0, relief="flat", width=px(12), arrowsize=px(12))
        # sem nada para rolar (estado "disabled") a barra some no fundo
        style.map("VHS.Vertical.TScrollbar", background=[("disabled", FIELD), ("active", WHITE)],
                  lightcolor=[("disabled", FIELD), ("active", WHITE)], darkcolor=[("disabled", FIELD), ("active", WHITE)],
                  bordercolor=[("disabled", FIELD)])

    # ------------------------------------------------------------------ montagem
    def _build(self):
        W, H = self.W, self.H
        c = self.c = tk.Canvas(self, width=W, height=H, bg=BLACK, bd=0, highlightthickness=0, takefocus=1)
        c.pack()
        # fundo: linhas de varredura (uma imagem so, desenhada uma vez)
        self._scan_step, line = max(2, px(3)), max(1, px(1))
        self._bg = tk.PhotoImage(width=W, height=H)
        self._bg.put(BLACK, to=(0, 0, W, H))
        for y in range(0, H, self._scan_step):
            self._bg.put(SCAN, to=(0, y, W, y + line))
        c.create_image(0, 0, anchor="nw", image=self._bg, tags=("bg",))
        self._build_osd()
        self._build_log()
        self._build_fields()

        c.bind("<Motion>", self._mouse_move)
        c.bind("<Leave>", lambda _e: c.configure(cursor=""))
        c.bind("<Button-1>", self._mouse_click)
        for seq, step in (("<Up>", -1), ("<Left>", -1), ("<Down>", 1), ("<Right>", 1)):
            self.bind(seq, lambda e, s=step: self._key_nav(s, e))
        self.bind("<Tab>", lambda e: self._key_nav(1, e, tab=True))
        self.bind("<Shift-Tab>", lambda e: self._key_nav(-1, e, tab=True))
        self.bind("<Return>", self._key_ok)
        self.bind("<KP_Enter>", self._key_ok)
        self.bind("<space>", self._key_ok)
        self.bind("<Escape>", self._key_esc)

    def _build_osd(self):
        """As informacoes de videocassete nos quatro cantos; ficam em todas as telas."""
        c, W, H = self.c, self.W, self.H
        m, top, bottom = px(40), px(50), H - px(28)
        cap, cell = M["osd"].cap, M["osd"].cell
        r = max(3, int(cap * 0.46))
        cy = top - cap // 2
        self._rec = c.create_oval(m, cy - r, m + 2 * r, cy + r, fill=RED, outline="", tags=("osd",))
        self.T(m + 2 * r + cell // 2 + px(2), top, "REC", "osd", WHITE, tags=("osd",))
        tri = cap                                           # PLAY e o triangulo (a VT323 nao tem a seta)
        c.create_polygon(W - m - int(tri * 0.85), top - tri, W - m - int(tri * 0.85), top, W - m, top - tri // 2,
                         fill=WHITE, outline="", tags=("osd",))
        self.T(W - m - int(tri * 0.85) - cell // 2 - px(2), top, "PLAY", "osd", WHITE, "e", tags=("osd",))
        self._counter = self.T(m, bottom, "SP 0:00:00", "osd", WHITE, tags=("osd",))
        today = datetime.date.today()
        self.T(W - m, bottom, f"{MONTHS[today.month - 1]} {today.day:02d} {today.year}", "osd", WHITE, "e", tags=("osd",))
        if self.target_root and not os.environ.get("PTBR_HIDE_TEST_TAG"):
            self.tag(W // 2, top, "MODO DE TESTE", "small", center=True, tags=("osd",))

    def _build_log(self):
        """O quadro dos detalhes existe o tempo todo (junta as mensagens desde o comeco); so aparece
        quando uma tela o coloca no canvas."""
        frame = self.log_frame = tk.Frame(self.c, bg=FIELD, bd=0, highlightthickness=max(1, px(1)),
                                          highlightbackground=DIM, highlightcolor=DIM)
        scroll = ttk.Scrollbar(frame, orient="vertical", style="VHS.Vertical.TScrollbar")
        scroll.pack(side="right", fill="y", padx=(0, px(2)), pady=px(2))
        self.txt = tk.Text(frame, height=4, width=20, wrap="word", state="disabled", bd=0, highlightthickness=0,
                           bg=FIELD, fg=GRAY, insertbackground=WHITE, selectbackground=WHITE,
                           selectforeground=BLACK, font=F["small"], padx=px(12), pady=px(6),
                           yscrollcommand=scroll.set, cursor="arrow")
        self.txt.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self.txt.yview)
        self.txt.tag_configure("step", foreground=WHITE)
        self.txt.tag_configure("note", foreground=WHITE)
        self.txt.tag_configure("error", foreground=RED)
        self.txt.tag_configure("ok", foreground=GREEN)
        self.txt.bind("<1>", lambda _e: self.txt.focus_set())      # so leitura, mas da para selecionar e copiar

    def _build_fields(self):
        """Os dois campos de pasta (Entry de verdade: da para digitar, colar e selecionar)."""
        self.fields = {}
        for key, var in (("game", self.var_game), ("depot", self.var_depot)):
            frame = tk.Frame(self.c, bg=FIELD, bd=0, highlightthickness=max(1, px(1)), highlightbackground=DIM,
                             highlightcolor=DIM)
            entry = tk.Entry(frame, textvariable=var, bd=0, highlightthickness=0, relief="flat", bg=FIELD, fg=WHITE,
                             insertbackground=WHITE, insertwidth=max(2, px(2)), selectbackground=WHITE,
                             selectforeground=BLACK, font=F["body"])
            entry.pack(fill="x", padx=px(10), pady=px(4))
            for seq, step in (("<Up>", -1), ("<Down>", 1), ("<Tab>", 1), ("<Shift-Tab>", -1)):
                entry.bind(seq, lambda _e, s=step: self._entry_nav(s))
            entry.bind("<Return>", lambda _e: self._entry_nav(1))
            entry.bind("<KP_Enter>", lambda _e: self._entry_nav(1))
            entry.bind("<Escape>", self._key_esc)
            entry.bind("<FocusIn>", lambda _e, k=key: self._entry_focus(k))
            self.fields[key] = (frame, entry)
        self.update_idletasks()             # para os campos ja saberem a altura que pedem

    # ------------------------------------------------------------------ desenho: pecas
    def T(self, x, yb, text, font="body", fill=WHITE, anchor="w", tags=("scr",)):
        """Texto de uma linha com a linha de base em yb. anchor: w (esquerda), c (centro) ou e (direita)."""
        return self.c.create_text(x, yb + M[font].descent, text=text, font=F[font], fill=fill,
                                  anchor={"w": "sw", "c": "s", "e": "se"}[anchor], tags=tags)

    def para(self, x, yb, text, font="body", fill=GRAY, width=None, tags=("scr",), limit=None, more="…"):
        """Paragrafo quebrado em linhas; devolve a linha de base da linha seguinte. Com `limit`, corta
        o que passar desse numero de linhas e termina com `more`."""
        width = width or (self.W - x - px(60))
        lines = wrap_text(text, font, width)
        if limit and len(lines) > limit:
            cols = max(8, int(width // M[font].cell))
            lines = lines[:limit]
            lines[-1] = lines[-1][:max(0, cols - len(more))].rstrip() + more
        pitch = px(PITCH[font])
        for i, line in enumerate(lines):
            self.T(x, yb + i * pitch, line, font, fill, tags=tags)
        return yb + len(lines) * pitch

    def tag(self, x, yb, text, font="body", bg=WHITE, fg=BLACK, center=False, tags=("scr",)):
        """Etiqueta invertida (letra escura numa faixa clara); devolve o x do fim."""
        cell, cap = M[font].cell, M[font].cap
        width = F[font].measure(text) + 2 * cell
        if center:
            x -= width // 2
        pad = max(2, int(cap * 0.42))
        self.c.create_rectangle(x, yb - cap - pad, x + width, yb + pad, fill=bg, outline="", tags=tags)
        self.T(x + cell, yb, text, font, fg, tags=tags)
        return x + width

    def heading(self, text, yb=None):
        """Titulo da tela, a esquerda, com um fio embaixo; devolve a linha de base do que vem depois."""
        yb = yb or px(116)
        self.T(px(60), yb, text, "h1", WHITE)
        y = yb + px(16)
        self.c.create_line(px(60), y, self.W - px(60), y, fill=DIM, width=max(1, px(2)), tags=("scr",))
        return y

    def action(self, key, x, yb, text, command, font="act", help="", fixed=0, fill=WHITE, tags=("scr",)) -> Item:
        """Cria um item do menu. x = onde fica o ">"; o texto comeca duas letras depois."""
        c = self.c
        item = Item(key, text, command, font, x, yb, help, "action", fill)
        item.fixed = fixed
        item.rect = c.create_rectangle(0, 0, 1, 1, fill=WHITE, outline="", state="hidden", tags=tags)
        item.cur = self.T(x, yb, ">", font, BLACK, tags=tags)
        c.itemconfigure(item.cur, state="hidden")
        item.txt = self.T(x + 2 * M[font].cell, yb, text, font, fill, tags=tags)
        item.tags = tags
        self._measure(item)
        self.items.append(item)
        return item

    def _measure(self, item: Item):
        cell, cap = M[item.font].cell, M[item.font].cap
        width = item.fixed or (2 * cell + F[item.font].measure(item.text))
        pad_x, pad_y = max(3, cell // 2), max(2, int(cap * 0.42))
        item.box = (item.x - pad_x, item.yb - cap - pad_y, item.x + width + pad_x, item.yb + pad_y)
        item.hit = item.box
        self.c.coords(item.rect, *item.box)

    def set_text(self, item: Item, text: str):
        item.text = text
        self.c.itemconfigure(item.txt, text=text)
        self._measure(item)
        if item is self.sel:
            self._paint(item, True)

    def width_of(self, text, font="act") -> int:
        """Largura que um item ocupa (com o lugar do ">")."""
        return 2 * M[font].cell + F[font].measure(text)

    def help_area(self, yb, lines=2):
        """Linhas de ajuda sobre o item escolhido (o lugar das antigas dicas de mouse)."""
        self.ids["help"] = [self.T(self.W // 2, yb + i * px(PITCH["small"]), "", "small", GRAY, "c")
                            for i in range(lines)]

    def hints(self, text):
        """Lembrete das teclas, no rodape. As setas sao desenhadas (a VT323 nao as tem)."""
        c, font = self.c, "small"
        cell, cap = M[font].cell, M[font].cap
        yb = self.H - px(28)
        x0 = (self.W - len(text) * cell) // 2
        run, run_x = "", x0
        for i, ch in enumerate(text + "\0"):
            if ch not in "↑↓\0":
                run += ch
                continue
            if run.strip():
                self.T(run_x, yb, run, font, MID)
            run, run_x = "", x0 + (i + 1) * cell
            if ch == "\0":
                break
            left, mid, right = x0 + i * cell + 1, x0 + i * cell + cell // 2, x0 + (i + 1) * cell - 1
            tip, base = (yb - cap, yb - px(2)) if ch == "↑" else (yb - px(2), yb - cap)
            c.create_polygon(left, base, right, base, mid, tip, fill=MID, outline="", tags=("scr",))

    def noise(self, y0, y1, seed, tags=("scr",), count=26):
        """Faixa de chuvisco de "tracking": tracos claros de tamanhos variados."""
        c, rnd, W = self.c, random.Random(seed), self.W
        for _ in range(count):
            w = px(rnd.choice((6, 10, 16, 28, 44, 70, 120)))
            x = rnd.randint(-w // 2, W)
            y = rnd.randint(y0, max(y0, y1 - px(3)))
            c.create_rectangle(x, y, x + w, y + px(rnd.choice((2, 2, 3))), outline="", tags=tags,
                               fill=rnd.choice((WHITE, WHITE, GRAY, DIM)))

    # ------------------------------------------------------------------ escolha (teclado e mouse)
    def _item(self, key) -> Item | None:
        return next((item for item in self.items if item.key == key), None)

    def _paint(self, item: Item, on: bool):
        c = self.c
        c.delete("barfx")
        if item.kind == "entry":
            item.frame.configure(highlightbackground=WHITE if on else DIM, highlightcolor=WHITE if on else DIM)
            c.itemconfigure(item.cur, state="normal" if on else "hidden")
            return
        c.itemconfigure(item.rect, state="normal" if on else "hidden")
        c.itemconfigure(item.cur, state="normal" if on else "hidden")
        c.itemconfigure(item.txt, fill=BLACK if on else (item.fill if item.enabled else MID))
        if on:                                              # as linhas de varredura tambem passam pela faixa
            x0, y0, x1, y1 = item.box
            step = self._scan_step
            for y in range(y0 + (-y0) % step, y1, step):
                c.create_line(x0, y, x1, y, fill=BAR_SCAN, tags=item.tags + ("barfx",))
            c.tag_raise(item.cur)
            c.tag_raise(item.txt)

    def _select(self, item: Item | None, focus=True):
        if item is self.sel:
            return
        if self.sel is not None:
            self._paint(self.sel, False)
        self.sel = item
        if item is not None:
            self._paint(item, True)
            if focus:
                (item.widget if item.kind == "entry" and item.widget is not None else self.c).focus_set()
        self._update_help()

    def _update_help(self):
        ids = self.ids.get("help")
        if not ids:
            return
        text = self.sel.help if self.sel is not None else ""
        if callable(text):
            text = text()
        color = GRAY
        if isinstance(text, tuple):
            text, color = text
        lines = wrap_text(text, "small", self.W - px(120)) if text else []
        for i, item_id in enumerate(ids):
            self.c.itemconfigure(item_id, text=lines[i] if i < len(lines) else "", fill=color)

    def _focus(self):
        with contextlib.suppress(Exception):
            return self.focus_get()
        return None

    def _ensure_input(self):
        """Rede de seguranca: nada pode deixar a janela sem responder ao mouse (um grab preso, ou a janela
        desligada por um dialogo do Windows que nao a religou). Clicar numa janela desligada so faz o som de
        erro do Windows, sem acionar nada."""
        if self._dialog_open:
            return                                          # com o "Procurar pasta" aberto, quem manda e ele
        with contextlib.suppress(Exception):
            grab = self.grab_current()
            if grab is not None:
                grab.grab_release()
        with contextlib.suppress(Exception):
            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
            if hwnd and not user32.IsWindowEnabled(hwnd):
                user32.EnableWindow(hwnd, True)

    def _move(self, step):
        items = [item for item in self.items if item.enabled]
        if not items:
            return
        if self.sel is not None and self.sel in items:
            self._select(items[(items.index(self.sel) + step) % len(items)])
        else:
            self._select(items[0 if step > 0 else -1])

    def _key_nav(self, step, event=None, tab=False):
        widget = self._focus()
        if isinstance(widget, tk.Text) or (isinstance(widget, tk.Entry) and not tab):
            return None                                     # as setas valem para o texto
        self._move(step)
        return "break"

    def _key_ok(self, _event=None):
        if isinstance(self._focus(), (tk.Entry, tk.Text)):
            return None
        if self.sel is not None and self.sel in self.items and self.sel.enabled and self.sel.command:
            self.sel.command()
        return "break"

    def _key_esc(self, _event=None):
        if self._modal is not None:
            self._close_modal(None)
        elif self.back is not None:
            self.back()
        return "break"

    def _entry_nav(self, step):
        self._refresh_paths()
        self._move(step)
        return "break"

    def _entry_focus(self, key):
        item = self._item("field_" + key)
        if item is not None and item is not self.sel:
            self._select(item, focus=False)

    def _item_at(self, x, y) -> Item | None:
        """O item sob o ponto (x, y) do canvas, ou None (area vazia, borda, item desligado ou sem area de mouse)."""
        for item in list(self.items):
            hit = getattr(item, "hit", None)
            if hit and item.enabled and hit[0] <= x <= hit[2] and hit[1] <= y <= hit[3]:
                return item
        return None

    def _mouse_move(self, event):
        item = self._item_at(event.x, event.y)
        self.c.configure(cursor="hand2" if item is not None else "")
        if item is not None and item is not self.sel and not isinstance(self._focus(), tk.Entry):
            self._select(item)

    def _mouse_click(self, event):
        item = self._item_at(event.x, event.y)
        if item is None:
            return
        self._select(item)
        if item in self.items and item.enabled and item.command:    # a tela pode ter mudado no meio do caminho
            item.command()

    # ------------------------------------------------------------------ telas
    def _later(self, ms, func):
        """after() que vale so para a tela atual (cancelado na troca de tela)."""
        job = self.after(ms, func)
        self._jobs.append(job)
        return job

    def _show(self, name, glitch=True, select=None, **kw):
        c = self.c
        self._close_modal(None, notify=False)
        for job in self._jobs:
            with contextlib.suppress(Exception):
                self.after_cancel(job)
        self._jobs = []
        if self._fx_job is not None:
            self.after_cancel(self._fx_job)
            self._fx_job, self._fx_dx = None, 0
        c.delete("fx")
        c.delete("barfx")
        c.delete("scr")
        self.items, self.sel, self.ids, self.back = [], None, {}, None
        self._ensure_input()
        self.screen, self.screen_kw = name, kw
        default = getattr(self, "_scr_" + name)(**kw)
        c.focus_set()
        self._select(self._item(select) or self._item(default))
        self._update_help()
        self._draw_progress(force=True)
        if glitch and self.fx:
            self._glitch(0)

    def _open(self, name, **kw):
        """Abre uma subtela (opcoes, guia, detalhes); o VOLTAR dela traz de volta para a tela de agora."""
        if self.screen not in ("options", "guide", "log"):
            self._ret = (self.screen, dict(self.screen_kw), self.sel.key if self.sel is not None else None)
        self._show(name, **kw)

    def _back(self):
        ret, self._ret = self._ret, None
        if ret is None:
            self._show_main()
        else:
            self._show(ret[0], select=ret[2], **ret[1])

    def _glitch(self, frame):
        """Troca de tela: a imagem treme por um instante e uma faixa de chuvisco desce."""
        c = self.c
        shifts = (5, -8, 3, 0)
        c.delete("fx")
        if self._fx_dx:
            c.move("scr", -self._fx_dx, 0)
            self._fx_dx = 0
        if frame >= len(shifts):
            self._fx_job = None
            return
        self._fx_dx = px(shifts[frame])
        if self._fx_dx:
            c.move("scr", self._fx_dx, 0)
        y = int(self.H * (frame + 0.6) / len(shifts)) + random.randint(-px(20), px(20))
        self.noise(y, y + px(14), random.random(), tags=("fx",), count=22)
        self._fx_job = self.after(45, lambda: self._glitch(frame + 1))

    def _tick(self):
        """Pisca o ponto do REC e o ">" do item escolhido."""
        if self.fx:
            self._blink = not self._blink
            self.c.itemconfigure(self._rec, fill=RED if self._blink else RED_OFF)
            if self.sel is not None:
                self.c.itemconfigure(self.sel.cur, state="normal" if self._blink else "hidden")
        self._tick_job = self.after(530, self._tick)

    # ---- menu
    def _scr_menu(self):
        p, W = px, self.W
        cx = W // 2
        for dx, color in ((-p(3), GHOST_R), (p(3), GHOST_B), (0, WHITE)):
            self.T(cx + dx, p(196), "CHAPTER 2 · PT-BR", "title", color, "c")
        self.T(cx, p(238), "DUBLAGEM · LEGENDAS · MENUS EM PORTUGUÊS DO BRASIL", "body", GRAY, "c")
        self.T(cx, p(266), f"MOD DE FÃ, NÃO OFICIAL · V{__version__}", "small", MID, "c")
        entries = [
            ("install", "INSTALAR DUBLAGEM", self._install, self._install_help),
            ("uninstall", "DESINSTALAR", self._uninstall, TIP_UNINSTALL),
            ("options", "OPÇÕES", lambda: self._open("options"), TIP_OPTIONS),
            ("howto", "COMO BAIXAR A VERSÃO DUBLADA", lambda: self._open("guide"), TIP_HOWTO),
            ("quit", "SAIR", self._on_close, TIP_QUIT),
        ]
        width = max(self.width_of(text, "menu") for _k, text, _c, _h in entries)
        x0 = cx - width // 2
        for i, (key, text, command, tip) in enumerate(entries):
            self.action(key, x0, p(336) + i * p(PITCH["menu"]), text, command, "menu", tip, fixed=width)
        left, right = x0 + 2 * M["menu"].cell, x0 + width
        for i, (key, label) in enumerate((("game", "JOGO NA STEAM"), ("depot", "VERSÃO DUBLADA (2024)"))):
            yb = p(578) + i * p(PITCH["body"])
            self.T(left, yb, label, "body", GRAY)
            self.ids["dots_" + key] = (self.T(left + F["body"].measure(label), yb, "", "body", FAINT), len(label),
                                       (right - left) // M["body"].cell)
            self.ids["state_" + key] = self.T(right, yb, "", "body", GRAY, "e")
        self.help_area(p(644), 2)
        self.hints(HINT_MENU)
        self.back = lambda: self._select(self._item("quit"))
        self._paint_paths()
        return "install"

    def _install_help(self):
        if self.game_ok and self.depot_ok:
            return TIP_INSTALL
        if self.detecting:
            return "Procurando as pastas nas bibliotecas da Steam…"
        return self._path_hint()

    def _path_state(self, ok, value) -> tuple[str, str]:
        if ok:
            return "OK", GREEN
        if self.detecting and not value:
            return "PROCURANDO…", GRAY
        return ("NÃO ENCONTRADO" if not value else "PASTA INCORRETA"), RED

    def _path_hint(self) -> tuple[str, str]:
        game, depot = self.var_game.get().strip(), self.var_depot.get().strip()
        if self.game_ok and self.depot_ok:
            return "As duas pastas foram encontradas. Tudo pronto: volte ao menu e escolha INSTALAR DUBLAGEM.", GRAY
        if self.detecting and not (game and depot):
            return "Procurando as pastas nas bibliotecas da Steam…", GRAY
        if not self.game_ok:
            return (("Não achei o Chapter 2 nessa pasta. Escolha a pasta “Poppy Playtime” "
                     "(dentro de steamapps\\common).") if game else
                    "Não achei o jogo sozinho. Em OPÇÕES, use PROCURAR e escolha a pasta “Poppy Playtime”."), RED_SOFT
        return (("Não achei a versão de 2024 nessa pasta. Escolha a pasta “depot_1817491”.") if depot else
                "Falta a versão dublada: são cerca de 9 GB, baixados pela própria Steam. "
                "Veja o passo a passo em COMO BAIXAR A VERSÃO DUBLADA."), RED_SOFT

    def _paint_paths(self):
        """Atualiza o que a tela atual mostra sobre as duas pastas."""
        c = self.c
        states = {"game": self._path_state(self.game_ok, self.var_game.get().strip()),
                  "depot": self._path_state(self.depot_ok, self.var_depot.get().strip())}
        for key, (text, color) in states.items():
            if "state_" + key in self.ids:
                c.itemconfigure(self.ids["state_" + key], text=text, fill=color)
            if "dots_" + key in self.ids:                   # pontilhado entre o nome e o estado (menu)
                item_id, used, total = self.ids["dots_" + key]
                c.itemconfigure(item_id, text=" " + "." * max(0, total - used - len(text) - 2))
        if "hint" in self.ids:
            text, color = self._path_hint()
            lines = wrap_text(text, "small", self.ids["hint_width"])
            for i, item_id in enumerate(self.ids["hint"]):
                c.itemconfigure(item_id, text=lines[i] if i < len(lines) else "", fill=color)
        self._update_help()

    # ---- opcoes
    def _scr_options(self):
        p, c, W = px, self.c, self.W
        self.heading("OPÇÕES")
        x, cell = p(60), M["act"].cell
        tx, right = x + 2 * cell, W - p(60)
        yb = p(178)
        self.T(tx, yb, "[X] DUBLAGEM E TEXTOS PT-BR", "act", MID)
        self.T(right, yb, "SEMPRE LIGADA", "small", GRAY, "e")
        for i, (key, label, var, tip) in enumerate((("subs", "LEGENDAS NAS FALAS", self.var_subs, TIP_SUBS),
                                                    ("ue4ss", "LANTERNA (UE4SS) — TECLA F", self.var_ue4ss, TIP_UE4SS))):
            item = self.action(key, x, yb + (i + 1) * p(38), "", None, "act", tip)
            item.command = lambda it=item, v=var, lb=label: (v.set(not v.get()), self._paint_toggle(it, v, lb))
            self._paint_toggle(item, var, label)
        browse_w = self.width_of("PROCURAR")
        field_w = right - tx - browse_w - p(22)
        for i, (key, label, tip, browse, browse_tip) in enumerate((
                ("game", "JOGO NA STEAM", TIP_GAME, self._browse_game, TIP_BROWSE_GAME),
                ("depot", "VERSÃO DUBLADA (DEPOT DE 2024)", TIP_DEPOT, self._browse_depot, TIP_BROWSE_DEPOT))):
            yb = p(322) + i * p(92)
            frame, entry = self.fields[key]
            self.T(tx, yb, label, "body", GRAY)
            self.ids["state_" + key] = self.T(right, yb, "", "body", GRAY, "e")
            top = yb + p(12)
            c.create_window(tx, top, anchor="nw", window=frame, width=field_w, tags=("scr", "win"))
            base = top + frame.winfo_reqheight() // 2 + M["act"].cap // 2
            item = Item("field_" + key, "", None, "act", x, base, tip, "entry")
            item.widget, item.frame, item.tags = entry, frame, ("scr",)
            item.cur = self.T(x, base, ">", "act", WHITE)
            c.itemconfigure(item.cur, state="hidden")
            frame.configure(highlightbackground=DIM, highlightcolor=DIM)
            self.items.append(item)
            self.action("browse_" + key, right - browse_w, base, "PROCURAR", browse, "act", browse_tip)
        self.ids["hint_width"] = right - tx
        self.ids["hint"] = [self.T(tx, p(500) + i * p(PITCH["small"]), "", "small", GRAY) for i in range(2)]
        self.action("back", x, p(576), "VOLTAR", self._back, "act", "Volta para o menu.")
        self.help_area(p(622), 3)
        self.hints(HINT_SUB)
        self.back = self._back
        self._paint_paths()
        return "subs"

    def _paint_toggle(self, item, var, label):
        self.set_text(item, ("[X] " if var.get() else "[ ] ") + label)

    # ---- guia: como baixar
    def _scr_guide(self):
        p, c, W = px, self.c, self.W
        x, right = p(60), W - p(60)
        cell = M["act"].cell
        tx = x + 4 * cell
        y = self.heading("COMO BAIXAR A VERSÃO DUBLADA", p(110)) + p(32)
        y = self.para(x, y, HOWTO_INTRO, "body", GRAY, right - x)
        for number, (title, text, code) in enumerate(HOWTO_STEPS, 1):
            y += p(14)
            self.tag(x, y, str(number), "act")
            self.T(tx, y, title.upper(), "act", WHITE)
            y += p(30)
            if text:
                y = self.para(tx, y, text, "body", GRAY, right - tx)
            if code == installer.DEFAULT_DEPOT:
                self.T(tx, y, code, "body", WHITE)
                y += p(PITCH["body"])
            elif code:
                y += p(8)
                width = F["act"].measure(code) + 2 * cell
                top, bottom = y - M["act"].cap - p(9), y + p(9)
                c.create_rectangle(tx, top, tx + width, bottom, fill=FIELD, outline=DIM, width=max(1, p(1)),
                                   tags=("scr",))
                self.T(tx + cell, y, code, "act", WHITE)
                ax = tx + width + p(20)
                item = self.action(f"copy{number}", ax, y, "COPIAR", None, "act")
                item.command = lambda it=item, value=code: self._copy(it, value)
                if code == STEAM_CONSOLE_URL:
                    self.action("console", ax + self.width_of("COPIADO") + p(16), y, "ABRIR CONSOLE",
                                lambda: open_path(STEAM_CONSOLE_URL), "act")
                y += p(34)
        self.para(x, y + p(12), HOWTO_NOTE, "small", MID, right - x)
        yb = self.H - p(72)
        self.action("again", x, yb, "JÁ BAIXEI, PROCURAR DE NOVO", self._search_again, "act")
        self.action("back", x + self.width_of("JÁ BAIXEI, PROCURAR DE NOVO") + p(28), yb, "VOLTAR", self._back, "act")
        self.hints(HINT_SUB)
        self.back = self._back
        return "copy1"

    def _copy(self, item: Item, value: str):
        copy_text(self, value)
        self.set_text(item, "COPIADO")
        self._later(1500, lambda: self.set_text(item, "COPIAR"))

    def _search_again(self):
        self._ret = None
        self._show("menu")
        self._detect()

    # ---- instalando
    def _scr_installing(self, action):
        p, c, W = px, self.c, self.W
        cx = W // 2
        dy = 0 if self.log_visible else p(84)               # com os detalhes fechados, o conjunto fica no meio
        self.T(cx, dy + p(168), "INSTALANDO" if action == "install" else "DESINSTALANDO", "h1", WHITE, "c")
        self.ids["status"] = self.T(cx, dy + p(236), "", "act", WHITE, "c")
        bw, gap, bh = p(16), p(4), p(30)
        total = BLOCKS * (bw + gap) - gap
        pct = 5 * M["act"].cell
        x0, top = cx - (total + pct) // 2, dy + p(268)
        self.ids["blocks"] = [c.create_rectangle(x0 + i * (bw + gap), top, x0 + i * (bw + gap) + bw, top + bh,
                                                 fill=DIM, outline="", stipple="gray25", tags=("scr",))
                              for i in range(BLOCKS)]
        self.ids["filled"] = 0
        self.ids["pct"] = self.T(x0 + total + pct, top + bh - (bh - M["act"].cap) // 2, "0%", "act", WHITE, "e")
        self.T(cx, dy + p(352), "NÃO FECHE O INSTALADOR NEM ABRA O JOGO ATÉ TERMINAR.", "small", GRAY, "c")
        label = "OCULTAR DETALHES" if self.log_visible else "DETALHES"
        self.action("details", cx - F["act"].measure(label) // 2 - 2 * M["act"].cell, dy + p(408), label,
                    self._toggle_log, "act")
        if self.log_visible:
            self._place_log(p(436), self.H - p(62))
        self._paint_status()
        return None

    def _place_log(self, top, bottom):
        x = px(60)
        self.c.create_window(x, top, anchor="nw", window=self.log_frame, width=self.W - 2 * x, height=bottom - top,
                             tags=("scr", "win", "logwin"))
        self.txt.see("end")

    def _toggle_log(self):
        """Mostra ou esconde os detalhes na tela "instalando"."""
        self.log_visible = not self.log_visible
        self._show("installing", glitch=False, select="details", **self.screen_kw)

    def _paint_status(self):
        if "status" not in self.ids:
            return
        text = (self.status_text or "Preparando…").upper()
        room = (self.W - px(120)) // M["act"].cell
        if len(text) > room:
            text = text[:room - 1] + "…"
        self.c.itemconfigure(self.ids["status"], text=text)

    def _draw_progress(self, force=False):
        """Barra de blocos, porcentagem e contador de fita, a partir do valor mostrado (0..1)."""
        c, value = self.c, self.progress_value
        seconds = int(value * TAPE_SECONDS + 0.5)
        c.itemconfigure(self._counter, text=f"SP {seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}")
        blocks = self.ids.get("blocks")
        if not blocks:
            return
        filled = min(BLOCKS, int(value * BLOCKS + 1e-6))
        if force or filled != self.ids["filled"]:
            for i, block in enumerate(blocks):
                if i < filled:
                    c.itemconfigure(block, fill=WHITE, stipple="")
                else:
                    c.itemconfigure(block, fill=DIM, stipple="gray25")
            self.ids["filled"] = filled
        c.itemconfigure(self.ids["pct"], text=f"{int(round(value * 100))}%")

    def _set_progress(self, fraction, instant=False):
        self.progress_target = max(0.0, min(1.0, float(fraction)))
        if instant:
            self.progress_value = self.progress_target
            self._draw_progress()
        elif self._anim_job is None:
            self._anim_job = self.after(33, self._animate)

    def _animate(self):
        """A barra anda suavemente ate o valor pedido."""
        self._anim_job = None
        gap = self.progress_target - self.progress_value
        if abs(gap) < 0.002:
            self.progress_value = self.progress_target
        else:
            self.progress_value += gap * 0.3
            self._anim_job = self.after(33, self._animate)
        self._draw_progress()

    # ---- concluido
    def _scr_done(self, action, result):
        p, c, W = px, self.c, self.W
        cx, x, right = W // 2, p(60), W - p(60)
        result = result or {}
        warnings = int(result.get("warnings", 0))
        install = action == "install"
        self.T(cx, p(124), "FITA GRAVADA COM SUCESSO" if install else "FITA APAGADA COM SUCESSO", "h1", WHITE, "c")
        if install:
            done = ["DUBLAGEM", "VÍDEOS", "MENUS"] + (["LEGENDAS"] if result.get("subtitles", True) else []) \
                + (["LANTERNA"] if result.get("ue4ss") else [])
            cell = M["body"].cell
            xx = cx - (sum(len(name) + 3 for name in done) + 3 * (len(done) - 1)) * cell // 2
            for i, name in enumerate(done):
                if i:
                    self.T(xx, p(162), " · ", "body", DIM)
                    xx += 3 * cell
                self.T(xx, p(162), name, "body", GRAY)
                self.T(xx + (len(name) + 1) * cell, p(162), "OK", "body", GREEN)
                xx += (len(name) + 3) * cell
            y = p(192)
            if warnings:
                self.T(cx, y, "Terminou com um aviso: veja em DETALHES.", "small", RED_SOFT, "c")
            y = p(234)
            self.tag(x, y, "FALTA UM PASSO (UMA VEZ SÓ)", "body")
            y = self.para(x, y + p(34), "Na Steam, clique com o botão direito em Poppy Playtime > Propriedades > Geral > "
                          "Opções de inicialização e escreva:", "body", GRAY, right - x)
            y = self._code_row(x, y + p(14), installer.CULTURE_OPTION, copy=True)
            y = self.para(x, y + p(4), "Sem isso os textos ficam em inglês (a dublagem e os vídeos já saem em português).",
                          "small", MID, right - x)
            notes = ["Os vídeos originais ficaram guardados na pasta PTBR_Backup, dentro da pasta do jogo.",
                     "Para recuperar espaço, você já pode apagar a pasta depot_1817491 (cerca de 9 GB).",
                     "Para desfazer tudo, abra este instalador e escolha DESINSTALAR."]
            if result.get("ue4ss"):
                notes.insert(0, "Teclas: F = lanterna, F8 = limite de FPS, F10 = console do jogo.")
            y += p(20)
            self.tag(x, y, "BOM SABER", "body")
            y += p(32)
            for note in notes:
                self.T(x, y, "-", "small", DIM)
                y = self.para(x + 2 * M["small"].cell, y, note, "small", GRAY, right - x - 2 * M["small"].cell)
            first = [("play", "JOGAR", self._play, "Abre o Poppy Playtime pela Steam."),
                     ("folder", "ABRIR PASTA", self._open_game_folder, "Abre a pasta do jogo no Explorador de Arquivos."),
                     ("quit", "SAIR", self._on_close, TIP_QUIT)]
        else:
            self.T(cx, p(162), "O mod foi removido e os vídeos originais voltaram para o lugar.", "body", GRAY, "c")
            if warnings:
                self.T(cx, p(192), "Terminou com um aviso: veja em DETALHES.", "small", RED_SOFT, "c")
            y = p(250)
            self.tag(x, y, "SÓ MAIS UM DETALHE", "body")
            y = self.para(x, y + p(34), "Na Steam, apague o texto abaixo das Opções de inicialização do jogo "
                          "(botão direito em Poppy Playtime > Propriedades > Geral):", "body", GRAY, right - x)
            self._code_row(x, y + p(14), installer.CULTURE_OPTION, copy=False)
            first = [("quit", "SAIR", self._on_close, TIP_QUIT),
                     ("folder", "ABRIR PASTA", self._open_game_folder, "Abre a pasta do jogo no Explorador de Arquivos.")]
        yb = self.H - p(118)
        xx = x
        for key, text, command, tip in first:
            self.action(key, xx, yb, text, command, "act", tip)
            xx += self.width_of(text) + p(22)
        xx = right - self.width_of("DETALHES")
        self.action("menu", xx - p(22) - self.width_of("MENU"), yb, "MENU", self._show_main, "act", "Volta para o menu.")
        self.action("details", xx, yb, "DETALHES", lambda: self._open("log"), "act",
                    "Mostra tudo o que o instalador fez, passo a passo.")
        self.help_area(self.H - p(76), 1)
        self.hints(HINT_SUB)
        self.back = self._show_main
        return "play" if install else "quit"

    def _code_row(self, x, yb, code, copy=True):
        """Um comando numa moldura, com o COPIAR ao lado; devolve a linha de base do que vem depois."""
        c, cell = self.c, M["act"].cell
        width = max(F["act"].measure(code) + 2 * cell, px(360))
        c.create_rectangle(x, yb - M["act"].cap - px(9), x + width, yb + px(9), fill=FIELD, outline=DIM,
                           width=max(1, px(1)), tags=("scr",))
        self.T(x + cell, yb, code, "act", WHITE)
        if copy:
            item = self.action("copy", x + width + px(20), yb, "COPIAR", None, "act",
                               "Copia o texto para você colar nas Opções de inicialização do jogo, na Steam.")
            item.command = lambda: self._copy(item, code)
        return yb + px(40)

    # ---- erro
    def _scr_error(self, action, error, result=None):
        p, c, W = px, self.c, self.W
        x, right = p(60), W - p(60)
        title, tips, howto = explain_error(error)
        partial = isinstance(error, installer.UE4SSFailed)
        message = str(error) if isinstance(error, installer.InstallError) else f"{type(error).__name__}: {error}"
        # a cara de fita desalinhada: chuvisco em cima e embaixo, "TRACKING" e o titulo com fantasmas de cor
        self.noise(p(74), p(92), 7, tags=("scr", "noise"))
        self.noise(self.H - p(68), self.H - p(56), 11, tags=("scr", "noise"), count=18)
        self.tag(x, p(134), "TRACKING", "small", bg=RED)
        self.T(x + F["small"].measure("TRACKING") + 3 * M["small"].cell, p(134),
               "ERRO NA GRAVAÇÃO" if not partial else "GRAVAÇÃO INCOMPLETA", "small", RED)
        lines = wrap_text(title.upper(), "menu", right - x)
        y = p(180)
        for line in lines:
            for dx, color, kind in ((-p(3), GHOST_R, "ghost_r"), (p(3), GHOST_B, "ghost_b"), (0, WHITE, "")):
                self.T(x + dx, y, line, "menu", color, tags=("scr", kind) if kind else ("scr",))
            y += p(PITCH["menu"])
        y = self.para(x, y - p(12), "Nada foi perdido. Veja abaixo o que aconteceu e como resolver." if not partial else
                      "O principal deu certo. Veja abaixo como resolver o que faltou.", "body", GRAY, right - x)
        yb = self.H - p(92)                                 # a linha das acoes, no pe da tela
        tip_lines = sum(len(wrap_text(tip, "body", right - x - 2 * M["body"].cell)) for tip in tips)
        y += p(22)
        # linhas que sobram para a mensagem, depois de reservar o lugar das dicas
        room = (yb - p(46) - (y + p(34)) - p(54)) // p(PITCH["body"]) - (tip_lines - 1)
        self.tag(x, y, "O QUE ACONTECEU", "body")
        y = self.para(x, y + p(34), message, "body", WHITE, right - x, limit=max(2, min(6, room)),
                      more="… (o texto completo está em DETALHES)")
        y += p(20)
        self.tag(x, y, "O QUE FAZER", "body")
        y += p(34)
        for tip in tips:
            self.T(x, y, "-", "body", DIM)
            y = self.para(x + 2 * M["body"].cell, y, tip, "body", WHITE, right - x - 2 * M["body"].cell)
        self.action("retry", x, yb, "VOLTAR E TENTAR DE NOVO", self._show_main, "act")
        xx = x + self.width_of("VOLTAR E TENTAR DE NOVO") + p(18)
        if howto:
            self.action("howto", xx, yb, "COMO BAIXAR A VERSÃO DUBLADA", lambda: self._open("guide"), "act")
        else:
            self.action("help", xx, yb, "PEDIR AJUDA", lambda: open_path(REPO_URL + "/issues"), "act")
        self.action("details", right - self.width_of("DETALHES"), yb, "DETALHES", lambda: self._open("log"), "act")
        self.hints(HINT_SUB)
        self.back = self._show_main
        if self.fx:
            self._later(2600, self._error_jitter)
        return "retry"

    def _error_jitter(self, phase=0):
        """De vez em quando os fantasmas de cor do titulo escorregam por um instante."""
        c, d = self.c, px(5)
        if phase == 0:
            c.move("ghost_r", -d, 0)
            c.move("ghost_b", d, 0)
            self._later(110, lambda: self._error_jitter(1))
        else:
            c.move("ghost_r", d, 0)
            c.move("ghost_b", -d, 0)
            self._later(random.randint(2200, 3600), self._error_jitter)

    # ---- detalhes (tela cheia)
    def _scr_log(self):
        p = px
        y = self.heading("DETALHES")
        self._place_log(y + p(18), self.H - p(118))
        yb = self.H - p(76)
        item = self.action("copy", p(60), yb, "COPIAR", None, "act")
        item.command = lambda: self._copy(item, self.txt.get("1.0", "end-1c"))
        self.action("back", p(60) + self.width_of("COPIADO") + p(22), yb, "VOLTAR", self._back, "act")
        self.hints(HINT_SUB)
        self.back = self._back
        return "back"

    # ---- pergunta / aviso por cima da tela
    def _ask(self, title, message, buttons, on_result=None, tone=WHITE, default=0):
        """Quadro por cima da tela. `buttons` = [(texto, valor), ...]; on_result(valor) (None = Esc)."""
        self._close_modal(None, notify=False)
        c, p = self.c, px
        width = p(660)
        lines = wrap_text(message, "body", width - p(80))
        height = p(64) + p(40) + len(lines) * p(PITCH["body"]) + p(84)
        x0, y0 = (self.W - width) // 2, (self.H - height) // 2
        c.itemconfigure("win", state="hidden")              # campos e detalhes ficariam por cima do quadro
        saved = (self.items, self.sel, self.back)
        self.items, self.sel = [], None
        tags = ("modal",)
        c.create_rectangle(0, 0, self.W, self.H, fill=BLACK, outline="", stipple="gray75", tags=tags)
        c.tag_raise("osd")                                  # REC, PLAY, contador e data continuam nitidos
        c.create_rectangle(x0, y0, x0 + width, y0 + height, fill=BLACK, outline=WHITE, width=max(2, p(2)), tags=tags)
        self.T(x0 + p(40), y0 + p(64), title, "act", tone, tags=tags)
        y = y0 + p(64) + p(40)
        for line in lines:
            self.T(x0 + p(40), y, line, "body", GRAY, tags=tags)
            y += p(PITCH["body"])
        xx = x0 + width - p(40)
        made = []
        for label, value in reversed(buttons):
            xx -= self.width_of(label)
            made.append(self.action("modal_" + label, xx, y0 + height - p(36), label,
                                    lambda v=value: self._close_modal(v), "act", tags=tags))
            xx -= p(20)
        self.items.reverse()
        self._modal = {"saved": saved, "callback": on_result}
        self.back = lambda: self._close_modal(None)
        self._select(self.items[min(default, len(self.items) - 1)])

    def _close_modal(self, value, notify=True):
        modal, self._modal = self._modal, None
        if modal is None:
            return
        c = self.c
        c.delete("modal")
        c.delete("barfx")
        c.tag_raise("osd", "bg")                            # de volta para baixo do conteudo da tela
        self._ensure_input()
        self.items, self.sel, self.back = modal["saved"]
        c.itemconfigure("win", state="normal")
        if notify:
            if self.sel is not None:
                self._paint(self.sel, True)
                (self.sel.widget if self.sel.kind == "entry" and self.sel.widget is not None else c).focus_set()
            if modal["callback"] is not None:
                modal["callback"](value)

    # ------------------------------------------------------------------ detalhes (log)
    def _append(self, text, tag=None):
        self.txt.configure(state="normal")
        self.txt.insert("end", text + "\n", (tag,) if tag else ())
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def _log(self, kind, text):
        """Chamado pela thread de trabalho: so enfileira."""
        self.events.put(("log", kind, text))

    def _keep_on_screen(self):
        left, top, right, bottom = _work_area(self)
        width, height = self.winfo_reqwidth(), self.winfo_reqheight() + px(40)        # + barra de titulo
        x = left + (right - left - width) // 2
        y = top + max(0, (bottom - top - height) // 2)
        self.geometry(f"+{max(left, x)}+{max(top, y)}")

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
                    self._set_progress(event[1])
                elif event[0] == "status":
                    self.status_text = event[1]
                    self._paint_status()
                elif event[0] == "detected":
                    self._detected(event[1], event[2])
                elif event[0] == "finished":
                    self._finished(*event[1:])
        except queue.Empty:
            pass
        self._poll_job = self.after(60, self._poll)

    def _notice(self, title, message, tone=WHITE):
        self._ask(title, message, [("ENTENDI", True)], tone=tone)

    def _on_close(self):
        if self.busy:
            self._notice("AINDA ESTOU TRABALHANDO", "Espere terminar antes de fechar: interromper agora "
                         "poderia deixar a instalação pela metade.")
            return
        self.destroy()

    def destroy(self):
        for job in [getattr(self, "_poll_job", None), getattr(self, "_tick_job", None), self._fx_job, self._anim_job,
                    self._validate_job] + self._jobs:
            if job is not None:
                with contextlib.suppress(Exception):
                    self.after_cancel(job)
        super().destroy()

    def report_callback_exception(self, exc, val, tb):
        self._ensure_input()
        self._append("".join(traceback.format_exception(exc, val, tb)), "error")
        with contextlib.suppress(Exception):
            self._notice("ERRO INESPERADO", f"{val}\n\nO texto completo está em DETALHES.", RED)

    # ------------------------------------------------------------------ pastas
    def _detect(self):
        if self.detecting:
            return
        self.detecting = True
        self._refresh_paths()

        def work():
            game, depot = self._find_folders()
            self.events.put(("detected", game, depot))
        threading.Thread(target=work, daemon=True).start()

    def _find_folders(self):
        """Procura o jogo e a versao dublada no PC (roda fora da thread da janela)."""
        game = depot = None
        with contextlib.suppress(Exception):
            game = installer.detect_game()
        with contextlib.suppress(Exception):
            depot = installer.detect_depot()
        return game, depot

    def _detected(self, game, depot):
        self.detecting = False
        if game and not installer.resolve_ch2_dir(self.var_game.get(), installer.STEAM_PAK_REL):
            self.var_game.set(game)
        if depot and not installer.resolve_ch2_dir(self.var_depot.get(), installer.DEPOT_PAK_REL):
            self.var_depot.set(depot)
        self._append("Jogo encontrado: " + game if game else
                     "Não encontrei o jogo sozinho: em OPÇÕES, use PROCURAR e escolha a pasta \"Poppy Playtime\".")
        self._append("Versão dublada encontrada: " + depot if depot else
                     "Não encontrei a versão dublada (depot de 2024): veja COMO BAIXAR A VERSÃO DUBLADA.")
        if self.target_root:
            self._append(f"MODO DE TESTE: instala e desinstala em {self.target_root}", "note")
        self._refresh_paths()

    def _paths_changed(self, *_args):
        if self._validate_job is not None:
            self.after_cancel(self._validate_job)
        self._validate_job = self.after(250, self._refresh_paths)

    def _refresh_paths(self):
        """Confere as duas pastas e atualiza o que a tela mostra sobre elas."""
        if self._validate_job is not None:
            self.after_cancel(self._validate_job)
        self._validate_job = None
        game, depot = self.var_game.get().strip(), self.var_depot.get().strip()
        self.game_ok = bool(installer.resolve_ch2_dir(game, installer.STEAM_PAK_REL))
        self.depot_ok = bool(installer.resolve_ch2_dir(depot, installer.DEPOT_PAK_REL))
        self._paint_paths()

    def _browse(self, var, title):
        start = var.get().strip()
        self._dialog_open = True
        try:
            chosen = filedialog.askdirectory(parent=self, title=title, mustexist=True,
                                             initialdir=start if os.path.isdir(start) else None)
        finally:                            # aconteca o que acontecer, a janela volta a responder
            self._dialog_open = False
            self._ensure_input()
        if chosen:
            var.set(os.path.normpath(chosen))
            self._refresh_paths()          # se a pasta nao servir, o estado e a dica ja dizem por que

    def _browse_game(self):
        self._browse(self.var_game, "Escolha a pasta \"Poppy Playtime\" da Steam")

    def _browse_depot(self):
        self._browse(self.var_depot, "Escolha a pasta \"depot_1817491\"")

    # ------------------------------------------------------------------ acoes
    def _start(self, action, func):
        """Roda func(log, progress, status) numa thread; o resultado volta pela fila."""
        self.busy = True
        self.status_text = ""
        self._set_progress(0.0, instant=True)
        self._ret = None
        self._show("installing", action=action)

        def progress(fraction):
            self.events.put(("progress", fraction))

        def work():
            error = result = None
            try:
                result = func(self._log, progress, lambda text: self.events.put(("status", text)))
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
            self._show("error", action="install", error=installer.GameRunning(), result=None)
            return
        game, depot = self.var_game.get().strip(), self.var_depot.get().strip()
        subtitles, ue4ss = bool(self.var_subs.get()), bool(self.var_ue4ss.get())
        target, ue4ss_zip = self.target_root, self.ue4ss_zip
        self._append("\n" + "-" * 60 + "\nInstalar")
        self._start("install", lambda log, progress, status: installer.install(
            game or None, depot or None, subtitles=subtitles, ue4ss=ue4ss, ue4ss_zip=ue4ss_zip if target else None,
            target_root=target, log=log, progress=progress, status=status))

    def _uninstall(self, confirm=True):
        if self.busy:
            return
        if not self.target_root and installer.is_game_running():
            self._show("error", action="uninstall", error=installer.GameRunning(), result=None)
            return
        if confirm:
            self._confirm_uninstall(lambda yes: yes and self._uninstall(confirm=False))
            return
        game, target = self.var_game.get().strip(), self.target_root
        self._append("\n" + "-" * 60 + "\nDesinstalar")
        self._start("uninstall", lambda log, progress, status: installer.uninstall(
            game or None, target_root=target, log=log, progress=progress, status=status))

    def _confirm_uninstall(self, on_result):
        self._ask("DESINSTALAR O MOD?", "O mod PT-BR será removido e os vídeos originais voltam do backup.",
                  [("CANCELAR", False), ("DESINSTALAR", True)], on_result)

    def _finished(self, action, error, result):
        if error is not None:
            self.busy = False
            self._append("\nERRO: " + (str(error) if isinstance(error, installer.InstallError)
                                       else f"Erro inesperado: {type(error).__name__}: {error}"), "error")
            self._show("error", action=action, error=error, result=result)
            return
        self._set_progress(1.0)

        def done():                 # a barra chega ao fim antes de a tela de resultado aparecer
            self.busy = False
            self._set_progress(1.0, instant=True)
            self._show("done", action=action, result=result)
        self.after(450, done)

    # ------------------------------------------------------------------ depois de terminar
    def _game_folder(self) -> str | None:
        if self.target_root:
            return self.target_root if os.path.isdir(self.target_root) else None
        resolved = installer.resolve_ch2_dir(self.var_game.get(), installer.STEAM_PAK_REL)
        return installer.root_arg(resolved) if resolved else None

    def _open_game_folder(self):
        folder = self._game_folder()
        if not folder or not open_path(folder):
            self._notice("NÃO ACHEI A PASTA", "A pasta do jogo não está mais no lugar informado em OPÇÕES.")

    def _play(self):
        if not open_path(STEAM_RUN_URL):
            self._notice("NÃO CONSEGUI ABRIR A STEAM", "Abra a Steam e inicie o Poppy Playtime por lá.")

    def _show_main(self):
        self._ret = None
        self._set_progress(0.0, instant=True)       # a fita volta para o comeco
        self._show("menu")
        self._refresh_paths()


def _run_gui(args) -> int:
    with contextlib.suppress(Exception):       # texto nitido em telas com escala (125%, 150%...)
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    with contextlib.suppress(Exception):       # icone proprio na barra de tarefas, mesmo rodando pelo python.exe
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    App(args).mainloop()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    ap.add_argument("--selftest-out")
    ap.add_argument("--selftest-expect")
    ap.add_argument("--game")
    ap.add_argument("--depot")
    args, rest = ap.parse_known_args(argv)
    if any(str(arg).startswith("--selftest") for arg in rest):
        # As outras opcoes de teste nao existem aqui nem no .exe. Nada de abrir a janela "normal" por engano.
        print("Esta opcao de teste nao existe no instalador: ela precisa do modulo de desenvolvimento, que so "
              "existe no codigo-fonte do repositorio (veja docs/AVANCADO.md).", file=sys.stderr)
        return 2
    if args.selftest_out:
        return _selftest(args)
    return _run_gui(args)


if __name__ == "__main__":
    sys.exit(main())
