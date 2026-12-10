#!/usr/bin/env python3
"""uepak.py - read/write Unreal Engine 4.27 .pak files (pak version 11,
FPakInfo::PakFile_Version_Fnv64BugFix).

Stdlib + pycryptodome only (pycryptodome is needed only when a key is used).

CLI
    python uepak.py list    <pak> [--key HEX64]
    python uepak.py extract <pak> <outdir> [--key HEX64] [--filter SUBSTRING]
    python uepak.py create  <srcdir> <outpak> --mount ../../../Game/Content/
    python uepak.py selftest [--workdir DIR]

Path convention
    extract writes   <outdir>/<mount point without leading ../>/<path in pak>
    create packs     <srcdir>/<path>  as  <mount point> + <path>
    so `extract X.pak out` followed by
       `create out/Game/Content new_P.pak --mount ../../../Game/Content/`
    round-trips the paths.

Layout of a v11 pak (as written by UnrealPak 4.27 / repak):
    [FPakEntry header + data] * N
    primary index            (footer.IndexOffset / IndexSize / IndexHash)
    path hash index          (offset/size/hash stored in the primary index)
    full directory index     (offset/size/hash stored in the primary index)
    footer (FPakInfo, 221 bytes)
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import os
import shutil
import struct
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Iterable

PAK_MAGIC = 0x5A6F12E1
PAK_VERSION = 11
COMPRESSION_NAME_LEN = 32
AES_BLOCK = 16
COPY_CHUNK = 1 << 20  # multiple of 16
INVALID_LOCATION = -0x80000000
M64 = 0xFFFFFFFFFFFFFFFF

VERSION_NAMES = {
    1: "Initial", 2: "NoTimestamps", 3: "CompressionEncryption",
    4: "IndexEncryption", 5: "RelativeChunkOffsets", 6: "DeleteRecords",
    7: "EncryptionKeyGuid", 8: "FNameBasedCompressionMethod",
    9: "FrozenIndex", 10: "PathHashIndex", 11: "Fnv64BugFix",
}

# (total footer size, number of 32-byte compression names, has bIndexIsFrozen, versions)
FOOTER_LAYOUTS = (
    (221, 5, False, (8, 10, 11)),   # 4.23+ v8, v10, v11
    (222, 5, True, (9,)),           # v9 (4.25): extra frozen-index byte
    (189, 4, False, (8,)),          # 4.22 v8: only 4 names
    (61, 0, False, (7,)),           # v7: guid + flag, no names
)


class PakError(Exception):
    """Clean, user-facing error."""


class NeedKeyError(PakError):
    """The pak index (or an entry) is encrypted and no key was supplied."""


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def align16(n: int) -> int:
    return (n + AES_BLOCK - 1) & ~(AES_BLOCK - 1)


def parse_key(text: str | None) -> bytes | None:
    """Accept 64 hex chars (optional 0x prefix) or base64 of 32 bytes."""
    if text is None:
        return None
    t = text.strip()
    if t.lower().startswith("0x"):
        t = t[2:]
    key = None
    try:
        if len(t) == 64:
            key = bytes.fromhex(t)
    except ValueError:
        key = None
    if key is None:
        try:
            cand = base64.b64decode(t, validate=True)
            if len(cand) == 32:
                key = cand
        except Exception:
            key = None
    if key is None or len(key) != 32:
        raise PakError("--key must be 64 hex characters (32 bytes, AES-256), optionally 0x-prefixed")
    return key


def _aes(key: bytes):
    try:
        from Crypto.Cipher import AES  # pycryptodome
    except ImportError as exc:  # pragma: no cover
        raise PakError("pycryptodome is required for encrypted paks (pip install pycryptodome)") from exc
    return AES.new(key, AES.MODE_ECB)


def aes_decrypt(key: bytes, data: bytes) -> bytes:
    """UE FAES::DecryptData: plain AES-256-ECB, key = 32 raw bytes."""
    if len(data) % AES_BLOCK:
        raise PakError("encrypted region is not a multiple of 16 bytes")
    if not data:
        return b""
    return _aes(key).decrypt(data)


def aes_encrypt(key: bytes, data: bytes) -> bytes:
    if len(data) % AES_BLOCK:
        raise PakError("data to encrypt is not a multiple of 16 bytes")
    if not data:
        return b""
    return _aes(key).encrypt(data)


def fnv64(data: bytes, seed: int) -> int:
    """FFnv::MemFnv64(Data, Length, InOffset) (the v11 'bug fixed' variant)."""
    h = (0xCBF29CE484222325 + seed) & M64
    for b in data:
        h ^= b
        h = (h * 0x00000100000001B3) & M64
    return h


def ue_lower(s: str) -> str:
    """TChar::ToLower in 4.27 only folds ASCII A-Z."""
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


def hash_path(rel_path: str, seed: int) -> int:
    """FPakFile::HashPath for version >= Fnv64BugFix: FNV-1a 64 over the
    lower-cased, mount-relative path as UTF-16LE bytes (no terminator)."""
    return fnv64(ue_lower(rel_path).encode("utf-16-le"), seed)


def fstring_bytes(s: str) -> bytes:
    """FString: int32 length incl. NUL; >0 = ANSI, <0 = UTF-16LE (-len chars)."""
    if s == "":
        return struct.pack("<i", 0)
    if s.isascii():
        raw = s.encode("ascii") + b"\0"
        return struct.pack("<i", len(raw)) + raw
    raw = s.encode("utf-16-le") + b"\0\0"
    return struct.pack("<i", -(len(raw) // 2)) + raw


class Reader:
    """Bounds-checked little-endian reader over a bytes object."""

    def __init__(self, data: bytes, what: str = "data"):
        self.d = data
        self.p = 0
        self.what = what

    def take(self, n: int) -> bytes:
        if n < 0 or self.p + n > len(self.d):
            raise PakError(f"{self.what}: truncated or corrupt (wanted {n} bytes at {self.p}, have {len(self.d)})")
        b = self.d[self.p:self.p + n]
        self.p += n
        return b

    def u8(self) -> int:
        return self.take(1)[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.take(8))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]

    def fstring(self) -> str:
        n = self.i32()
        if n == 0:
            return ""
        if n > 0:
            raw = self.take(n)
            if raw.endswith(b"\0"):
                raw = raw[:-1]
            return raw.decode("latin-1")
        raw = self.take(-n * 2)
        if raw.endswith(b"\0\0"):
            raw = raw[:-2]
        return raw.decode("utf-16-le", errors="replace")

    def remaining(self) -> int:
        return len(self.d) - self.p


# --------------------------------------------------------------------------
# footer (FPakInfo)
# --------------------------------------------------------------------------

@dataclass
class Footer:
    key_guid: bytes
    encrypted_index: bool
    magic: int
    version: int
    index_offset: int
    index_size: int
    index_hash: bytes
    compression: list[str]
    footer_offset: int
    file_size: int

    def method_name(self, index: int) -> str:
        """CompressionMethodIndex: 0 = none, N = N-th name stored in the footer."""
        if index == 0:
            return "None"
        if 1 <= index <= len(self.compression) and self.compression[index - 1]:
            return self.compression[index - 1]
        return f"?{index}"


def read_footer(f: BinaryIO) -> Footer:
    f.seek(0, os.SEEK_END)
    total = f.tell()
    for size, nnames, frozen, versions in FOOTER_LAYOUTS:
        if total < size:
            continue
        f.seek(total - size)
        buf = f.read(size)
        guid, enc, magic, ver, ioff, isz = struct.unpack_from("<16sBIiqq", buf, 0)
        if magic != PAK_MAGIC or ver not in versions:
            continue
        index_hash = buf[41:61]
        p = 61 + (1 if frozen else 0)
        names = []
        for i in range(nnames):
            raw = buf[p + i * COMPRESSION_NAME_LEN: p + (i + 1) * COMPRESSION_NAME_LEN]
            names.append(raw.split(b"\0", 1)[0].decode("latin-1"))
        return Footer(guid, bool(enc), magic, ver, ioff, isz, index_hash, names, total - size, total)
    raise PakError("not a supported pak file: footer magic 0x5A6F12E1 not found "
                   "(only footers of pak version 7-11 are recognised)")


def footer_bytes(index_offset: int, index_size: int, index_hash: bytes,
                 compression: Iterable[str] = (), encrypted_index: bool = False,
                 key_guid: bytes = b"\0" * 16, version: int = PAK_VERSION) -> bytes:
    out = bytearray()
    out += key_guid
    out += struct.pack("<B", 1 if encrypted_index else 0)
    out += struct.pack("<Ii", PAK_MAGIC, version)
    out += struct.pack("<qq", index_offset, index_size)
    out += index_hash
    names = list(compression)[:5]
    names += [""] * (5 - len(names))
    for n in names:
        raw = n.encode("ascii")
        if len(raw) >= COMPRESSION_NAME_LEN:
            raise PakError("compression method name too long")
        out += raw.ljust(COMPRESSION_NAME_LEN, b"\0")
    assert len(out) == 221
    return bytes(out)


# --------------------------------------------------------------------------
# FPakEntry
# --------------------------------------------------------------------------

@dataclass
class PakEntry:
    offset: int = 0                 # absolute offset of the FPakEntry header in the pak
    size: int = 0                   # stored (compressed) size
    usize: int = 0                  # uncompressed size
    method: int = 0                 # CompressionMethodIndex, 0 = none
    encrypted: bool = False
    block_size: int = 0             # CompressionBlockSize
    blocks: list[tuple[int, int]] = field(default_factory=list)  # (start, end) relative to .offset
    sha1: bytes = b"\0" * 20        # only known for full (non-encoded) entries
    deleted: bool = False

    def serialized_size(self) -> int:
        """FPakEntry::GetSerializedSize for version >= 8 (4.23+):
        Offset(8) Size(8) UncompressedSize(8) CompressionMethodIndex(4) Hash(20)
        [int32 count + 16 * blocks if compressed] Flags(1) CompressionBlockSize(4)."""
        n = 8 + 8 + 8 + 4 + 20 + 1 + 4
        if self.method != 0:
            n += 4 + 16 * len(self.blocks)
        return n


def serialize_entry(e: PakEntry, offset: int | None = None) -> bytes:
    """FPakEntry::Serialize (v11). The copy placed in front of the file data
    is written with Offset = 0."""
    out = bytearray()
    out += struct.pack("<qqqI", e.offset if offset is None else offset, e.size, e.usize, e.method)
    out += e.sha1
    if e.method != 0:
        out += struct.pack("<i", len(e.blocks))
        for s, en in e.blocks:
            out += struct.pack("<qq", s, en)
    flags = (1 if e.encrypted else 0) | (2 if e.deleted else 0)
    out += struct.pack("<BI", flags, e.block_size)
    return bytes(out)


def read_entry(r: Reader) -> PakEntry:
    """FPakEntry::Serialize (v8b+ layout, uint32 compression method index)."""
    e = PakEntry()
    e.offset = r.i64()
    e.size = r.i64()
    e.usize = r.i64()
    e.method = r.u32()
    e.sha1 = r.take(20)
    if e.method != 0:
        n = r.i32()
        if n < 0 or n > 0x1000000:
            raise PakError(f"{r.what}: bad compression block count {n}")
        e.blocks = [(r.i64(), r.i64()) for _ in range(n)]
    flags = r.u8()
    e.encrypted = bool(flags & 1)
    e.deleted = bool(flags & 2)
    e.block_size = r.u32()
    return e


def decode_entry(blob: bytes, pos: int) -> PakEntry:
    """FPakFile::DecodePakEntry (4.27).

    uint32 Value:
        bit 31     Offset fits in 32 bits
        bit 30     UncompressedSize fits in 32 bits
        bit 29     Size fits in 32 bits
        bits 28-23 CompressionMethodIndex
        bit 22     encrypted
        bits 21-6  compression block count
        bits 5-0   CompressionBlockSize >> 11, or 0x3f = explicit uint32 follows
    then: [uint32 CompressionBlockSize] Offset(4|8) UncompressedSize(4|8)
          [Size(4|8) if compressed] [uint32 block size * count, unless count == 1 and not encrypted]
    """
    r = Reader(blob, "encoded pak entries")
    if pos < 0 or pos >= len(blob):
        raise PakError(f"encoded entry offset {pos} outside blob of {len(blob)} bytes")
    r.p = pos
    value = r.u32()
    e = PakEntry()
    packed_bs = value & 0x3F
    block_size = r.u32() if packed_bs == 0x3F else packed_bs << 11
    e.method = (value >> 23) & 0x3F
    e.offset = r.u32() if value & (1 << 31) else r.u64()
    e.usize = r.u32() if value & (1 << 30) else r.u64()
    if e.method != 0:
        e.size = r.u32() if value & (1 << 29) else r.u64()
    else:
        e.size = e.usize
    e.encrypted = bool(value & (1 << 22))
    count = (value >> 6) & 0xFFFF
    e.block_size = 0
    if count > 0:
        e.block_size = e.usize if e.usize < block_size else block_size
        if count == 1:
            e.block_size = e.usize
    # serialized size depends on the block count, so set placeholders first
    e.blocks = [(0, 0)] * count
    base = e.serialized_size()      # v11: block offsets are relative to the entry
    if count == 1 and not e.encrypted:
        e.blocks = [(base, base + e.size)]
    elif count > 0:
        cur = base
        blocks = []
        for _ in range(count):
            n = r.u32()
            blocks.append((cur, cur + n))
            cur += align16(n) if e.encrypted else n
        e.blocks = blocks
    return e


def encode_entry(e: PakEntry) -> bytes:
    """FPakFile::EncodePakEntry (inverse of decode_entry)."""
    count = len(e.blocks) if e.method != 0 else 0
    if e.method >= (1 << 6) or count >= (1 << 16):
        raise PakError("entry cannot be bit-encoded")
    packed_bs = (e.block_size >> 11) & 0x3F
    if (packed_bs << 11) != e.block_size:
        packed_bs = 0x3F
    off32 = e.offset <= 0xFFFFFFFF
    usize32 = e.usize <= 0xFFFFFFFF
    size32 = e.size <= 0xFFFFFFFF
    value = (packed_bs | (count << 6) | (int(e.encrypted) << 22) | (e.method << 23)
             | (int(size32) << 29) | (int(usize32) << 30) | (int(off32) << 31))
    out = bytearray(struct.pack("<I", value))
    if packed_bs == 0x3F:
        out += struct.pack("<I", e.block_size)
    out += struct.pack("<I" if off32 else "<Q", e.offset)
    out += struct.pack("<I" if usize32 else "<Q", e.usize)
    if e.method != 0:
        out += struct.pack("<I" if size32 else "<Q", e.size)
        if count > 1 or (count == 1 and e.encrypted):
            for s, en in e.blocks:
                out += struct.pack("<I", en - s)
    return bytes(out)


# --------------------------------------------------------------------------
# directory index (FPakDirectoryIndex = TMap<FString, TMap<FString, int32>>)
# --------------------------------------------------------------------------

def read_directory_index(data: bytes, what: str) -> list[tuple[str, str, int]]:
    r = Reader(data, what)
    out = []
    ndirs = r.i32()
    if ndirs < 0:
        raise PakError(f"{what}: negative directory count")
    for _ in range(ndirs):
        dname = r.fstring()
        nfiles = r.i32()
        if nfiles < 0:
            raise PakError(f"{what}: negative file count")
        for _ in range(nfiles):
            fname = r.fstring()
            loc = r.i32()
            out.append((dname, fname, loc))
    return out


def build_directory_index(paths_to_loc: dict[str, int]) -> bytes:
    """Directory keys are '/' for the mount root, else 'A/B/' (trailing slash,
    no leading slash); every parent directory gets a (possibly empty) entry,
    exactly as FPakFile::AddEntryToIndex / repak do."""
    dirs: dict[str, dict[str, int]] = {}
    for path, loc in paths_to_loc.items():
        parts = path.split("/")
        fname = parts[-1]
        dname = "/".join(parts[:-1]) + "/" if len(parts) > 1 else "/"
        dirs.setdefault("/", {})
        for i in range(1, len(parts)):
            dirs.setdefault("/".join(parts[:i]) + "/", {})
        dirs[dname][fname] = loc
    out = bytearray(struct.pack("<i", len(dirs)))
    for dname in sorted(dirs):
        files = dirs[dname]
        out += fstring_bytes(dname)
        out += struct.pack("<i", len(files))
        for fname in sorted(files):
            out += fstring_bytes(fname)
            out += struct.pack("<i", files[fname])
    return bytes(out)


# --------------------------------------------------------------------------
# reader
# --------------------------------------------------------------------------

def _decompress(method_name: str, data: bytes) -> bytes:
    n = method_name.lower()
    try:
        if n == "zlib":
            return zlib.decompress(data)
        if n == "gzip":
            return zlib.decompress(data, 31)
    except zlib.error as exc:
        raise PakError(f"{method_name} decompression failed: {exc}") from exc
    raise PakError(f"unsupported compression method {method_name!r}")


class PakFile:
    """Parsed pak. `footer` is always available; `entries` after load_index()."""

    def __init__(self, path: str | os.PathLike, key: bytes | None = None):
        self.path = str(path)
        self.key = key
        self.warnings: list[str] = []
        with open(self.path, "rb") as f:
            self.footer = read_footer(f)
        self.mount = ""
        self.num_entries = 0
        self.path_hash_seed = 0
        self.has_phi = False
        self.phi = (0, 0, b"")      # offset, size, sha1
        self.has_fdi = False
        self.fdi = (0, 0, b"")
        self.encoded = b""
        self.files: list[PakEntry] = []          # non-encoded entries
        self.entries: dict[str, PakEntry] = {}   # mount-relative path -> entry
        self.locations: dict[str, int] = {}      # mount-relative path -> FPakEntryLocation
        self.loaded = False

    def _warn(self, msg: str) -> None:
        self.warnings.append(msg)
        print(f"warning: {msg}", file=sys.stderr)

    def _read_region(self, f: BinaryIO, offset: int, size: int, expect: bytes, what: str,
                     fatal_hash: bool) -> bytes:
        ft = self.footer
        enc = ft.encrypted_index
        stored = align16(size) if enc else size
        if offset < 0 or size < 0 or offset + stored > ft.file_size:
            raise PakError(f"{what}: offset/size outside the file (corrupt pak)")
        f.seek(offset)
        data = f.read(stored)
        if len(data) != stored:
            raise PakError(f"{what}: truncated")
        if enc:
            if self.key is None:
                raise NeedKeyError("index encrypted, need --key")
            data = aes_decrypt(self.key, data)
        # UE hashes the decrypted buffer (padding included)
        if hashlib.sha1(data).digest() != expect and hashlib.sha1(data[:size]).digest() != expect:
            if enc and fatal_hash:
                raise PakError(f"{what}: SHA1 mismatch after decryption - wrong --key?")
            self._warn(f"{what}: SHA1 mismatch (corrupt or modified pak)")
        return data

    def load_index(self) -> None:
        ft = self.footer
        if ft.version < 10:
            raise PakError(f"pak version {ft.version} is not supported (need v10/v11 path-hash index layout)")
        if ft.encrypted_index and self.key is None:
            raise NeedKeyError("index encrypted, need --key")
        with open(self.path, "rb") as f:
            primary = self._read_region(f, ft.index_offset, ft.index_size, ft.index_hash,
                                        "primary index", fatal_hash=True)
            r = Reader(primary, "primary index")
            self.mount = r.fstring()
            self.num_entries = r.i32()
            self.path_hash_seed = r.u64()
            self.has_phi = r.u32() != 0
            if self.has_phi:
                self.phi = (r.i64(), r.i64(), r.take(20))
            self.has_fdi = r.u32() != 0
            if self.has_fdi:
                self.fdi = (r.i64(), r.i64(), r.take(20))
            enc_size = r.i32()
            if enc_size < 0:
                raise PakError("primary index: negative encoded entries size")
            self.encoded = r.take(enc_size)
            nfiles = r.i32()
            if nfiles < 0:
                raise PakError("primary index: negative non-encoded entry count")
            self.files = [read_entry(r) for _ in range(nfiles)]

            if not self.has_fdi or self.fdi[0] < 0:
                raise PakError("pak has no full directory index; file names cannot be recovered")
            fdi_data = self._read_region(f, self.fdi[0], self.fdi[1], self.fdi[2],
                                         "full directory index", fatal_hash=False)
        for dname, fname, loc in read_directory_index(fdi_data, "full directory index"):
            d = dname.lstrip("/")
            if d and not d.endswith("/"):
                d += "/"
            rel = d + fname
            if loc == INVALID_LOCATION:
                continue
            if loc >= 0:
                entry = decode_entry(self.encoded, loc)
            else:
                idx = -(loc + 1)
                if idx >= len(self.files):
                    raise PakError(f"directory index references missing entry {idx} for {rel}")
                entry = self.files[idx]
            self.entries[rel] = entry
            self.locations[rel] = loc
        if len(self.entries) != self.num_entries:
            self._warn(f"index says {self.num_entries} entries, directory index lists {len(self.entries)}")
        self.loaded = True

    # ---- data access -----------------------------------------------------

    def read_inline_header(self, f: BinaryIO, e: PakEntry) -> PakEntry:
        """The FPakEntry copy stored right before the entry's data."""
        f.seek(e.offset)
        return read_entry(Reader(f.read(e.serialized_size()), "inline entry header"))

    def extract_entry(self, f: BinaryIO, e: PakEntry, out: BinaryIO) -> None:
        if e.deleted:
            raise PakError("entry is a delete record")
        if e.encrypted and self.key is None:
            raise NeedKeyError("entry is encrypted, need --key")
        data_start = e.offset + e.serialized_size()
        if e.method == 0:
            f.seek(data_start)
            remaining = e.size
            while remaining > 0:
                want = min(remaining, COPY_CHUNK)
                stored = align16(want) if e.encrypted else want
                buf = f.read(stored)
                if len(buf) != stored:
                    raise PakError("entry data truncated")
                if e.encrypted:
                    buf = aes_decrypt(self.key, buf)[:want]
                out.write(buf)
                remaining -= want
            return
        name = self.footer.method_name(e.method)
        total = 0
        for start, end in e.blocks:      # relative to the entry start in v11
            n = end - start
            stored = align16(n) if e.encrypted else n
            f.seek(e.offset + start)
            buf = f.read(stored)
            if n < 0 or len(buf) != stored:
                raise PakError("compressed block truncated")
            if e.encrypted:
                buf = aes_decrypt(self.key, buf)[:n]
            raw = _decompress(name, buf)
            out.write(raw)
            total += len(raw)
        if total != e.usize:
            raise PakError(f"decompressed {total} bytes, expected {e.usize}")

    def read(self, rel_path: str) -> bytes:
        bio = io.BytesIO()
        with open(self.path, "rb") as f:
            self.extract_entry(f, self.entries[rel_path], bio)
        return bio.getvalue()


