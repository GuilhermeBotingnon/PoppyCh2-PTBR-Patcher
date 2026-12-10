"""Cooked UE4.27 SoundWave pairs (.uasset + .uexp): parsing, name-map renames and the
compressed-format-key patch that makes a 2024 Portuguese wave playable in the 2022 build.

Why the patch is needed: the 2022 runtime looks the cooked audio up under its own platform
format key ("OGG10000-1-1-1-1-1"). The 2024 files store the same inline OGG data under
"OGG00000000", so an unpatched 2024 wave loads fine but is silent.
"""
import struct

from . import uasset as U

OLD_KEY, NEW_KEY = "OGG00000000", "OGG10000-1-1-1-1-1"
L10N_PREFIX = "/Game/L10N/pt/"


class PatchError(Exception):
    """An asset does not have the structure this patcher was written (and verified) for."""


def load(hdr: bytes, uexp: bytes):
    a = U.parse(hdr)
    a.uexp = uexp
    a.hdr = hdr
    return a


def parse_export(a):
    """Returns dict with props and class-specific tail parse for the single export."""
    e = a.exports[0]
    start = e["serial_off"] - a.total_header_size
    end = start + e["serial_size"]
    out = {"start": start, "end": end, "uexp_len": len(a.uexp), "tail_tag": a.uexp[-4:].hex()}
    props, pos = U.read_props(a, a.uexp, start, end)
    out["props"] = props
    r = U.R(a.uexp, pos)
    has_guid = r.i32()
    out["obj_guid"] = has_guid
    if has_guid: r.take(16)
    cls = U.index_name(a, e["cls"])
    out["cls"] = cls
    if cls == "SoundWave":
        out["bCooked"] = r.i32()
        # decide layout by peeking: non-streaming => FFormatContainer
        n = r.i32(); out["num_formats"] = n; fmts = []
        for _ in range(n):
            name = a.fname(r); flags = r.u32()
            if flags & 0x2000: cnt, disk = r.i64(), r.i64()
            else: cnt, disk = r.i32(), r.i32()
            off = r.i64()
            if flags & 0x8000: r.take(2)
            inline = not (flags & 0x0001) and not (flags & 0x0100)
            payload_off = r.p if inline else None
            head = bytes(a.uexp[r.p:r.p + 4]) if inline else b""
            if inline: r.take(disk)
            fmts.append(dict(name=name, flags=hex(flags), count=cnt, disk=disk, off=off, inline=inline, head=head, payload_off=payload_off,
                             off_minus_hdr=off - a.total_header_size))
        out["formats"] = fmts
        out["guid"] = r.take(16).hex()
    out["consumed_to"] = r.p
    out["leftover"] = end - r.p
    return out


# ---------------------------------------------------------------- name-map rename
def summary_positions(data):
    """Byte positions of the offset fields inside FPackageFileSummary (unversioned 4.27 cooked)."""
    r = U.R(data); pos = {}
    r.u32(); legacy = r.i32()
    if legacy != -4: r.i32()
    r.i32(); r.i32()
    if legacy <= -2:
        for _ in range(r.i32()): r.take(20)
    pos["total_header_size"] = r.p; r.i32()
    r.fstr(); flags = r.u32()
    r.i32(); pos["name_off"] = r.p; r.i32()
    if not flags & 0x80000000: r.fstr()
    r.i32(); pos["gather_off"] = r.p; r.i32()
    r.i32(); pos["export_off"] = r.p; r.i32()
    r.i32(); pos["import_off"] = r.p; r.i32()
    pos["depends_off"] = r.p; r.i32()
    r.i32(); pos["softref_off"] = r.p; r.i32()
    pos["searchable_off"] = r.p; r.i32()
    pos["thumb_off"] = r.p; r.i32()
    r.take(16)
    if not flags & 0x80000000: r.take(16)
    for _ in range(r.i32()): r.take(8)
    for _ in range(2): r.take(10); r.fstr()
    r.u32()
    if r.i32(): raise ValueError("compressed chunks")
    r.u32()
    for _ in range(r.i32()): r.fstr()
    if legacy > -7: r.i32()
    pos["assetreg_off"] = r.p; r.i32()
    pos["bulk_start"] = r.p; r.i64()
    pos["worldtile_off"] = r.p; r.i32()
    for _ in range(r.i32()): r.i32()
    r.i32(); pos["preload_off"] = r.p; r.i32()
    return pos


def name_entries(data, a):
    """[(start, end, name)] byte ranges of each name-map entry (FString + 4 hash bytes)."""
    r = U.R(data, a.name_off); out = []
    for _ in range(a.name_count):
        s = r.p; name = r.fstr(); r.take(4); out.append((s, r.p, name))
    return out


