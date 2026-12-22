"""BACnet tests: codec, MS/TP framing, and end-to-end against the simulator
over UDP (localhost) and over a virtual RS-485 line."""
import os
import queue
import sys
import threading
import time

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from modlens.bacnet import codec, mstp  # noqa: E402
from modlens.bacnet.client import BACnetClient, IpTransport, MstpTransport  # noqa: E402
from modlens.bacnet.codec import ObjectId  # noqa: E402
import bacnet_sim  # noqa: E402


def test_crc_residues():
    hdr = bytes([0, 5, 16, 0, 0])
    crc = 0xFF
    for b in hdr + bytes([mstp.header_crc(hdr)]):
        crc = mstp.crc8_update(b, crc)
    assert crc == 0x55
    data = b"\x01\x04\x00\x05\x01\x0c\x0c\x00\x00\x00\x01\x19\x55"
    c = 0xFFFF
    for b in data + mstp.data_crc(data):
        c = mstp.crc16_update(b, c)
    assert c == 0xF0B8


def test_frame_roundtrip():
    p = mstp.FrameParser()
    raw = mstp.encode_frame(6, 3, 9, b"hello") + mstp.encode_frame(0, 9, 3)
    frames = p.feed(b"\x00\xFF" + raw)
    assert [(f.ftype, f.dest, f.src, f.data) for f in frames] == [(6, 3, 9, b"hello"), (0, 9, 3, b"")]
    bad = bytearray(mstp.encode_frame(6, 3, 9, b"hello")); bad[-3] ^= 1
    assert p.feed(bytes(bad)) == [] and p.bad_frames == 1


def test_codec_values():
    for v in (0, 1, 255, 256, 70000):
        t, _ = codec.read_tag(codec.app_uint(v), 0); assert codec.decode_app(t) == v
    for v in (-1, -129, 5000, -70000):
        t, _ = codec.read_tag(codec.app_sint(v), 0); assert codec.decode_app(t) == v
    t, _ = codec.read_tag(codec.app_real(21.5), 0); assert codec.decode_app(t) == 21.5
    t, _ = codec.read_tag(codec.app_string("Zone ü"), 0); assert codec.decode_app(t) == "Zone ü"
    long = "x" * 300
    t, _ = codec.read_tag(codec.app_string(long), 0); assert codec.decode_app(t) == long
    assert ObjectId.parse("av,3") == ObjectId(2, 3)
    assert str(ObjectId(0, 7)) == "analog-input,7"


def _exercise(client: BACnetClient, wait: float):
    devs = client.who_is(wait=wait)
    assert [d.instance for d in devs] == [1001], devs
    dev = devs[0]
    objs = client.object_list(dev)
    assert ObjectId(0, 1) in objs and len(objs) == 9
    name = client.read(dev, ObjectId(0, 1), 77)
    assert name == ["Supply Air Temp"]
    pv = client.read(dev, ObjectId(0, 1), 85)[0]
    assert 15.0 < pv < 21.0
    client.write(dev, ObjectId(2, 1), 85, codec.encode_for_write("24.25", 2), priority=8)
    assert client.read(dev, ObjectId(2, 1), 85) == [24.25]
    try:
        client.read(dev, ObjectId(0, 99), 85); assert False
    except codec.BACnetError as e:
        assert "unknown-object" in str(e)
    try:
        client.write(dev, ObjectId(0, 1), 85, codec.app_real(1.0)); assert False
    except codec.BACnetError as e:
        assert "write-access-denied" in str(e)


def test_ip_end_to_end():
    port = 47909
    threading.Thread(target=bacnet_sim.run_ip, args=(bacnet_sim.SimDevice(1001), port), daemon=True).start()
    time.sleep(0.3)
    t = IpTransport("127.0.0.1", 0, broadcast_ip="127.0.0.1")
    t.port = port  # broadcast target port = sim port
    c = BACnetClient(t)
    try:
        _exercise(c, 0.5)
    finally:
        c.close()


class _Wire:
    """Shared RS-485 bus: every byte written by one end is read by the other."""

    def __init__(self):
        self.a, self.b = queue.Queue(), queue.Queue()

    def end(self, rx, tx):
        class End:
            timeout = 0.005

            def read(self_, n):
                out = bytearray()
                try:
                    out += rx.get(timeout=0.005)
                    while len(out) < n:
                        out += rx.get_nowait()
                except queue.Empty:
                    pass
                return bytes(out)

            def write(self_, data):
                tx.put(bytes(data))

            def close(self_):
                pass
        return End()


