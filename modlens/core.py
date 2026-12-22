"""Modbus connection layer (thin, thread-safe wrapper over pymodbus)."""
from __future__ import annotations

import inspect
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field

import pymodbus
from pymodbus.client import ModbusSerialClient, ModbusTcpClient, ModbusUdpClient

try:  # pymodbus >= 3.7
    from pymodbus import FramerType

    _FRAMERS = {"RTU": FramerType.RTU, "ASCII": FramerType.ASCII, "SOCKET": FramerType.SOCKET}
except ImportError:  # older 3.x
    from pymodbus.framer import ModbusAsciiFramer, ModbusRtuFramer, ModbusSocketFramer

    _FRAMERS = {"RTU": ModbusRtuFramer, "ASCII": ModbusAsciiFramer, "SOCKET": ModbusSocketFramer}

# Function code -> (label, is_bit, writable)
FUNCTIONS = {
    1: ("01 Read Coils (0x)", True),
    2: ("02 Read Discrete Inputs (1x)", True),
    3: ("03 Read Holding Registers (4x)", False),
    4: ("04 Read Input Registers (3x)", False),
}


@dataclass
class ConnSettings:
    mode: str = "TCP"            # TCP | UDP | RTU over TCP | RTU over UDP | RTU | ASCII
    host: str = "127.0.0.1"
    port: int = 502
    serial_port: str = "COM1"
    baudrate: int = 9600
    bytesize: int = 8
    parity: str = "N"
    stopbits: int = 1
    timeout: float = 1.0          # response timeout, seconds
    retries: int = 0
    poll_delay_ms: int = 20       # minimum gap between requests
    connect_timeout: float = 3.0  # seconds (TCP)
    ipv6: bool = False
    local_echo: bool = False      # ignore own echo on 2-wire RS-485 adapters
    tls: bool = False             # Modbus/TCP Security (TLS)
    tls_ca: str = ""
    tls_cert: str = ""
    tls_key: str = ""
    tls_password: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "ConnSettings":
        names = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class Stats:
    tx: int = 0
    rx: int = 0
    errors: int = 0
    last_error: str = ""
    by_type: dict = field(default_factory=dict)      # error kind -> count
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


class ModbusError(Exception):
    pass


def _resolve(host: str, ipv6: bool) -> str:
    """Resolve a node name to an IPv4 or IPv6 address as chosen."""
    try:
        fam = socket.AF_INET6 if ipv6 else socket.AF_INET
        return socket.getaddrinfo(host, None, fam)[0][4][0]
    except OSError:
        return host


def _tls_context(s: "ConnSettings") -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=s.tls_ca or None)
    if not s.tls_ca:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    if s.tls_cert:
        ctx.load_cert_chain(s.tls_cert, s.tls_key or None, s.tls_password or None)
    return ctx