def entry_bytes(name, hashes):
    raw = name.encode("ascii") + b"\0"
    return struct.pack("<i", len(raw)) + raw + hashes


def rename(hdr, uexp, renames, bulk_offset_positions=()):
    """renames: {old_name: (new_name, 4 hash bytes)}. bulk_offset_positions: positions inside uexp of
    int64 FByteBulkData.BulkDataOffsetInFile values that are absolute (header-relative) and must follow the header size.
    Returns (new_hdr, new_uexp, delta)."""
    a = U.parse(hdr)
    ents = name_entries(hdr, a)
    todo = dict(renames)
    blob = bytearray()
    for s, e, name in ents:
        if name in todo:
            new, hashes = todo.pop(name); blob += entry_bytes(new, hashes)
        else:
            blob += hdr[s:e]
    if todo: raise ValueError(f"names not found: {sorted(todo)}")
    names_start, names_end = ents[0][0], ents[-1][1]
    delta = len(blob) - (names_end - names_start)
    out = bytearray(hdr[:names_start] + bytes(blob) + hdr[names_end:])
    pos = summary_positions(hdr)
    if a.summary_end > names_start or max(pos.values()) + 4 > a.summary_end: raise ValueError("summary overlaps name map")
    for field, p in pos.items():
        if field == "name_off": continue
        fmt = "<q" if field == "bulk_start" else "<i"
        v = struct.unpack_from(fmt, out, p)[0]
        if field == "total_header_size" or v >= names_end:
            struct.pack_into(fmt, out, p, v + delta)
        elif v > names_start:
            raise ValueError(f"{field}={v} points inside the name map")
    exp_off = a.export_off + delta
    for i in range(a.export_count):
        p = exp_off + i * 104 + 36
        v = struct.unpack_from("<q", out, p)[0]
        if v != a.exports[i]["serial_off"]: raise ValueError("export table position mismatch")
        struct.pack_into("<q", out, p, v + delta)
    ux = bytearray(uexp)
    for p in bulk_offset_positions:
        v = struct.unpack_from("<q", ux, p)[0]
        struct.pack_into("<q", ux, p, v + delta)
    return bytes(out), bytes(ux), delta


# ---------------------------------------------------------------- layout invariants
INVARIANTS_INFO_ONLY = ("zero_offsets(gather,softref,searchable,thumb,worldtile)", "assetreg_bytes", "leftover")


def invariants(hdr, uexp):
    """Layout facts that hold for every genuine cooked single-export asset in both builds."""
    a = load(hdr, uexp)
    e = a.exports[0]
    ents = name_entries(hdr, a)
    res = {
        "hdr_len==total_header_size": len(hdr) == a.total_header_size,
        "name_off==summary_end": a.name_off == a.summary_end,
        "import_off==names_end": a.import_off == ents[-1][1],
        "export_off==import_end": a.export_off == a.import_off + 28 * a.import_count,
        "depends_off==export_end": a.depends_off == a.export_off + 104 * a.export_count,
        "assetreg_off==depends_end": a.assetreg_off == a.depends_off + 4 * a.export_count,
        "preload_off==assetreg_off+4": a.preload_off == a.assetreg_off + 4,
        "preload_end==hdr_len": a.preload_off + 4 * a.preload_count == len(hdr),
        "export0.serial_off==hdr_len": e["serial_off"] == len(hdr),
        "export0.serial_size==uexp-4": e["serial_size"] == len(uexp) - 4,
        "bulk_start==hdr+uexp-4": a.bulk_start == len(hdr) + len(uexp) - 4,
        "zero_offsets(gather,softref,searchable,thumb,worldtile)": (a.gather_off, a.softref_off, a.searchable_off, a.thumb_off, a.worldtile_off),
        "assetreg_bytes": hdr[a.assetreg_off:a.assetreg_off + 4].hex(),
        "names_ascii": all(n.isascii() for n in a.names),
    }
    x = parse_export(a)
    if x["cls"] == "SoundWave":
        f = x["formats"][0]
        res["bulk_off==hdr+payload_pos"] = f["off"] == len(hdr) + f["payload_off"]
        res["count==disk"] = f["count"] == f["disk"]
        res["leftover"] = x["leftover"]
    return res


def invariants_hold(inv):
    return all(v is True for k, v in inv.items() if k not in INVARIANTS_INFO_ONLY) and inv["leftover"] == 0


# ---------------------------------------------------------------- the format-key patch
def export_class(hdr: bytes) -> str:
    a = U.parse(hdr)
    return U.index_name(a, a.exports[0]["cls"]) if a.exports else ""