def test_mstp_end_to_end():
    w = _Wire()
    sim_end, cli_end = w.end(w.a, w.b), w.end(w.b, w.a)
    node = bacnet_sim.run_mstp(bacnet_sim.SimDevice(1001, 3), sim_end, mac=5)
    t = MstpTransport("virtual", mac=10, port_obj=cli_end)
    c = BACnetClient(t)
    try:
        _exercise(c, 3.0)
        assert t.node.stats["tokens"] > 0 and node.stats["tokens"] > 0
        assert 5 in t.node.peers
    finally:
        c.close(); node.stop()



def test_identify_by_address_only():
    port = 47911
    threading.Thread(target=bacnet_sim.run_ip, args=(bacnet_sim.SimDevice(2002), port), daemon=True).start()
    time.sleep(0.3)
    c = BACnetClient(IpTransport("127.0.0.1", 0, broadcast_ip="127.0.0.1"))
    try:
        dev = c.identify(("127.0.0.1", port))            # no instance given
        assert dev.instance == 2002, dev
        assert c.read(dev, ObjectId(0, 1), 77) == ["Supply Air Temp"]
    finally:
        c.close()


def test_mstp_identify_and_probe():
    w = _Wire()
    sim_end, cli_end = w.end(w.a, w.b), w.end(w.b, w.a)
    node = bacnet_sim.run_mstp(bacnet_sim.SimDevice(3003, 3), sim_end, mac=7)
    from modlens.bacnet.mstp import pick_mac, probe_line
    time.sleep(1.2)                                       # sim alone: becomes sole master, polls
    res = probe_line("virtual", [38400], listen=1.0, port_factory=lambda b: cli_end)
    assert res["baud"] == 38400 and 7 in res["masters"], res
    mac = pick_mac(res["peers"], res["masters"])
    assert mac == 8, mac
    t = MstpTransport("virtual", mac=mac, port_obj=cli_end)
    c = BACnetClient(t)
    try:
        dev = c.identify(7)
        assert dev.instance == 3003
        assert "ring" in t.node.diagnose() or "master" in t.node.diagnose()
    finally:
        c.close(); node.stop()


def test_mstp_silent_line_fails_fast_and_stops_cleanly():
    w = _Wire()
    cli_end = w.end(w.b, w.a)                             # nobody on the other end
    t = MstpTransport("virtual", mac=3, port_obj=cli_end)
    c = BACnetClient(t)
    try:
        time.sleep(1.0)
        t0 = time.time()
        try:
            c.read(bacnet_sim and __import__("modlens.bacnet.client", fromlist=["Device"]).Device(1, 9),
                   ObjectId(8, 1), 75)
            assert False
        except codec.BACnetError as e:
            assert "timeout" in str(e)
        took = time.time() - t0
        assert took < 7.5, took                          # timeout x (retries+1), no 5 s sweeps
        assert t.node.stats["tokens"] > 20, t.node.stats   # sole master keeps the token moving
        assert "Nothing received" in t.node.diagnose() or "only master" in t.node.diagnose()
    finally:
        c.close()
    assert not any(th.is_alive() for th in t.node._threads)



def test_read_many_rpm_and_fallback():
    port = 47913
    sim = bacnet_sim.SimDevice(5005)
    threading.Thread(target=bacnet_sim.run_ip, args=(sim, port), daemon=True).start()
    time.sleep(0.3)
    c = BACnetClient(IpTransport("127.0.0.1", 0, broadcast_ip="127.0.0.1"))
    try:
        dev = c.identify(("127.0.0.1", port))
        objs = c.object_list(dev)
        items = [(o, [77, 85, 117]) for o in objs if o.type != 8]
        tx0 = c.stats["tx"]
        res = c.read_many(dev, items)
        assert dev.rpm is True and c.stats["tx"] - tx0 <= 3, (dev.rpm, c.stats["tx"] - tx0)
        assert res[(ObjectId(2, 2), 85)] == [1234567.25]
        assert codec.format_value(res[(ObjectId(2, 2), 117)], 117) == "kWh"
        assert codec.format_value(res[(ObjectId(2, 2), 85)], 85) == "1234567.25"
        assert res[(ObjectId(19, 1), 110)] if (ObjectId(19, 1), 110) in res else True
        assert isinstance(res[(ObjectId(3, 1), 117)], codec.BACnetError)   # no units on binary
        # device without RPM: falls back to single reads
        sim.rpm = False
        dev.rpm = None
        res = c.read_many(dev, items[:2])
        assert dev.rpm is False and res[(items[0][0], 77)]
    finally:
        c.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            t0 = time.time(); fn(); print(f"PASS {name} ({time.time() - t0:.2f}s)")
