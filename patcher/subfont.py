"""Build /Game/PTBR/PTBR_SubtitleFont: the UFont the engine uses to draw the native subtitles.

Nothing of it ships with the patcher. It is made at patch time as a clone of the user's own 2022
UFont /Game/Assets/Fonts/VCR_OSD_MONO_1_001_Font, with
  * the package and object renamed in the name map (hashes recomputed),
  * two names appended (IntProperty, LegacyFontSize),
  * one tagged property inserted:  LegacyFontSize : IntProperty = <size>  (the subtitle manager
    draws at this size),
  * a fresh package GUID and the PackageSource CRC of the new file name.
The FontFace import (/Game/Assets/Fonts/VCR_OSD_MONO_1_001, already in the user's base pak, with
the Portuguese accents) is untouched: the clone only points at it, no outline is copied.

The engine loads the asset only when Engine.ini names it (instalar.ps1 writes these lines):
    [/Script/Engine.Engine]
    SubtitleFontName=/Game/PTBR/PTBR_SubtitleFont.PTBR_SubtitleFont
Without them the asset is never loaded and the subtitles use the engine's small default font.
"""
import hashlib
import struct

from . import namehash, soundwave
from . import uasset as U
from .subtitles import summary_extra_positions

# Content-relative paths (no extension)
SOURCE = "Assets/Fonts/VCR_OSD_MONO_1_001_Font"     # the UFont that is cloned (user's 2022 pak)
FACE = "Assets/Fonts/VCR_OSD_MONO_1_001"            # the FontFace it imports (stays in the base pak)
TARGET = "PTBR/PTBR_SubtitleFont"                   # the new asset
REFERENCE = "Engine/Content/EngineFonts/Roboto"     # pak path of an engine UFont that has a LegacyFontSize tag

OLD_PKG, OLD_OBJ = "/Game/Assets/Fonts/VCR_OSD_MONO_1_001_Font", "VCR_OSD_MONO_1_001_Font"
NEW_PKG, NEW_OBJ = "/Game/PTBR/PTBR_SubtitleFont", "PTBR_SubtitleFont"
OBJECT_PATH = NEW_PKG + "." + NEW_OBJ
FACE_OBJECT = "/Game/Assets/Fonts/VCR_OSD_MONO_1_001.VCR_OSD_MONO_1_001"
NEW_NAMES = ["IntProperty", "LegacyFontSize"]
SIZE = 30                                           # pixels, fixed (does not follow the resolution)
PKG_TAG = struct.pack("<I", U.TAG)
_INFO_ONLY = ("zero_offsets(gather,softref,searchable,thumb,worldtile)", "assetreg_bytes")


def strcrc_deprecated(s):
    """FCrc::StrCrc_DEPRECATED over TCHARs (low byte, high byte).
    FPackageFileSummary.PackageSource = crc(upper(base file name))."""
    crc = 0xFFFFFFFF
    for ch in s:
        for b in (ord(ch) & 255, (ord(ch) >> 8) & 255):
            crc = ((crc << 8) & 0xFFFFFFFF) ^ namehash._DEP[((crc >> 24) ^ b) & 0xFF]
    return crc ^ 0xFFFFFFFF


def summary_guid_source_positions(hdr):
    """Byte positions of FPackageFileSummary.Guid and .PackageSource (unversioned 4.27 cooked)."""
    r = U.R(hdr); r.u32(); legacy = r.i32()
    if legacy != -4: r.i32()
    r.i32(); r.i32()
    if legacy <= -2:
        for _ in range(r.i32()): r.take(20)
    r.i32(); r.fstr(); flags = r.u32()
    r.i32(); r.i32()
    if not flags & 0x80000000: r.fstr()
    for _ in range(11): r.i32()      # gather c/o, export c/o, import c/o, depends, softref c/o, searchable, thumb
    guid_pos = r.p; r.take(16)
    if not flags & 0x80000000: r.take(16)
    for _ in range(r.i32()): r.take(8)
    for _ in range(2): r.take(10); r.fstr()
    r.u32()
    if r.i32(): raise ValueError("compressed chunks")
    return guid_pos, r.p


