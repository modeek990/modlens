"""Value formats: turn raw 16-bit registers into display text and back."""
from __future__ import annotations

import struct

# name -> (registers per value, kind, word/byte order)
FORMATS: dict[str, tuple[int, str, str]] = {
    "Signed": (1, "i16", ""),
    "Unsigned": (1, "u16", ""),
    "Hex": (1, "hex", ""),
    "Binary": (1, "bin", ""),
    "Long AB CD": (2, "i32", "ABCD"),
    "Long CD AB": (2, "i32", "CDAB"),
    "Long BA DC": (2, "i32", "BADC"),
    "Long DC BA": (2, "i32", "DCBA"),
    "ULong AB CD": (2, "u32", "ABCD"),
    "ULong CD AB": (2, "u32", "CDAB"),
    "Float AB CD": (2, "f32", "ABCD"),
    "Float CD AB": (2, "f32", "CDAB"),
    "Float BA DC": (2, "f32", "BADC"),
    "Float DC BA": (2, "f32", "DCBA"),
    "Double AB CD EF GH": (4, "f64", "ABCDEFGH"),
    "Double GH EF CD AB": (4, "f64", "GHEFCDAB"),
    "Double BA DC FE HG": (4, "f64", "BADCFEHG"),
    "Double HG FE DC BA": (4, "f64", "HGFEDCBA"),
    "ASCII": (1, "ascii", ""),
    "Binary LSB": (1, "binl", ""),
    "ULong BA DC": (2, "u32", "BADC"),
    "ULong DC BA": (2, "u32", "DCBA"),
    "Int64 AB CD EF GH": (4, "i64", "ABCDEFGH"),
    "Int64 GH EF CD AB": (4, "i64", "GHEFCDAB"),
    "Int64 BA DC FE HG": (4, "i64", "BADCFEHG"),
    "Int64 HG FE DC BA": (4, "i64", "HGFEDCBA"),
    "UInt64 AB CD EF GH": (4, "u64", "ABCDEFGH"),
    "UInt64 GH EF CD AB": (4, "u64", "GHEFCDAB"),
    "UInt64 BA DC FE HG": (4, "u64", "BADCFEHG"),
    "UInt64 HG FE DC BA": (4, "u64", "HGFEDCBA"),
}

_STRUCT = {"i32": ">i", "u32": ">I", "f32": ">f", "f64": ">d", "i64": ">q", "u64": ">Q"}

_O32 = (("Big-endian", "AB CD"), ("Little-endian", "DC BA"),
        ("Big-endian byte swap", "BA DC"), ("Little-endian byte swap", "CD AB"))
_O64 = (("Big-endian", "AB CD EF GH"), ("Little-endian", "HG FE DC BA"),
        ("Big-endian byte swap", "BA DC FE HG"), ("Little-endian byte swap", "GH EF CD AB"))

# Right-click / Display menu layout: (label, shortcut or None, format name | [(sub label, format)]); None = separator
FORMAT_MENU = [
    ("Signed", "Alt+Shift+S", "Signed"),
    ("Unsigned", "Alt+Shift+U", "Unsigned"),
    ("Hex", "Alt+Shift+H", "Hex"),
    ("ASCII - Hex", "Alt+Shift+A", "ASCII"),
    ("Binary", None, [("MSB first", "Binary"), ("LSB first", "Binary LSB")]),
    None,
    ("32-bit Signed", None, [(a, f"Long {o}") for a, o in _O32]),
    ("32-bit Unsigned", None, [(a, f"ULong {o}") for a, o in _O32]),
    ("64-bit Signed", None, [(a, f"Int64 {o}") for a, o in _O64]),
    ("64-bit Unsigned", None, [(a, f"UInt64 {o}") for a, o in _O64]),
    None,
    ("32-bit Float", None, [(a, f"Float {o}") for a, o in _O32]),
    ("64-bit Double", None, [(a, f"Double {o}") for a, o in _O64]),
]