class Connection:
    """One shared link; every request is serialised by a lock."""

    def __init__(self) -> None:
        self.client = None
        self.settings = ConnSettings()
        self.stats = Stats()
        self._lock = threading.Lock()
        self.on_traffic = None  # callable(direction: str, text: str)

    # ---- connect -------------------------------------------------------
    def open(self, s: ConnSettings) -> None:
        self.close()
        self.settings = s
        common = dict(timeout=s.timeout, retries=s.retries)
        host = _resolve(s.host, s.ipv6) if s.mode not in ("RTU", "ASCII") else s.host
        if s.mode == "TCP" and s.tls:
            from pymodbus.client import ModbusTlsClient
            c = ModbusTlsClient(host, port=s.port, sslctx=_tls_context(s), **common)
        elif s.mode == "TCP":
            c = ModbusTcpClient(host, port=s.port, **common)
        elif s.mode == "UDP":
            c = ModbusUdpClient(host, port=s.port, **common)
        elif s.mode == "RTU over TCP":
            c = ModbusTcpClient(host, port=s.port, framer=_FRAMERS["RTU"], **common)
        elif s.mode == "RTU over UDP":
            c = ModbusUdpClient(host, port=s.port, framer=_FRAMERS["RTU"], **common)
        else:
            extra = {"handle_local_echo": True} if s.local_echo else {}
            c = ModbusSerialClient(
                port=s.serial_port, framer=_FRAMERS[s.mode], baudrate=s.baudrate,
                bytesize=s.bytesize, parity=s.parity, stopbits=s.stopbits, **common, **extra)
        if hasattr(getattr(c, "comm_params", None), "timeout_connect"):
            c.comm_params.timeout_connect = s.connect_timeout
        self._last = 0.0
        if not c.connect():
            raise ModbusError(f"Could not connect ({s.mode})")
        self.client = c

    def close(self) -> None:
        if self.client is not None:
            try:
                self.client.close()
            finally:
                self.client = None

    @property
    def connected(self) -> bool:
        return self.client is not None

    # ---- requests ------------------------------------------------------
    def _call(self, name: str, slave: int, *args, **kw):
        if self.client is None:
            raise ModbusError("Not connected")
        fn = getattr(self.client, name)
        kw[_UNIT_KW] = slave
        with self._lock:
            gap = self.settings.poll_delay_ms / 1000 - (time.monotonic() - getattr(self, "_last", 0.0))
            if gap > 0:
                time.sleep(gap)                       # "Delay between polls"
            self._trace("TX", f"[{slave}] {name}{args}")
            with self.stats.lock:
                self.stats.tx += 1
            try:
                rr = fn(*args, **kw)
            except Exception as exc:  # timeouts, IO errors
                self._fail(str(exc) or type(exc).__name__)
                raise ModbusError(str(exc) or type(exc).__name__) from exc
            finally:
                self._last = time.monotonic()
            if rr is None or rr.isError():
                msg = _describe_error(rr)
                self._fail(msg)
                raise ModbusError(msg)
            with self.stats.lock:
                self.stats.rx += 1
            self._trace("RX", f"[{slave}] {_describe_ok(rr)}")
            return rr

    def _fail(self, msg: str) -> None:
        kind = error_kind(msg)
        with self.stats.lock:
            self.stats.errors += 1
            self.stats.last_error = msg
            self.stats.by_type[kind] = self.stats.by_type.get(kind, 0) + 1
        self._trace("ERR", msg)

    def _trace(self, direction: str, text: str) -> None:
        if self.on_traffic:
            self.on_traffic(direction, text)

    def read(self, slave: int, fc: int, address: int, count: int, enron: bool = False) -> list[int]:
        """Read `count` items. In Enron/Daniel mode each address holds a 32-bit
        value, so the device answers with 2 registers per requested item."""
        name = {1: "read_coils", 2: "read_discrete_inputs",
                3: "read_holding_registers", 4: "read_input_registers"}[fc]
        rr = self._call(name, slave, address, count=count)
        if fc in (1, 2):
            return [int(b) for b in rr.bits[:count]]
        return list(rr.registers[: count * 2 if enron else count])

    def write_coil(self, slave: int, address: int, value: bool) -> None:
        self._call("write_coil", slave, address, bool(value))

    def write_register(self, slave: int, address: int, value: int) -> None:
        self._call("write_register", slave, address, value)

    def write_registers(self, slave: int, address: int, values: list[int]) -> None:
        self._call("write_registers", slave, address, list(values))

    def write_coils(self, slave: int, address: int, values: list[bool]) -> None:
        self._call("write_coils", slave, address, [bool(v) for v in values])

    def report_id(self, slave: int) -> str:
        """FC17 Report Slave/Server ID."""
        name = "report_device_id" if hasattr(self.client, "report_device_id") else "report_slave_id"
        rr = self._call(name, slave)
        ident = getattr(rr, "identifier", b"") or b""
        status = getattr(rr, "status", None)
        text = ident.decode("latin-1", "replace") if isinstance(ident, (bytes, bytearray)) else str(ident)
        hexs = ident.hex(" ") if isinstance(ident, (bytes, bytearray)) else ""
        run = "" if status is None else f"\nRun indicator: {'ON' if status else 'OFF'}"
        return f"ID (text): {text}\nID (hex): {hexs}{run}"

    def mask_write(self, slave: int, address: int, and_mask: int, or_mask: int) -> None:
        """FC22 Mask Write Register: result = (current AND and_mask) OR (or_mask AND NOT and_mask)."""
        self._call("mask_write_register", slave, address=address, and_mask=and_mask, or_mask=or_mask)

    def read_write(self, slave: int, read_addr: int, read_count: int,
                   write_addr: int, values: list[int]) -> list[int]:
        """FC23 Read/Write Multiple Registers."""
        rr = self._call("readwrite_registers", slave, read_address=read_addr, read_count=read_count,
                        write_address=write_addr, values=list(values))
        return list(rr.registers[:read_count])


