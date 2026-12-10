"""Native USoundWave subtitles for the Portuguese voice lines.

The 2022 build has no subtitle system of its own, but the engine does: a SoundWave may carry
Subtitles[] (FSubtitleCue: Text + Time) plus bManualWordWrap / bSingleLine, and the engine shows
them while the wave plays. The 2024 build keeps its subtitle lines in DataTables under
/Game/SubtitlesData/. This module READS the Portuguese text and the timings from the user's own
2024 DataTables at patch time and writes them as cues into the staged SoundWave pairs.

Nothing in this repository contains subtitle text: data/subs_map.json only says which rows of
which table belong to which wave (asset path -> table name + row numbers).
"""
import hashlib
import struct

from . import namehash
from . import props as P
from . import soundwave as SW
from . import uasset as U
from .soundwave import PatchError

TABLE_DIR = "SubtitlesData/"
TABLE_PREFIX = "Formatted_Poppy_Playtime_Chapter_2_-_Subtitles_Closed_Captioning_-_"

GAP = 0.30            # seconds of silence after which a blank cue clears the line
FIT_SLACK = 0.35      # a row timeline may run this much past the end of the wave
CHAR_MAP = {"…": "...", "’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "}

# One Portuguese wave is shorter than its row timeline (the timings were authored for the English
# audio): its cue times are compressed to fit, leaving SCALE_MARGIN seconds at the end.
SCALE_STEM = "cutout_candy_cat_04"
SCALE_MARGIN = 0.2


# ---------------------------------------------------------------- reading the 2024 DataTables
def table_path(table):
    """Pak-relative path (below Content/, no extension) of a subtitle DataTable."""
    return TABLE_DIR + TABLE_PREFIX + table


def read_table(hdr, uexp):
    """Rows of a cooked DataTable as dicts: {"row": name, <column>: value, ...}.
    Column names are the part of the user-struct property name before its first '_'."""
    a = U.parse(hdr); x = uexp
    e = a.exports[0]; off = e["serial_off"] - a.total_header_size; end = off + e["serial_size"]
    props, p = U.read_props(a, x, off, end)
    r = U.R(x, p)
    r.i32()                     # object guid flag
    nrows = r.i32()
    rows = []
    for _ in range(nrows):
        rn = a.fname(r)
        rp, np_ = U.read_props(a, x, r.p, end)
        r.p = np_
        row = {"row": rn}
        for q in rp:
            key = q["name"].split("_")[0]
            v = U.simple_value(a, q)
            if q["type"] == "TextProperty" and isinstance(v, dict):
                row[key] = v.get("src", v.get("invariant", v))
            else:
                row[key] = v
        rows.append(row)
    return rows


def rows_for(table_rows, table, ids):
    """[{id, t, d, pt}] for the given row numbers, read from the user's table."""
    by_name = {r["row"]: r for r in table_rows}
    out = []
    for n in ids:
        r = by_name.get(f"Subtitle#{n}")
        if r is None:
            raise PatchError(f"tabela {table}: linha Subtitle#{n} nao existe neste build")
        pt = r.get("PORTUGUESE") or ""
        t, d = r.get("StartTime"), r.get("Duration")
        if not isinstance(pt, str) or not isinstance(t, float) or not isinstance(d, float):
            raise PatchError(f"tabela {table}: linha Subtitle#{n} sem as colunas PORTUGUESE/StartTime/Duration esperadas")
        out.append({"id": n, "t": t, "d": d, "pt": pt})
    return out


# ---------------------------------------------------------------- cues
def norm_text(s):
    for k, v in CHAR_MAP.items(): s = s.replace(k, v)
    s = s.strip()
    bad = [c for c in s if ord(c) > 255 or 0x80 <= ord(c) <= 0x9F]
    if bad: raise ValueError(f"character outside the engine subtitle font (Latin-1): {bad!r} in {s!r}")
    return s