def _mount_parts(mount: str) -> list[str]:
    return [p for p in mount.replace("\\", "/").split("/") if p not in ("", ".", "..") and ":" not in p]


def _safe_parts(rel: str) -> list[str]:
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or ":" in p for p in parts):
        raise PakError(f"unsafe path in pak: {rel!r}")
    return parts


def extract_pak(pak_path: str, outdir: str, key: bytes | None = None,
                filt: str | None = None, quiet: bool = False) -> tuple[int, int]:
    pak = PakFile(pak_path, key)
    pak.load_index()
    base = Path(outdir).joinpath(*_mount_parts(pak.mount))
    ok = failed = 0
    needle = filt.lower() if filt else None
    with open(pak_path, "rb") as f:
        for rel, e in pak.entries.items():
            if needle is not None and needle not in rel.lower():
                continue
            if e.deleted:
                continue
            try:
                dest = base.joinpath(*_safe_parts(rel))
                hdr = pak.read_inline_header(f, e)
                if (hdr.size, hdr.usize, hdr.method) != (e.size, e.usize, e.method):
                    pak._warn(f"{rel}: in-data header differs from index entry")
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".uepak_tmp")
                try:
                    with open(tmp, "wb") as out:
                        pak.extract_entry(f, e, out)
                    os.replace(tmp, dest)
                finally:
                    if tmp.exists():
                        tmp.unlink()
                ok += 1
                if not quiet:
                    print(f"extracted {rel} ({e.usize} bytes)")
            except PakError as exc:
                failed += 1
                print(f"error: {rel}: {exc}", file=sys.stderr)
    return ok, failed


