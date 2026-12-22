"""BACnet MS/TP data link (RS-485) – master node, client-oriented.

Implements frame encoding/decoding with header CRC-8 and data CRC-16,
and a simplified master-node token state machine (ASHRAE 135 clause 9):
answers Poll-For-Master, accepts the token, sends queued frames while
holding it, passes the token on, discovers its successor with
Poll-For-Master, and generates a token when the line is silent.

Timing note: MS/TP slaves expect replies within ~15 ms. On USB-RS485
adapters set the driver latency timer to 1 ms (FTDI: Device Manager ->
Port Settings -> Advanced -> Latency Timer).
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass

FT_TOKEN = 0
FT_POLL_FOR_MASTER = 1
FT_REPLY_TO_PFM = 2
FT_TEST_REQUEST = 3
FT_TEST_RESPONSE = 4
FT_DATA_EXPECTING_REPLY = 5
FT_DATA_NOT_EXPECTING_REPLY = 6
FT_REPLY_POSTPONED = 7

BROADCAST = 255

# Timing (seconds)
T_NO_TOKEN = 0.500
T_SLOT = 0.010
T_USAGE_TIMEOUT = 0.040      # spec minimum 20 ms; relaxed for USB adapters (Poll-For-Master)
T_TOKEN_USE = 0.150          # wait this long for the successor to use a passed token
T_REPLY_TIMEOUT = 0.300
T_FRAME_ABORT = 0.060        # inter-byte gap that aborts a frame
N_POLL = 50
N_RETRY_TOKEN = 1
N_MAX_INFO_FRAMES = 1


# ------------------------------------------------------------- CRCs
def crc8_update(byte: int, crc: int) -> int:
    crc ^= byte
    crc = crc ^ (crc << 1) ^ (crc << 2) ^ (crc << 3) ^ (crc << 4) ^ (crc << 5) ^ (crc << 6) ^ (crc << 7)
    return ((crc & 0xFE) ^ ((crc >> 8) & 1)) & 0xFF


def crc16_update(byte: int, crc: int) -> int:
    low = (crc & 0xFF) ^ byte
    crc = (crc >> 8) ^ (low << 8) ^ (low << 3) ^ (low << 12) ^ (low >> 4) ^ (low & 0x0F) ^ ((low & 0x0F) << 7)
    return crc & 0xFFFF


def header_crc(hdr: bytes) -> int:
    crc = 0xFF
    for b in hdr:
        crc = crc8_update(b, crc)
    return (~crc) & 0xFF


def data_crc(data: bytes) -> bytes:
    crc = 0xFFFF
    for b in data:
        crc = crc16_update(b, crc)
    crc = (~crc) & 0xFFFF
    return bytes([crc & 0xFF, crc >> 8])   # LSB first


def encode_frame(ftype: int, dest: int, src: int, data: bytes = b"") -> bytes:
    hdr = bytes([ftype, dest, src, len(data) >> 8, len(data) & 0xFF])
    out = b"\x55\xFF" + hdr + bytes([header_crc(hdr)])
    if data:
        out += data + data_crc(data)
    return out


@dataclass
class Frame:
    ftype: int
    dest: int
    src: int
    data: bytes = b""


class FrameParser:
    """Byte-at-a-time receiver; validates both CRCs."""

    def __init__(self):
        self.reset()
        self.bad_frames = 0

    def reset(self):
        self.state = 0
        self.buf = bytearray()
        self.need = 0

    def feed(self, data: bytes) -> list[Frame]:
        frames = []
        for b in data:
            if self.state == 0:                      # wait 0x55
                if b == 0x55:
                    self.state = 1
            elif self.state == 1:                    # wait 0xFF
                self.state = 2 if b == 0xFF else (1 if b == 0x55 else 0)
                self.buf.clear()
            elif self.state == 2:                    # header (5) + crc (1)
                self.buf.append(b)
                if len(self.buf) == 6:
                    crc = 0xFF
                    for x in self.buf:
                        crc = crc8_update(x, crc)
                    if crc != 0x55:
                        self.bad_frames += 1
                        self.reset()
                        continue
                    length = (self.buf[3] << 8) | self.buf[4]
                    if length == 0:
                        frames.append(Frame(self.buf[0], self.buf[1], self.buf[2]))
                        self.reset()
                    elif length > 1497:
                        self.bad_frames += 1
                        self.reset()
                    else:
                        self.need = length + 2
                        self.state = 3
            elif self.state == 3:                    # data + crc16
                self.buf.append(b)
                if len(self.buf) == 6 + self.need:
                    body = bytes(self.buf[6:])
                    crc = 0xFFFF
                    for x in body:
                        crc = crc16_update(x, crc)
                    if crc == 0xF0B8:
                        frames.append(Frame(self.buf[0], self.buf[1], self.buf[2], body[:-2]))
                    else:
                        self.bad_frames += 1
                    self.reset()
        return frames


# ------------------------------------------------------------- master node
class MstpMaster:
    """Runs the token-passing master in a background thread.

    `port` is any object with pyserial-style read(n)/write(b) and a
    `timeout` attribute; `on_npdu(src_mac, npdu)` receives BACnet data.
    """

    def __init__(self, port, mac: int, max_master: int = 127, on_npdu=None, on_log=None):
        if not 0 <= mac <= 127:
            raise ValueError("MS/TP master MAC must be 0..127")
        self.port = port
        self.ts = mac
        self.max_master = max_master
        self.on_npdu = on_npdu
        self.on_log = on_log
        self.ns = mac            # next station (successor)
        self.ps = mac            # poll station
        self.token_count = 0
        self.sole_master = False
        self.tx_queue: queue.Queue = queue.Queue()
        self.parser = FrameParser()
        self._rx: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._token = False                 # we hold the token
        self._last_rx = time.monotonic()
        self.started = time.monotonic()
        self.invited_at: float | None = None  # first token / Poll-For-Master addressed to us
        self.error = ""
        self.stats = {"tokens": 0, "frames_rx": 0, "frames_tx": 0, "bad": 0}
        self.peers: set[int] = set()
        self.masters: set[int] = set()   # stations seen passing token / polling
        self._threads: list[threading.Thread] = []

    # -- public
    def start(self):
        for fn in (self._reader, self._run):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stop.set()
        for t in self._threads:
            t.join(timeout=1)

    def send(self, dest: int, npdu: bytes, expecting_reply: bool):
        ft = FT_DATA_EXPECTING_REPLY if expecting_reply and dest != BROADCAST else FT_DATA_NOT_EXPECTING_REPLY
        self.tx_queue.put((ft, dest, npdu))

    def ready(self) -> bool:
        """True once we can send: we hold the token sometimes (joined the ring or sole master)."""
        return self.invited_at is not None or self.sole_master

    def wait_ready(self, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end and not self._stop.is_set():
            if self.ready():
                return True
            time.sleep(0.05)
        return self.ready()

    def diagnose(self) -> str:
        """Plain-language view of what is happening on the RS-485 line."""
        st, age = self.stats, time.monotonic() - self.started
        if self.error:
            return f"Serial port error: {self.error}. Check the adapter is plugged in and not used by another program."
        if st["frames_rx"] == 0 and st["bad"] == 0:
            if age < 2:
                return "Listening on the line…"
            return ("Nothing received on the RS-485 line. Check: A/B (+/-) wiring and polarity, "
                    "that the adapter is the right COM port, and that devices are powered. "
                    "Slave-only devices stay silent until asked — use Add device with their MAC.")
        if st["frames_rx"] == 0 and st["bad"] > 0:
            return ("Data is arriving but no valid MS/TP frames: wrong baud rate or A/B swapped. "
                    "Try Baud rate = Auto-detect.")
        others = sorted(self.masters - {self.ts})
        if self.ts in self.peers:
            return f"MAC {self.ts} is already used by another device. Choose a different MAC."
        if others and self.invited_at is None and age > 4:
            return (f"Masters on the line: {others}, but none passed the token to MAC {self.ts}. "
                    f"Their Max Master may be lower than {self.ts}: choose a MAC between 1 and {max(others) + 1}.")
        if self.sole_master:
            return "This PC is the only master on the line (token kept locally)."
        if others:
            return f"In the token ring with masters {others}."
        return "Line active."

    # -- io
    def _log(self, text):
        if self.on_log:
            self.on_log(text)

    def _write(self, ftype, dest, data=b""):
        if self._stop.is_set():
            raise _Stopped()
        try:
            self.port.write(encode_frame(ftype, dest, self.ts, data))
        except Exception as exc:
            self.error = str(exc)
            self._log(f"serial write failed: {exc}")
            self._stop.set()
            raise _Stopped() from exc
        self.stats["frames_tx"] += 1

    def _reader(self):
        while not self._stop.is_set():
            try:
                chunk = self.port.read(256)
            except Exception as exc:
                if self._stop.is_set():
                    return
                self.error = str(exc)
                self._log(f"serial error: {exc}")
                time.sleep(0.2)
                continue
            if not chunk:
                continue
            self._last_rx = time.monotonic()
            for f in self.parser.feed(chunk):
                self.stats["frames_rx"] += 1
                self._rx.put(f)
            self.stats["bad"] = self.parser.bad_frames

    def _next_frame(self, timeout: float) -> Frame | None:
        try:
            return self._rx.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return None

    # -- state machine (no recursion: holding the token is just a flag)
    def _handle_passive(self, f: Frame) -> bool:
        """Handle one received frame. Returns True if it gave us the token."""
        if f.src != self.ts and f.src <= 127:
            self.peers.add(f.src)
            if f.ftype in (FT_TOKEN, FT_POLL_FOR_MASTER):
                self.masters.add(f.src)
                if self.ns == self.ts:
                    # another master is alive: stop being sole master, make it our successor
                    self.ns, self.sole_master = f.src, False
        if f.dest not in (self.ts, BROADCAST):
            return False
        if f.ftype == FT_TOKEN and f.dest == self.ts:
            if self.invited_at is None:
                self.invited_at = time.monotonic()
            self._token = True
            return True
        if f.ftype == FT_POLL_FOR_MASTER and f.dest == self.ts:
            if self.invited_at is None:
                self.invited_at = time.monotonic()
            self._write(FT_REPLY_TO_PFM, f.src)
        elif f.ftype == FT_TEST_REQUEST and f.dest == self.ts:
            self._write(FT_TEST_RESPONSE, f.src, f.data)
        elif f.ftype in (FT_DATA_NOT_EXPECTING_REPLY, FT_DATA_EXPECTING_REPLY):
            if f.ftype == FT_DATA_EXPECTING_REPLY and f.dest == self.ts:
                # we are a client: we never serve requests; tell the peer to wait
                self._write(FT_REPLY_POSTPONED, f.src)
            if self.on_npdu and f.data:
                self.on_npdu(f.src, f.data)
        return False

    def _run(self):
        try:
            # listen first: never disturb a running ring before we know it
            self._last_rx = time.monotonic()
            while not self._stop.is_set():
                if self._token:
                    self._token = False
                    self._use_token()
                    continue
                f = self._next_frame(0.02)
                if f is not None:
                    self._handle_passive(f)
                    continue
                if time.monotonic() - self._last_rx > T_NO_TOKEN + T_SLOT * self.ts:
                    # line silent: we may create the token (spec: after Tno_token + Tslot*TS)
                    self._last_rx = time.monotonic()
                    if not self.sole_master:
                        self._log("line silent – generating token")
                        if self.masters - {self.ts}:
                            self._find_successor()       # a ring existed: find our successor
                        else:
                            # nothing heard: start at once as sole master; new masters are
                            # found by the rolling Poll-For-Master below
                            self.ns = self.ps = self.ts
                    self._token = True
        except _Stopped:
            pass

    def _use_token(self):
        self.stats["tokens"] += 1
        sent = 0
        while sent < N_MAX_INFO_FRAMES and not self.tx_queue.empty():
            ft, dest, npdu = self.tx_queue.get_nowait()
            self._write(ft, dest, npdu)
            sent += 1
            if ft == FT_DATA_EXPECTING_REPLY:
                self._await_reply(dest)
        self.token_count += 1
        if self.token_count >= (1 if self.ns == self.ts else N_POLL):
            self.token_count = 0
            self._poll_next()                     # look for a new master between us and NS
        if self.ns == self.ts:
            # sole master: keep the token, idle briefly when there is nothing to send
            self.sole_master = True
            if self.tx_queue.empty():
                f = self._next_frame(0.005)
                if f is not None:
                    self._handle_passive(f)
            self._last_rx = time.monotonic()
            self._token = True
            return
        self.sole_master = False
        self._pass_token()

    def _await_reply(self, dest: int):
        deadline = time.monotonic() + T_REPLY_TIMEOUT
        while time.monotonic() < deadline:
            f = self._next_frame(deadline - time.monotonic())
            if f is None:
                break
            if f.src == dest and f.dest == self.ts:
                if f.ftype == FT_REPLY_POSTPONED:
                    return  # answer will arrive later while passive
                if f.ftype in (FT_DATA_NOT_EXPECTING_REPLY, FT_DATA_EXPECTING_REPLY):
                    if self.on_npdu and f.data:
                        self.on_npdu(f.src, f.data)
                    return
            else:
                self._handle_passive(f)

    def _pass_token(self):
        for _ in range(N_RETRY_TOKEN + 1):
            self._write(FT_TOKEN, self.ns)
            deadline = time.monotonic() + T_TOKEN_USE
            while time.monotonic() < deadline:
                f = self._next_frame(deadline - time.monotonic())
                if f is None:
                    break
                self._handle_passive(f)
                if f.src == self.ns or self._token:   # successor is using the token
                    return
        self._log(f"station {self.ns} not responding – searching successor")
        self._find_successor()
        if self.ns != self.ts:
            self._write(FT_TOKEN, self.ns)
        else:
            self._token = True                       # nobody else: keep it

    def _ring_after(self, a: int) -> int:
        return (a - self.ts - 1) % (self.max_master + 1)

    def _pfm(self, addr: int) -> bool:
        self._write(FT_POLL_FOR_MASTER, addr)
        deadline = time.monotonic() + T_USAGE_TIMEOUT
        while time.monotonic() < deadline:
            f = self._next_frame(deadline - time.monotonic())
            if f is None:
                break
            if f.ftype == FT_REPLY_TO_PFM and f.dest == self.ts:
                self.ns = self.ps = f.src
                self.peers.add(f.src); self.masters.add(f.src)
                return True
            self._handle_passive(f)
        return False

    def _find_successor(self):
        """Find the next master after TS: known masters first, then a full sweep."""
        self.ns = self.ts
        for m in sorted(self.masters - {self.ts}, key=self._ring_after):
            if self._pfm(m):
                self.ps = self.ts
                return
        addr = self.ts
        for _ in range(self.max_master):
            if self._stop.is_set():
                raise _Stopped()
            addr = (addr + 1) % (self.max_master + 1)
            if addr == self.ts:
                break
            if self._pfm(addr):
                return
        self.ps = self.ts

    def _poll_next(self):
        """Poll one address after PS (between TS and NS) so new masters can join."""
        if self.ns == self.ts:
            # sole master but masters were heard: invite them back first
            for m in sorted(self.masters - {self.ts}, key=self._ring_after):
                if self._pfm(m):
                    self.sole_master = False
                    return
        nxt = (self.ps + 1) % (self.max_master + 1)
        if nxt in (self.ns, self.ts):
            nxt = (self.ts + 1) % (self.max_master + 1)
        if nxt in (self.ns, self.ts):
            return
        self.ps = nxt
        self._pfm(nxt)


class _Stopped(Exception):
    """Raised inside the worker when the port is closed or fails."""


def probe_line(port_name: str, bauds=(38400, 76800, 19200, 9600, 57600, 115200), listen: float = 1.2,
               port_factory=None) -> dict:
    """Listen at each baud rate and report what is on the line.
    Returns {"baud": best or None, "masters": set, "peers": set, "results": {baud: (good, bad)}}."""
    results, best, best_good, info = {}, None, 0, {}
    for baud in bauds:
        if port_factory:
            sp = port_factory(baud)
        else:
            import serial
            sp = serial.Serial(port_name, baudrate=baud, bytesize=8, parity="N", stopbits=1, timeout=0.02)
        parser, good, masters, peers = FrameParser(), 0, set(), set()
        end = time.monotonic() + listen
        try:
            while time.monotonic() < end:
                for f in parser.feed(sp.read(256)):
                    good += 1
                    if f.src <= 127:
                        peers.add(f.src)
                        if f.ftype in (FT_TOKEN, FT_POLL_FOR_MASTER):
                            masters.add(f.src)
        finally:
            sp.close()
        results[baud] = (good, parser.bad_frames)
        if good > best_good:
            best, best_good, info = baud, good, {"masters": masters, "peers": peers}
        if good >= 5:
            break                       # clear winner, stop early
    return {"baud": best, "masters": info.get("masters", set()), "peers": info.get("peers", set()),
            "results": results}


def pick_mac(peers: set[int], masters: set[int]) -> int:
    """A free MAC that existing masters will reach: just above the highest master."""
    used = set(peers) | set(masters)
    if masters:
        for m in range(max(masters) + 1, 128):
            if m not in used:
                return m
    for m in range(1, 128):
        if m not in used:
            return m
    return 127