def patch_format_key(stem, pt_hdr, pt_uexp, base_hdr, base_uexp):
    """Turn the 2024 Portuguese SoundWave `stem` (path below L10N/pt, no extension) into a drop-in
    replacement for the 2022 asset of the same path.

    Two name-map entries are renamed (the format key, and the package self-name so it matches the
    base path) and every offset that moves is fixed up. The audio payload is not touched.
    Returns (new_hdr, new_uexp, info). Raises PatchError when the pair is not what was verified."""
    p, b = load(pt_hdr, pt_uexp), load(base_hdr, base_uexp)
    xp, xb = parse_export(p), parse_export(b)
    if xp["cls"] != "SoundWave" or xb["cls"] != "SoundWave":
        raise PatchError(f"{stem}: not a SoundWave in both builds ({xp['cls']} / {xb['cls']})")
    same_shape = ([(e["name"], U.index_path(p, e["cls"])) for e in p.exports] == [(e["name"], U.index_path(b, e["cls"])) for e in b.exports]
                  and sorted(U.import_path(p, -(i + 1)) for i in range(len(p.imports))) == sorted(U.import_path(b, -(i + 1)) for i in range(len(b.imports))))
    imports_native = all(U.import_package(p, -(i + 1)).startswith("/Script/") for i in range(len(p.imports)))
    pv = {q["name"]: U.simple_value(p, q) for q in xp["props"]}; bv = {q["name"]: U.simple_value(b, q) for q in xb["props"]}
    fp, fb = xp["formats"][0], xb["formats"][0]
    ok = (same_shape and imports_native and fb["name"] == NEW_KEY and fp["name"] == OLD_KEY and fp["flags"] == fb["flags"]
          and fp["head"] == b"OggS" and xp["num_formats"] == 1 and xp["leftover"] == 0 and pv.get("NumChannels") == bv.get("NumChannels"))
    if not ok:
        raise PatchError(f"{stem}: unexpected SoundWave structure (format keys {fp['name']!r} / {fb['name']!r})")
    base_hash = {n: b.hdr[e2 - 4:e2] for s2, e2, n in name_entries(b.hdr, b)}
    # FName numbering: a package called X_1 stores its self-name as "X" (+ number), so match by prefix
    l10n = [n for n in p.names if n.startswith("/Game/L10N/")]
    if len(l10n) != 1 or not (L10N_PREFIX + stem).startswith(l10n[0]):
        raise PatchError(f"{stem}: unexpected package self path {l10n}")
    self_old = l10n[0]; self_new = "/Game/" + self_old[len(L10N_PREFIX):]
    if self_new not in base_hash:
        raise PatchError(f"{stem}: base package self path missing")
    renames = {OLD_KEY: (NEW_KEY, base_hash[NEW_KEY]), self_old: (self_new, base_hash[self_new])}
    new_hdr, new_uexp, delta = rename(p.hdr, p.uexp, renames, [fp["payload_off"] - 8])
    # ---- validation of the patched pair
    q = load(new_hdr, new_uexp); xq = parse_export(q)
    inv = invariants(new_hdr, new_uexp)
    changed = [i for i in range(len(new_uexp)) if new_uexp[i] != p.uexp[i]] if len(new_uexp) == len(p.uexp) else None
    checks = {
        "delta==-1": delta == len(NEW_KEY) - len(OLD_KEY) + len(self_new) - len(self_old) == -1,
        "names renamed only": q.names == [{OLD_KEY: NEW_KEY, self_old: self_new}.get(n, n) for n in p.names],
        "imports unchanged": q.imports == p.imports,
        "exports unchanged except offset": [{k: v2 for k, v2 in e.items() if k != "serial_off"} for e in q.exports] == [{k: v2 for k, v2 in e.items() if k != "serial_off"} for e in p.exports],
        "format key now base key": xq["formats"][0]["name"] == NEW_KEY == fb["name"],
        "props identical": [(z["name"], z["type"], z["raw"]) for z in xq["props"]] == [(z["name"], z["type"], z["raw"]) for z in xp["props"]],
        "ogg payload identical": new_uexp[xq["formats"][0]["payload_off"]:][:fp["disk"]] == p.uexp[fp["payload_off"]:][:fp["disk"]],
        "uexp differs only in bulk offset field": bool(changed) and all(fp["payload_off"] - 8 <= i < fp["payload_off"] for i in changed),
        "name entry bytes == base entry bytes": all(new_hdr[s2:e2] == next(b.hdr[s3:e3] for s3, e3, n3 in name_entries(b.hdr, b) if n3 == n) for s2, e2, n in name_entries(new_hdr, q) if n in (NEW_KEY, self_new)),
        "all cooker layout invariants": invariants_hold(inv),
        "no L10N string left in header": b"L10N" not in new_hdr,
    }
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise PatchError(f"{stem}: patched SoundWave failed validation: {failed}")
    info = {"duration": pv.get("Duration"), "base_duration": bv.get("Duration"), "checks": len(checks)}
    return new_hdr, new_uexp, info
