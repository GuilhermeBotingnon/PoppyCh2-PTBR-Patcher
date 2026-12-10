"""Instalar / desinstalar o mod: a mesma logica do instalar.ps1 e do desinstalar.ps1, em Python.

E usado pelo instalador grafico (gui/app.py). Os scripts PowerShell continuam valendo; os dois
caminhos gravam o mesmo registro (ptbr_install.json), entao um pode desinstalar o que o outro
instalou. O comportamento e o dos scripts:

    instalar    gera o pak numa pasta temporaria (pipeline.build), copia o pak e os videos em
                portugues para a pasta do jogo guardando os originais em PTBR_Backup, liga a fonte
                das legendas no Engine.ini (com backup) e, se pedido, baixa o UE4SS v4.0.0 do
                GitHub oficial, confere o SHA-256 e instala o mod da lanterna (mods.txt).
    desinstalar apaga o pak, devolve os videos, tira a linha do Engine.ini, remove a lanterna e
                o UE4SS que esta instalacao colocou.

Diferencas em relacao aos scripts (so o que a opcao nova e a interface pedem):
    - subtitles=False: o pak sai sem legendas e sem a fonte das legendas, e a linha do Engine.ini
      nao e gravada (se uma instalacao anterior a gravou, ela e retirada, porque apontaria para um
      asset que nao existe mais no pak);
    - se o passo do UE4SS falhar, o registro da instalacao e gravado mesmo assim (o pak e os
      videos ja estao instalados nesse ponto), e o erro diz isso.

Nada aqui contem arquivo do jogo nem a chave: tudo e lido dos arquivos do proprio usuario.
"""
from __future__ import annotations

import ctypes
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

# ----------------------------------------------------------------------------- constantes
CH2_REL = r"WindowsNoEditor\Playtime_Prototype4"
STEAM_PAK_REL = r"Content\Paks\Playtime_Prototype4-WindowsNoEditor.pak"
DEPOT_PAK_REL = r"Content\Paks\pakchunk0-WindowsNoEditor.pak"
PAK_NAME = "pakchunk99-WindowsNoEditor_P.pak"
GAME_PROCESS = "Playtime_Prototype4-Win64-Shipping"
GAME_FOLDER = "Poppy Playtime"
DEPOT_REL = r"steamapps\content\app_1817490\depot_1817491"
DEFAULT_GAME = r"D:\SteamLibrary\steamapps\common\Poppy Playtime"
DEFAULT_DEPOT = r"C:\Program Files (x86)\Steam\steamapps\content\app_1817490\depot_1817491"
DEPOT_COMMAND = "download_depot 1817490 1817491 6474053569987505700"
MOMMY_TARGET = "Mommy Commercial.mp4"
MOMMY_SOURCE = "new_mommy_commercial.mp4"
EXPECTED_MOVIES = 10
MANIFEST_NAME = "ptbr_install.json"
MOD_NAME = "PTFlashlight"
UE4SS_URL = "https://github.com/UE4SS-RE/RE-UE4SS/releases/download/v4.0.0/UE4SS_v4.0.0.zip"
UE4SS_SHA256 = "251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45"
# Fonte das legendas: o asset vai no pak; o motor so o usa se o Engine.ini apontar para ele.
ENGINE_INI_REL = r"Playtime_Prototype4\Saved\Config\WindowsNoEditor\Engine.ini"
INI_SECTION = "[/Script/Engine.Engine]"
INI_KEY = "SubtitleFontName"
INI_VALUE = "/Game/PTBR/PTBR_SubtitleFont.PTBR_SubtitleFont"
CULTURE_OPTION = "-culture=pt"


class InstallError(Exception):
    """Erro com mensagem pronta para mostrar ao usuario."""


class GameRunning(InstallError):
    def __init__(self):
        super().__init__(f"O jogo ({GAME_PROCESS}) está aberto. Feche o jogo e tente de novo.")


class UE4SSFailed(InstallError):
    """So o passo opcional (UE4SS + lanterna) falhou: o pak, os videos e o registro ja estao instalados."""


class Reporter:
    """Para onde vao as mensagens e o progresso. `log(kind, text)` com kind em
    'step' | 'info' | 'note' | 'ok' | 'error'; `progress(fracao 0..1)`; `status(texto)` e a
    frase curta do que esta sendo feito agora (para mostrar junto da barra de progresso)."""

    def __init__(self, log=None, progress=None, status=None):
        self._log = log or (lambda kind, text: None)
        self._progress = progress or (lambda fraction: None)
        self._status = status or (lambda text: None)

    def status(self, text):
        self._status(str(text))

    def step(self, text):
        self._log("step", text)

    def info(self, text):
        self._log("info", text)

    def note(self, text):
        self._log("note", text)

    def ok(self, text):
        self._log("ok", text)

    def progress(self, fraction):
        self._progress(max(0.0, min(1.0, float(fraction))))


