"""The whole build: user's game files in, mod pak out.

Inputs (read only, never modified):
    game   the installed Steam build (2022)           <game>/WindowsNoEditor/Playtime_Prototype4
    depot  the 2024 build fetched with download_depot <depot>/WindowsNoEditor/Playtime_Prototype4

Output: <out>/pakchunk99-WindowsNoEditor_P.pak (+ build_report.json). This module never writes
anywhere else than the output and work directories, and refuses to use a directory inside the
game or the depot for either.
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import struct
import tempfile
from pathlib import Path

from . import __version__
from . import keyfinder, locres_edits, soundwave, subfont, subtitles, uepak
from . import uasset as U
from .soundwave import PatchError

PROJECT = "Playtime_Prototype4"
GAME_SUBDIR = Path("WindowsNoEditor") / PROJECT
EXE = Path("Binaries") / "Win64" / "Playtime_Prototype4-Win64-Shipping.exe"
STEAM_PAK = Path("Content") / "Paks" / "Playtime_Prototype4-WindowsNoEditor.pak"
DEPOT_PAK = Path("Content") / "Paks" / "pakchunk0-WindowsNoEditor.pak"

CONTENT = PROJECT + "/Content/"                 # every path below is relative to this
MOUNT = "../../../" + CONTENT
PAK_NAME = "pakchunk99-WindowsNoEditor_P.pak"

L10N_PT = "L10N/pt/"
LOC_DIR = "Localization/Game/"
STEAM_FONT = "Ubuntu-Title.ufont"               # 2022: the face sits in the Content root
DEPOT_FONT = "Assets/Fonts/Ubuntu-Title.ufont"  # 2024
SUBS_MAP = Path(__file__).resolve().parent / "data" / "subs_map.json"

EXPECTED_WAVES = 82


def _no_progress(stage: str, done: int, total: int) -> None:
    """Default for the optional `progress(stage, done, total)` callback of build(): do nothing.
    Stages, in order: key, waves, subtitles, text, font, stage, pak, verify. The callback only
    reports where the build is; it never changes what is written."""


def resolve_root(path: str | Path, pak_rel: Path, what: str) -> Path:
    """Accept the folder the user sees (e.g. '...\\common\\Poppy Playtime' or '...\\depot_1817491')
    or any level down to Playtime_Prototype4; return the Playtime_Prototype4 folder."""
    base = Path(path)
    for cand in (base / GAME_SUBDIR, base / PROJECT, base):
        if (cand / pak_rel).is_file():
            return cand
    raise PatchError(f"{what}: nao encontrei {pak_rel} em {base} (nem em {base / GAME_SUBDIR})")


class Pak:
    """A game pak addressed by Content-relative, case-insensitive paths."""

    def __init__(self, path: Path, key: bytes | None):
        self.path = Path(path)
        self.pak = uepak.PakFile(self.path, key)
        self.pak.load_index()           # checks the index SHA-1, so a wrong key cannot get past here
        prefix = "/".join(uepak._mount_parts(self.pak.mount))
        prefix = prefix + "/" if prefix else ""
        self.index = {}                 # lower-cased Content-relative path -> (Content-relative path, pak key)
        self.outside = {}               # lower-cased full path of everything else (engine content) -> pak key
        for rel in self.pak.entries:
            full = prefix + rel
            if full.startswith(CONTENT):
                self.index[full[len(CONTENT):].lower()] = (full[len(CONTENT):], rel)
            else:
                self.outside[full.lower()] = rel
        self._f = open(self.path, "rb")

    def close(self):
        self._f.close()

    def has(self, rel: str) -> bool:
        return rel.lower() in self.index

    def _extract(self, key: str) -> bytes:
        out = io.BytesIO()
        self.pak.extract_entry(self._f, self.pak.entries[key], out)
        return out.getvalue()

    def read(self, rel: str) -> bytes:
        hit = self.index.get(rel.lower())
        if hit is None:
            raise PatchError(f"{self.path.name}: arquivo nao encontrado no pak: {CONTENT}{rel}")
        return self._extract(hit[1])

    def read_outside(self, full: str) -> bytes | None:
        """A file outside the project's Content (e.g. 'Engine/Content/...'), or None."""
        key = self.outside.get(full.lower())
        return None if key is None else self._extract(key)

    def list(self, prefix: str, suffix: str = "") -> list[str]:
        """Content-relative paths (original case) below `prefix` ending in `suffix`."""
        p = prefix.lower()
        return sorted(orig for low, (orig, _) in self.index.items() if low.startswith(p) and low.endswith(suffix))


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_paks(game: Path, depot: Path, log):
    """Find the key in the user's executables and open both paks with it."""
    depot_exe, game_exe = depot / EXE, game / EXE
    if not depot_exe.is_file():
        raise PatchError(f"executavel do build 2024 nao encontrado: {depot_exe}")
    key = keyfinder.find_key([depot_exe, game_exe], depot / DEPOT_PAK, log)
    dub = Pak(depot / DEPOT_PAK, key)
    block = keyfinder.index_first_block(game / STEAM_PAK)
    steam_key = key
    if block is not None and (key is None or not keyfinder.key_opens(key, block)):
        steam_key = keyfinder.find_key([game_exe, depot_exe], game / STEAM_PAK, log)
    steam = Pak(game / STEAM_PAK, steam_key)
    return dub, steam