def build_cues(rows, duration):
    """rows: [{t, d, pt}] -> [(time, text)], first cue always at 0.0 (FSubtitleManager skips sets whose first cue is in the future)."""
    cues = []
    live = [r for r in rows if r["pt"].strip()]
    for i, r in enumerate(live):
        t = round(float(r["t"]), 3); end = round(t + float(r["d"]), 3)
        if not cues and t > 0.05: cues.append((0.0, ""))
        if not cues: t = 0.0
        if cues and t <= cues[-1][0]: raise ValueError("non-increasing cue time")
        if t >= duration: raise ValueError(f"cue at {t}s is past the end of the wave ({duration}s)")
        cues.append((t, norm_text(r["pt"])))
        nxt = float(live[i + 1]["t"]) if i + 1 < len(live) else duration
        if end < nxt - GAP and end > t: cues.append((end, ""))
    return cues


def scaled_rows(rows, duration):
    last_end = max(float(r["t"]) + float(r["d"]) for r in rows)
    f = (duration - SCALE_MARGIN) / last_end
    return [dict(r, t=float(r["t"]) * f, d=float(r["d"]) * f) for r in rows], f


# ---------------------------------------------------------------- serialisation
def fstring(s):
    if s == "": return struct.pack("<i", 1) + b"\0"          # cooked form of an empty-but-present string
    if s.isascii(): b = s.encode("ascii") + b"\0"; return struct.pack("<i", len(b)) + b
    b = s.encode("utf-16-le") + b"\0\0"; return struct.pack("<i", -(len(b) // 2)) + b


def ftext(text, key):
    if text == "": return struct.pack("<Ib", 0, -1) + struct.pack("<i", 0)      # empty FText: history None, no invariant string
    return struct.pack("<Ib", 0, 0) + fstring("") + fstring(key) + fstring(text)  # Base history: ns "", key, source


class Names:
    def __init__(self, a): self.names = list(a.names); self.added = []
    def idx(self, n):
        if n not in self.names: self.names.append(n); self.added.append(n)
        return self.names.index(n)
    def fn(self, n): return struct.pack("<ii", self.idx(n), 0)


def tag(N, name, typ, value, extra=b""):
    """FPropertyTag (UE4.27): Name, Type, Size, ArrayIndex, type-specific extra, HasPropertyGuid(0), value."""
    return N.fn(name) + N.fn(typ) + struct.pack("<ii", len(value), 0) + extra + b"\0" + value


def subtitle_props(N, cues, key_prefix):
    elems = b""
    for i, (t, text) in enumerate(cues):
        key = hashlib.md5(f"{key_prefix}#{i}".encode()).hexdigest().upper()
        elems += tag(N, "Text", "TextProperty", ftext(text, key)) + tag(N, "Time", "FloatProperty", struct.pack("<f", t)) + N.fn("None")
    inner = N.fn("Subtitles") + N.fn("StructProperty") + struct.pack("<ii", len(elems), 0) + N.fn("SubtitleCue") + b"\0" * 16 + b"\0"
    value = struct.pack("<i", len(cues)) + inner + elems
    out = N.fn("bManualWordWrap") + N.fn("BoolProperty") + struct.pack("<ii", 0, 0) + b"\x01" + b"\0"
    out += N.fn("bSingleLine") + N.fn("BoolProperty") + struct.pack("<ii", 0, 0) + b"\x01" + b"\0"
    out += tag(N, "Subtitles", "ArrayProperty", value, extra=N.fn("StructProperty"))
    return out


def summary_extra_positions(hdr):
    """positions of NameCount and of the generation entries (ExportCount, NameCount) in the summary."""
    r = U.R(hdr); r.u32(); legacy = r.i32()
    if legacy != -4: r.i32()
    r.i32(); r.i32()
    if legacy <= -2:
        for _ in range(r.i32()): r.take(20)
    r.i32(); r.fstr(); flags = r.u32()
    name_count_pos = r.p; r.i32(); r.i32()
    if not flags & 0x80000000: r.fstr()
    for _ in range(4): r.i32()          # gather count/off, export count/off
    r.i32(); r.i32(); r.i32(); r.i32(); r.i32(); r.i32(); r.i32()   # import count/off, depends, softref count/off, searchable, thumb
    r.take(16)
    if not flags & 0x80000000: r.take(16)
    gens = []
    for _ in range(r.i32()): gens.append(r.p); r.take(8)
    return name_count_pos, gens


def patch(hdr, uexp, cues, key_prefix):
    a = SW.load(hdr, uexp)
    x = SW.parse_export(a)
    if x["cls"] != "SoundWave" or len(a.exports) != 1 or x["num_formats"] != 1 or x["leftover"] != 0: raise ValueError("unexpected SoundWave layout")
    if any(p["name"] in ("Subtitles", "bManualWordWrap", "bSingleLine") for p in x["props"]): raise ValueError("already has subtitle properties")
    e = a.exports[0]; start = e["serial_off"] - a.total_header_size
    _, after_none = U.read_props(a, uexp, start, start + e["serial_size"]); none_pos = after_none - 8
    if uexp[none_pos:after_none] != struct.pack("<ii", a.names.index("None"), 0): raise ValueError("None terminator not where expected")
    N = Names(a)
    blob = subtitle_props(N, cues, key_prefix)
    # ---- header: append the new names at the end of the name map and move everything behind it
    ents = SW.name_entries(hdr, a); names_end = ents[-1][1]
    add = b"".join(SW.entry_bytes(n, namehash.hash_bytes(n)) for n in N.added); dh = len(add)
    out = bytearray(hdr[:names_end] + add + hdr[names_end:])
    pos = SW.summary_positions(hdr); ncp, gens = summary_extra_positions(hdr)
    if struct.unpack_from("<i", hdr, ncp)[0] != a.name_count: raise ValueError("NameCount position mismatch")
    struct.pack_into("<i", out, ncp, a.name_count + len(N.added))
    for g in gens:
        ec, nc = struct.unpack_from("<ii", hdr, g)
        if nc == a.name_count: struct.pack_into("<i", out, g + 4, nc + len(N.added))
    for field, p in pos.items():
        if field == "name_off": continue
        fmt = "<q" if field == "bulk_start" else "<i"
        v = struct.unpack_from(fmt, out, p)[0]
        if field == "bulk_start": struct.pack_into(fmt, out, p, v + dh + len(blob))
        elif field == "total_header_size" or v >= names_end: struct.pack_into(fmt, out, p, v + dh)
        elif v > ents[0][0]: raise ValueError(f"{field} points inside the name map")
    ep = a.export_off + dh
    size_pos, off_pos = ep + 28, ep + 36
    if struct.unpack_from("<q", out, size_pos)[0] != e["serial_size"] or struct.unpack_from("<q", out, off_pos)[0] != e["serial_off"]: raise ValueError("export table position mismatch")
    struct.pack_into("<q", out, size_pos, e["serial_size"] + len(blob)); struct.pack_into("<q", out, off_pos, e["serial_off"] + dh)
    # ---- uexp: insert the properties before the None terminator, move the inline bulk-data offset
    ux = bytearray(uexp[:none_pos] + blob + uexp[none_pos:])
    bp = x["formats"][0]["payload_off"] - 8 + len(blob)
    old = struct.unpack_from("<q", ux, bp)[0]
    if old != a.total_header_size + x["formats"][0]["payload_off"]: raise ValueError("bulk offset field not where expected")
    struct.pack_into("<q", ux, bp, old + dh + len(blob))
    return bytes(out), bytes(ux), dict(names_added=N.added, header_delta=dh, uexp_delta=len(blob), none_pos=none_pos, bulk_off_pos=bp)


def verify(hdr0, uexp0, hdr1, uexp1, cues, info):
    a0 = SW.load(hdr0, uexp0); x0 = SW.parse_export(a0)
    a1 = SW.load(hdr1, uexp1); x1 = SW.parse_export(a1)
    inv = SW.invariants(hdr1, uexp1)
    dec = P.decode_export(a1, a1.exports[0])
    got = [(round(c.get("Time", 0.0), 3), (c["Text"].get("src") if c["Text"].get("src") is not None else "")) for c in dec["Subtitles"]]
    f0, f1 = x0["formats"][0], x1["formats"][0]
    old_props = [(p["name"], p["type"], p["raw"]) for p in x0["props"]]
    new_props = [(p["name"], p["type"], p["raw"]) for p in x1["props"]]
    checks = {
        "re-parse: cues round-trip (time,text)": got == [(round(t, 3), s) for t, s in cues],
        "re-parse: bManualWordWrap & bSingleLine true": dec.get("bManualWordWrap") is True and dec.get("bSingleLine") is True,
        "original properties byte-identical and first": new_props[:len(old_props)] == old_props and [p[0] for p in new_props[len(old_props):]] == ["bManualWordWrap", "bSingleLine", "Subtitles"],
        "name map: old names unchanged, new appended": a1.names[:len(a0.names)] == a0.names and a1.names[len(a0.names):] == info["names_added"],
        "imports unchanged": a1.imports == a0.imports,
        "export unchanged except size/offset": {k: v for k, v in a1.exports[0].items() if k not in ("serial_off", "serial_size")} == {k: v for k, v in a0.exports[0].items() if k not in ("serial_off", "serial_size")},
        "ogg payload byte-identical": uexp1[f1["payload_off"]:f1["payload_off"] + f1["disk"]] == uexp0[f0["payload_off"]:f0["payload_off"] + f0["disk"]] and f1["disk"] == f0["disk"],
        "format key/flags/guid unchanged": (f1["name"], f1["flags"], x1["guid"]) == (f0["name"], f0["flags"], x0["guid"]),
        "tail after properties byte-identical (except bulk offset)": uexp1[info["bulk_off_pos"] + 8:] == uexp0[info["bulk_off_pos"] - info["uexp_delta"] + 8:],
        "cooker layout invariants all hold": SW.invariants_hold(inv),
        "generation NameCount == NameCount": a1.generations[-1][1] == a1.name_count == len(a1.names),
        "sizes": (len(hdr1) - len(hdr0), len(uexp1) - len(uexp0)) == (info["header_delta"], info["uexp_delta"]),
    }
    return checks, got, inv


def name_hash_check(hdr):
    a = U.parse(hdr); bad = []
    for s, e, n in SW.name_entries(hdr, a):
        if n.isascii() and hdr[e - 4:e] != namehash.hash_bytes(n): bad.append(n)
    return bad


# ---------------------------------------------------------------- one wave, start to finish
def add_subtitles(stem, hdr0, uexp0, rows, duration):
    """Inject the cues built from `rows` (read from the user's DataTable) into the staged pair.
    `duration` is the Duration property of the Portuguese wave. Returns (hdr, uexp, report)."""
    last_end = max(r["t"] + r["d"] for r in rows)
    monotonic = all(rows[i]["t"] <= rows[i + 1]["t"] for i in range(len(rows) - 1))
    fits = last_end <= duration + FIT_SLACK
    factor = None
    if stem.rsplit("/", 1)[-1] == SCALE_STEM:
        rows, factor = scaled_rows(rows, duration)
    elif not (fits and monotonic):
        raise PatchError(f"{stem}: as linhas de legenda nao cabem no audio PT ({last_end:.2f}s > {duration:.2f}s) e nenhuma regra cobre este caso")
    try:
        cues = build_cues(rows, duration)
        hdr1, uexp1, info = patch(hdr0, uexp0, cues, "ptsub:" + stem)
    except ValueError as exc:
        raise PatchError(f"{stem}: {exc}") from exc
    checks, got, inv = verify(hdr0, uexp0, hdr1, uexp1, cues, info)
    checks["name hashes: every name-map entry (old and new) matches the UE4 hash"] = not name_hash_check(hdr1)
    checks["first cue at 0.0, times strictly increasing"] = cues[0][0] == 0.0 and all(cues[i][0] < cues[i + 1][0] for i in range(len(cues) - 1))
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise PatchError(f"{stem}: legendas falharam na validacao: {failed}")
    report = {"cues": len(cues), "text_cues": sum(1 for _, s in cues if s), "scale": factor, "checks": len(checks)}
    return hdr1, uexp1, report