def resource_dir() -> Path:
    """Pasta onde estao 'mods' e 'patcher': a do pacote, ou a pasta temporaria do .exe."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)))
    return Path(__file__).resolve().parent.parent


# ----------------------------------------------------------------------------- caminhos
def _clean(path) -> str:
    """O que o usuario digitou ou escolheu: sem aspas, sem a barra final, com barras do Windows."""
    p = str(path).strip().strip('"').replace("/", "\\").rstrip("\\")
    if p.endswith(":"):
        p += "\\"          # "C:" sozinho seria "a pasta atual do disco C"
    return p


def _same_path(a, b) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def steam_roots() -> list[str]:
    roots = []
    try:
        import winreg
        for hive, key, name in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    value = winreg.QueryValueEx(k, name)[0]
                if value:
                    roots.append(str(value).replace("/", "\\"))
            except OSError:
                pass
    except ImportError:
        pass
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(var)
        if base:
            roots.append(os.path.join(base, "Steam"))
    seen, out = set(), []
    for r in roots:
        n = r.rstrip("\\")
        if n and n.lower() not in seen and os.path.exists(n):
            seen.add(n.lower())
            out.append(n)
    return out


def steam_libraries() -> list[str]:
    """Todas as bibliotecas da Steam: a raiz + cada "path" de libraryfolders.vdf."""
    seen, out = set(), []
    for root in steam_roots():
        libs = [root]
        for vdf in (os.path.join(root, r"steamapps\libraryfolders.vdf"), os.path.join(root, r"config\libraryfolders.vdf")):
            if os.path.isfile(vdf):
                try:
                    text = Path(vdf).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    libs.append(m.group(1).replace("\\\\", "\\"))
        for lib in libs:
            n = lib.rstrip("\\")
            if n and n.lower() not in seen:
                seen.add(n.lower())
                out.append(n)
    return out


def resolve_ch2_dir(path, pak_rel: str) -> str | None:
    """Aceita a pasta "Poppy Playtime", "WindowsNoEditor" ou "Playtime_Prototype4"; devolve a Playtime_Prototype4."""
    if not path or not str(path).strip():
        return None
    p = _clean(path)
    for cand in (os.path.join(p, CH2_REL), os.path.join(p, "Playtime_Prototype4"), p):
        if os.path.isfile(os.path.join(cand, pak_rel)):
            return os.path.abspath(cand).rstrip("\\")
    return None


def root_arg(ch2_dir: str) -> str:
    """A pasta que o usuario ve ("Poppy Playtime" / "depot_1817491") quando a estrutura e a padrao."""
    tail = "\\" + CH2_REL.lower()
    if ch2_dir.lower().endswith(tail):
        return ch2_dir[:len(ch2_dir) - len(tail)]
    return ch2_dir


def game_candidates() -> list[str]:
    return [os.path.join(lib, "steamapps", "common", GAME_FOLDER) for lib in steam_libraries()] + [DEFAULT_GAME]


def depot_candidates() -> list[str]:
    return [os.path.join(lib, DEPOT_REL) for lib in steam_libraries()] + [DEFAULT_DEPOT]


def _disk_case(path: str) -> str:
    """O mesmo caminho com maiusculas/minusculas como estao no disco (o registro da Steam vem em minusculas)."""
    try:
        real = str(Path(path).resolve())
    except OSError:
        return path
    return real if os.path.normcase(real) == os.path.normcase(path) else path


def detect_game() -> str | None:
    """A pasta "Poppy Playtime" detectada, ou None."""
    for c in game_candidates():
        r = resolve_ch2_dir(c, STEAM_PAK_REL)
        if r:
            return _disk_case(root_arg(r))
    return None


def detect_depot() -> str | None:
    """A pasta "depot_1817491" detectada, ou None."""
    for c in depot_candidates():
        r = resolve_ch2_dir(c, DEPOT_PAK_REL)
        if r:
            return _disk_case(root_arg(r))
    return None


def _find_ch2(given, candidates, pak_rel, what, hint="") -> str:
    if given and str(given).strip():
        r = resolve_ch2_dir(given, pak_rel)
        if not r:
            raise InstallError(f"{what}: não encontrei '{pak_rel}' em '{_clean(given)}'.")
        return r
    for c in candidates:
        r = resolve_ch2_dir(c, pak_rel)
        if r:
            return r
    raise InstallError(f"{what} não foi encontrada. Informe o caminho." + (f" {hint}" if hint else ""))


def _inside_dir(child: str, parent: str) -> bool:
    c = os.path.abspath(child).rstrip("\\").lower() + "\\"
    p = os.path.abspath(parent).rstrip("\\").lower() + "\\"
    return c.startswith(p)


def default_engine_ini() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, ENGINE_INI_REL)


# ----------------------------------------------------------------------------- jogo aberto?
def is_process_running(name: str) -> bool:
    """Existe um processo chamado <name>.exe? (lista de processos do Windows, sem programas externos)"""
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    wanted = {name.lower(), name.lower() + ".exe"}
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)           # TH32CS_SNAPPROCESS
    if snap is None or snap == wintypes.HANDLE(-1).value:
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot")
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() in wanted:
                return True
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
        return False
    finally:
        k32.CloseHandle(snap)


def is_game_running() -> bool:
    try:
        return is_process_running(GAME_PROCESS)
    except Exception:
        return False        # como no script: se nao da para listar os processos, segue


# ----------------------------------------------------------------------------- arquivos
def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def same_file(a, b) -> bool:
    if not os.path.isfile(a) or not os.path.isfile(b):
        return False
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    return sha256_file(a) == sha256_file(b)


def _writable(path) -> None:
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def _remove_file(path) -> None:
    """Apaga mesmo se o arquivo for somente leitura (Remove-Item -Force)."""
    try:
        os.remove(path)
    except PermissionError:
        _writable(path)
        os.remove(path)


def _remove_tree(path) -> None:
    def retry(func, p, _exc):
        _writable(p)
        func(p)
    shutil.rmtree(path, onerror=retry)


def copy_file_safe(source, target) -> None:
    """Copia para um nome temporario e so depois troca: o destino nunca fica pela metade."""
    tmp = str(target) + ".ptbr_tmp"
    if os.path.exists(tmp):
        _remove_file(tmp)
    shutil.copy2(source, tmp)
    if os.path.getsize(tmp) != os.path.getsize(source):
        _remove_file(tmp)
        raise InstallError(f"Cópia incompleta: {target}")
    try:
        os.replace(tmp, target)
    except PermissionError:
        _writable(target)
        os.replace(tmp, target)


def _remove_dir_if_empty(path) -> bool:
    if os.path.isdir(path) and not os.listdir(path):
        os.rmdir(path)
        return True
    return False


def _mp4_files(folder) -> list[str]:
    """Nomes dos .mp4 da pasta, em ordem de nome."""
    names = [n for n in os.listdir(folder) if n.lower().endswith(".mp4") and os.path.isfile(os.path.join(folder, n))]
    return sorted(names, key=str.lower)


def movie_plan(depot_movies) -> list[tuple[str, str]]:
    """Lista (origem, nome de destino) dos videos em portugues do depot."""
    plan = [(os.path.join(depot_movies, n), n) for n in _mp4_files(depot_movies)]
    mommy = os.path.join(depot_movies, MOMMY_SOURCE)
    if os.path.isfile(mommy):
        # o jogo de 2022 toca "Mommy Commercial.mp4": o video PT entra tambem com esse nome
        plan.append((mommy, MOMMY_TARGET))
    return plan


def read_manifest(path, out: Reporter | None = None):
    if os.path.isfile(path):
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                return doc
            raise ValueError("formato inesperado")
        except (OSError, ValueError):
            if out:
                out.note(f"Registro de instalação ilegível: {path}")
    return None


def _prop(obj, name, default):
    if isinstance(obj, dict) and name in obj and obj[name] is not None:
        return obj[name]
    return default


def _names(value) -> list[str]:
    """Lista de nomes vinda do registro (o PowerShell pode gravar um nome so como texto)."""
    if isinstance(value, str):
        return [value]
    return [str(v) for v in (value or [])]


def _write_text_no_bom(path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


# ----------------------------------------------------------------------------- mods.txt
def _read_lines(path) -> list[str]:
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    lines = re.split(r"\r\n|\n|\r", text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


_MOD_LINE_RX = re.compile(r"^\s*" + re.escape(MOD_NAME) + r"\s*:", re.I)


def enable_mod_line(mods_txt) -> bool:
    """Garante a linha "PTFlashlight : 1" em mods.txt (antes do bloco final "Keybinds"). True se mudou."""
    lines = _read_lines(mods_txt) if os.path.isfile(mods_txt) else []
    wanted = f"{MOD_NAME} : 1"
    for i, line in enumerate(lines):
        if _MOD_LINE_RX.search(line):
            if line.strip().lower() == wanted.lower():
                return False
            lines[i] = wanted
            _write_text_no_bom(mods_txt, "\r\n".join(lines) + "\r\n")
            return True
    # ponto de insercao: depois da ultima linha de mod que vem antes de "Keybinds"
    limit = len(lines)
    for i, line in enumerate(lines):
        if re.search(r"^\s*Keybinds\s*:", line, re.I):
            limit = i
            break
    at = 0
    for i in range(limit):
        if re.search(r"^\s*[^;\s][^:]*:\s*\d", lines[i]):
            at = i + 1
    new = lines[:at] + [wanted] + lines[at:]
    _write_text_no_bom(mods_txt, "\r\n".join(new) + "\r\n")
    return True


def remove_mod_line(mods_txt) -> bool:
    """Tira a linha "PTFlashlight : ..." de mods.txt. True se mudou."""
    if not os.path.isfile(mods_txt):
        return False
    lines = _read_lines(mods_txt)
    kept = [line for line in lines if not _MOD_LINE_RX.search(line)]
    if len(kept) == len(lines):
        return False
    _write_text_no_bom(mods_txt, "\r\n".join(kept) + "\r\n")
    return True


# ----------------------------------------------------------------------------- Engine.ini
_BOMS = {"utf16le": b"\xff\xfe", "utf16be": b"\xfe\xff", "utf8bom": b"\xef\xbb\xbf", "bytes": b""}
_CODECS = {"utf16le": "utf-16-le", "utf16be": "utf-16-be", "utf8bom": "utf-8",
           "bytes": "latin-1"}      # 1 byte = 1 caractere: o resto do arquivo volta identico


def read_ini_text(path) -> tuple[str, str, str]:
    """Le o .ini guardando a codificacao (BOM) e o fim de linha, para regravar do mesmo jeito.
    Devolve (texto, tipo, fim de linha)."""
    data = Path(path).read_bytes()
    kind = "bytes"
    for name in ("utf16le", "utf16be", "utf8bom"):
        if data.startswith(_BOMS[name]):
            kind = name
            break
    try:
        text = data[len(_BOMS[kind]):].decode(_CODECS[kind])
    except UnicodeDecodeError as exc:
        # nunca regravar um arquivo que nao da para ler de volta byte a byte
        raise InstallError(f"{path}: o arquivo não está numa codificação que eu consiga regravar sem perdas "
                           f"({exc.reason})") from exc
    eol = "\r\n"
    if "\r\n" not in text and "\n" in text:
        eol = "\n"
    return text, kind, eol


def write_ini_text(path, text: str, kind: str) -> None:
    data = _BOMS[kind] + text.encode(_CODECS[kind])
    read_only = False
    if os.path.isfile(path) and not os.access(path, os.W_OK):
        read_only = True
        _writable(path)
    try:
        Path(path).write_bytes(data)
    finally:
        if read_only:
            os.chmod(path, stat.S_IREAD)


_HEAD_RX = re.compile(r"^[ \t]*" + re.escape(INI_SECTION) + r"[ \t]*\r?$", re.I | re.M)
_NEXT_RX = re.compile(r"^[ \t]*\[", re.I | re.M)
_KEY_RX = re.compile(r"^[ \t]*" + re.escape(INI_KEY) + r"[ \t]*=[ \t]*(?P<v>[^\r\n]*?)[ \t]*\r?$", re.I | re.M)
_LINE_RX = re.compile(r"^[ \t]*" + re.escape(INI_KEY) + r"[ \t]*=[ \t]*" + re.escape(INI_VALUE)
                      + r"[ \t]*(?P<eol>\r?\n|\r?\Z)", re.I | re.M)


def set_ini_font_line(text: str, eol: str) -> tuple[str, bool, str]:
    """Garante "SubtitleFontName=<nosso asset>" dentro de [/Script/Engine.Engine], sem duplicar a secao.
    Devolve (novo texto, mudou?, valor diferente que a chave tinha antes ou '')."""
    line = f"{INI_KEY}={INI_VALUE}"
    heads = list(_HEAD_RX.finditer(text))
    for h in heads:
        body_start = h.end()
        nxt = _NEXT_RX.search(text, body_start)
        body_end = nxt.start() if nxt else len(text)
        k = _KEY_RX.search(text[body_start:body_end])
        if k:
            value = k.group("v")
            if value.lower() == INI_VALUE.lower():
                return text, False, ""                      # ja esta la
            at = body_start + k.start("v")
            return text[:at] + INI_VALUE + text[at + len(value):], True, value
    if heads:
        # a secao existe, sem a chave: a linha entra logo depois do cabecalho
        at = heads[0].end()
        if at < len(text) and text[at] == "\n":
            return text[:at + 1] + line + eol + text[at + 1:], True, ""
        return text[:at] + eol + line + eol + text[at:], True, ""
    # sem a secao: vai para o fim do arquivo, com uma linha em branco antes
    t = text
    if len(t) > 0 and not t.endswith("\n"):
        t += eol
    if len(t.strip()) > 0 and not (t.endswith("\n\n") or t.endswith("\n\r\n")):
        t += eol
    return t + INI_SECTION + eol + line + eol, True, ""


def remove_ini_font_line(text: str, previous: str) -> tuple[str, bool]:
    """Tira "SubtitleFontName=<nosso asset>" de [/Script/Engine.Engine] (ou devolve o valor que a chave
    tinha antes da instalacao). Se a secao ficar vazia, o cabecalho sai junto. Devolve (texto, mudou?)."""
    changed = False
    for _ in range(100):
        hit = False
        t = text
        for h in _HEAD_RX.finditer(t):
            body_start = h.end()
            nxt = _NEXT_RX.search(t, body_start)
            body_end = nxt.start() if nxt else len(t)
            body = t[body_start:body_end]
            m = _LINE_RX.search(body)
            if not m:
                continue
            new = ""
            if previous:
                new = f"{INI_KEY}={previous}" + m.group("eol")
                previous = ""
            body = body[:m.start()] + new + body[m.end():]
            if len(body.strip()) == 0:
                text = t[:h.start()] + t[body_end:]         # secao vazia: sai o cabecalho
            else:
                text = t[:body_start] + body + t[body_end:]
            changed = True
            hit = True
            break
        if not hit:
            break
    return text, changed


def set_engine_ini_font(path, backup, state: dict, out: Reporter) -> None:
    """Aplica no arquivo (backup antes da primeira alteracao). `state` e atualizado no lugar."""
    exists = os.path.isfile(path)
    text, kind, eol = read_ini_text(path) if exists else ("", "bytes", "\r\n")
    new_text, changed, previous = set_ini_font_line(text, eol)
    if not changed:
        out.info(f"o Engine.ini já tem a linha da fonte das legendas: {path}")
        return
    if exists:
        if not os.path.isfile(backup):
            os.makedirs(os.path.dirname(backup), exist_ok=True)
            shutil.copy2(path, backup)
            if sha256_file(backup) != sha256_file(path):
                raise InstallError(f"O backup do Engine.ini não confere: {backup}")
            out.info(f"backup feito : {backup}")
        state["backup"] = backup
    else:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        state["file_created"] = True
    if previous:
        state["previous_value"] = previous
        out.note(f"O Engine.ini tinha {INI_KEY}={previous} ; o valor foi trocado (a desinstalação devolve o anterior).")
    write_ini_text(path, new_text, kind)
    check_text, _, check_eol = read_ini_text(path)
    if set_ini_font_line(check_text, check_eol)[1]:
        raise InstallError(f"O Engine.ini não ficou com a linha esperada: {path}")
    out.info(f"linha acrescentada em: {path}" if exists else f"arquivo criado com a linha: {path}")


def unset_engine_ini_font(path, previous: str, created_by_us: bool, out: Reporter) -> str:
    """Tira a nossa linha do arquivo. Devolve 'absent' | 'unchanged' | 'removed_file' | 'restored' | 'removed_line'."""
    if not os.path.isfile(path):
        out.info(f"Engine.ini não encontrado, nada a fazer: {path}")
        return "absent"
    text, kind, _ = read_ini_text(path)
    new_text, changed = remove_ini_font_line(text, previous)
    if not changed:
        out.info(f"o Engine.ini não tem a linha da fonte das legendas: {path}")
        return "unchanged"
    if created_by_us and len(new_text.strip()) == 0:
        _remove_file(path)
        out.info(f"removido (tinha sido criado pela instalação): {path}")
        return "removed_file"
    write_ini_text(path, new_text, kind)
    if previous:
        out.info(f"valor anterior de {INI_KEY} devolvido em: {path}")
        return "restored"
    out.info(f"linha {INI_KEY} removida de: {path}")
    return "removed_line"


# ----------------------------------------------------------------------------- UE4SS
def ue4ss_layout(win64) -> tuple[bool, str]:
    """(instalado?, pasta Mods). v4: Win64\\dwmapi.dll + Win64\\ue4ss\\{UE4SS.dll,Mods}.
    Instalacoes antigas: tudo direto em Win64."""
    if os.path.exists(os.path.join(win64, "ue4ss", "UE4SS.dll")):
        return True, os.path.join(win64, "ue4ss", "Mods")
    if os.path.exists(os.path.join(win64, "UE4SS.dll")):
        return True, os.path.join(win64, "Mods")
    return False, os.path.join(win64, "ue4ss", "Mods")


def _download(url: str, dest: str) -> None:
    """Baixa `url` para `dest`. Primeiro pelo Python; se a conexao segura falhar (por exemplo um
    certificado raiz que o Windows ainda nao baixou), pelo proprio Windows (urlmon), no mesmo endereco."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "PoppyCh2-PTBR-Instalador"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 16)
        return
    except Exception as first:
        try:
            if os.path.exists(dest):
                os.remove(dest)
            urlmon = ctypes.WinDLL("urlmon")
            urlmon.URLDownloadToFileW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                                  ctypes.c_uint32, ctypes.c_void_p]
            urlmon.URLDownloadToFileW.restype = ctypes.c_long
            hr = urlmon.URLDownloadToFileW(None, url, dest, 0, None)
            if hr != 0 or not os.path.isfile(dest):
                raise OSError(f"URLDownloadToFile devolveu 0x{hr & 0xFFFFFFFF:08X}")
        except Exception as second:
            raise InstallError(f"Não consegui baixar o UE4SS de {url} ({first}; {second}). "
                               "Confira a internet e tente de novo.") from second


