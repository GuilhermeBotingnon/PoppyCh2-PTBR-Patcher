"""Reader/writer for Unreal Engine 4.27 .locres (FTextLocalizationResource).

Layout (version >= 1, "Compact"; fields marked [v2+] exist from "Optimized_CRC32" on):

    FGuid   magic                 0x7574140E 0xFC034A67 0x9D90154A 0x1B7F37C3 (4 x uint32 LE)
    uint8   version               0 Legacy (no magic), 1 Compact, 2 Optimized_CRC32,
                                  3 Optimized_CityHash64_UTF16
    int64   string_array_offset   absolute file offset of the localized-string array
    uint32  entries_count         [v2+] total number of keys in all namespaces
    uint32  namespace_count
    per namespace:
        uint32  namespace_hash    [v2+]
        TextKey namespace         int32 length incl. NUL (>0 ANSI, <0 UTF-16), never 0
        uint32  key_count
        per key:
            uint32  key_hash      [v2+]
            TextKey key
            uint32  source_hash   CRC32 of the *source* (native-culture) string
            int32   string_index  index into the localized-string array
    at string_array_offset:
        int32   string_count
        per string:
            FString text          int32 length incl. NUL (>0 ANSI, <0 UTF-16, 0 empty)
            int32   refcount      [v2+] number of keys that point at this string

The engine builds the string array by de-duplicating (case-sensitively) in order of
first use, so the writer rebuilds it the same way: editing a text never needs manual
index or refcount bookkeeping, and an untouched file re-serializes byte for byte.

Key/namespace hashes are stored, not recomputed, when a file is edited. For version 3
they are CityHash64 over the UTF-16LE string folded to 32 bits (text_key_hash below),
with 0 for the empty string; verify_hashes() checks the stored values against that.
"""
import struct
import sys
import zlib
from collections import OrderedDict
from pathlib import Path

MAGIC = struct.pack("<4I", 0x7574140E, 0xFC034A67, 0x9D90154A, 0x1B7F37C3)
VERSION_NAMES = {0: "Legacy", 1: "Compact", 2: "Optimized_CRC32", 3: "Optimized_CityHash64_UTF16"}


# ----------------------------------------------------------------------------- reading
class R:
    def __init__(s, d, p=0): s.d, s.p = d, p
    def u8(s): v = s.d[s.p]; s.p += 1; return v
    def i32(s): v = struct.unpack_from("<i", s.d, s.p)[0]; s.p += 4; return v
    def u32(s): v = struct.unpack_from("<I", s.d, s.p)[0]; s.p += 4; return v
    def i64(s): v = struct.unpack_from("<q", s.d, s.p)[0]; s.p += 8; return v

    def fstr(s):
        """FString / TextKey: int32 length including the NUL; negative means UTF-16LE."""
        n = s.i32()
        if n == 0:
            return ""
        size = n if n > 0 else -2 * n
        if size > len(s.d) - s.p:
            raise ValueError("string length %d at offset %d runs past the end of the file" % (n, s.p - 4))
        raw = s.d[s.p:s.p + size]; s.p += size
        if n > 0:
            if raw[-1:] != b"\0": raise ValueError("ANSI string without NUL terminator before offset %d" % s.p)
            return raw[:-1].decode("latin-1")
        if raw[-2:] != b"\0\0": raise ValueError("UTF-16 string without NUL terminator before offset %d" % s.p)
        return raw[:-2].decode("utf-16-le", "surrogatepass")


# ----------------------------------------------------------------------------- writing
def _is_pure_ansi(text):
    return all(ord(c) < 0x80 for c in text)