def stage_waves(dub: Pak, steam: Pak, log, progress=_no_progress) -> tuple[dict, dict]:
    """Format-key patch of every Portuguese SoundWave. Returns (files, {stem: duration})."""
    files, durations, skipped = {}, {}, []
    stems = sorted({p[len(L10N_PT):].rsplit(".", 1)[0] for p in dub.list(L10N_PT, ".uasset")})
    headers = {stem: dub.read(L10N_PT + stem + ".uasset") for stem in stems}
    classes = {stem: soundwave.export_class(headers[stem]) for stem in stems}
    total = sum(1 for cls in classes.values() if cls == "SoundWave")       # only so that progress can say "n/82"
    for stem in stems:
        pt_hdr, cls = headers[stem], classes[stem]
        if cls != "SoundWave":
            skipped.append((stem, cls))     # FileMediaSource: the videos are replaced as loose files instead
            continue
        progress("waves", len(durations) + 1, total)
        if not steam.has(stem + ".uasset"):
            raise PatchError(f"{stem}: o build da Steam nao tem este audio (build diferente do previsto)")
        hdr, uexp, info = soundwave.patch_format_key(
            stem, pt_hdr, dub.read(L10N_PT + stem + ".uexp"),
            steam.read(stem + ".uasset"), steam.read(stem + ".uexp"))
        files[stem + ".uasset"], files[stem + ".uexp"] = hdr, uexp
        durations[stem] = info["duration"]
    log(f"  {len(durations)} audios PT corrigidos (chave de formato OGG); "
        f"{len(skipped)} outros assets ignorados ({', '.join(sorted({c for _, c in skipped})) or '-'})")
    if len(durations) != EXPECTED_WAVES:
        log(f"  AVISO: esperava {EXPECTED_WAVES} audios; o depot baixado pode ser de outra versao")
    return files, durations


def stage_subtitles(dub: Pak, files: dict, durations: dict, log, progress=_no_progress) -> int:
    """Read text + timings from the user's 2024 DataTables and inject them as native cues."""
    subs_map = json.loads(SUBS_MAP.read_text(encoding="utf-8"))
    missing = [s for s in subs_map if s not in durations]
    if missing:
        raise PatchError(f"audios mapeados para legenda que nao existem no depot: {missing[:5]}")
    tables, total = {}, 0
    for n, stem in enumerate(sorted(subs_map), 1):
        progress("subtitles", n, len(subs_map))
        m = subs_map[stem]
        table = m["table"]
        if table not in tables:
            path = subtitles.table_path(table)
            tables[table] = subtitles.read_table(dub.read(path + ".uasset"), dub.read(path + ".uexp"))
        rows = subtitles.rows_for(tables[table], table, m["ids"])
        hdr, uexp, rep = subtitles.add_subtitles(stem, files[stem + ".uasset"], files[stem + ".uexp"], rows, durations[stem])
        files[stem + ".uasset"], files[stem + ".uexp"] = hdr, uexp
        total += rep["cues"]
    unmapped = sorted(s.rsplit("/", 1)[-1] for s in durations if s not in subs_map)
    log(f"  legendas lidas de {len(tables)} tabelas do build 2024: {len(subs_map)} audios, {total} marcacoes"
        + (f"; sem legenda: {', '.join(unmapped)}" if unmapped else ""))
    return total