def _unit_kw() -> str:
    """pymodbus renamed 'slave' to 'device_id' in 3.10."""
    params = inspect.signature(ModbusTcpClient.read_holding_registers).parameters
    for k in ("device_id", "slave", "unit"):
        if k in params:
            return k
    return "slave"


_UNIT_KW = _unit_kw()


def _describe_error(rr) -> str:
    if rr is None:
        return "No response"
    code = getattr(rr, "exception_code", None)
    names = {1: "Illegal function", 2: "Illegal data address", 3: "Illegal data value",
             4: "Slave device failure", 5: "Acknowledge", 6: "Slave device busy",
             10: "Gateway path unavailable", 11: "Gateway target failed to respond"}
    if code is not None:
        return f"Exception {code}: {names.get(code, 'Unknown')}"
    return str(rr)


ERROR_KINDS = ("Timeout (no response)", "CRC / LRC error", "Framing / invalid response",
               "Illegal function", "Illegal data address", "Illegal data value", "Slave device failure",
               "Acknowledge", "Slave device busy", "Gateway path unavailable",
               "Gateway target failed to respond", "Connection lost", "Other")


def error_kind(msg: str) -> str:
    m = msg.lower()
    for k in ERROR_KINDS[3:11]:
        if k.lower() in m:
            return k
    if "crc" in m or "lrc" in m or "checksum" in m:
        return "CRC / LRC error"
    if "no response" in m or "timeout" in m or "timed out" in m:
        return "Timeout (no response)"
    if "frame" in m or "invalid" in m or "unable to decode" in m:
        return "Framing / invalid response"
    if "connect" in m or "closed" in m or "reset" in m or "broken" in m:
        return "Connection lost"
    return "Other"


def _describe_ok(rr) -> str:
    if getattr(rr, "registers", None):
        return f"{type(rr).__name__} {list(rr.registers)}"
    if getattr(rr, "bits", None) is not None and len(rr.bits):
        return f"{type(rr).__name__} {[int(b) for b in rr.bits]}"
    return type(rr).__name__


PYMODBUS_VERSION = pymodbus.__version__


# ---------------------------------------------------------------- frame preview
def _crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def request_pdu(slave: int, fc: int, address: int, quantity: int) -> bytes:
    return bytes([slave & 0xFF, fc & 0xFF, (address >> 8) & 0xFF, address & 0xFF,
                  (quantity >> 8) & 0xFF, quantity & 0xFF])


def rtu_frame(slave: int, fc: int, address: int, quantity: int) -> bytes:
    body = request_pdu(slave, fc, address, quantity)
    crc = _crc16(body)
    return body + bytes([crc & 0xFF, crc >> 8])          # CRC low byte first


def ascii_frame(slave: int, fc: int, address: int, quantity: int) -> bytes:
    body = request_pdu(slave, fc, address, quantity)
    lrc = (-sum(body)) & 0xFF
    return b":" + (body.hex() + f"{lrc:02x}").upper().encode() + b"\r\n"