def _pack_chars(text):
    """Characters + NUL, with the length prefix UE uses (ANSI only for pure 7-bit text)."""
    if _is_pure_ansi(text):
        raw = text.encode("ascii") + b"\0"
        return struct.pack("<i", len(raw)) + raw
    raw = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
    return struct.pack("<i", -(len(raw) // 2)) + raw


def pack_text_key(text):
    """Namespace/key: always written with its NUL, so "" is length 1."""
    return _pack_chars(text)


def pack_fstring(text):
    """FString: the empty string is a bare zero length."""
    return struct.pack("<i", 0) if text == "" else _pack_chars(text)


# ----------------------------------------------------------------------------- hashes
def src_hash(s):
    """FTextLocalizationResource::HashString = FCrc::StrCrc32 over TCHAR (UTF-16 code units, each widened to 4 bytes)."""
    b = s.encode("utf-16-le")
    return zlib.crc32(b"".join(b[i:i + 2] + b"\0\0" for i in range(0, len(b), 2))) & 0xFFFFFFFF


_M = 0xFFFFFFFFFFFFFFFF
_K0, _K1, _K2 = 0xC3A5C85C97CB3127, 0xB492B66FBE98F273, 0x9AE16A3B2F90404F


def _rot(v, n): return v if n == 0 else ((v >> n) | (v << (64 - n))) & _M
def _smix(v): return v ^ (v >> 47)
def _f64(s, i): return struct.unpack_from("<Q", s, i)[0]
def _f32(s, i): return struct.unpack_from("<I", s, i)[0]
def _bswap(v): return int.from_bytes(v.to_bytes(8, "little"), "big")


def _hl16(u, v, mul=0x9DDFEA08EB382D69):
    a = ((u ^ v) * mul) & _M; a ^= a >> 47
    b = ((v ^ a) * mul) & _M; b ^= b >> 47
    return (b * mul) & _M


def _weak32(s, i, a, b):
    w, x, y, z = _f64(s, i), _f64(s, i + 8), _f64(s, i + 16), _f64(s, i + 24)
    a = (a + w) & _M
    b = _rot((b + a + z) & _M, 21)
    c = a
    a = (a + x + y) & _M
    b = (b + _rot(a, 44)) & _M
    return (a + z) & _M, (b + c) & _M


def cityhash64(s):
    """CityHash64 v1.1 (the copy UE4 ships in Core/Private/Hash/CityHash.cpp)."""
    n = len(s)
    if n <= 16:
        if n >= 8:
            mul = (_K2 + n * 2) & _M
            a = (_f64(s, 0) + _K2) & _M; b = _f64(s, n - 8)
            c = (_rot(b, 37) * mul + a) & _M; d = ((_rot(a, 25) + b) * mul) & _M
            return _hl16(c, d, mul)
        if n >= 4:
            mul = (_K2 + n * 2) & _M
            return _hl16((n + (_f32(s, 0) << 3)) & _M, _f32(s, n - 4), mul)
        if n > 0:
            y = (s[0] + (s[n >> 1] << 8)) & 0xFFFFFFFF; z = (n + (s[n - 1] << 2)) & 0xFFFFFFFF
            return (_smix(((y * _K2) & _M) ^ ((z * _K0) & _M)) * _K2) & _M
        return _K2
    if n <= 32:
        mul = (_K2 + n * 2) & _M
        a = (_f64(s, 0) * _K1) & _M; b = _f64(s, 8)
        c = (_f64(s, n - 8) * mul) & _M; d = (_f64(s, n - 16) * _K2) & _M
        return _hl16((_rot((a + b) & _M, 43) + _rot(c, 30) + d) & _M, (a + _rot((b + _K2) & _M, 18) + c) & _M, mul)
    if n <= 64:
        mul = (_K2 + n * 2) & _M
        a = (_f64(s, 0) * _K2) & _M; b = _f64(s, 8); c = _f64(s, n - 24); d = _f64(s, n - 32)
        e = (_f64(s, 16) * _K2) & _M; f = (_f64(s, 24) * 9) & _M
        g = _f64(s, n - 8); h = (_f64(s, n - 16) * mul) & _M
        u = (_rot((a + g) & _M, 43) + ((_rot(b, 30) + c) * 9)) & _M
        v = ((((a + g) & _M) ^ d) + f + 1) & _M
        w = (_bswap(((u + v) * mul) & _M) + h) & _M
        x = (_rot((e + f) & _M, 42) + c) & _M
        y = ((_bswap(((v + w) * mul) & _M) + g) * mul) & _M
        z = (e + f + c) & _M
        a = (_bswap(((x + z) * mul + y) & _M) + b) & _M
        b = (_smix(((z + a) * mul + d + h) & _M) * mul) & _M
        return (b + x) & _M
    x = _f64(s, n - 40)
    y = (_f64(s, n - 16) + _f64(s, n - 56)) & _M
    z = _hl16((_f64(s, n - 48) + n) & _M, _f64(s, n - 24))
    v = _weak32(s, n - 64, n, z)
    w = _weak32(s, n - 32, (y + _K1) & _M, x)
    x = (x * _K1 + _f64(s, 0)) & _M
    i, left = 0, (n - 1) & ~63
    while True:
        x = (_rot((x + y + v[0] + _f64(s, i + 8)) & _M, 37) * _K1) & _M
        y = (_rot((y + v[1] + _f64(s, i + 48)) & _M, 42) * _K1) & _M
        x ^= w[1]
        y = (y + v[0] + _f64(s, i + 40)) & _M
        z = (_rot((z + w[0]) & _M, 33) * _K1) & _M
        v = _weak32(s, i, (v[1] * _K1) & _M, (x + w[0]) & _M)
        w = _weak32(s, i + 32, (z + w[1]) & _M, (y + _f64(s, i + 16)) & _M)
        z, x = x, z
        i += 64; left -= 64
        if left == 0:
            break
    return _hl16((_hl16(v[0], w[0]) + ((_smix(y) * _K1) & _M) + z) & _M, (_hl16(v[1], w[1]) + x) & _M)


def text_key_hash(text):
    """FTextKey hash for version 3: CityHash64 of the UTF-16LE string, folded like
    GetTypeHash(uint64). The engine stores 0 for the empty key."""
    if text == "":
        return 0
    h = cityhash64(text.encode("utf-16-le", "surrogatepass"))
    return ((h & 0xFFFFFFFF) + ((h >> 32) * 23)) & 0xFFFFFFFF


# ----------------------------------------------------------------------------- model
class Entry:
    __slots__ = ("key", "key_hash", "source_hash", "text")

    def __init__(self, key, key_hash, source_hash, text):
        self.key, self.key_hash, self.source_hash, self.text = key, key_hash, source_hash, text


class Namespace:
    __slots__ = ("name", "name_hash", "entries")

    def __init__(self, name, name_hash):
        self.name, self.name_hash, self.entries = name, name_hash, []


class LocRes:
    """Namespaces and keys keep their file order; the string table is derived on write."""

    def __init__(self, version=3):
        self.version = version
        self.namespaces = []
        # What the file itself said, kept only so a round-trip can be audited.
        self.file_entries_count = None
        self.file_strings = None        # [(text, refcount)] exactly as stored

    # ---- reading
    @classmethod
    def load(cls, path):
        return cls.parse(Path(path).read_bytes())

    @classmethod
    def parse(cls, d):
        if d[:16] != MAGIC:
            raise ValueError("no locres magic: legacy (version 0) files are not supported by this tool")
        r = R(d, 16)
        self = cls(r.u8())
        if self.version not in (1, 2, 3):
            raise ValueError("unsupported locres version %d" % self.version)
        off = r.i64()
        if not 0 < off <= len(d) - 4:
            raise ValueError("localized-string array offset %d is outside the file" % off)
        sr = R(d, off)
        self.file_strings = []
        for _ in range(sr.i32()):
            text = sr.fstr()
            self.file_strings.append((text, sr.i32() if self.version >= 2 else -1))
        if sr.p != len(d):
            raise ValueError("%d trailing bytes after the string array" % (len(d) - sr.p))
        if self.version >= 2:
            self.file_entries_count = r.u32()
        for _ in range(r.u32()):
            nh = r.u32() if self.version >= 2 else 0
            ns = Namespace(r.fstr(), nh)
            for _ in range(r.u32()):
                kh = r.u32() if self.version >= 2 else 0
                key = r.fstr(); sh = r.u32(); idx = r.i32()
                if not 0 <= idx < len(self.file_strings):
                    raise ValueError("key %r points at string %d of %d" % (key, idx, len(self.file_strings)))
                ns.entries.append(Entry(key, kh, sh, self.file_strings[idx][0]))
            self.namespaces.append(ns)
        if r.p != off:
            raise ValueError("key table ends at %d but the string array starts at %d" % (r.p, off))
        return self

    # ---- access
    def items(self):
        for ns in self.namespaces:
            for e in ns.entries:
                yield ns.name, e

    def __len__(self):
        return sum(len(ns.entries) for ns in self.namespaces)

    def as_dict(self):
        """{(namespace, key): Entry}; raises on duplicate keys rather than hiding one."""
        out = {}
        for ns, e in self.items():
            if (ns, e.key) in out:
                raise ValueError("duplicate key %r in namespace %r" % (e.key, ns))
            out[(ns, e.key)] = e
        return out

    def set_text(self, namespace, key, text):
        """Change the localized text of one key. Hashes are left alone: the key hash
        depends on the key and the source hash on the source-culture string."""
        hits = [e for ns, e in self.items() if ns == namespace and e.key == key]
        if len(hits) != 1:
            raise KeyError("%d entries for key %r in namespace %r" % (len(hits), key, namespace))
        old, hits[0].text = hits[0].text, text
        return old

    # ---- writing
    def build_string_table(self):
        """[(text, refcount)] in order of first use, plus the index of each text."""
        index = OrderedDict()
        for _, e in self.items():
            index[e.text] = index.get(e.text, 0) + 1
        return list(index.items()), {t: i for i, t in enumerate(index)}

    def to_bytes(self):
        if self.version not in (1, 2, 3):
            raise ValueError("cannot write locres version %d" % self.version)
        strings, index = self.build_string_table()
        v2 = self.version >= 2
        body = bytearray()
        if v2:
            body += struct.pack("<I", len(self))
        body += struct.pack("<I", len(self.namespaces))
        for ns in self.namespaces:
            if v2: body += struct.pack("<I", ns.name_hash)
            body += pack_text_key(ns.name)
            body += struct.pack("<I", len(ns.entries))
            for e in ns.entries:
                if v2: body += struct.pack("<I", e.key_hash)
                body += pack_text_key(e.key)
                body += struct.pack("<Ii", e.source_hash, index[e.text])
        header_len = len(MAGIC) + 1 + 8
        out = bytearray(MAGIC) + bytes([self.version]) + struct.pack("<q", header_len + len(body)) + body
        out += struct.pack("<i", len(strings))
        for text, refs in strings:
            out += pack_fstring(text)
            if v2: out += struct.pack("<i", refs)
        return bytes(out)

    def save(self, path):
        data = self.to_bytes()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(data)
        return data

    # ---- checks
    def verify_hashes(self):
        """Count stored namespace/key hashes that match text_key_hash (version 3 only)."""
        if self.version != 3:
            return None
        ns_ok = sum(1 for ns in self.namespaces if ns.name_hash == text_key_hash(ns.name))
        key_ok = sum(1 for _, e in self.items() if e.key_hash == text_key_hash(e.key))
        return {"namespaces_ok": ns_ok, "namespaces": len(self.namespaces), "keys_ok": key_ok, "keys": len(self)}


def semantic_view(loc):
    """Everything that matters to the engine, independent of string-table layout."""
    return (loc.version, [(ns.name, ns.name_hash, [(e.key, e.key_hash, e.source_hash, e.text) for e in ns.entries])
                          for ns in loc.namespaces])


def roundtrip_report(path):
    """Parse, re-serialize and compare; returns a dict describing the outcome."""
    original = Path(path).read_bytes()
    loc = LocRes.parse(original)
    rebuilt = loc.to_bytes()
    table, _ = loc.build_string_table()
    rep = {
        "path": str(path), "size": len(original), "version": loc.version,
        "version_name": VERSION_NAMES.get(loc.version, "?"),
        "namespaces": [(ns.name, len(ns.entries)) for ns in loc.namespaces],
        "keys": len(loc), "file_entries_count": loc.file_entries_count,
        "strings_in_file": len(loc.file_strings), "strings_rebuilt": len(table),
        "string_table_identical": table == loc.file_strings,
        "refcount_sum": sum(r for _, r in loc.file_strings),
        "hashes": loc.verify_hashes(),
        "rebuilt_size": len(rebuilt), "byte_identical": rebuilt == original,
        "semantically_identical": semantic_view(LocRes.parse(rebuilt)) == semantic_view(loc),
    }
    if not rep["byte_identical"]:
        n = min(len(rebuilt), len(original))
        rep["first_difference"] = next((i for i in range(n) if rebuilt[i] != original[i]), n)
    return rep


# ----------------------------------------------------------------------------- old API
def parse_locres(path):
    """Kept for the earlier scripts: (version, {(namespace, key): (source_hash, text)})."""
    loc = LocRes.load(path)
    return loc.version, {k: (e.source_hash, e.text) for k, e in loc.as_dict().items()}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: locres.py FILE.locres [FILE.locres ...]   (round-trip check of each file)")
    bad = 0
    for p in sys.argv[1:]:
        rep = roundtrip_report(p)
        for k, v in rep.items():
            print("%-24s %s" % (k, v))
        print()
        bad += not rep["byte_identical"]
    sys.exit(1 if bad else 0)
