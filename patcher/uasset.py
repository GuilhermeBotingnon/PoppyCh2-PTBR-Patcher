"""Minimal UE4.27 cooked .uasset header parser (summary, names, imports, exports)
plus a generic tagged-property walker for .uexp export data."""
import struct

TAG = 0x9E2A83C1

class R:
    def __init__(self, d, p=0): self.d, self.p = d, p
    def i32(self): v = struct.unpack_from("<i", self.d, self.p)[0]; self.p += 4; return v
    def u32(self): v = struct.unpack_from("<I", self.d, self.p)[0]; self.p += 4; return v
    def i64(self): v = struct.unpack_from("<q", self.d, self.p)[0]; self.p += 8; return v
    def u16(self): v = struct.unpack_from("<H", self.d, self.p)[0]; self.p += 2; return v
    def u8(self): v = self.d[self.p]; self.p += 1; return v
    def take(self, n):
        if n < 0 or self.p + n > len(self.d): raise ValueError(f"read past end ({n} at {self.p}/{len(self.d)})")
        v = self.d[self.p:self.p + n]; self.p += n; return v
    def fstr(self):
        n = self.i32()
        if n == 0: return ""
        if n > 0:
            if n > 1 << 20: raise ValueError("fstring too long")
            return self.take(n)[:-1].decode("latin-1")
        if -n > 1 << 20: raise ValueError("fstring too long")
        return self.take(-n * 2)[:-2].decode("utf-16-le", "replace")

class Asset:
    pass

def parse(data: bytes) -> Asset:
    a = Asset(); r = R(data)
    if r.u32() != TAG: raise ValueError("bad magic")
    a.legacy = r.i32()
    if a.legacy != -4: a.ue3 = r.i32()
    a.ue4ver = r.i32(); a.licver = r.i32()
    a.custom_versions = []
    if a.legacy <= -2:
        n = r.i32()
        for _ in range(n):
            a.custom_versions.append((r.take(16).hex(), r.i32()))
    a.total_header_size = r.i32()
    a.folder = r.fstr()
    a.pkg_flags = r.u32()
    a.name_count, a.name_off = r.i32(), r.i32()
    a.filter_editor_only = bool(a.pkg_flags & 0x80000000)
    if not a.filter_editor_only:
        a.loc_id = r.fstr()
    a.gather_count, a.gather_off = r.i32(), r.i32()
    a.export_count, a.export_off = r.i32(), r.i32()
    a.import_count, a.import_off = r.i32(), r.i32()
    a.depends_off = r.i32()
    a.softref_count, a.softref_off = r.i32(), r.i32()
    a.searchable_off = r.i32()
    a.thumb_off = r.i32()
    a.guid = r.take(16).hex()
    if not a.filter_editor_only:
        r.take(16)  # PersistentGuid (>= 518); OwnerPersistentGuid only 520..521
    gen = r.i32()
    a.generations = [(r.i32(), r.i32()) for _ in range(gen)]
    def engver():
        ma, mi, pa = r.u16(), r.u16(), r.u16(); cl = r.u32(); br = r.fstr()
        return f"{ma}.{mi}.{pa}-{cl}+{br}"
    a.saved_by = engver(); a.compatible = engver()
    a.compression_flags = r.u32()
    nchunks = r.i32()
    if nchunks: raise ValueError("compressed chunks present")
    a.package_source = r.u32()
    a.additional = [r.fstr() for _ in range(r.i32())]
    if a.legacy > -7: r.i32()
    a.assetreg_off = r.i32()
    a.bulk_start = r.i64()
    a.worldtile_off = r.i32()
    a.chunk_ids = [r.i32() for _ in range(r.i32())]
    a.preload_count, a.preload_off = r.i32(), r.i32()
    a.summary_end = r.p
    # names
    r.p = a.name_off; a.names = []
    for _ in range(a.name_count):
        s = r.fstr(); r.take(4); a.names.append(s)
    a.names_end = r.p
    def fname(rr):
        i, num = rr.i32(), rr.i32()
        s = a.names[i]
        return s if num == 0 else f"{s}_{num - 1}"
    a.fname = fname
    # imports
    a.import_size = (a.export_off - a.import_off) // a.import_count if a.import_count else 28
    if a.import_count and a.import_size != 28: raise ValueError(f"import entry size {a.import_size} != 28")
    r.p = a.import_off; a.imports = []
    for _ in range(a.import_count):
        a.imports.append(dict(class_package=fname(r), class_name=fname(r), outer=r.i32(), name=fname(r)))
    # exports
    a.export_size = (a.depends_off - a.export_off) // a.export_count if a.export_count else 104
    if a.export_count and a.export_size != 104: raise ValueError(f"export entry size {a.export_size} != 104")
    r.p = a.export_off; a.exports = []
    for _ in range(a.export_count):
        e = dict(cls=r.i32(), sup=r.i32(), template=r.i32(), outer=r.i32(), name=fname(r), flags=r.u32(),
                 serial_size=r.i64(), serial_off=r.i64(), forced=r.i32(), not_client=r.i32(), not_server=r.i32())
        r.take(16); e["pkg_flags"] = r.u32(); e["not_always_loaded"] = r.i32(); e["is_asset"] = r.i32()
        e["deps"] = [r.i32() for _ in range(5)]
        a.exports.append(e)
    # soft package references
    a.softrefs = []
    if a.softref_count:
        r.p = a.softref_off
        a.softrefs = [fname(r) for _ in range(a.softref_count)]
    # preload dependencies (FPackageIndex array)
    r.p = a.preload_off
    a.preload = [r.i32() for _ in range(a.preload_count)] if a.preload_count > 0 else []
    a.size = len(data)
    return a