# --------------------------------------------------------------------------
# writer
# --------------------------------------------------------------------------

def _collect_files(srcdir: Path, exclude: Path | None) -> list[tuple[str, Path]]:
    out = []
    for root, dirs, files in os.walk(srcdir):
        dirs.sort()
        for name in sorted(files):
            p = Path(root) / name
            if exclude is not None and p.resolve() == exclude:
                continue
            out.append((p.relative_to(srcdir).as_posix(), p))
    out.sort(key=lambda t: t[0])
    return out


def _pad16(data: bytes) -> bytes:
    return data + b"\0" * (align16(len(data)) - len(data))


def _store_plain(out: BinaryIO, src: Path) -> PakEntry:
    """Unencrypted, uncompressed: FPakEntry header (Offset = 0) + raw bytes."""
    e = PakEntry(offset=out.tell())
    sha = hashlib.sha1()
    size = 0
    with open(src, "rb") as f:
        while True:
            buf = f.read(COPY_CHUNK)
            if not buf:
                break
            sha.update(buf)
            size += len(buf)
        e.size = e.usize = size
        e.sha1 = sha.digest()
        out.write(serialize_entry(e, offset=0))
        f.seek(0)
        copied = 0
        check = hashlib.sha1()
        while True:
            buf = f.read(COPY_CHUNK)
            if not buf:
                break
            out.write(buf)
            check.update(buf)
            copied += len(buf)
    if copied != size or check.digest() != e.sha1:
        raise PakError(f"{src}: file changed while packing")
    return e


