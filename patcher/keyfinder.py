"""Find the pak AES-256 key inside the user's own game executable.

Nothing secret is stored in this file. Unreal Engine 4 projects embed the pak key in the
Shipping executable as a tiny function that writes the 32 key bytes onto its stack as eight
32-bit immediates and then copies them out. In the 2024 Chapter 2 build that function looks
like this (immediates elided):

    C7 45 D0 xx xx xx xx        mov dword ptr [rbp-30h], imm32
    C7 45 D4 xx xx xx xx        mov dword ptr [rbp-2Ch], imm32
    48 8D 41 1F                 lea rax, [rcx+1Fh]
    C7 45 D8 xx xx xx xx        mov dword ptr [rbp-28h], imm32
    ...                         (eight stores, displacement +4 each)
    C7 45 EC xx xx xx xx        mov dword ptr [rbp-14h], imm32

The key is the eight immediates in order of ascending stack displacement, little-endian.

The scan looks for that *shape* anywhere in the executable code (not for a fixed address):
eight "mov dword ptr [rbp|rsp + disp], imm32" stores close together whose displacements form
a contiguous run with step 4. Every hit is only a candidate; a candidate becomes the key
when it decrypts the first block of an encrypted pak index into a plausible mount point
(int32 length followed by "../../../").
"""
from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Iterable, Iterator

from . import uepak

MAX_GAP = 16            # bytes of other instructions tolerated between two consecutive stores
KEY_DWORDS = 8
MOUNT_PREFIX = b"../../../"

# mov dword ptr [base + disp], imm32   (base = rbp or rsp, 8- or 32-bit displacement)
_STORE = re.compile(
    rb"\xC7(?:"
    rb"\x45(?P<bp8>.)"              # C7 45 d8        [rbp+d8]
    rb"|\x44\x24(?P<sp8>.)"         # C7 44 24 d8     [rsp+d8]
    rb"|\x85(?P<bp32>.{4})"         # C7 85 d32       [rbp+d32]
    rb"|\x84\x24(?P<sp32>.{4})"     # C7 84 24 d32    [rsp+d32]
    rb")(?P<imm>.{4})",
    re.DOTALL,
)


class KeyNotFound(Exception):
    pass


def code_ranges(data: bytes) -> list[tuple[int, int]]:
    """(file offset, size) of every executable PE section; the whole file if it is not a PE."""
    try:
        if data[:2] != b"MZ":
            raise ValueError
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe:pe + 4] != b"PE\0\0":
            raise ValueError
        nsec, = struct.unpack_from("<H", data, pe + 6)
        opt_size, = struct.unpack_from("<H", data, pe + 20)
        table = pe + 24 + opt_size
        out = []
        for i in range(nsec):
            sec = table + 40 * i
            raw_size, raw_ptr = struct.unpack_from("<II", data, sec + 16)
            flags, = struct.unpack_from("<I", data, sec + 36)
            if flags & 0x20000020 and raw_size:        # MEM_EXECUTE | CNT_CODE
                out.append((raw_ptr, min(raw_size, len(data) - raw_ptr)))
        if out:
            return out
    except (struct.error, ValueError):
        pass
    return [(0, len(data))]


def _stores(data: bytes, start: int, size: int) -> Iterator[tuple[int, int, str, int, bytes]]:
    """(offset, end, base register, signed displacement, imm32 bytes) of each dword store."""
    for m in _STORE.finditer(data, start, start + size):
        if m.group("bp8") is not None:
            base, disp = "bp", struct.unpack("<b", m.group("bp8"))[0]
        elif m.group("sp8") is not None:
            base, disp = "sp", struct.unpack("<b", m.group("sp8"))[0]
        elif m.group("bp32") is not None:
            base, disp = "bp", struct.unpack("<i", m.group("bp32"))[0]
        else:
            base, disp = "sp", struct.unpack("<i", m.group("sp32"))[0]
        yield m.start(), m.end(), base, disp, m.group("imm")


def candidates(data: bytes) -> Iterator[tuple[int, bytes]]:
    """Yield (file offset, 32 candidate key bytes) for every group of eight nearby stores that
    fill a contiguous 32-byte stack area. Duplicates are skipped."""
    seen = set()
    for start, size in code_ranges(data):
        run: list[tuple[int, int, str, int, bytes]] = []
        for store in _stores(data, start, size):
            if run and (store[0] - run[-1][1] > MAX_GAP or store[2] != run[-1][2]):
                run = []
            run.append(store)
            if len(run) < KEY_DWORDS:
                continue
            window = run[-KEY_DWORDS:]
            by_disp = sorted(window, key=lambda s: s[3])
            lowest = by_disp[0][3]
            if [s[3] for s in by_disp] != [lowest + 4 * i for i in range(KEY_DWORDS)]:
                continue
            key = b"".join(s[4] for s in by_disp)
            if key not in seen:
                seen.add(key)
                yield window[0][0], key


def index_first_block(pak_path: str | Path) -> bytes | None:
    """First 16 bytes of the pak's primary index if that index is encrypted, else None."""
    with open(pak_path, "rb") as f:
        footer = uepak.read_footer(f)
        if not footer.encrypted_index:
            return None
        f.seek(footer.index_offset)
        block = f.read(16)
    return block if len(block) == 16 else None


def key_opens(key: bytes, first_block: bytes) -> bool:
    """True if `key` decrypts the block into "<int32 mount length>../../../"."""
    plain = uepak.aes_decrypt(key, first_block)
    n = struct.unpack_from("<i", plain, 0)[0]
    return 0 < n < 1024 and plain[4:4 + len(MOUNT_PREFIX)] == MOUNT_PREFIX


def find_key(exe_paths: Iterable[str | Path], pak_path: str | Path, log=print) -> bytes | None:
    """Scan the executables in order and return the first candidate that opens `pak_path`.
    Returns None when the pak index is not encrypted (no key needed).
    The key itself is never printed or written anywhere."""
    block = index_first_block(pak_path)
    if block is None:
        return None
    tried = 0
    for exe in exe_paths:
        exe = Path(exe)
        if not exe.is_file():
            continue
        data = exe.read_bytes()
        for offset, key in candidates(data):
            tried += 1
            if key_opens(key, block):
                log(f"  chave encontrada em {exe.name} (padrao de instrucoes no offset 0x{offset:x}, "
                    f"{tried} candidato(s) testado(s)); validada no indice de {Path(pak_path).name}")
                return key
    raise KeyNotFound(
        f"nenhuma chave valida para {Path(pak_path).name} foi encontrada no executavel "
        f"({tried} candidato(s) testado(s)). O executavel e o .pak sao da mesma versao do jogo?")