def import_path(a, idx):
    """idx: negative package index. Returns full object path of an import."""
    imp = a.imports[-idx - 1]
    if imp["outer"] == 0: return imp["name"]
    outer = import_path(a, imp["outer"]) if imp["outer"] < 0 else export_path(a, imp["outer"])
    return outer + "." + imp["name"]

def import_package(a, idx):
    imp = a.imports[-idx - 1]
    while imp["outer"] < 0:
        imp = a.imports[-imp["outer"] - 1]
    return imp["name"]

def export_path(a, idx):
    e = a.exports[idx - 1]
    if e["outer"] == 0: return e["name"]
    return (export_path(a, e["outer"]) if e["outer"] > 0 else import_path(a, e["outer"])) + "." + e["name"]

def index_name(a, idx):
    if idx == 0: return "None(0)"
    if idx < 0: return a.imports[-idx - 1]["name"]
    return a.exports[idx - 1]["name"]

def index_path(a, idx):
    if idx == 0: return "0"
    return import_path(a, idx) if idx < 0 else "export:" + export_path(a, idx)

# ---------------- tagged properties -----------------
class PropError(Exception): pass

def read_props(a, data, pos, end):
    """Walk tagged properties starting at pos (offset inside `data`). Returns (props, pos_after_None).
    Each prop: dict(name, type, size, index, extra, value_off, raw)."""
    r = R(data, pos); props = []
    while True:
        if r.p + 8 > end: raise PropError("ran past export end")
        name = a.fname(r)
        if name == "None": break
        typ = a.fname(r); size = r.i32(); arr = r.i32(); extra = {}
        if size < 0 or size > end - r.p: raise PropError(f"bad size for {name}:{typ}")
        if typ == "StructProperty": extra["struct"] = a.fname(r); r.take(16)
        elif typ == "BoolProperty": extra["bool"] = r.u8()
        elif typ in ("ByteProperty", "EnumProperty"): extra["enum"] = a.fname(r)
        elif typ in ("ArrayProperty", "SetProperty"): extra["inner"] = a.fname(r)
        elif typ == "MapProperty": extra["inner"] = a.fname(r); extra["value"] = a.fname(r)
        if r.u8(): r.take(16)  # property guid
        voff = r.p; raw = r.take(size)
        props.append(dict(name=name, type=typ, size=size, index=arr, extra=extra, value_off=voff, raw=raw))
    return props, r.p

def simple_value(a, p):
    """Decode simple property values for reporting."""
    t, raw = p["type"], p["raw"]
    try:
        if t == "BoolProperty": return bool(p["extra"]["bool"])
        if t == "IntProperty": return struct.unpack("<i", raw)[0]
        if t == "UInt32Property": return struct.unpack("<I", raw)[0]
        if t == "FloatProperty": return round(struct.unpack("<f", raw)[0], 6)
        if t == "ObjectProperty": return index_path(a, struct.unpack("<i", raw)[0])
        if t in ("NameProperty",): return a.fname(R(raw))
        if t == "EnumProperty": return a.fname(R(raw))
        if t == "ByteProperty": return a.fname(R(raw)) if len(raw) == 8 else raw[0]
        if t == "StrProperty": return R(raw).fstr()
        if t == "SoftObjectProperty":
            rr = R(raw); return a.fname(rr) + "|" + rr.fstr()
        if t == "TextProperty": return parse_ftext(raw)
    except Exception as exc:  # noqa
        return f"<undecoded {t} {len(raw)}b: {exc}>"
    return f"<{t} {len(raw)}b>"

def parse_ftext(raw):
    r = R(raw); flags = r.u32(); hist = struct.unpack("<b", r.take(1))[0]
    if hist == 0:
        return dict(flags=flags, ns=r.fstr(), key=r.fstr(), src=r.fstr())
    if hist == -1:
        has = r.i32()
        return dict(flags=flags, invariant=r.fstr() if has else "")
    return dict(flags=flags, history=hist, raw_len=len(raw))
