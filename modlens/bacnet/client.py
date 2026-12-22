"""BACnet client: transports (IP / MS/TP) + request/response matching."""
from __future__ import annotations

import socket
import struct
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field

from . import codec
from .codec import BACnetError, IAm, ObjectId, Reply, Route
from .mstp import BROADCAST, MstpMaster

BACNET_PORT = 47808
WILDCARD = 4194303          # "any device" instance for ReadProperty


@dataclass
class Device:
    instance: int
    address: object            # (ip, port) for IP; int MAC for MS/TP
    max_apdu: int = 480
    vendor_id: int = 0
    route: Route | None = None  # set when reached through a router (SNET/SADR)
    name: str = ""
    seen: float = field(default_factory=time.time)
    rpm: bool | None = None     # supports ReadPropertyMultiple (None = not tried yet)
    rpm_chunk: int = 0

    def where(self) -> str:
        if isinstance(self.address, tuple):
            ip, port = self.address
            w = ip if port == BACNET_PORT else f"{ip}:{port}"
        else:
            w = f"MAC {self.address}"
        if self.route:
            w = f"{w} → net {self.route.dnet} MAC {self.route.dadr.hex().upper() or '-'}"
        return w

    def label(self) -> str:
        name = f"  {self.name}" if self.name else ""
        return f"{self.instance}{name}\n{self.where()}"


class Transport:
    max_apdu_code = codec.MAX_APDU_1476
    on_receive = None  # callable(src_address, npdu)

    def send(self, dest, npdu: bytes, expecting_reply: bool): ...
    def broadcast(self, npdu: bytes): ...
    def close(self): ...


