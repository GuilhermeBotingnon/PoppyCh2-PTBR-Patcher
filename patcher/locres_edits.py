"""Apply our label edits (data/locres_edits.json) to the user's own Portuguese Game.locres.

An edit is addressed by its text key. Two kinds:
    {"key": K, "text": "..."}                  replace the whole label with one we wrote
    {"key": K, "find": "a", "replace": "b"}    change one fragment of the text already in the file
"source_hash" (CRC of the English source string, as stored in the file next to the key) is checked
before editing, so an edit can never land on a key that now means something else.

Only localized text changes: keys, key order, key hashes and source hashes stay as they are, which
is verified from the re-parsed output before it is returned.
"""
import json
from pathlib import Path

from . import locres as L
from .soundwave import PatchError

DATA = Path(__file__).resolve().parent / "data" / "locres_edits.json"


def load_edits(path=DATA):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    return doc["namespace"], doc["expected_keys"], doc["edits"]


def apply_edits(src_bytes: bytes, path=DATA):
    """Returns (edited locres bytes, number of keys changed)."""
    namespace, expected_keys, edits = load_edits(path)
    loc, before = L.LocRes.parse(src_bytes), L.LocRes.parse(src_bytes)
    if len(loc) != expected_keys:
        raise PatchError(f"Game.locres (pt): {len(loc)} chaves, esperado {expected_keys} - build diferente do previsto")
    if loc.to_bytes() != src_bytes:
        raise PatchError("Game.locres (pt): o arquivo nao e regravado byte a byte; edicao recusada")
    entries = loc.as_dict()
    applied = {}
    for ed in edits:
        key = ed["key"]
        e = entries.get((namespace, key))
        if e is None:
            raise PatchError(f"Game.locres (pt): chave {key} nao existe neste build")
        if e.source_hash != int(ed["source_hash"], 16):
            raise PatchError(f"Game.locres (pt): a chave {key} mudou de texto-fonte neste build")
        old = e.text
        if "text" in ed:
            new = ed["text"]
        else:
            if old.count(ed["find"]) != 1:
                raise PatchError(f"Game.locres (pt): trecho esperado nao encontrado (uma vez) na chave {key}")
            new = old.replace(ed["find"], ed["replace"])
        if new == old or key in applied:
            raise PatchError(f"Game.locres (pt): edicao sem efeito ou repetida na chave {key}")
        loc.set_text(namespace, key, new)
        applied[key] = (old, new)

    out = loc.to_bytes()

    # ---- verify from the output bytes, against the original file
    got = L.LocRes.parse(out)
    b_items, g_items = list(before.items()), list(got.items())
    changed = {e.key: (b.text, e.text) for (_, b), (_, e) in zip(b_items, g_items) if b.text != e.text}
    hv = got.verify_hashes()
    checks = {
        "output round-trips": got.to_bytes() == out,
        "version and key count unchanged": got.version == before.version and len(got) == expected_keys
                                           and got.file_entries_count == before.file_entries_count,
        "keys, order and hashes unchanged": [(ns, e.key, e.key_hash, e.source_hash) for ns, e in b_items]
                                            == [(ns, e.key, e.key_hash, e.source_hash) for ns, e in g_items],
        "namespace hashes unchanged": [ns.name_hash for ns in before.namespaces] == [ns.name_hash for ns in got.namespaces],
        "changed set is exactly the edits": changed == applied,
        "refcounts consistent": sum(r for _, r in got.file_strings) == expected_keys and all(r > 0 for _, r in got.file_strings),
        "stored hashes valid": hv is None or (hv["keys_ok"] == hv["keys"] and hv["namespaces_ok"] == hv["namespaces"]),
    }
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise PatchError(f"Game.locres (pt): validacao falhou: {failed}")
    return out, len(applied)
