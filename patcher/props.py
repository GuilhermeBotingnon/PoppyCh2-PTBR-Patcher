"""Recursive tagged-property decoder on top of uasset.py (UE 4.27 cooked, unversioned-props OFF)."""
import struct

from . import uasset as U


def ftext(r):
    flags = r.u32(); hist = struct.unpack("<b", r.take(1))[0]
    if hist == 0:
        ns = r.fstr(); key = r.fstr(); src = r.fstr()
        return {"flags": flags, "ns": ns, "key": key, "src": src}
    if hist == -1:
        has = r.i32()
        return {"flags": flags, "invariant": r.fstr() if has else None}
    raise ValueError(f"FText history {hist}")


NATIVE_STRUCTS = {"Vector": 12, "Rotator": 12, "Vector2D": 8, "Quat": 16, "LinearColor": 16, "Color": 4, "Guid": 16,
                  "IntPoint": 8, "Vector4": 16, "DateTime": 8, "Timespan": 8, "SoftObjectPath": None, "SoftClassPath": None,
                  "FrameNumber": 4, "IntVector": 12, "Box": 25, "Box2D": 17, "TwoVectors": 24, "Plane": 16}


def value(a, typ, extra, raw, depth=0):
    r = U.R(raw)
    if typ == "BoolProperty": return bool(extra.get("bool"))
    if typ == "IntProperty": return r.i32()
    if typ == "FloatProperty": return round(struct.unpack("<f", raw)[0], 6)
    if typ == "ObjectProperty": return U.index_path(a, r.i32())
    if typ == "NameProperty": return a.fname(r)
    if typ == "EnumProperty": return a.fname(r)
    if typ == "ByteProperty": return a.fname(r) if len(raw) == 8 else raw[0]
    if typ == "StrProperty": return r.fstr()
    if typ == "TextProperty": return ftext(r)
    if typ == "StructProperty":
        sn = extra.get("struct")
        if sn in NATIVE_STRUCTS: return {"_native": sn, "hex": raw.hex()}
        props, _ = U.read_props(a, raw, 0, len(raw))
        return {p["name"]: value(a, p["type"], p["extra"], p["raw"], depth + 1) for p in props}
    if typ == "ArrayProperty":
        inner = extra.get("inner"); n = r.i32(); out = []
        if inner == "StructProperty":
            name = a.fname(r); t2 = a.fname(r); size = r.i32(); idx = r.i32(); sn = a.fname(r); r.take(16)
            if r.u8(): r.take(16)
            if sn in NATIVE_STRUCTS: return {"_array_of": sn, "n": n}
            for _ in range(n):
                props, endp = U.read_props(a, raw, r.p, len(raw)); r.p = endp
                out.append({p["name"]: value(a, p["type"], p["extra"], p["raw"], depth + 1) for p in props})
            return out
        for _ in range(n):
            if inner == "IntProperty": out.append(r.i32())
            elif inner == "FloatProperty": out.append(round(struct.unpack("<f", r.take(4))[0], 6))
            elif inner == "ObjectProperty": out.append(U.index_path(a, r.i32()))
            elif inner in ("NameProperty", "EnumProperty"): out.append(a.fname(r))
            elif inner == "StrProperty": out.append(r.fstr())
            elif inner == "TextProperty": out.append(ftext(r))
            elif inner == "BoolProperty": out.append(bool(r.u8()))
            elif inner == "ByteProperty": out.append(r.u8() if (len(raw) - 4) == n else a.fname(r))
            else: return f"<array of {inner} x{n}, {len(raw)}b>"
        return out
    return f"<{typ} {len(raw)}b>"


def export_props(a, e):
    off = e["serial_off"] - a.total_header_size
    props, endp = U.read_props(a, a.uexp, off, off + e["serial_size"])
    return props, off, endp


def decode_export(a, e):
    props, off, endp = export_props(a, e)
    out = {}
    for p in props:
        try: out[p["name"]] = value(a, p["type"], p["extra"], p["raw"])
        except Exception as ex: out[p["name"]] = f"<err {p['type']} {ex}>"
    return out
