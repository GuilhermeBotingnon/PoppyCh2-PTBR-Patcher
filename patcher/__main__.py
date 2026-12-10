"""Command line: python -m patcher build|check ...

    python -m patcher build --game  <pasta "Poppy Playtime" da Steam>
                            --depot <pasta "depot_1817491" baixada com download_depot>
                            --out   <pasta de saida, fora da pasta do jogo>
    python -m patcher build --game ... --depot ... --dry-run      (build + verify, keep nothing)
    python -m patcher build ... --no-subtitles                    (no subtitle cues, no subtitle font)
    python -m patcher check --game ... --depot ...                (paths, key and pak indices only)

Nothing here writes to the game folder: installing the result is instalar.ps1's job.
"""
from __future__ import annotations

import argparse
import contextlib
import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m patcher", description="Poppy Playtime Chapter 2 - patcher PT-BR (mod de fa, nao oficial)")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def paths(p):
        p.add_argument("--game", required=True, help="pasta do jogo instalado pela Steam (a pasta 'Poppy Playtime')")
        p.add_argument("--depot", required=True, help="pasta do depot 2024 baixado (a pasta 'depot_1817491')")

    b = sub.add_parser("build", help="gera o pak do mod a partir dos seus arquivos do jogo")
    paths(b)
    g = b.add_mutually_exclusive_group(required=True)
    g.add_argument("--out", help="pasta onde gravar o pak (nunca a pasta do jogo)")
    g.add_argument("--dry-run", action="store_true", help="gera e confere tudo, mas nao guarda nada")
    b.add_argument("--work", help="pasta de trabalho (padrao: pasta temporaria, apagada no final)")
    b.add_argument("--keep-work", action="store_true", help="nao apagar a pasta de trabalho (arquivos intermediarios)")
    b.add_argument("--verbose", action="store_true", help="mostrar detalhes (ex.: cada letra adicionada na fonte)")
    b.add_argument("--no-subtitles", action="store_true",
                   help="gera o pak sem as legendas nas falas e sem a fonte das legendas")

    c = sub.add_parser("check", help="confere as pastas, encontra a chave e abre os dois paks; nao grava nada")
    paths(c)

    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(errors="backslashreplace")

    def log(msg):
        print(msg, flush=True)

    # imported here so that --help works even before the requirements are installed
    from . import keyfinder, pipeline, uepak
    from .soundwave import PatchError
    try:
        if args.cmd == "check":
            game = pipeline.resolve_root(args.game, pipeline.STEAM_PAK, "jogo (Steam)")
            depot = pipeline.resolve_root(args.depot, pipeline.DEPOT_PAK, "depot 2024")
            dub, steam = pipeline.open_paks(game, depot, log)
            log(f"  depot 2024: {len(dub.index)} arquivos de conteudo; jogo (Steam): {len(steam.index)}")
            dub.close(); steam.close()
            log("OK")
            return 0
        detail = (lambda m: log("    " + m)) if args.verbose else (lambda m: None)
        pipeline.build(args.game, args.depot, None if args.dry_run else args.out,
                       work_dir=args.work, keep_work=args.keep_work, log=log, detail=detail,
                       subtitles=not args.no_subtitles)
        return 0
    except (PatchError, uepak.PakError, keyfinder.KeyNotFound) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERRO de arquivo: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