def get_ue4ss_zip(work, given, out: Reporter) -> str:
    if given:
        if not os.path.isfile(given):
            raise InstallError(f"Arquivo não encontrado: {given}")
        zip_path = os.path.abspath(given)
    else:
        zip_path = os.path.join(work, "UE4SS_v4.0.0.zip")
        out.status("Baixando o UE4SS v4.0.0 do GitHub oficial…")
        out.info(f"baixando {UE4SS_URL}")
        _download(UE4SS_URL, zip_path)
    digest = sha256_file(zip_path)
    if digest != UE4SS_SHA256:
        raise InstallError(f"O SHA-256 do UE4SS não confere (esperado {UE4SS_SHA256}, obtido {digest}). "
                           "Nada foi instalado dele.")
    out.info("SHA-256 do UE4SS_v4.0.0.zip conferido")
    return zip_path


def _install_ue4ss(win64, work, ue4ss_zip, state: dict, out: Reporter) -> None:
    if not os.path.isdir(win64):
        raise InstallError(f"Pasta não encontrada: {win64}")
    present, mods = ue4ss_layout(win64)
    if present:
        out.info("UE4SS já está instalado: mantido como está; só o mod da lanterna será atualizado.")
    else:
        if os.path.exists(os.path.join(win64, "dwmapi.dll")):
            raise InstallError(f"Já existe um dwmapi.dll em {win64} que não é desta instalação do UE4SS. "
                               "Remova-o (ou instale o UE4SS manualmente) e tente de novo.")
        zip_path = get_ue4ss_zip(work, ue4ss_zip, out)
        unz = os.path.join(work, "ue4ss_zip")
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(unz)
        for need in ("dwmapi.dll", r"ue4ss\UE4SS.dll", r"ue4ss\Mods\mods.txt"):
            if not os.path.exists(os.path.join(unz, need)):
                raise InstallError(f"Conteúdo inesperado no zip do UE4SS: falta {need}")
        shutil.copytree(os.path.join(unz, "ue4ss"), os.path.join(win64, "ue4ss"), dirs_exist_ok=True)
        shutil.copy2(os.path.join(unz, "dwmapi.dll"), os.path.join(win64, "dwmapi.dll"))
        state["installed_by_us"] = True
        present, mods = ue4ss_layout(win64)
        out.info(f"UE4SS instalado em: {win64} (dwmapi.dll + pasta ue4ss)")
    out.status("Instalando a lanterna (PTFlashlight)…")
    mod_src = os.path.join(str(resource_dir()), "mods", MOD_NAME)
    lua = os.path.join(mod_src, "Scripts", "main.lua")
    if not os.path.isfile(lua):
        raise InstallError(f"Mod não encontrado: {mod_src}")
    mod_dst = os.path.join(mods, MOD_NAME)
    os.makedirs(os.path.join(mod_dst, "Scripts"), exist_ok=True)
    target = os.path.join(mod_dst, "Scripts", "main.lua")
    if os.path.isfile(target):
        _writable(target)
    shutil.copy2(lua, target)
    changed = enable_mod_line(os.path.join(mods, "mods.txt"))
    state["mod_installed"] = True
    state["mods_dir"] = mods
    out.info(f"mod {MOD_NAME} instalado e ligado em mods.txt" if changed
             else f"mod {MOD_NAME} atualizado (já estava ligado em mods.txt)")