def _store_test(out: BinaryIO, src: Path, compress: bool, key: bytes | None) -> PakEntry:
    """TEST-ONLY (selftest): zlib blocks and/or AES, mirroring what the reader
    expects of UnrealPak output. Not exposed through `create`."""
    data = src.read_bytes()
    e = PakEntry(offset=out.tell(), usize=len(data), encrypted=key is not None)
    if compress and data:
        e.method = 1
        bs = 65536
        chunks = [data[i:i + bs] for i in range(0, len(data), bs)]
        e.block_size = bs if len(chunks) > 1 else len(data)
        e.blocks = [(0, 0)] * len(chunks)
        cur = e.serialized_size()
        stored = bytearray()
        blocks = []
        for c in chunks:
            cb = zlib.compress(c)
            blocks.append((cur, cur + len(cb)))
            piece = aes_encrypt(key, _pad16(cb)) if key else cb
            stored += piece
            cur += len(piece)
        e.blocks = blocks
        e.size = len(stored)
        stored = bytes(stored)
    else:
        e.size = len(data)
        stored = aes_encrypt(key, _pad16(data)) if key else data
    e.sha1 = hashlib.sha1(stored).digest()
    out.write(serialize_entry(e, offset=0))
    out.write(stored)
    return e


def write_pak(out_path: str | os.PathLike, files: list[tuple[str, Path]], mount: str, *,
              path_hash_seed: int | None = None, pruned_index: str = "full",
              _test_compress: bool = False, _test_key: bytes | None = None, progress=None) -> dict:
    """Write a v11 pak. Public use: unencrypted + uncompressed (the `_test_*`
    arguments exist only for the selftest of the reader).
    `progress(done, total)`, if given, is called after each file is stored (progress bars only)."""
    mount = mount.replace("\\", "/")
    if not mount.endswith("/"):
        mount += "/"
    if pruned_index not in ("full", "empty"):
        raise PakError("pruned_index must be 'full' or 'empty'")
    seen = set()
    for rel, _ in files:
        if rel.startswith("/") or "\\" in rel or any(p in ("", ".", "..") for p in rel.split("/")):
            raise PakError(f"bad path for pak entry: {rel!r}")
        if rel.lower() in seen:
            raise PakError(f"duplicate path (case-insensitive) in pak: {rel!r}")
        seen.add(rel.lower())
    files = sorted(files, key=lambda t: t[0])
    out_path = Path(out_path)
    if path_hash_seed is None:
        # UnrealPak derives the seed from the lower-cased pak file name; any value is valid.
        path_hash_seed = zlib.crc32(out_path.name.lower().encode("utf-16-le"))
    key = _test_key
    testing = _test_compress or key is not None

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(out_path.name + ".tmp")
    try:
        with open(tmp_path, "wb") as out:
            entries: list[tuple[str, PakEntry]] = []
            for rel, src in files:
                e = _store_test(out, src, _test_compress, key) if testing else _store_plain(out, src)
                entries.append((rel, e))
                if progress is not None:
                    progress(len(entries), len(files))

            index_offset = out.tell()
            encoded = bytearray()
            locs: dict[str, int] = {}
            for rel, e in entries:
                locs[rel] = len(encoded)
                encoded += encode_entry(e)
            if len(encoded) > 0x7FFFFFFF:
                raise PakError("encoded entries blob too large")

            # path hash index: TMap<uint64, int32>, then the *pruned* directory index
            hashes: dict[int, str] = {}
            phi = bytearray(struct.pack("<i", len(entries)))
            for rel, _ in entries:
                h = hash_path(rel, path_hash_seed)
                if h in hashes:
                    raise PakError(f"path hash collision between {rel!r} and {hashes[h]!r}; change the pak name/seed")
                hashes[h] = rel
                phi += struct.pack("<Qi", h, locs[rel])
            phi += build_directory_index(locs) if pruned_index == "full" else struct.pack("<i", 0)
            fdi = build_directory_index(locs)

            def primary(phi_off: int, phi_sz: int, phi_hash: bytes,
                        fdi_off: int, fdi_sz: int, fdi_hash: bytes) -> bytes:
                b = bytearray()
                b += fstring_bytes(mount)
                b += struct.pack("<i", len(entries))
                b += struct.pack("<Q", path_hash_seed)
                b += struct.pack("<I", 1) + struct.pack("<qq", phi_off, phi_sz) + phi_hash
                b += struct.pack("<I", 1) + struct.pack("<qq", fdi_off, fdi_sz) + fdi_hash
                b += struct.pack("<i", len(encoded)) + encoded
                b += struct.pack("<i", 0)          # no non-encoded FPakEntry records
                return bytes(b)

            encrypt = key is not None
            phi_b = _pad16(bytes(phi)) if encrypt else bytes(phi)
            fdi_b = _pad16(bytes(fdi)) if encrypt else bytes(fdi)
            zero = b"\0" * 20
            primary_len = len(primary(0, 0, zero, 0, 0, zero))
            primary_stored = align16(primary_len) if encrypt else primary_len
            phi_off = index_offset + primary_stored
            fdi_off = phi_off + len(phi_b)
            prim = primary(phi_off, len(phi_b), hashlib.sha1(phi_b).digest(),
                           fdi_off, len(fdi_b), hashlib.sha1(fdi_b).digest())
            assert len(prim) == primary_len
            prim_b = _pad16(prim) if encrypt else prim
            index_hash = hashlib.sha1(prim_b).digest()
            if encrypt:
                out.write(aes_encrypt(key, prim_b))
                out.write(aes_encrypt(key, phi_b))
                out.write(aes_encrypt(key, fdi_b))
            else:
                out.write(prim_b)
                out.write(phi_b)
                out.write(fdi_b)
            out.write(footer_bytes(index_offset, len(prim_b), index_hash,
                                   compression=["Zlib"] if _test_compress else [],
                                   encrypted_index=encrypt))
            total = out.tell()
        os.replace(tmp_path, out_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()
    return {"files": len(entries), "index_offset": index_offset, "index_size": len(prim_b),
            "size": total, "mount": mount, "path_hash_seed": path_hash_seed}


def create_pak(srcdir: str, outpak: str, mount: str, pruned_index: str = "full", progress=None) -> dict:
    src = Path(srcdir)
    if not src.is_dir():
        raise PakError(f"source directory not found: {srcdir}")
    files = _collect_files(src, Path(outpak).resolve())
    if not files:
        raise PakError(f"no files under {srcdir}")
    return write_pak(outpak, files, mount, pruned_index=pruned_index, progress=progress)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def print_footer(pak: PakFile) -> None:
    ft = pak.footer
    names = [n for n in ft.compression if n]
    print(f"pak: {pak.path}")
    print(f"  file size:           {ft.file_size}")
    print(f"  magic:               0x{ft.magic:08X}")
    print(f"  version:             {ft.version} ({VERSION_NAMES.get(ft.version, '?')})")
    print(f"  index offset:        {ft.index_offset}")
    print(f"  index size:          {ft.index_size}")
    print(f"  index sha1:          {ft.index_hash.hex()}")
    print(f"  encrypted index:     {'yes' if ft.encrypted_index else 'no'}")
    print(f"  encryption key guid: {ft.key_guid.hex()}")
    print(f"  compression methods: {', '.join(names) if names else '(none)'}")


def cmd_list(args) -> int:
    pak = PakFile(args.pak, parse_key(args.key))
    print_footer(pak)
    try:
        pak.load_index()
    except NeedKeyError as exc:
        print(f"{exc} (64 hex chars, AES-256); footer parsed OK, file list unavailable", file=sys.stderr)
        return 2
    print(f"  mount point:         {pak.mount}")
    print(f"  entries:             {pak.num_entries}")
    print(f"  path hash seed:      0x{pak.path_hash_seed:016X}")
    print(f"  path hash index:     {'yes' if pak.has_phi else 'no'}"
          f"   full directory index: {'yes' if pak.has_fdi else 'no'}")
    print(f"{'size':>12} {'uncompressed':>12} {'compressed':<10} {'encrypted':<9} path")
    for rel, e in pak.entries.items():
        comp = pak.footer.method_name(e.method) if e.method else "no"
        enc = "yes" if e.encrypted else "no"
        suffix = "  [deleted]" if e.deleted else ""
        print(f"{e.size:>12} {e.usize:>12} {comp:<10} {enc:<9} {rel}{suffix}")
    return 0


def cmd_extract(args) -> int:
    try:
        ok, failed = extract_pak(args.pak, args.outdir, parse_key(args.key), args.filter)
    except NeedKeyError as exc:
        print(f"error: {exc} (64 hex chars, AES-256)", file=sys.stderr)
        return 2
    print(f"{ok} file(s) extracted, {failed} failed -> {args.outdir}")
    return 1 if failed else 0


def cmd_create(args) -> int:
    info = create_pak(args.srcdir, args.outpak, args.mount, args.pruned_index)
    for rel, _ in _collect_files(Path(args.srcdir), Path(args.outpak).resolve()):
        if not rel.isascii():
            print(f"warning: non-ASCII path {rel!r}: path hash uses ASCII-only lower-casing "
                  f"(assumed 4.27 behaviour)", file=sys.stderr)
    print(f"created {args.outpak}: {info['files']} file(s), {info['size']} bytes, "
          f"mount {info['mount']}, index at {info['index_offset']} (+{info['index_size']})")
    return 0


# --------------------------------------------------------------------------
# selftest
# --------------------------------------------------------------------------

def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def selftest(workdir: str | None = None) -> int:
    import random

    import tempfile

    work = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="uepak_selftest_"))
    if work.exists():
        shutil.rmtree(work)
    src = work / "src"
    mount = "../../../Playtime_Prototype4/Content/"
    mount_sub = Path("Playtime_Prototype4") / "Content"
    rng = random.Random(1817490)
    big = (b"localization line %d\r\n" * 1) + b"".join(b"text key %06d = value\n" % i for i in range(9000))
    big += rng.randbytes(120_000)
    sample = {
        "root.txt": b"hello pak\n",
        "Localization/Game/en/Game.locres": rng.randbytes(1500),
        "Localization/Game/pt-BR/Game.locres": rng.randbytes(2700) + b"A" * 300,
        "Localization/Game/Game.locmeta": b"\x00locmeta\x01" * 7,
        "Deep/A/B/C/big.bin": big,                          # > 64 KiB, several compression blocks
        "Deep/A/exact64k.bin": bytes(range(256)) * 256,     # exactly one 65536-byte block
        "Deep/A/blocks2048x3.bin": b"abcdefgh" * 768,       # 6144 bytes: block size packs into 6 bits
        "Deep/A/empty.dat": b"",
        "Unicode/naïve_файл.txt": "UTF-16 FString path\n".encode("utf-8"),
    }
    assert len(big) > 65536
    for rel, data in sample.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    results: list[tuple[bool, str]] = []

    def check(cond: bool, label: str) -> bool:
        results.append((bool(cond), label))
        print(f"  [{'PASS' if cond else 'FAIL'}] {label}")
        return bool(cond)

    def roundtrip(tag: str, pak_path: Path, key_hex: str | None) -> None:
        keyargs = ["--key", key_hex] if key_hex else []
        rc, out, err = _run_cli(["list", str(pak_path)] + keyargs)
        check(rc == 0 and "version:             11" in out, f"{tag}: list exits 0 and reports version 11")
        listed_ok = all(any(line.endswith(" " + rel) and line.split()[1] == str(len(data))
                            for line in out.splitlines()) for rel, data in sample.items())
        check(listed_ok, f"{tag}: list shows all {len(sample)} paths with correct uncompressed sizes")
        outdir = work / f"out_{tag}"
        rc, out, err = _run_cli(["extract", str(pak_path), str(outdir)] + keyargs)
        check(rc == 0, f"{tag}: extract exits 0" + ("" if rc == 0 else f" ({err.strip()[:200]})"))
        got = _tree(outdir / mount_sub) if (outdir / mount_sub).is_dir() else {}
        check(set(got) == set(sample), f"{tag}: extracted file set == source file set (under {mount_sub.as_posix()}/)")
        check(all(got.get(k) == v for k, v in sample.items()), f"{tag}: every extracted file is byte-identical")

    # ---- A: the public `create` path (unencrypted, uncompressed) ----------
    print("A. create (unencrypted, uncompressed) -> list -> extract -> compare")
    pak_a = work / "selftest_P.pak"
    rc, out, err = _run_cli(["create", str(src), str(pak_a), "--mount", mount])
    print("    " + out.strip())
    check(rc == 0 and pak_a.is_file(), "A: create exits 0")
    raw = pak_a.read_bytes()
    ft = raw[-221:]
    guid, enc, magic, ver, ioff, isz = struct.unpack_from("<16sBIiqq", ft, 0)
    check(magic == PAK_MAGIC and ver == 11 and enc == 0 and guid == b"\0" * 16,
          "A: footer = 221 bytes, magic 0x5A6F12E1, version 11, unencrypted, zero key guid")
    check(ft[61:] == b"\0" * 160, "A: footer compression method names all empty")
    check(hashlib.sha1(raw[ioff:ioff + isz]).digest() == ft[41:61], "A: footer SHA1 == SHA1(primary index)")
    pak = PakFile(pak_a)
    pak.load_index()
    check(pak.mount == mount and pak.num_entries == len(sample), "A: mount point and entry count round-trip")
    po, ps, ph = pak.phi
    fo, fs, fh = pak.fdi
    check(pak.has_phi and hashlib.sha1(raw[po:po + ps]).digest() == ph, "A: path hash index present, SHA1 correct")
    check(pak.has_fdi and hashlib.sha1(raw[fo:fo + fs]).digest() == fh, "A: full directory index present, SHA1 correct")
    check(ioff + isz == po and po + ps == fo and fo + fs == len(raw) - 221,
          "A: regions contiguous: primary index | path hash index | full directory index | footer")
    pr = Reader(raw[po:po + ps], "phi")
    phi_map = {}
    for _ in range(pr.i32()):
        h = pr.u64()
        phi_map[h] = pr.i32()
    check(len(phi_map) == len(sample) and all(
        phi_map.get(hash_path(rel, pak.path_hash_seed)) == pak.locations[rel] for rel in sample),
        "A: path hash index maps FNV64(lower(path) as UTF-16LE, seed) -> same encoded offset as directory index")
    check(raw[po + pr.p:po + ps] == raw[fo:fo + fs], "A: pruned directory index (after the hash map) == full directory index")
    hdr_ok = data_ok = True
    for rel, data in sample.items():
        e = pak.entries[rel]
        h = read_entry(Reader(raw[e.offset:e.offset + 53], "hdr"))
        hdr_ok &= (h.offset == 0 and h.size == len(data) and h.usize == len(data) and h.method == 0
                   and h.sha1 == hashlib.sha1(data).digest() and not h.encrypted and h.block_size == 0)
        data_ok &= raw[e.offset + 53:e.offset + 53 + len(data)] == data
    check(hdr_ok, "A: each in-data FPakEntry header: Offset 0, sizes, method 0, SHA1(file), flags 0")
    check(data_ok, "A: raw file bytes sit at entry offset + 53 (checked without the extractor)")
    roundtrip("A", pak_a, None)
    rc, out, err = _run_cli(["extract", str(pak_a), str(work / "out_A_filter"), "--filter", "pt-br"])
    got = _tree(work / "out_A_filter")
    check(rc == 0 and list(got) == [(mount_sub / "Localization/Game/pt-BR/Game.locres").as_posix()],
          "A: extract --filter pt-br extracts exactly one file")
    pak_a2 = work / "selftest_emptypruned_P.pak"
    write_pak(pak_a2, _collect_files(src, None), mount, pruned_index="empty")
    p2 = PakFile(pak_a2)
    p2.load_index()
    check(not p2.warnings and all(p2.read(rel) == data for rel, data in sample.items()),
          "A: repak-style variant (empty pruned directory index) reads back identically")

    # ---- B/C/D: reader paths that `create` does not produce ---------------
    # These paks come from a test-only writer in this file, so they prove the
    # reader is self-consistent, not that it matches UnrealPak byte-for-byte.
    files = _collect_files(src, None)
    key = bytes(rng.randrange(256) for _ in range(32))
    wrong = bytes(b ^ 0x5A for b in key)

    print("B. reader: zlib-compressed entries (test-only writer)")
    pak_b = work / "test_zlib.pak"
    write_pak(pak_b, files, mount, _test_compress=True)
    pb = PakFile(pak_b)
    pb.load_index()
    check(len(pb.entries["Deep/A/B/C/big.bin"].blocks) > 1 and pb.entries["Deep/A/B/C/big.bin"].method == 1,
          "B: big file decoded as multi-block Zlib entry")
    check(pb.entries["Deep/A/exact64k.bin"].block_size == 65536 and pb.entries["root.txt"].block_size == len(sample["root.txt"]),
          "B: compression block size decoded (6-bit packed form and explicit uint32 form)")
    roundtrip("B", pak_b, None)

    print("C. reader: zlib + AES-256-ECB entries + encrypted index (test-only writer)")
    pak_c = work / "test_zlib_aes.pak"
    write_pak(pak_c, files, mount, _test_compress=True, _test_key=key)
    rc, out, err = _run_cli(["list", str(pak_c)])
    check(rc == 2 and "index encrypted, need --key" in err and "encrypted index:     yes" in out and "Zlib" in out,
          "C: list without key prints footer + 'index encrypted, need --key' (exit 2, no crash)")
    rc, out, err = _run_cli(["list", str(pak_c), "--key", wrong.hex()])
    check(rc == 2 and "wrong --key" in err, "C: list with a wrong key fails cleanly (SHA1 mismatch)")
    rc, out, err = _run_cli(["extract", str(pak_c), str(work / "out_C_nokey")])
    check(rc == 2 and not (work / "out_C_nokey").exists(), "C: extract without key fails cleanly, writes nothing")
    roundtrip("C", pak_c, "0x" + key.hex())

    print("D. reader: AES-256-ECB entries, uncompressed + encrypted index (test-only writer)")
    pak_d = work / "test_aes.pak"
    write_pak(pak_d, files, mount, _test_key=key)
    roundtrip("D", pak_d, key.hex())

    print("E. bit-packed entry encode/decode edge cases")
    cases = [
        PakEntry(offset=0x1_2345_6789, size=10, usize=10),                       # 64-bit offset
        PakEntry(offset=5, size=0x2_0000_0000, usize=0x2_0000_0000),             # 64-bit sizes
        PakEntry(offset=7, size=100, usize=100, encrypted=True),                 # encrypted, uncompressed
        PakEntry(offset=9, size=48, usize=200, method=1, encrypted=True, block_size=200,
                 blocks=[(73, 73 + 40)]),                                         # 1 encrypted block: size stored
        PakEntry(offset=9, size=300, usize=3 * 0x3F * 2048, method=2, block_size=0x3F << 11,
                 blocks=[(53 + 4 + 48, 53 + 4 + 48 + 100), (53 + 4 + 48 + 100, 53 + 4 + 48 + 220),
                         (53 + 4 + 48 + 220, 53 + 4 + 48 + 300)]),               # block size whose packed form is 0x3f
    ]
    ok = True
    for c in cases:
        blob = b"\xAA" * 3 + encode_entry(c) + b"\xBB" * 5
        d = decode_entry(blob, 3)
        ok &= ((d.offset, d.size, d.usize, d.method, d.encrypted, d.block_size, d.blocks)
               == (c.offset, c.size, c.usize, c.method, c.encrypted, c.block_size, c.blocks))
    check(ok, "E: encode -> decode identity for 64-bit fields, encrypted single block, 0x3f block size")
    check(fnv64(b"", 0) == 0xCBF29CE484222325 and fnv64(b"a", 0) == 0xAF63DC4C8601EC8C,
          "E: FNV-1a 64 matches the published test vectors")

    failed = [label for okay, label in results if not okay]
    print(f"\nselftest: {len(results) - len(failed)}/{len(results)} checks passed"
          + ("" if not failed else f", {len(failed)} FAILED"))
    print(f"selftest files: {work}")
    return 1 if failed else 0


