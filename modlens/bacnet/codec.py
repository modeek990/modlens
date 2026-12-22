"""Minimal BACnet NPDU/APDU encoder and decoder (client side).

Implements what a poll tool needs: Who-Is / I-Am, ReadProperty,
WriteProperty, plus decoding of application-tagged values, Error,
Reject and Abort PDUs. Written from the public BACnet encoding rules
(ASHRAE 135, clause 20).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

# ------------------------------------------------------------ name tables
OBJECT_TYPES = {
    0: "analog-input", 1: "analog-output", 2: "analog-value", 3: "binary-input",
    4: "binary-output", 5: "binary-value", 6: "calendar", 7: "command", 8: "device",
    9: "event-enrollment", 10: "file", 11: "group", 12: "loop", 13: "multi-state-input",
    14: "multi-state-output", 15: "notification-class", 16: "program", 17: "schedule",
    19: "multi-state-value", 20: "trend-log", 40: "characterstring-value",
    45: "integer-value", 46: "large-analog-value", 48: "positive-integer-value",
}
OBJECT_TYPE_IDS = {v: k for k, v in OBJECT_TYPES.items()}

PROPERTIES = {
    12: "application-software-version", 28: "description", 36: "event-state",
    44: "firmware-revision", 62: "max-apdu-length-accepted", 70: "model-name",
    74: "number-of-states", 75: "object-identifier", 76: "object-list", 77: "object-name",
    79: "object-type", 81: "out-of-service", 85: "present-value", 87: "priority-array",
    103: "reliability", 104: "relinquish-default", 107: "segmentation-supported",
    110: "state-text", 111: "status-flags", 112: "system-status", 117: "units",
    120: "vendor-identifier", 121: "vendor-name",
}
PROPERTY_IDS = {v: k for k, v in PROPERTIES.items()}

# BACnet engineering units (ASHRAE 135 enumeration order, id -> symbol)
UNITS = {0: "m²", 1: "ft²", 2: "mA", 3: "A", 4: "Ω", 5: "V", 6: "kV", 7: "MV", 8: "VA", 9: "kVA", 10: "MVA", 11: "VAR", 12: "kVAR", 13: "MVAR", 14: "°phase", 15: "PF", 16: "J", 17: "kJ", 18: "Wh", 19: "kWh", 20: "BTU", 21: "therm", 22: "ton·h", 23: "J/kg", 24: "BTU/lb", 25: "cph", 26: "cpm", 27: "Hz", 28: "g/kg", 29: "%RH", 30: "mm", 31: "m", 32: "in", 33: "ft", 34: "W/ft²", 35: "W/m²", 36: "lm", 37: "lx", 38: "fc", 39: "kg", 40: "lb", 41: "t", 42: "kg/s", 43: "kg/min", 44: "kg/h", 45: "lb/min", 46: "lb/h", 47: "W", 48: "kW", 49: "MW", 50: "BTU/h", 51: "hp", 52: "TR", 53: "Pa", 54: "kPa", 55: "bar", 56: "psi", 57: "cmH2O", 58: "inH2O", 59: "mmHg", 60: "cmHg", 61: "inHg", 62: "°C", 63: "K", 64: "°F", 65: "°C·d", 66: "°F·d", 67: "yr", 68: "mo", 69: "wk", 70: "d", 71: "h", 72: "min", 73: "s", 74: "m/s", 75: "km/h", 76: "ft/s", 77: "ft/min", 78: "mph", 79: "ft³", 80: "m³", 81: "imp-gal", 82: "L", 83: "US-gal", 84: "cfm", 85: "m³/s", 86: "imp-gal/min", 87: "L/s", 88: "L/min", 89: "gpm", 90: "°angle", 91: "°C/h", 92: "°C/min", 93: "°F/h", 94: "°F/min", 95: "", 96: "ppm", 97: "ppb", 98: "%", 99: "%/s", 100: "/min", 101: "/s", 102: "psi/°F", 103: "rad", 104: "rpm", 105: "cur1", 106: "cur2", 107: "cur3", 108: "cur4", 109: "cur5", 110: "cur6", 111: "cur7", 112: "cur8", 113: "cur9", 114: "cur10", 115: "in²", 116: "cm²", 117: "BTU/lb", 118: "cm", 119: "lb/s", 120: "Δ°F", 121: "ΔK", 122: "kΩ", 123: "MΩ", 124: "mV", 125: "kJ/kg", 126: "MJ", 127: "J/K", 128: "J/kg·K", 129: "kHz", 130: "MHz", 131: "/h", 132: "mW", 133: "hPa", 134: "mbar", 135: "m³/h", 136: "L/h", 137: "kWh/m²", 138: "kWh/ft²", 139: "MJ/m²", 140: "MJ/ft²", 141: "W/m²·K", 142: "ft³/s", 143: "%obsc/ft", 144: "%obsc/m", 145: "mΩ", 146: "MWh", 147: "kBTU", 148: "MBTU", 149: "kJ/kg-dry", 150: "MJ/kg-dry", 151: "kJ/K", 152: "MJ/K", 153: "N", 154: "g/s", 155: "g/min", 156: "t/h", 157: "kBTU/h", 158: "1/100s", 159: "ms", 160: "N·m", 161: "mm/s", 162: "mm/min", 163: "m/min", 164: "m/h", 165: "m³/min", 166: "m/s²", 167: "A/m", 168: "A/m²", 169: "A·m²", 170: "F", 171: "H", 172: "Ω·m", 173: "S", 174: "S/m", 175: "T", 176: "V/K", 177: "V/m", 178: "Wb", 179: "cd", 180: "cd/m²", 181: "K/h", 182: "K/min", 183: "J·s", 184: "rad/s", 185: "m²/N", 186: "kg/m³", 187: "N·s", 188: "N/m", 189: "W/m·K", 190: "µS", 191: "ft³/h", 192: "US-gal/h", 193: "km", 194: "µm", 195: "g", 196: "mg", 197: "mL", 198: "mL/s", 199: "dB", 200: "dBmV", 201: "dBV", 202: "mS", 203: "VARh", 204: "kVARh", 205: "MVARh", 206: "mmH2O", 207: "‰", 208: "g/g", 209: "kg/kg", 210: "g/kg", 211: "mg/g", 212: "mg/kg", 213: "g/mL", 214: "g/L", 215: "mg/L", 216: "µg/L", 217: "g/m³", 218: "mg/m³", 219: "µg/m³", 220: "ng/m³", 221: "g/cm³", 222: "Bq", 223: "kBq", 224: "MBq", 225: "Gy", 226: "mGy", 227: "µGy", 228: "Sv", 229: "mSv", 230: "µSv", 231: "µSv/h", 232: "dBA", 233: "NTU", 234: "pH", 235: "g/m²", 236: "min/K", 237: "Ω·m²/m", 238: "A·s", 239: "VAh", 240: "kVAh", 241: "MVAh", 242: "VARh", 243: "kVARh", 244: "MVARh", 245: "V²h", 246: "A²h", 247: "J/h", 248: "ft³/d", 249: "m³/d", 250: "Wh/m³", 251: "J/m³", 252: "mol%", 253: "Pa·s", 254: "MMSCFM"}

ERROR_CLASSES = {0: "device", 1: "object", 2: "property", 3: "resources", 4: "security",
                 5: "services", 6: "vt", 7: "communication"}
ERROR_CODES = {0: "other", 2: "configuration-in-progress", 9: "invalid-data-type",
               31: "unknown-object", 32: "unknown-property", 37: "value-out-of-range",
               40: "write-access-denied", 42: "invalid-array-index", 50: "property-is-not-an-array"}
REJECT_REASONS = {0: "other", 1: "buffer-overflow", 2: "inconsistent-parameters",
                  3: "invalid-parameter-data-type", 4: "invalid-tag", 5: "missing-required-parameter",
                  6: "parameter-out-of-range", 7: "too-many-arguments", 8: "undefined-enumeration",
                  9: "unrecognized-service"}
ABORT_REASONS = {0: "other", 1: "buffer-overflow", 2: "invalid-apdu-in-this-state",
                 3: "preempted-by-higher-priority-task", 4: "segmentation-not-supported",
                 9: "apdu-too-long"}

SVC_READ_PROPERTY = 12
SVC_READ_PROPERTY_MULTIPLE = 14
SVC_WRITE_PROPERTY = 15
SVC_WHO_IS = 8
SVC_I_AM = 0

# Max-APDU code for the request header: 3 = 480 bytes (MS/TP), 5 = 1476 bytes (IP)
MAX_APDU_480 = 0x03
MAX_APDU_1476 = 0x05


@dataclass(frozen=True)
class ObjectId:
    type: int
    instance: int

    def __str__(self) -> str:
        return f"{OBJECT_TYPES.get(self.type, f'type-{self.type}')},{self.instance}"

    def encode(self) -> bytes:
        return struct.pack(">I", (self.type << 22) | (self.instance & 0x3FFFFF))

    @staticmethod
    def parse(text: str) -> "ObjectId":
        """'analog-value,3' or 'av,3' or '2,3'."""
        short = {"ai": 0, "ao": 1, "av": 2, "bi": 3, "bo": 4, "bv": 5, "dev": 8,
                 "msi": 13, "mso": 14, "msv": 19}
        t, i = (p.strip() for p in text.split(","))
        typ = short.get(t.lower(), OBJECT_TYPE_IDS.get(t.lower()))
        if typ is None:
            typ = int(t)
        return ObjectId(typ, int(i))


class BACnetError(Exception):
    pass


# ------------------------------------------------------------- tag encode
def _tag(num: int, context: bool, data: bytes) -> bytes:
    n = len(data)
    cls = 0x08 if context else 0x00
    if num <= 14:
        first = (num << 4) | cls
        ext = b""
    else:
        first = 0xF0 | cls
        ext = bytes([num])
    if n <= 4:
        return bytes([first | n]) + ext + data
    if n <= 253:
        return bytes([first | 5]) + ext + bytes([n]) + data
    return bytes([first | 5]) + ext + b"\xFE" + struct.pack(">H", n) + data


def _uint_bytes(v: int) -> bytes:
    if v < 0:
        raise ValueError("unsigned value cannot be negative")
    n = max(1, (v.bit_length() + 7) // 8)
    return v.to_bytes(n, "big")


def _sint_bytes(v: int) -> bytes:
    for n in (1, 2, 3, 4):
        if -(1 << (8 * n - 1)) <= v < (1 << (8 * n - 1)):
            return v.to_bytes(n, "big", signed=True)
    raise ValueError("signed value too large")


def ctx_uint(num: int, v: int) -> bytes:
    return _tag(num, True, _uint_bytes(v))


def ctx_objid(num: int, oid: ObjectId) -> bytes:
    return _tag(num, True, oid.encode())


def opening(num: int) -> bytes:
    return bytes([(num << 4) | 0x0E])


def closing(num: int) -> bytes:
    return bytes([(num << 4) | 0x0F])


def app_null() -> bytes:
    return b"\x00"


def app_bool(v: bool) -> bytes:
    return bytes([0x10 | (1 if v else 0)])


def app_uint(v: int) -> bytes:
    return _tag(2, False, _uint_bytes(v))


def app_sint(v: int) -> bytes:
    return _tag(3, False, _sint_bytes(v))


def app_real(v: float) -> bytes:
    return _tag(4, False, struct.pack(">f", v))


def app_double(v: float) -> bytes:
    return _tag(5, False, struct.pack(">d", v))


def app_string(v: str) -> bytes:
    return _tag(7, False, b"\x00" + v.encode("utf-8"))


def app_enum(v: int) -> bytes:
    return _tag(9, False, _uint_bytes(v))


# ------------------------------------------------------------- tag decode
@dataclass
class Tag:
    number: int
    context: bool
    kind: str          # "data" | "open" | "close"
    data: bytes = b""
    lvt: int = 0       # raw length/value/type field (booleans keep their value here)


def read_tag(buf: bytes, pos: int) -> tuple[Tag, int]:
    b = buf[pos]
    pos += 1
    num = b >> 4
    context = bool(b & 0x08)
    lvt = b & 0x07
    if num == 0x0F:
        num = buf[pos]
        pos += 1
    if context and lvt == 6:
        return Tag(num, True, "open"), pos
    if context and lvt == 7:
        return Tag(num, True, "close"), pos
    if not context and num == 1:          # application boolean: value in lvt
        return Tag(1, False, "data", b"", lvt), pos
    if lvt == 5:
        lvt = buf[pos]
        pos += 1
        if lvt == 254:
            lvt = struct.unpack_from(">H", buf, pos)[0]
            pos += 2
        elif lvt == 255:
            lvt = struct.unpack_from(">I", buf, pos)[0]
            pos += 4
    data = bytes(buf[pos:pos + lvt])
    if len(data) != lvt:
        raise BACnetError("truncated tag")
    return Tag(num, context, "data", data, lvt), pos + lvt


def _bitstring(data: bytes) -> list[int]:
    if not data:
        return []
    unused = data[0]
    bits = []
    for byte in data[1:]:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
    return bits[: len(bits) - unused] if unused else bits


def decode_app(tag: Tag):
    d = tag.data
    n = tag.number
    if n == 0:
        return None
    if n == 1:
        return bool(tag.lvt)
    if n in (2, 9):
        return int.from_bytes(d, "big") if d else 0
    if n == 3:
        return int.from_bytes(d, "big", signed=True) if d else 0
    if n == 4:
        return struct.unpack(">f", d)[0]
    if n == 5:
        return struct.unpack(">d", d)[0]
    if n == 6:
        return d.hex(" ")
    if n == 7:
        enc = d[0] if d else 0
        body = d[1:]
        if enc == 0:
            return body.decode("utf-8", "replace")
        if enc == 4:
            return body.decode("utf-16-be", "replace")
        if enc == 5:
            return body.decode("latin-1")
        return body.decode("latin-1", "replace")
    if n == 8:
        return _bitstring(d)
    if n == 10:
        y, m, day, wd = d
        return f"{1900 + y if y != 255 else '*'}-{m if m != 255 else '*'}-{day if day != 255 else '*'}"
    if n == 11:
        h, mi, s, hu = d
        return f"{h:02d}:{mi:02d}:{s:02d}.{hu:02d}"
    if n == 12:
        v = struct.unpack(">I", d)[0]
        return ObjectId(v >> 22, v & 0x3FFFFF)
    return d.hex(" ")


def decode_values(buf: bytes, pos: int, end_tag: int) -> tuple[list, int]:
    """Decode application values until closing tag `end_tag`. Nested
    constructed data is returned as nested lists."""
    out: list = []
    while pos < len(buf):
        tag, pos = read_tag(buf, pos)
        if tag.kind == "close" and tag.number == end_tag:
            return out, pos
        if tag.kind == "open":
            inner, pos = decode_values(buf, pos, tag.number)
            out.append(inner)
        elif tag.context:
            out.append(int.from_bytes(tag.data, "big") if tag.data else 0)
        else:
            out.append(decode_app(tag))
    raise BACnetError("missing closing tag")


# ------------------------------------------------------------- NPDU
@dataclass
class Route:
    """Remote network address for devices behind a BACnet router
    (e.g. an MS/TP trunk reached through an IP router)."""
    dnet: int
    dadr: bytes = b""


def build_npdu(apdu: bytes, expecting_reply: bool, route: Route | None = None,
               broadcast_net: bool = False) -> bytes:
    ctrl = 0x04 if expecting_reply else 0x00
    hdr = b""
    if route is not None:
        ctrl |= 0x20
        hdr = struct.pack(">HB", route.dnet, len(route.dadr)) + route.dadr
        hdr += b"\xFF"  # hop count
    elif broadcast_net:
        ctrl |= 0x20
        hdr = b"\xFF\xFF\x00\xFF"  # global broadcast, dlen 0, hop count
    return bytes([0x01, ctrl]) + hdr + apdu


@dataclass
class NpduInfo:
    apdu: bytes
    snet: int | None = None
    sadr: bytes = b""
    is_network_msg: bool = False


def parse_npdu(npdu: bytes) -> NpduInfo:
    if len(npdu) < 2 or npdu[0] != 0x01:
        raise BACnetError("bad NPDU version")
    ctrl = npdu[1]
    pos = 2
    if ctrl & 0x20:  # DNET present
        dlen = npdu[pos + 2]
        pos += 3 + dlen
    snet, sadr = None, b""
    if ctrl & 0x08:  # SNET present
        snet = struct.unpack_from(">H", npdu, pos)[0]
        slen = npdu[pos + 2]
        sadr = bytes(npdu[pos + 3: pos + 3 + slen])
        pos += 3 + slen
    if ctrl & 0x20:
        pos += 1  # hop count
    if ctrl & 0x80:
        return NpduInfo(b"", snet, sadr, True)
    return NpduInfo(bytes(npdu[pos:]), snet, sadr)


# ------------------------------------------------------------- APDUs
def who_is(low: int | None = None, high: int | None = None) -> bytes:
    apdu = bytes([0x10, SVC_WHO_IS])
    if low is not None and high is not None:
        apdu += ctx_uint(0, low) + ctx_uint(1, high)
    return apdu


def read_property(invoke: int, oid: ObjectId, prop: int, index: int | None = None,
                  max_apdu: int = MAX_APDU_1476) -> bytes:
    body = ctx_objid(0, oid) + ctx_uint(1, prop)
    if index is not None:
        body += ctx_uint(2, index)
    return bytes([0x00, max_apdu, invoke & 0xFF, SVC_READ_PROPERTY]) + body


def read_property_multiple(invoke: int, items: list[tuple[ObjectId, list[int]]],
                           max_apdu: int = MAX_APDU_1476) -> bytes:
    body = b""
    for oid, props in items:
        body += ctx_objid(0, oid) + opening(1)
        for p in props:
            body += ctx_uint(0, p)
        body += closing(1)
    return bytes([0x00, max_apdu, invoke & 0xFF, SVC_READ_PROPERTY_MULTIPLE]) + body


def _parse_rpm_ack(apdu: bytes, pos: int) -> dict:
    """{(ObjectId, prop): values list | BACnetError}"""
    out: dict = {}
    while pos < len(apdu):
        t, pos = read_tag(apdu, pos)                    # [0] object id
        raw = struct.unpack(">I", t.data)[0]
        oid = ObjectId(raw >> 22, raw & 0x3FFFFF)
        t, pos = read_tag(apdu, pos)                    # open [1]
        while True:
            t, pos = read_tag(apdu, pos)
            if t.kind == "close" and t.number == 1:
                break
            prop = int.from_bytes(t.data, "big")        # [2] property id
            t, pos = read_tag(apdu, pos)
            if t.context and t.number == 3 and t.kind == "data":   # array index
                t, pos = read_tag(apdu, pos)
            if t.kind == "open" and t.number == 4:
                vals, pos = decode_values(apdu, pos, 4)
                out[(oid, prop)] = vals
            elif t.kind == "open" and t.number == 5:
                e1, pos = read_tag(apdu, pos); e2, pos = read_tag(apdu, pos)
                _, pos = read_tag(apdu, pos)            # close [5]
                c1, c2 = int.from_bytes(e1.data, "big"), int.from_bytes(e2.data, "big")
                out[(oid, prop)] = BACnetError(f"{ERROR_CLASSES.get(c1, c1)}: {ERROR_CODES.get(c2, c2)}")
    return out


def write_property(invoke: int, oid: ObjectId, prop: int, value_bytes: bytes,
                   priority: int | None = None, index: int | None = None,
                   max_apdu: int = MAX_APDU_1476) -> bytes:
    body = ctx_objid(0, oid) + ctx_uint(1, prop)
    if index is not None:
        body += ctx_uint(2, index)
    body += opening(3) + value_bytes + closing(3)
    if priority is not None:
        body += ctx_uint(4, priority)
    return bytes([0x00, max_apdu, invoke & 0xFF, SVC_WRITE_PROPERTY]) + body


@dataclass
class IAm:
    device: ObjectId
    max_apdu: int
    segmentation: int
    vendor_id: int


@dataclass
class Reply:
    """A decoded confirmed-service answer (or failure)."""
    invoke: int
    ok: bool
    values: list | None = None
    error: str = ""


def parse_apdu(apdu: bytes):
    """Return IAm, Reply, or None for PDUs a client does not care about."""
    if not apdu:
        return None
    ptype = apdu[0] >> 4
    if ptype == 1 and len(apdu) >= 2 and apdu[1] == SVC_I_AM:
        pos = 2
        vals = []
        for _ in range(4):
            tag, pos = read_tag(apdu, pos)
            vals.append(decode_app(tag))
        return IAm(vals[0], vals[1], vals[2], vals[3])
    if ptype == 2:   # Simple-ACK
        return Reply(apdu[1], True, [])
    if ptype == 3:   # Complex-ACK
        if apdu[0] & 0x08:
            return Reply(apdu[1], False, error="segmented reply not supported (reduce request size)")
        invoke, svc = apdu[1], apdu[2]
        pos = 3
        if svc == SVC_READ_PROPERTY:
            while pos < len(apdu):
                tag, pos = read_tag(apdu, pos)
                if tag.kind == "open" and tag.number == 3:
                    vals, pos = decode_values(apdu, pos, 3)
                    return Reply(invoke, True, vals)
            return Reply(invoke, False, error="malformed ReadProperty-ACK")
        if svc == SVC_READ_PROPERTY_MULTIPLE:
            try:
                return Reply(invoke, True, [_parse_rpm_ack(apdu, pos)])
            except Exception as e:
                return Reply(invoke, False, error=f"malformed ReadPropertyMultiple-ACK: {e}")
        return Reply(invoke, True, [])
    if ptype == 5:   # Error
        invoke = apdu[1]
        pos = 3
        try:
            t1, pos = read_tag(apdu, pos)
            if t1.kind == "open":
                t1, pos = read_tag(apdu, pos)
            t2, pos = read_tag(apdu, pos)
            cls = int.from_bytes(t1.data, "big")
            code = int.from_bytes(t2.data, "big")
            msg = f"{ERROR_CLASSES.get(cls, cls)}: {ERROR_CODES.get(code, code)}"
        except Exception:
            msg = "error"
        return Reply(invoke, False, error=msg)
    if ptype == 6:   # Reject
        return Reply(apdu[1], False, error=f"reject: {REJECT_REASONS.get(apdu[2], apdu[2])}")
    if ptype == 7:   # Abort
        return Reply(apdu[1], False, error=f"abort: {ABORT_REASONS.get(apdu[2], apdu[2])}")
    return None


# ------------------------------------------------------------- display
def fmt_number(v: float) -> str:
    """Readable number: no scientific notation for normal meter values."""
    if v != v or v in (float("inf"), float("-inf")):
        return str(v)
    a = abs(v)
    if a != 0 and (a >= 1e15 or a < 1e-4):
        return f"{v:.6g}"
    if float(v).is_integer():
        return f"{v:.0f}"
    decimals = 2 if a >= 100 else 3 if a >= 1 else 4
    return f"{v:.{decimals}f}".rstrip("0").rstrip(".")


def format_value(values: list, prop: int | None = None, obj_type: int | None = None) -> str:
    if values is None:
        return "—"
    if len(values) == 1:
        v = values[0]
        if isinstance(v, float):
            return fmt_number(v)
        if prop == 117 and isinstance(v, int):
            return UNITS.get(v, f"units-{v}")
        if prop == 85 and obj_type in (3, 4, 5) and isinstance(v, int):
            return "active" if v else "inactive"
        if prop == 111 and isinstance(v, list):
            names = ["in-alarm", "fault", "overridden", "out-of-service"]
            on = [names[i] for i, b in enumerate(v[:4]) if b]
            return ", ".join(on) or "normal"
        return str(v)
    return "[" + ", ".join(str(v) for v in values) + "]"


def encode_for_write(text: str, obj_type: int) -> bytes:
    """Pick the right application tag for a present-value write."""
    t = text.strip()
    if t.lower() in ("null", "relinquish"):
        return app_null()
    if obj_type in (3, 4, 5):     # binary: enumerated active/inactive
        v = 1 if t.lower() in ("1", "on", "active", "true") else 0
        return app_enum(v)
    if obj_type in (13, 14, 19, 48):
        return app_uint(int(t))
    if obj_type == 45:
        return app_sint(int(t))
    if obj_type == 40:
        return app_string(t)
    if obj_type == 46:
        return app_double(float(t))
    return app_real(float(t))