def number(regs: list[int], fmt: str):
    """Numeric value of a cell, or None for text-like formats (hex, binary, ASCII)."""
    n, kind, order = FORMATS[fmt]
    if len(regs) < n or kind in ("hex", "bin", "binl", "ascii"):
        return None
    r = regs[0] & 0xFFFF
    if kind == "u16":
        return r
    if kind == "i16":
        return r - 0x10000 if r & 0x8000 else r
    return struct.unpack(_STRUCT[kind], _reorder(_regs_to_bytes(regs[:n]), order))[0]


def _regs_to_bytes(regs: list[int]) -> bytes:
    return b"".join(struct.pack(">H", r & 0xFFFF) for r in regs)


def _reorder(data: bytes, order: str) -> bytes:
    """Map bytes received in `order` into big-endian ABCD... order."""
    letters = "ABCDEFGH"[: len(data)]
    # data[i] holds the byte named order[i]
    pos = {ch: i for i, ch in enumerate(order)}
    return bytes(data[pos[ch]] for ch in letters)


def _unorder(data: bytes, order: str) -> bytes:
    """Inverse of _reorder: big-endian bytes -> wire order."""
    letters = "ABCDEFGH"[: len(data)]
    return bytes(data[letters.index(ch)] for ch in order)


def width(fmt: str) -> int:
    return FORMATS[fmt][0]


def decode(regs: list[int], fmt: str) -> str:
    n, kind, order = FORMATS[fmt]
    if len(regs) < n:
        return "-"
    r = regs[0] & 0xFFFF
    if kind == "u16":
        return str(r)
    if kind == "i16":
        return str(r - 0x10000 if r & 0x8000 else r)
    if kind == "hex":
        return f"0x{r:04X}"
    if kind == "bin":
        return f"{r:016b}"
    if kind == "binl":
        return f"{r:016b}"[::-1]
    if kind == "ascii":
        return "".join(chr(b) if 32 <= b < 127 else "." for b in (r >> 8, r & 0xFF))
    raw = _reorder(_regs_to_bytes(regs[:n]), order)
    val = struct.unpack(_STRUCT[kind], raw)[0]
    if kind in ("f32", "f64"):
        return f"{val:.6g}"
    return str(val)


def encode(text: str, fmt: str) -> list[int]:
    """Parse user text into the registers to write. Raises ValueError."""
    n, kind, order = FORMATS[fmt]
    t = text.strip()
    if kind == "ascii":
        b = t.encode("latin-1")[:2].ljust(2, b"\0")
        return [b[0] << 8 | b[1]]
    if kind == "binl":
        return [int(t.replace("0b", "")[::-1], 2) & 0xFFFF]
    if kind in ("u16", "i16", "hex", "bin"):
        if kind == "hex" or t.lower().startswith("0x"):
            v = int(t, 16)
        elif kind == "bin" or t.lower().startswith("0b"):
            v = int(t.replace("0b", ""), 2)
        else:
            v = int(t)
        if not -0x8000 <= v <= 0xFFFF:
            raise ValueError("value out of 16-bit range")
        return [v & 0xFFFF]
    if kind in ("f32", "f64"):
        raw = struct.pack(_STRUCT[kind], float(t))
    else:
        v = int(t, 0)
        if kind == "i32" and not -(2**31) <= v < 2**31:
            raise ValueError("value out of 32-bit signed range")
        if kind == "u32" and not 0 <= v < 2**32:
            raise ValueError("value out of 32-bit unsigned range")
        if kind == "u64" and not 0 <= v < 2**64:
            raise ValueError("value out of 64-bit unsigned range")
        raw = struct.pack(_STRUCT[kind], v)
    wire = _unorder(raw, order)
    return [struct.unpack(">H", wire[i:i + 2])[0] for i in range(0, len(wire), 2)]