# ----------------------------------------------------------------------------- instalar
# Etapas do pipeline (pipeline.build chama progress(etapa, feito, total)): onde cada uma comeca e
# termina dentro da parte "gerar o pak" da barra, e a frase mostrada. As fatias seguem o tempo
# medido de cada etapa.
_BUILD_STAGES = {
    "key": (0.00, 0.18, "Extraindo a chave dos seus arquivos…"),
    "waves": (0.18, 0.40, "Gerando vozes {done}/{total}…"),
    "subtitles": (0.40, 0.46, "Gravando legendas {done}/{total}…"),
    "text": (0.46, 0.47, "Traduzindo menus e textos…"),
    "font": (0.47, 0.57, "Montando as fontes com acentos…"),
    "stage": (0.57, 0.63, "Preparando arquivos {done}/{total}…"),
    "pak": (0.63, 0.94, "Empacotando o mod {done}/{total}…"),
    "verify": (0.94, 1.00, "Conferindo o pak {done}/{total}…"),
}


def _build_pak(game_root, depot_root, build_out, subtitles, out: Reporter, lo: float, hi: float) -> None:
    """Gera o pak com o pipeline; o progresso anda entre `lo` e `hi` conforme as etapas do pipeline."""
    from . import keyfinder, pipeline, uepak
    from .soundwave import PatchError

    def log(message):
        out.info(str(message))

    def progress(stage, done, total):
        start, end, text = _BUILD_STAGES.get(stage, (0.0, 1.0, ""))
        part = start + (end - start) * (done / total if total else 1.0)
        out.progress(lo + (hi - lo) * part)
        if text:
            out.status(text.format(done=done, total=total))

    try:
        pipeline.build(game_root, depot_root, build_out, log=log, subtitles=subtitles, progress=progress)
    except (PatchError, uepak.PakError, keyfinder.KeyNotFound) as exc:
        raise InstallError(f"A geração do mod falhou: {exc}") from exc
    except OSError as exc:
        raise InstallError(f"A geração do mod falhou (erro de arquivo): {exc}") from exc
    out.progress(hi)