class IpTransport(Transport):
    """BACnet/IP (Annex J) over UDP with BVLC framing."""

    def __init__(self, bind_ip: str = "0.0.0.0", port: int = BACNET_PORT,
                 broadcast_ip: str | list[str] = "255.255.255.255",
                 bbmd: tuple[str, int] | None = None, ttl: int = 300, on_log=None):
        self.port = port
        self.broadcast_ips = [broadcast_ip] if isinstance(broadcast_ip, str) else list(broadcast_ip)
        self.bbmd, self.ttl, self.on_log = bbmd, ttl, on_log
        self.fd_status = ""
        self.port_busy = False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            self.sock.bind((bind_ip, port))
        except OSError:
            # 47808 taken (another BACnet tool running) -> use any free port;
            # unicast replies still reach us, broadcast I-Ams may not.
            self.sock.bind((bind_ip, 0))
            self.port_busy = True
        self.sock.settimeout(0.2)
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        if bbmd:
            self._fd_timer = threading.Thread(target=self._fd_keepalive, daemon=True)
            self._fd_timer.start()

    def _fd_keepalive(self):
        """Register as a foreign device with the BBMD and renew before the TTL runs out."""
        while not self._stop.is_set():
            try:
                self.sock.sendto(struct.pack(">BBHH", 0x81, 0x05, 6, self.ttl), self.bbmd)
            except OSError as e:
                self.fd_status = f"BBMD registration failed: {e}"
            self._stop.wait(max(10, self.ttl // 2))

    @property
    def local_port(self) -> int:
        return self.sock.getsockname()[1]

    def _bvlc(self, func: int, npdu: bytes) -> bytes:
        return struct.pack(">BBH", 0x81, func, len(npdu) + 4) + npdu

    def send(self, dest, npdu, expecting_reply):
        self.sock.sendto(self._bvlc(0x0A, npdu), dest)

    def broadcast(self, npdu):
        if self.bbmd:   # foreign device: the BBMD forwards to every subnet
            self.sock.sendto(self._bvlc(0x09, npdu), self.bbmd)
        for ip in self.broadcast_ips:
            try:
                self.sock.sendto(self._bvlc(0x0B, npdu), (ip, self.port))
            except OSError:
                pass                     # interface down / no route

    def _loop(self):
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            if len(data) < 4 or data[0] != 0x81:
                continue
            func = data[1]
            if func == 0x00 and len(data) >= 6:   # BVLC-Result
                code = struct.unpack(">H", data[4:6])[0]
                self.fd_status = "Registered with BBMD" if code == 0 else f"BBMD refused registration (code {code})"
                continue
            if func in (0x0A, 0x0B):
                npdu = data[4:]
            elif func == 0x04:   # Forwarded-NPDU: original source in bytes 4..10
                ip = socket.inet_ntoa(data[4:8])
                port = struct.unpack(">H", data[8:10])[0]
                addr, npdu = (ip, port), data[10:]
            else:
                continue
            if self.on_receive:
                self.on_receive(addr, npdu)

    def close(self):
        self._stop.set()
        self.sock.close()


class MstpTransport(Transport):
    """BACnet MS/TP over an RS-485 serial port."""
    max_apdu_code = codec.MAX_APDU_480

    def __init__(self, serial_port: str, baudrate: int = 38400, mac: int = 127,
                 max_master: int = 127, on_log=None, port_obj=None):
        if port_obj is None:
            import serial
            try:
                port_obj = serial.Serial(serial_port, baudrate=baudrate, bytesize=8,
                                         parity="N", stopbits=1, timeout=0.005)
            except Exception as e:
                raise BACnetError(f"Cannot open {serial_port}: {e}") from e
        self.baudrate, self.mac = baudrate, mac
        self.serial = port_obj
        self.node = MstpMaster(port_obj, mac, max_master,
                               on_npdu=lambda src, npdu: self.on_receive and self.on_receive(src, npdu),
                               on_log=on_log)
        self.node.start()

    def send(self, dest, npdu, expecting_reply):
        self.node.send(dest, npdu, expecting_reply)

    def broadcast(self, npdu):
        self.node.send(BROADCAST, npdu, False)

    def close(self):
        self.node.stop()
        try:
            self.serial.close()
        except Exception:
            pass


class BACnetClient:
    def __init__(self, transport: Transport, on_log=None):
        self.t = transport
        self.t.on_receive = self._on_receive
        self.on_log = on_log
        self.devices: dict[int, Device] = {}
        self._pending: dict[int, Future] = {}
        self._invoke = 0
        self._lock = threading.Lock()
        self.timeout = 3.0 if isinstance(transport, MstpTransport) else 2.0
        self.retries = 1 if isinstance(transport, MstpTransport) else 2
        self.stats = {"tx": 0, "rx": 0, "errors": 0, "iam": 0}
        self.on_device = None      # callable(Device) for each I-Am (new or updated)

    def _log(self, d, text):
        if self.on_log:
            self.on_log(d, text)

    # -- receive
    def _on_receive(self, src, npdu: bytes):
        try:
            info = codec.parse_npdu(npdu)
            if info.is_network_msg:
                return
            msg = codec.parse_apdu(info.apdu)
        except Exception as exc:
            self._log("ERR", f"decode error from {src}: {exc}")
            return
        if isinstance(msg, IAm):
            route = Route(info.snet, info.sadr) if info.snet is not None else None
            dev = self.devices.get(msg.device.instance)
            if dev is None:
                dev = Device(msg.device.instance, src, msg.max_apdu, msg.vendor_id, route)
                self.devices[dev.instance] = dev
            else:  # keep the same object so open windows stay attached to it
                dev.address, dev.max_apdu, dev.vendor_id, dev.route = src, msg.max_apdu, msg.vendor_id, route
                dev.seen = time.time()
            self.stats["iam"] += 1
            self._log("RX", f"I-Am {msg.device} from {src} vendor {msg.vendor_id}")
            if self.on_device:
                self.on_device(dev)
        elif isinstance(msg, Reply):
            with self._lock:
                fut = self._pending.pop(msg.invoke, None)
            self.stats["rx"] += 1
            self._log("RX", f"invoke {msg.invoke}: {'ok ' + str(msg.values) if msg.ok else msg.error}")
            if fut and not fut.done():
                fut.set_result(msg)

    # -- requests
    def who_is(self, low: int | None = None, high: int | None = None, wait: float = 3.0,
               repeat: int = 2, stop=None) -> list[Device]:
        """Broadcast Who-Is (local + global) a few times; I-Ams arrive via on_device."""
        self._ready()
        apdu = codec.who_is(low, high)
        rng = f"{low}-{high}" if low is not None else "all"
        for n in range(max(1, repeat)):
            self.t.broadcast(codec.build_npdu(apdu, False))
            # also reach devices behind routers (MS/TP trunks) via global broadcast
            self.t.broadcast(codec.build_npdu(apdu, False, broadcast_net=True))
            self._log("TX", f"Who-Is {rng}" + (f" (repeat {n + 1})" if n else ""))
            end = time.monotonic() + wait / max(1, repeat)
            while time.monotonic() < end:
                if stop is not None and stop.is_set():
                    break
                time.sleep(0.05)
        return sorted(self.devices.values(), key=lambda d: d.instance)

    def who_is_at(self, address, route: Route | None = None, low=None, high=None):
        """Directed (unicast) Who-Is, for devices that broadcasts cannot reach."""
        self._ready()
        self.t.send(address, codec.build_npdu(codec.who_is(low, high), False, route), False)
        self._log("TX", f"Who-Is → {address}")

    def identify(self, address, route: Route | None = None, instance: int | None = None,
                 wait: float = 2.5) -> Device:
        """Find out which device sits at an address (IP or MS/TP MAC).
        Tries ReadProperty on the wildcard device 4194303, then a directed Who-Is."""
        if instance is not None:
            dev = self.devices.get(instance) or Device(instance, address, route=route)
            dev.address, dev.route = address, route
            self.devices[instance] = dev
            self.read(dev, ObjectId(8, instance), 75)      # proves it answers
            return dev
        probe = Device(WILDCARD, address, route=route)
        try:
            v = self.read(probe, ObjectId(8, WILDCARD), 75)
            oid = next(x for x in v if isinstance(x, ObjectId))
            return self.identify(address, route, oid.instance)
        except (BACnetError, StopIteration):
            pass
        t0 = time.time()
        self.who_is_at(address, route)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            for d in list(self.devices.values()):
                if d.address == address and d.seen >= t0:
                    return d
            time.sleep(0.05)
        raise BACnetError("timeout – no response")

    def _next_invoke(self) -> int:
        with self._lock:
            for _ in range(256):
                self._invoke = (self._invoke + 1) & 0xFF
                if self._invoke not in self._pending:
                    return self._invoke
        raise BACnetError("too many outstanding requests")

    def _ready(self):
        """On MS/TP wait (once) until we have joined the token ring, instead of timing out."""
        if isinstance(self.t, MstpTransport) and not self.t.node.ready():
            self._log("MSTP", "waiting to join the token ring…")
            if not self.t.node.wait_ready(15.0):
                raise BACnetError("timeout – not invited into the MS/TP token ring")

    def _request(self, dev: Device, build) -> Reply:
        self._ready()
        invoke = self._next_invoke()
        apdu = build(invoke)
        fut: Future = Future()
        with self._lock:
            self._pending[invoke] = fut
        npdu = codec.build_npdu(apdu, True, dev.route)
        reply = None
        for attempt in range(self.retries + 1):
            self.t.send(dev.address, npdu, True)
            self.stats["tx"] += 1
            try:
                reply = fut.result(timeout=self.timeout)
                break
            except Exception:
                self._log("ERR", f"invoke {invoke}: no answer"
                          + (f", retry {attempt + 1}" if attempt < self.retries else ""))
        if reply is None:
            with self._lock:
                self._pending.pop(invoke, None)
            self.stats["errors"] += 1
            raise BACnetError("timeout – no response")
        if not reply.ok:
            self.stats["errors"] += 1
            raise BACnetError(reply.error)
        return reply

    def read(self, dev: Device, oid: ObjectId, prop: int, index: int | None = None) -> list:
        code = self.t.max_apdu_code
        self._log("TX", f"ReadProperty {oid} {codec.PROPERTIES.get(prop, prop)}"
                        f"{'' if index is None else f'[{index}]'} → dev {dev.instance}")
        return self._request(dev, lambda inv: codec.read_property(inv, oid, prop, index, code)).values

    def read_many(self, dev: Device, items: list[tuple[ObjectId, list[int]]]) -> dict:
        """Read several properties of several objects, as fast as the device allows.
        Uses ReadPropertyMultiple in chunks; falls back to single reads.
        Returns {(oid, prop): values | BACnetError}."""
        out: dict = {}
        todo = list(items)
        if dev.rpm is not False:
            code = self.t.max_apdu_code
            limit = min(dev.max_apdu or 480, 480 if code == codec.MAX_APDU_480 else 1476)
            chunk = dev.rpm_chunk or max(1, limit // 120)
            while todo:
                part = todo[:chunk]
                self._log("TX", f"ReadPropertyMultiple {len(part)} object(s) → dev {dev.instance}")
                try:
                    r = self._request(dev, lambda inv, p=part: codec.read_property_multiple(inv, p, code))
                    out.update(r.values[0]); todo = todo[chunk:]
                    dev.rpm, dev.rpm_chunk = True, chunk
                except BACnetError as e:
                    msg = str(e)
                    if ("segment" in msg or "too-long" in msg or "buffer" in msg) and chunk > 1:
                        chunk = max(1, chunk // 2); continue          # answer too big: smaller pieces
                    if "timeout" in msg and dev.rpm:
                        raise
                    if "timeout" in msg or "reject" in msg or "abort" in msg or "services" in msg:
                        dev.rpm = False                               # device has no RPM
                        break
                    for oid, props in part:                           # whole request refused
                        for p in props:
                            out[(oid, p)] = e
                    todo = todo[chunk:]
        for oid, props in todo:
            for p in props:
                try:
                    out[(oid, p)] = self.read(dev, oid, p)
                except BACnetError as e:
                    if "timeout" in str(e):
                        raise
                    out[(oid, p)] = e
        return out

    def write(self, dev: Device, oid: ObjectId, prop: int, value_bytes: bytes,
              priority: int | None = None) -> None:
        code = self.t.max_apdu_code
        self._log("TX", f"WriteProperty {oid} {codec.PROPERTIES.get(prop, prop)} prio {priority} → dev {dev.instance}")
        self._request(dev, lambda inv: codec.write_property(inv, oid, prop, value_bytes, priority, None, code))

    def object_list(self, dev: Device) -> list[ObjectId]:
        did = ObjectId(8, dev.instance)
        try:
            vals = self.read(dev, did, 76)
            return [v for v in vals if isinstance(v, ObjectId)]
        except BACnetError:
            pass  # too big / segmented: read element by element
        n = self.read(dev, did, 76, 0)[0]
        out = []
        for i in range(1, int(n) + 1):
            v = self.read(dev, did, 76, i)[0]
            if isinstance(v, ObjectId):
                out.append(v)
        return out

    def add_device(self, instance: int, address, route: Route | None = None) -> Device:
        """Add a device manually (no Who-Is), e.g. when broadcasts are blocked."""
        dev = Device(instance, address, route=route)
        self.devices[instance] = dev
        return dev

    def close(self):
        self.t.close()