# ---------------------------------------------------------------- extra functions
DIAG_SUBFUNCTIONS = {
    0: ("Return Query Data", "diag_query_data"),
    1: ("Restart Communications", "diag_restart_communication"),
    2: ("Return Diagnostic Register", "diag_read_diagnostic_register"),
    10: ("Clear Counters and Diagnostic Register", "diag_clear_counters"),
    11: ("Return Bus Message Count", "diag_read_bus_message_count"),
    12: ("Return Bus Communication Error Count", "diag_read_bus_comm_error_count"),
    13: ("Return Bus Exception Error Count", "diag_read_bus_exception_error_count"),
    14: ("Return Server Message Count", "diag_read_device_message_count"),
    15: ("Return Server No Response Count", "diag_read_device_no_response_count"),
    16: ("Return Server NAK Count", "diag_read_device_nak_count"),
    17: ("Return Server Busy Count", "diag_read_device_busy_count"),
    18: ("Return Bus Character Overrun Count", "diag_read_bus_char_overrun_count"),
    20: ("Clear Overrun Counter and Flag", "diag_clear_overrun_counter"),
}

DEVICE_ID_OBJECTS = {0: "VendorName", 1: "ProductCode", 2: "MajorMinorRevision", 3: "VendorUrl",
                     4: "ProductName", 5: "ModelName", 6: "UserApplicationName"}


def _ext_methods():
    def diagnostics(self, slave: int, sub: int, data: bytes = b"\x00\x00") -> str:
        """FC08 Diagnostics."""
        name = DIAG_SUBFUNCTIONS[sub][1]
        if sub == 0:
            rr = self._call(name, slave, data or b"\x00\x00")
        elif sub == 1:
            rr = self._call(name, slave, bool(data and data[0] == 0xFF))
        else:
            rr = self._call(name, slave)
        msg = getattr(rr, "message", None)
        if isinstance(msg, (bytes, bytearray)):
            return f"Data: {msg.hex(' ').upper()}"
        if isinstance(msg, (list, tuple)):
            return "Data: " + ", ".join(str(m) for m in msg)
        return f"Data: {msg}" if msg is not None else "OK"

    def comm_event_counter(self, slave: int) -> tuple[int, int]:
        """FC11 Get Comm Event Counter -> (status, event count)."""
        rr = self._call("diag_get_comm_event_counter", slave)
        return int(getattr(rr, "status", 0)), int(getattr(rr, "count", 0))

    def device_identification(self, slave: int, read_code: int = 1, object_id: int = 0) -> dict[int, str]:
        """FC43/14 Read Device Identification."""
        rr = self._call("read_device_information", slave, read_code=read_code, object_id=object_id)
        out = {}
        for k, v in (getattr(rr, "information", {}) or {}).items():
            if isinstance(v, list):
                v = b" ".join(x if isinstance(x, bytes) else str(x).encode() for x in v)
            out[int(k)] = v.decode("latin-1", "replace") if isinstance(v, (bytes, bytearray)) else str(v)
        return out

    def raw(self, frame: bytes, wait: float = 1.0) -> bytes:
        """Send raw bytes on the open link and return whatever comes back (Test Center)."""
        import time as _t
        if self.client is None:
            raise ModbusError("Not connected")
        with self._lock:
            self._trace("TX", "raw " + frame.hex(" ").upper())
            with self.stats.lock:
                self.stats.tx += 1
            self.client.send(frame)
            got = b""
            end = _t.monotonic() + wait
            while _t.monotonic() < end:
                try:
                    chunk = self.client.recv(None)
                except Exception:
                    chunk = b""
                if chunk:
                    got += chunk
                    end = min(end, _t.monotonic() + 0.05)
                else:
                    _t.sleep(0.01)
            if got:
                with self.stats.lock:
                    self.stats.rx += 1
            self._trace("RX" if got else "ERR", "raw " + (got.hex(" ").upper() if got else "no response"))
            return got

    for f in (diagnostics, comm_event_counter, device_identification, raw):
        setattr(Connection, f.__name__, f)


_ext_methods()


def tcp_frame(pdu_with_unit: bytes, transaction: int = 1) -> bytes:
    """Wrap 'unit + PDU' in an MBAP header."""
    return bytes([transaction >> 8 & 0xFF, transaction & 0xFF, 0, 0,
                  len(pdu_with_unit) >> 8 & 0xFF, len(pdu_with_unit) & 0xFF]) + pdu_with_unit


def add_crc(data: bytes) -> bytes:
    crc = _crc16(data)
    return data + bytes([crc & 0xFF, crc >> 8])