def install(game_path=None, depot_path=None, *, subtitles=True, ue4ss=False, ue4ss_zip=None,
            backup_dir=None, engine_ini=None, target_root=None, dry_run=False, out_dir=None,
            log=None, progress=None, status=None) -> dict:
    """Gera e instala o mod. Devolve {'pak_sha256', 'warnings', 'ue4ss', 'dry_run', ...}.
    Levanta InstallError (GameRunning se o jogo estiver aberto)."""
    out = Reporter(log, progress, status)
    out.progress(0.0)
    if dry_run:
        out.note("SIMULAÇÃO: nada será alterado na pasta do jogo.")

    # ---- 1. caminhos
    out.status("Procurando o jogo e a versão dublada…")
    out.step("Localizando o jogo e o depot de 2024")
    game_ch2 = _find_ch2(game_path, game_candidates(), STEAM_PAK_REL, "A pasta do jogo (Steam)",
                         rf"Exemplo: D:\SteamLibrary\steamapps\common\{GAME_FOLDER}")
    depot_ch2 = _find_ch2(depot_path, depot_candidates(), DEPOT_PAK_REL, "A pasta do depot de 2024 (depot_1817491)",
                          f"Baixe-o antes pelo console da Steam (steam://open/console):  {DEPOT_COMMAND}")
    if _same_path(game_ch2, depot_ch2):
        raise InstallError("A pasta do jogo e a do depot são a mesma.")
    out.info(f"jogo  : {game_ch2}")
    out.info(f"depot : {depot_ch2}")

    install_ch2 = game_ch2
    engine_ini_path = default_engine_ini()
    if target_root:
        t = _clean(target_root)
        install_ch2 = os.path.join(t, CH2_REL)
        if not os.path.isdir(os.path.join(install_ch2, "Content", "Paks")):
            raise InstallError(f"A pasta de teste precisa ter a estrutura da pasta do jogo: falta {install_ch2}\\Content\\Paks")
        out.note(f"destino de teste: {install_ch2}")
        engine_ini_path = os.path.join(t, r"Saved\Config\WindowsNoEditor\Engine.ini")    # teste: nunca o Engine.ini de verdade
    if engine_ini:
        engine_ini_path = os.path.abspath(_clean(engine_ini))
    install_root = root_arg(install_ch2)                # a pasta "Poppy Playtime"
    paks_dir = os.path.join(install_ch2, "Content", "Paks")
    movies_dir = os.path.join(install_ch2, "Content", "Movies")
    win64_dir = os.path.join(install_ch2, "Binaries", "Win64")
    depot_movies = os.path.join(depot_ch2, "Content", "Movies", "Portuguese")
    backup_dir = _clean(backup_dir) if backup_dir else os.path.join(install_root, "PTBR_Backup")
    backup_movies = os.path.join(backup_dir, "Movies_EN")
    backup_ini = os.path.join(backup_dir, "Config", "Engine.ini")
    manifest_path = os.path.join(backup_dir, MANIFEST_NAME)

    # ---- 2. jogo aberto?
    same_as_game = _same_path(install_ch2, game_ch2)
    if not dry_run and same_as_game and is_game_running():
        raise GameRunning()

    # a pasta de saida e conferida aqui, antes de criar qualquer pasta ou arquivo
    game_root, depot_root = root_arg(game_ch2), root_arg(depot_ch2)
    out_dir_full = None
    if out_dir:
        out_dir_full = os.path.abspath(_clean(out_dir)).rstrip("\\")
        for protected in (game_root, depot_root, game_ch2, depot_ch2):
            if _inside_dir(out_dir_full, protected):
                raise InstallError(f"A pasta de saída não pode ficar dentro da pasta do jogo nem do depot: {out_dir_full}")
    out.progress(0.03)

    # ---- 3. gerar o pak
    work = tempfile.mkdtemp(prefix="PoppyCh2_PTBR_")
    result = {"dry_run": bool(dry_run), "subtitles": bool(subtitles), "warnings": 0, "ue4ss": False}
    try:
        if out_dir_full:
            build_out = out_dir_full
            os.makedirs(build_out, exist_ok=True)
        else:
            build_out = os.path.join(work, "out")
        out.step("Gerando o mod a partir dos seus arquivos (leva alguns segundos)")
        _build_pak(game_root, depot_root, build_out, subtitles, out, 0.05, 0.45)
        pak_src = os.path.join(build_out, PAK_NAME)
        if not os.path.isfile(pak_src):
            raise InstallError(f"O pak não foi gerado: {pak_src}")
        result["pak_sha256"] = sha256_file(pak_src)

        # ---- 4. plano de instalacao
        if not os.path.isdir(depot_movies):
            raise InstallError(f"Vídeos em português não encontrados no depot: {depot_movies}")
        plan = movie_plan(depot_movies)
        pt_count = len(_mp4_files(depot_movies))
        if pt_count != EXPECTED_MOVIES:
            out.note(f"Esperava {EXPECTED_MOVIES} vídeos em português no depot, encontrei {pt_count}.")

        if dry_run:
            out.step("Simulação: o que seria instalado")
            out.info(f"pak    : {pak_src}")
            out.info(f"      -> {os.path.join(paks_dir, PAK_NAME)}")
            for source, name in plan:
                target = os.path.join(movies_dir, name)
                if same_file(source, target):
                    state = "já está em português"
                elif os.path.exists(target):
                    state = "original iria para o backup"
                else:
                    state = "arquivo novo"
                out.info(f"video  : {name}  ({state})")
            out.info(f"backup : {backup_movies}")
            out.info(f"Engine.ini : {engine_ini_path}")
            if not subtitles:
                out.info("      -> sem legendas: a linha da fonte das legendas não seria gravada")
            elif os.path.isfile(engine_ini_path):
                text, _, eol = read_ini_text(engine_ini_path)
                out.info("      -> receberia a linha " + INI_KEY + "=... (com backup antes)"
                         if set_ini_font_line(text, eol)[1] else "      -> já tem a linha da fonte das legendas")
            else:
                out.info("      -> seria criado com a linha da fonte das legendas")
            out.info(f"UE4SS  : seria instalado em {win64_dir}" if ue4ss else "UE4SS  : não")
            out.info(f"SHA-256 do pak: {result['pak_sha256']}")
            if out_dir_full:
                out.info(f"pak mantido em: {build_out}")
            out.progress(1.0)
            out.ok("Simulação concluída. Nada foi alterado na pasta do jogo.")
            return result

        for d in (paks_dir, movies_dir):
            if not os.path.isdir(d):
                raise InstallError(f"Pasta não encontrada: {d}")
        os.makedirs(backup_movies, exist_ok=True)
        old = read_manifest(manifest_path, out)
        old_added = _names(_prop(old, "movies_added", []))
        old_ue = _prop(old, "ue4ss", None)

        # ---- 5. pak
        out.status("Instalando o pak na pasta do jogo…")
        out.step("Instalando o pak")
        pak_dst = os.path.join(paks_dir, PAK_NAME)
        copy_file_safe(pak_src, pak_dst)
        if not same_file(pak_src, pak_dst):
            raise InstallError(f"O pak copiado não confere: {pak_dst}")
        out.info(f"instalado: {pak_dst}")
        out.progress(0.50)

        # ---- 6. videos
        out.step("Instalando os vídeos em português (os originais vão para o backup)")
        added = []
        total_bytes = sum(os.path.getsize(source) for source, _ in plan) or 1
        done_bytes = 0
        for index, (source, name) in enumerate(plan, 1):
            out.status(f"Copiando vídeos {index}/{len(plan)}: {name}")
            target = os.path.join(movies_dir, name)
            bak = os.path.join(backup_movies, name)
            if same_file(source, target):
                out.info(f"já em português : {name}")
            else:
                if os.path.isfile(target):
                    if not os.path.isfile(bak):
                        copy_file_safe(target, bak)
                        out.info(f"backup feito    : {name}")
                elif not os.path.isfile(bak):
                    added.append(name)
                copy_file_safe(source, target)
                out.info(f"instalado       : {name}")
            if name in old_added and name not in added and not os.path.isfile(bak):
                added.append(name)
            done_bytes += os.path.getsize(source)
            out.progress(0.50 + 0.40 * done_bytes / total_bytes)

        # ---- 7. Engine.ini: liga a fonte das legendas (o asset esta no pak)
        out.status("Ajustando a fonte das legendas (Engine.ini)…")
        out.step("Fonte das legendas (Engine.ini)")
        old_ini = _prop(old, "engine_ini", None)
        ini_state = {"path": engine_ini_path, "backup": "", "file_created": False, "previous_value": ""}
        if old_ini and str(_prop(old_ini, "path", "")).lower() == engine_ini_path.lower():
            ini_state["backup"] = str(_prop(old_ini, "backup", ""))
            ini_state["file_created"] = bool(_prop(old_ini, "file_created", False))
            ini_state["previous_value"] = str(_prop(old_ini, "previous_value", ""))
        try:
            if subtitles:
                set_engine_ini_font(engine_ini_path, backup_ini, ini_state, out)
            else:
                # sem legendas o pak nao tem a fonte: a linha nao entra, e uma linha de antes sai
                out.info("legendas desligadas: a linha da fonte das legendas não é usada")
                done = unset_engine_ini_font(engine_ini_path, ini_state["previous_value"], ini_state["file_created"], out)
                if done in ("removed_file", "restored", "removed_line"):
                    ini_state["previous_value"] = ""
                if done == "removed_file":
                    ini_state["file_created"] = False
        except Exception as exc:
            result["warnings"] += 1
            out.note(f"Não consegui alterar o Engine.ini: {exc}")
            if subtitles:
                out.note("As legendas funcionam assim mesmo, mas com a letra pequena padrão do motor.")
                out.note(f"Para corrigir, acrescente estas duas linhas no fim de {engine_ini_path} :")
                out.note(f"   {INI_SECTION}")
                out.note(f"   {INI_KEY}={INI_VALUE}")
            else:
                out.note(f"Apague à mão a linha  {INI_KEY}={INI_VALUE}  em {engine_ini_path}")
        out.progress(0.92)

        # ---- 8. UE4SS (opcional)
        ue_state = {
            "installed_by_us": bool(_prop(old_ue, "installed_by_us", False)),
            "mod_installed": bool(_prop(old_ue, "mod_installed", False)),
            "mods_dir": str(_prop(old_ue, "mods_dir", "")),
        }
        ue_error = None
        if ue4ss:
            out.status("Instalando o UE4SS + lanterna…")
            out.step("UE4SS v4.0.0 + lanterna (PTFlashlight)")
            try:
                _install_ue4ss(win64_dir, work, ue4ss_zip, ue_state, out)
            except (InstallError, OSError, zipfile.BadZipFile) as exc:
                ue_error = exc
        out.progress(0.98)

        # ---- 9. registro da instalacao (usado para desinstalar)
        out.status("Gravando o registro da instalação…")
        manifest = {
            "version": 1,
            "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "install_dir": install_ch2,
            "pak": pak_dst,
            "movies": [name for _, name in plan],
            "movies_added": added,
            "engine_ini": ini_state,
            "ue4ss": ue_state,
            "subtitles": bool(subtitles),
        }
        _write_text_no_bom(manifest_path, json.dumps(manifest, indent=4))
        result.update(ue4ss=bool(ue_state["mod_installed"]), backup_movies=backup_movies, manifest=manifest_path)
        if ue_error is not None:
            raise UE4SSFailed("A dublagem e os textos em PT-BR foram instalados, mas o UE4SS + lanterna não: "
                              f"{ue_error}") from ue_error

        out.progress(1.0)
        out.status("Instalação concluída.")
        out.ok("Instalação concluída, com aviso (veja acima)." if result["warnings"] else "Instalação concluída.")
        out.info("")
        out.info("FALTA UM PASSO (uma vez só): na Steam, clique com o botão direito em Poppy Playtime >")
        out.info(f"Propriedades > Geral > Opções de inicialização e escreva:   {CULTURE_OPTION}")
        out.info("")
        out.info(f"Backup dos vídeos originais: {backup_movies}")
        if ue_state["mod_installed"]:
            out.info("Teclas: F = lanterna, F8 = limite de FPS, F10 (ou ~) = console.")
        return result
    finally:
        # a pasta temporaria contem arquivos derivados do jogo: nunca fica para tras
        shutil.rmtree(work, ignore_errors=True)


