"""UE4 FNameEntrySerialized hashes: uint16 NonCasePreservingHash (Strihash_DEPRECATED) + uint16 CasePreservingHash (StrCrc32)."""
import struct
_DEP = []
for i in range(256):
    c = i << 24
    for _ in range(8): c = ((c << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if c & 0x80000000 else (c << 1) & 0xFFFFFFFF
    _DEP.append(c)
_SB8 = []
for i in range(256):
    c = i
    for _ in range(8): c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
    _SB8.append(c)
def strihash_deprecated(s: str) -> int:
    h = 0
    for ch in s.upper().encode("latin-1"):
        h = ((h >> 8) & 0x00FFFFFF) ^ _DEP[(h ^ ch) & 0xFF]
    return h
def strcrc32(s: str) -> int:
    crc = 0xFFFFFFFF
    for ch in s.encode("latin-1"):
        for b in (ch, 0, 0, 0):
            crc = (crc >> 8) ^ _SB8[(crc ^ b) & 0xFF]
    return crc ^ 0xFFFFFFFF
def hash_bytes(name: str) -> bytes:
    return struct.pack("<HH", strihash_deprecated(name) & 0xFFFF, strcrc32(name) & 0xFFFF)