def stage_localization(dub: Pak, files: dict, log) -> None:
    for rel in ("Game.locmeta", "en/Game.locres"):
        files[LOC_DIR + rel] = dub.read(LOC_DIR + rel)
    out, n = locres_edits.apply_edits(dub.read(LOC_DIR + "pt/Game.locres"))
    files[LOC_DIR + "pt/Game.locres"] = out
    log(f"  textos da interface: Game.locres (pt) do build 2024 com {n} rotulos ajustados")


def stage_font(dub: Pak, steam: Pak, files: dict, log, detail) -> None:
    try:
        from . import font
    except ImportError as exc:
        raise PatchError(f"dependencia ausente para a fonte ({exc.name}); rode: pip install -r requirements.txt") from exc
    try:
        data, added = font.build_font(steam.read(STEAM_FONT), dub.read(DEPOT_FONT), detail)
    except ValueError as exc:
        raise PatchError(f"fonte Ubuntu-Title: {exc}") from exc
    files[STEAM_FONT] = data
    log(f"  fonte Ubuntu-Title de 2022 + {added} letras acentuadas montadas a partir da fonte de 2024")


def stage_subtitle_font(steam: Pak, files: dict, log) -> None:
    """Clone the user's own 2022 UFont into /Game/PTBR/PTBR_SubtitleFont (see subfont.py)."""
    missing = [rel for rel in (subfont.SOURCE + ".uasset", subfont.SOURCE + ".uexp",
                               subfont.FACE + ".uasset", subfont.FACE + ".uexp", subfont.FACE + ".ufont") if not steam.has(rel)]
    if missing:
        raise PatchError(f"fonte das legendas: o pak do jogo nao tem {missing}")
    names = [subfont.TARGET + ".uasset", subfont.TARGET + ".uexp"]
    if any(steam.has(rel) for rel in names) or any(rel in files for rel in names):
        raise PatchError(f"fonte das legendas: {subfont.NEW_PKG} ja existe")
    hdr0, uexp0 = steam.read(subfont.SOURCE + ".uasset"), steam.read(subfont.SOURCE + ".uexp")
    ref = steam.read_outside(subfont.REFERENCE + ".uasset"), steam.read_outside(subfont.REFERENCE + ".uexp")
    try:
        hdr1, uexp1, info = subfont.build(hdr0, uexp0, subfont.SIZE)
        ref_tag = subfont.reference_tag(*ref) if None not in ref else None
        checks = subfont.verify(hdr0, uexp0, hdr1, uexp1, subfont.SIZE, info, ref_tag)
    except (ValueError, KeyError, IndexError, struct.error, U.PropError) as exc:
        raise PatchError(f"fonte das legendas ({subfont.OLD_OBJ}): {exc}") from exc
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise PatchError(f"fonte das legendas: verificacao falhou: {failed[:3]}")
    files[names[0]], files[names[1]] = hdr1, uexp1
    log(f"  fonte das legendas: {subfont.NEW_PKG} criada a partir de {subfont.OLD_OBJ} do seu jogo, "
        f"tamanho {subfont.SIZE} ({len(checks)} verificacoes ok)")


def write_and_verify(files: dict, stage_dir: Path, pak_path: Path, log, progress=_no_progress) -> dict:
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    for n, (rel, data) in enumerate(files.items(), 1):
        dest = stage_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        progress("stage", n, len(files))
    progress("pak", 0, len(files))
    info = uepak.create_pak(str(stage_dir), str(pak_path), MOUNT,
                            progress=lambda done, total: progress("pak", done, total))
    # read the pak back with a fresh reader: every entry must be exactly the staged bytes
    back = uepak.PakFile(pak_path)
    back.load_index()
    bad = []
    for n, rel in enumerate(files, 1):
        if rel not in back.entries or back.read(rel) != files[rel]:
            bad.append(rel)
        progress("verify", n, len(files))
    if bad or set(back.entries) != set(files) or back.mount != MOUNT or back.warnings:
        raise PatchError(f"o pak gerado nao confere com os arquivos preparados: {bad[:5] or back.warnings}")
    log(f"  {pak_path.name}: {info['files']} arquivos, {info['size']} bytes, relido e conferido")
    return info