def build(hdr, uexp, size=SIZE):
    """(new .uasset, new .uexp, info) from the genuine source UFont. Raises ValueError when the
    source does not have the expected shape."""
    if not 8 <= size <= 96: raise ValueError("size out of range")
    a = U.parse(hdr)
    if len(a.exports) != 1 or U.index_path(a, a.exports[0]["cls"]) != "/Script/Engine.Font": raise ValueError("source is not a single-export UFont")
    if any(n in a.names for n in NEW_NAMES + [NEW_PKG, NEW_OBJ]): raise ValueError("source already has one of the new names")
    e = a.exports[0]
    if e["serial_off"] != a.total_header_size or e["serial_size"] != len(uexp) - 4 or uexp[-4:] != PKG_TAG: raise ValueError("unexpected export layout")
    # ---- uexp: insert LegacyFontSize right after FontCacheType (class declaration order, as in the engine's own UFonts)
    data = hdr + uexp
    props, after = U.read_props(a, data, e["serial_off"], e["serial_off"] + e["serial_size"])
    if [p["name"] for p in props] != ["FontCacheType", "CompositeFont"]: raise ValueError(f"unexpected properties {[p['name'] for p in props]}")
    if U.simple_value(a, props[0]) != "EFontCacheType::Runtime": raise ValueError("source font is not a Runtime font")
    ins = props[0]["value_off"] + props[0]["size"] - a.total_header_size        # uexp offset right after the FontCacheType value
    i_int, i_lfs = a.name_count, a.name_count + 1                                 # indices of the appended names
    blob = struct.pack("<iiii", i_lfs, 0, i_int, 0) + struct.pack("<ii", 4, 0) + b"\0" + struct.pack("<i", size)
    ux = uexp[:ins] + blob + uexp[ins:]
    # ---- header: rename two names in place, append two names, move everything behind the name map
    ents = soundwave.name_entries(hdr, a); names_start, names_end = ents[0][0], ents[-1][1]
    ren = {OLD_PKG: NEW_PKG, OLD_OBJ: NEW_OBJ}; done = []
    nm = bytearray()
    for s, en, name in ents:
        if name in ren: nm += soundwave.entry_bytes(ren[name], namehash.hash_bytes(ren[name])); done.append(name)
        else: nm += hdr[s:en]
    if sorted(done) != sorted(ren): raise ValueError(f"renamed {done}, expected {sorted(ren)}")
    for n in NEW_NAMES: nm += soundwave.entry_bytes(n, namehash.hash_bytes(n))
    dh = len(nm) - (names_end - names_start)
    out = bytearray(hdr[:names_start] + bytes(nm) + hdr[names_end:])
    pos = soundwave.summary_positions(hdr); ncp, gens = summary_extra_positions(hdr)
    if a.summary_end > names_start or max(pos.values()) + 4 > a.summary_end: raise ValueError("summary overlaps the name map")
    if struct.unpack_from("<i", hdr, ncp)[0] != a.name_count: raise ValueError("NameCount position mismatch")
    struct.pack_into("<i", out, ncp, a.name_count + len(NEW_NAMES))
    for g in gens:
        ec, nc = struct.unpack_from("<ii", hdr, g)
        if nc == a.name_count: struct.pack_into("<i", out, g + 4, nc + len(NEW_NAMES))
    for field, p in pos.items():
        if field == "name_off": continue
        fmt = "<q" if field == "bulk_start" else "<i"
        v = struct.unpack_from(fmt, out, p)[0]
        if field == "bulk_start": struct.pack_into(fmt, out, p, v + dh + len(blob))
        elif field == "total_header_size" or v >= names_end: struct.pack_into(fmt, out, p, v + dh)
        elif v > names_start: raise ValueError(f"{field}={v} points inside the name map")
    ep = a.export_off + dh
    if struct.unpack_from("<q", out, ep + 28)[0] != e["serial_size"] or struct.unpack_from("<q", out, ep + 36)[0] != e["serial_off"]: raise ValueError("export table position mismatch")
    struct.pack_into("<q", out, ep + 28, e["serial_size"] + len(blob)); struct.pack_into("<q", out, ep + 36, e["serial_off"] + dh)
    gp, sp = summary_guid_source_positions(hdr)
    if hdr[gp:gp + 16].hex() != a.guid or struct.unpack_from("<I", hdr, sp)[0] != a.package_source: raise ValueError("guid/package_source position mismatch")
    if a.package_source != strcrc_deprecated(OLD_OBJ.upper()): raise ValueError("PackageSource rule does not reproduce the source value")
    new_guid = hashlib.md5(("ptbr-subfont:" + NEW_PKG).encode()).digest()
    out[gp:gp + 16] = new_guid
    struct.pack_into("<I", out, sp, strcrc_deprecated(NEW_OBJ.upper()))
    return bytes(out), ux, dict(header_delta=dh, uexp_delta=len(blob), insert_at=ins, blob=blob.hex(), guid=new_guid.hex(), name_idx=dict(IntProperty=i_int, LegacyFontSize=i_lfs))


