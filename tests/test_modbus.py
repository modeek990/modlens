"""Modbus tests: value formats, and end-to-end against the simulator."""
import os
import struct
import sys
import threading
import time

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from modlens.formats import FORMATS, decode, encode  # noqa: E402


def test_formats_roundtrip():
    cases = {"Signed": "-1234", "Unsigned": "65000", "Hex": "0xBEEF", "Long AB CD": "-123456789",
             "Long CD AB": "123456789", "Long BA DC": "-5", "Long DC BA": "99999",
             "ULong AB CD": "4000000000", "Float AB CD": "21.5", "Float CD AB": "-0.125",
             "Float BA DC": "3.25", "Float DC BA": "1e+06", "Double AB CD EF GH": "3.14159",
             "Double GH EF CD AB": "-2.5", "Double BA DC FE HG": "1234.5", "Double HG FE DC BA": "0.001"}
    for fmt, text in cases.items():
        regs = encode(text, fmt)
        assert len(regs) == FORMATS[fmt][0]
        out = decode(regs, fmt)
        if fmt == "Hex":
            assert out == "0xBEEF"
        else:
            assert float(out) == float(text), (fmt, text, out)


def test_known_word_orders():
    hi, lo = struct.unpack(">HH", struct.pack(">f", 21.5))
    assert decode([hi, lo], "Float AB CD") == "21.5"
    assert decode([lo, hi], "Float CD AB") == "21.5"
    assert decode([0xFFFF], "Signed") == "-1"
    assert decode([0x00FF], "Binary") == "0000000011111111"


def test_tcp_end_to_end():
    import modbus_sim
    from pymodbus.server import StartTcpServer
    from modlens.core import ConnSettings, Connection, ModbusError

    port = 5029
    store, ctx = modbus_sim.build_context()
    threading.Thread(target=StartTcpServer, kwargs=dict(context=ctx, address=("127.0.0.1", port)),
                     daemon=True).start()
    time.sleep(1.0)
    log = []
    c = Connection(); c.on_traffic = lambda d, t: log.append(d)
    c.open(ConnSettings(mode="TCP", host="127.0.0.1", port=port, timeout=1))
    try:
        assert c.read(1, 3, 0, 10) == list(range(10))
        assert c.read(1, 4, 5, 3) == [50, 60, 70]
        c.write_register(1, 20, 4321)
        assert c.read(1, 3, 20, 1) == [4321]
        c.write_registers(1, 30, encode("21.5", "Float AB CD"))
        assert decode(c.read(1, 3, 30, 2), "Float AB CD") == "21.5"
        c.write_coil(1, 50, True)
        assert c.read(1, 1, 50, 1) == [1]
        try:
            c.read(1, 3, 500, 10); assert False, "expected exception"
        except ModbusError as e:
            assert "Illegal data address" in str(e), e
        assert c.stats.errors == 1 and "TX" in log and "RX" in log
        # FC15 write multiple coils
        c.write_coils(1, 60, [True, False, True])
        assert c.read(1, 1, 60, 3) == [1, 0, 1]
        # FC22 mask write: (0x00F0 AND 0x0F0F) OR (0x1010 AND NOT 0x0F0F) = 0x1010
        c.write_register(1, 40, 0x00F0)
        c.mask_write(1, 40, 0x0F0F, 0x1010)
        assert c.read(1, 3, 40, 1) == [0x1010]
        # FC23 read/write in one request
        got = c.read_write(1, 0, 3, 45, [7, 8])
        assert got[1:3] == [1, 2] and c.read(1, 3, 45, 2) == [7, 8]
        # FC17 report slave id
        assert "ID (hex)" in c.report_id(1)
    finally:
        c.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            t0 = time.time(); fn(); print(f"PASS {name} ({time.time() - t0:.2f}s)")
    os._exit(0)