def build(game_dir, depot_dir, out_dir=None, work_dir=None, keep_work=False, log=print, detail=lambda *a: None,
          subtitles=True, progress=None) -> dict:
    """Run every step. `out_dir=None` is a dry run: the pak is built and verified in the work
    directory and then discarded. Returns the build report.

    `subtitles=False` leaves the subtitle cues out of the audio assets and does not create the
    subtitle font asset (so the Engine.ini line is not needed either); everything else is the same.

    `progress(stage, done, total)`, if given, is called as the build advances (see _no_progress);
    it is for progress bars only and has no effect on the output."""
    progress = progress or _no_progress
    game = resolve_root(game_dir, STEAM_PAK, "jogo (Steam)")
    depot = resolve_root(depot_dir, DEPOT_PAK, "depot 2024")
    if game.resolve() == depot.resolve():
        raise PatchError("a pasta do jogo e a pasta do depot sao a mesma")
    protected = (Path(game_dir), game, Path(depot_dir), depot)
    for label, d in (("saida", out_dir), ("trabalho", work_dir)):
        if d is not None and any(_inside(Path(d), root) for root in protected):
            raise PatchError(f"a pasta de {label} nao pode ficar dentro da pasta do jogo nem do depot: {d}")

    own_work = work_dir is None
    work = Path(tempfile.mkdtemp(prefix="poppy_ptbr_")) if own_work else Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    out = Path(out_dir) if out_dir is not None else work / "out"
    out.mkdir(parents=True, exist_ok=True)
    pak_path = out / PAK_NAME
    dub = steam = None
    try:
        log("[1/6] Chave e indices dos paks (lidos dos seus proprios arquivos)")
        progress("key", 0, 1)
        dub, steam = open_paks(game, depot, log)
        progress("key", 1, 1)
        files: dict[str, bytes] = {}
        log("[2/6] Dublagem")
        wave_files, durations = stage_waves(dub, steam, log, progress)
        files.update(wave_files)
        log("[3/6] Legendas")
        if subtitles:
            cues = stage_subtitles(dub, files, durations, log, progress)
        else:
            cues = 0
            log("  legendas desligadas: os audios ficam sem marcacoes de legenda")
        log("[4/6] Textos da interface")
        progress("text", 0, 1)
        stage_localization(dub, files, log)
        progress("text", 1, 1)
        log("[5/6] Fontes")
        progress("font", 0, 2)
        stage_font(dub, steam, files, log, detail)
        progress("font", 1, 2)
        if subtitles:
            stage_subtitle_font(steam, files, log)
        else:
            log("  fonte das legendas: nao criada (legendas desligadas)")
        progress("font", 2, 2)
        log("[6/6] Pak")
        info = write_and_verify(files, work / "stage", pak_path, log, progress)
        report = {
            "patcher_version": __version__,
            "pak": PAK_NAME,
            "pak_size": info["size"],
            "pak_sha256": _sha256(pak_path.read_bytes()),
            "mount": MOUNT,
            "waves": len(durations),
            "subtitles": bool(subtitles),
            "subtitle_cues": cues,
            "subtitle_font": {"object_path": subfont.OBJECT_PATH, "size": subfont.SIZE,
                              "engine_ini": "[/Script/Engine.Engine] SubtitleFontName=" + subfont.OBJECT_PATH}
                             if subtitles else None,
            "files": {rel: {"size": len(data), "sha256": _sha256(data)} for rel, data in sorted(files.items())},
        }
        if out_dir is not None:
            (out / "build_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            log(f"Pronto: {pak_path}")
        else:
            log("Simulacao concluida: o pak foi gerado e conferido, e descartado em seguida.")
        log(f"SHA-256 do pak: {report['pak_sha256']}")
        return report
    finally:
        for p in (dub, steam):
            if p is not None:
                p.close()
        # game-derived intermediates never outlive the run unless the caller asks for them
        if keep_work:
            log(f"Arquivos de trabalho mantidos em: {work}")
        elif own_work:
            shutil.rmtree(work, ignore_errors=True)
        else:
            shutil.rmtree(work / "stage", ignore_errors=True)
            if out_dir is None:
                shutil.rmtree(work / "out", ignore_errors=True)