def reference_tag(ref_hdr, ref_uexp):
    """The 29-byte LegacyFontSize tag of a genuine engine UFont (None when it has none)."""
    ra = U.parse(ref_hdr); rd = ref_hdr + ref_uexp; rx = ra.exports[0]
    rp, _ = U.read_props(ra, rd, rx["serial_off"], rx["serial_off"] + rx["serial_size"])
    rl = next((p for p in rp if p["name"] == "LegacyFontSize"), None)
    return rd[rl["value_off"] - 25:rl["value_off"] + 4] if rl else None


def verify(hdr0, uexp0, hdr1, uexp1, size, info, ref_tag=None):
    """{check description: bool} for the built asset against its genuine source. `ref_tag` is the
    LegacyFontSize tag of a genuine engine UFont from the user's pak, when there is one."""
    a0, a1 = U.parse(hdr0), U.parse(hdr1)
    d0, d1 = hdr0 + uexp0, hdr1 + uexp1
    e0, e1 = a0.exports[0], a1.exports[0]
    p0, end0 = U.read_props(a0, d0, e0["serial_off"], e0["serial_off"] + e0["serial_size"])
    p1, end1 = U.read_props(a1, d1, e1["serial_off"], e1["serial_off"] + e1["serial_size"])
    inv = soundwave.invariants(hdr1, uexp1)
    bad_hash = [n for s, e, n in soundwave.name_entries(hdr1, a1) if hdr1[e - 4:e] != namehash.hash_bytes(n)]
    l1 = next((p for p in p1 if p["name"] == "LegacyFontSize"), None)
    mytag = d1[l1["value_off"] - 25:l1["value_off"] + 4] if l1 else b""
    # tag = name(8) type(8) size(4) array index(4) has-guid(1) value(4)
    tag_ok = len(mytag) == 29 and mytag[4:8] == mytag[12:16] == b"\0\0\0\0" and mytag[16:25] == struct.pack("<ii", 4, 0) + b"\0"
    if ref_tag is not None:
        tag_ok = tag_ok and len(ref_tag) == 29 and mytag[16:25] == ref_tag[16:25] and ref_tag[4:8] == ref_tag[12:16] == b"\0\0\0\0"
    ren = {OLD_PKG: NEW_PKG, OLD_OBJ: NEW_OBJ}
    exp_names = [ren.get(n, n) for n in a0.names] + NEW_NAMES
    strip = lambda e: {k: v for k, v in e.items() if k not in ("serial_off", "serial_size", "name")}
    cf0 = next(p for p in p0 if p["name"] == "CompositeFont"); cf1 = next((p for p in p1 if p["name"] == "CompositeFont"), None)
    face_name = FACE_OBJECT.split(".")[0].encode() + b"\0"
    return {
        "re-parse: 1 export, class /Script/Engine.Font, object name PTBR_SubtitleFont": len(a1.exports) == 1 and U.index_path(a1, e1["cls"]) == "/Script/Engine.Font" and e1["name"] == NEW_OBJ,
        "export sits at the package root (outer 0), template Default__Font": e1["outer"] == 0 and U.index_path(a1, e1["template"]) == "/Script/Engine.Default__Font",
        "name map == source names with the 2 renames + [IntProperty, LegacyFontSize] appended": a1.names == exp_names,
        "old package/object names are gone from the header": OLD_PKG.encode() + b"\0" not in hdr1 and (b"\0" + OLD_OBJ.encode() + b"\0") not in hdr1.replace(face_name, b""),
        "every name-map entry carries the correct UE4 hash pair": not bad_hash,
        "imports identical to the source (FontFace kept)": a1.imports == a0.imports and FACE_OBJECT in [U.import_path(a1, -(i + 1)) for i in range(a1.import_count)],
        "export entry identical except name/size/offset": strip(e1) == strip(e0),
        "preload dependencies identical": a1.preload == a0.preload and a1.preload_count == a0.preload_count,
        "properties are FontCacheType, LegacyFontSize, CompositeFont in that order": [p["name"] for p in p1] == ["FontCacheType", "LegacyFontSize", "CompositeFont"],
        "FontCacheType == EFontCacheType::Runtime (raw bytes identical to source)": U.simple_value(a1, p1[0]) == "EFontCacheType::Runtime" and p1[0]["raw"] == p0[0]["raw"],
        f"LegacyFontSize : IntProperty == {size}": l1 is not None and l1["type"] == "IntProperty" and l1["size"] == 4 and U.simple_value(a1, l1) == size,
        "LegacyFontSize tag layout" + (" == the tag in a genuine engine UFont (indices/value aside)" if ref_tag is not None else " (no engine reference in the pak)"): tag_ok,
        "CompositeFont struct bytes identical to source": cf1 is not None and cf1["raw"] == cf0["raw"] and cf1["extra"] == cf0["extra"],
        "tail after the properties identical (8 zero bytes) + package tag": d1[end1:] == d0[end0:] == b"\0" * 8 + PKG_TAG and end1 == e1["serial_off"] + e1["serial_size"] - 8,
        "uexp == source with only the 29-byte tag inserted": uexp1 == uexp0[:info["insert_at"]] + bytes.fromhex(info["blob"]) + uexp0[info["insert_at"]:],
        "cooker layout invariants all hold": all(v is True for k, v in inv.items() if k not in _INFO_ONLY),
        "zero offsets (gather, softref, searchable, thumb, worldtile) as in source": inv[_INFO_ONLY[0]] == (0, 0, 0, 0, 0),
        "NameCount == generation NameCount == len(names) == source + 2": a1.name_count == a1.generations[-1][1] == len(a1.names) == a0.name_count + 2,
        "summary: versions/flags/counts unchanged": (a1.legacy, a1.ue4ver, a1.licver, a1.custom_versions, a1.pkg_flags, a1.folder, a1.export_count, a1.import_count, a1.compression_flags, a1.chunk_ids, a1.additional) == (a0.legacy, a0.ue4ver, a0.licver, a0.custom_versions, a0.pkg_flags, a0.folder, a0.export_count, a0.import_count, a0.compression_flags, a0.chunk_ids, a0.additional),
        "package guid is new; PackageSource == crc(upper(file name))": a1.guid == info["guid"] != a0.guid and a1.package_source == strcrc_deprecated(NEW_OBJ.upper()),
        "sizes: header/uexp deltas as computed": (len(hdr1) - len(hdr0), len(uexp1) - len(uexp0)) == (info["header_delta"], info["uexp_delta"]),
        "all names ASCII": all(n.isascii() for n in a1.names),
    }