def cmd_selftest(args) -> int:
    return selftest(args.workdir)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="uepak", description="UE 4.27 pak v11 list / extract / create")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="show footer and file table")
    p.add_argument("pak")
    p.add_argument("--key", help="AES-256 key, 64 hex chars")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("extract", help="extract files to <outdir>/<mount>/<path>")
    p.add_argument("pak")
    p.add_argument("outdir")
    p.add_argument("--key", help="AES-256 key, 64 hex chars")
    p.add_argument("--filter", help="only paths containing this substring (case-insensitive)")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("create", help="write an unencrypted, uncompressed v11 pak")
    p.add_argument("srcdir", help="directory whose contents map to the mount point")
    p.add_argument("outpak", help="output file, e.g. pakchunk99-WindowsNoEditor_P.pak")
    p.add_argument("--mount", required=True, help="mount point, e.g. ../../../Game/Content/")
    p.add_argument("--pruned-index", choices=("full", "empty"), default="full",
                   help="directory index stored after the path hash map: 'full' (default, a copy of "
                        "the full directory index) or 'empty' (what repak writes)")
    p.set_defaults(func=cmd_create)

    p = sub.add_parser("selftest", help="create/list/extract round-trip test")
    p.add_argument("--workdir", help="scratch directory (default: a new temporary directory)")
    p.set_defaults(func=cmd_selftest)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except PakError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            _s.reconfigure(errors="backslashreplace")
    sys.exit(main())