# ----------------------------------------------------------------------------- desinstalar
def uninstall(game_path=None, *, backup_dir=None, engine_ini=None, target_root=None,
              keep_backup=False, keep_ue4ss=False, log=None, progress=None, status=None) -> dict:
    """Desfaz a instalacao. Nao precisa do depot. Devolve {'warnings': n}."""
    out = Reporter(log, progress, status)
    out.progress(0.0)
    out.status("Procurando o jogo…")

    # ---- 1. pasta do jogo
    default_ini = default_engine_ini()
    if target_root:
        t = _clean(target_root)
        ch2 = os.path.join(t, CH2_REL)
        if not os.path.isdir(os.path.join(ch2, "Content", "Paks")):
            raise InstallError(f"Pasta de teste: falta {ch2}\\Content\\Paks")
        out.note(f"pasta de teste: {ch2}")
        is_real_game = False
        default_ini = os.path.join(t, r"Saved\Config\WindowsNoEditor\Engine.ini")       # teste: nunca o Engine.ini de verdade
    else:
        ch2 = _find_ch2(game_path, game_candidates(), STEAM_PAK_REL, "A pasta do jogo (Steam)")
        is_real_game = True
    out.info(f"pasta: {ch2}")

    root = root_arg(ch2)
    paks_dir = os.path.join(ch2, "Content", "Paks")
    movies_dir = os.path.join(ch2, "Content", "Movies")
    win64_dir = os.path.join(ch2, "Binaries", "Win64")
    backup_dir = _clean(backup_dir) if backup_dir else os.path.join(root, "PTBR_Backup")
    backup_movies = os.path.join(backup_dir, "Movies_EN")
    backup_config = os.path.join(backup_dir, "Config")
    manifest_path = os.path.join(backup_dir, MANIFEST_NAME)

    # ---- 2. jogo aberto?
    if is_real_game and is_game_running():
        raise GameRunning()

    manifest = read_manifest(manifest_path, out)
    if not manifest:
        out.note(f"Registro de instalação não encontrado em {backup_dir} : removendo o pak e restaurando "
                 "os vídeos que estiverem no backup.")
    warnings = 0

    # ---- 3. pak
    out.status("Removendo o pak do mod…")
    out.step("Pak")
    pak = os.path.join(paks_dir, PAK_NAME)
    if os.path.isfile(pak):
        _remove_file(pak)
        out.info(f"removido: {pak}")
    else:
        out.info(f"o pak não estava instalado: {pak}")
    out.progress(0.10)

    # ---- 4. videos
    out.step("Vídeos")
    restored = []
    added = _names(_prop(manifest, "movies_added", []))
    if os.path.isdir(backup_movies):
        names = _mp4_files(backup_movies)
        for i, name in enumerate(names):
            out.status(f"Restaurando vídeos {i + 1}/{len(names)}: {name}")
            source = os.path.join(backup_movies, name)
            copy_file_safe(source, os.path.join(movies_dir, name))
            restored.append(name)
            out.info(f"restaurado: {name}")
            if not keep_backup:
                _remove_file(source)
            out.progress(0.10 + 0.70 * (i + 1) / len(names))
    for name in added:
        # video que nao existia antes da instalacao: so sai se nao veio um original do backup
        target = os.path.join(movies_dir, name)
        if name not in restored and os.path.isfile(target):
            _remove_file(target)
            out.info(f"removido (não existia antes): {name}")
    left = [n for n in _names(_prop(manifest, "movies", [])) if n not in restored and n not in added]
    if not restored and not left:
        out.info("nenhum vídeo no backup para restaurar")
    if left:
        out.note(f"Sem backup para: {', '.join(left)}")
        out.note("Se esses vídeos estiverem em português, use na Steam: Propriedades > Arquivos instalados > "
                 "Verificar integridade.")
    out.progress(0.82)

    # ---- 5. Engine.ini: sai so a linha da fonte das legendas (o jogo pode ter mudado o resto desde a instalacao)
    out.status("Desfazendo o ajuste do Engine.ini…")
    out.step("Fonte das legendas (Engine.ini)")
    ini_info = _prop(manifest, "engine_ini", None)
    ini_path = str(_prop(ini_info, "path", ""))
    if target_root or not ini_path:
        ini_path = default_ini
    if engine_ini:
        ini_path = os.path.abspath(_clean(engine_ini))
    previous, created_by_us = "", False
    if ini_info and str(_prop(ini_info, "path", "")).lower() == ini_path.lower():
        previous = str(_prop(ini_info, "previous_value", ""))
        created_by_us = bool(_prop(ini_info, "file_created", False))
    try:
        unset_engine_ini_font(ini_path, previous, created_by_us, out)
        if not keep_backup:
            backup_ini = os.path.join(backup_config, "Engine.ini")
            if os.path.isfile(backup_ini):
                _remove_file(backup_ini)
            _remove_dir_if_empty(backup_config)
    except Exception as exc:
        warnings += 1
        out.note(f"Não consegui alterar o Engine.ini: {exc}")
        out.note(f"Apague à mão a linha  {INI_KEY}={INI_VALUE}  em {ini_path}")
    out.progress(0.88)

    # ---- 6. UE4SS / lanterna
    if keep_ue4ss:
        out.step("UE4SS: mantido")
    else:
        out.status("Removendo a lanterna e o UE4SS…")
        out.step("UE4SS / lanterna")
        ue = _prop(manifest, "ue4ss", None)
        by_us = bool(_prop(ue, "installed_by_us", False))
        mods_dirs = []
        recorded = str(_prop(ue, "mods_dir", ""))
        for md in ([recorded] if recorded else []) + [os.path.join(win64_dir, "ue4ss", "Mods"), os.path.join(win64_dir, "Mods")]:
            if md not in mods_dirs:
                mods_dirs.append(md)
        touched = False
        for md in mods_dirs:
            mod_dir = os.path.join(md, MOD_NAME)
            if os.path.isdir(mod_dir):
                _remove_tree(mod_dir)
                out.info(f"removido: {mod_dir}")
                touched = True
            if remove_mod_line(os.path.join(md, "mods.txt")):
                out.info(f"linha '{MOD_NAME}' removida de mods.txt")
                touched = True
        if by_us:
            for item in (os.path.join(win64_dir, "dwmapi.dll"), os.path.join(win64_dir, "ue4ss")):
                if os.path.isdir(item):
                    _remove_tree(item)
                elif os.path.exists(item):
                    _remove_file(item)
                else:
                    continue
                out.info(f"removido: {item}")
                touched = True
            # pasta que o UE4SS cria ao abrir o jogo; so sai se estiver vazia
            if _remove_dir_if_empty(os.path.join(paks_dir, "LogicMods")):
                out.info(r"removida a pasta vazia Content\Paks\LogicMods")
        elif os.path.exists(os.path.join(win64_dir, "ue4ss", "UE4SS.dll")) or os.path.exists(os.path.join(win64_dir, "UE4SS.dll")):
            out.note("O UE4SS não foi instalado por este instalador (ou não há registro): ele foi mantido.")
            out.note(f"Para remover manualmente, apague dwmapi.dll e a pasta ue4ss em: {win64_dir}")
        if not touched:
            out.info("nada do UE4SS / lanterna para remover")
    out.progress(0.96)

    # ---- 7. registro e pasta de backup
    if os.path.isfile(manifest_path):
        _remove_file(manifest_path)
    if not keep_backup:
        _remove_dir_if_empty(backup_movies)
        _remove_dir_if_empty(backup_dir)

    out.progress(1.0)
    out.status("Desinstalação concluída.")
    out.ok("Desinstalação concluída, com aviso (veja acima)." if warnings else "Desinstalação concluída.")
    out.info(f"Lembre de tirar  {CULTURE_OPTION}  das opções de inicialização do jogo na Steam.")
    return {"warnings": warnings}
