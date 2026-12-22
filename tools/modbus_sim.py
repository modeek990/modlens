"""Simple Modbus TCP slave simulator for testing ModLens.

    python tools/modbus_sim.py [--port 5020]
    python tools/modbus_sim.py --load snapshot.json   # serve values exported from ModLens

Holding registers 0..99 count up once per second; 10..11 hold the float
21.5 (AB CD), coils 0..15 toggle.
"""
from __future__ import annotations

import argparse
import struct
import threading
import time

from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext
from pymodbus.server import StartTcpServer

try:  # pymodbus >= 3.10
    from pymodbus.datastore import ModbusDeviceContext as _Ctx
    _KW = "devices"
except ImportError:
    from pymodbus.datastore import ModbusSlaveContext as _Ctx
    _KW = "slaves"


def _area(snapshot: dict | None, name: str, default: list[int]) -> list[int]:
    """Values for one table, starting from `default`, overlaid with the snapshot."""
    vals = list(default)
    if snapshot:
        for slave in snapshot.get("slaves", {}).values():   # all unit IDs share one map
            for addr, v in slave.get(name, {}).items():
                a = int(addr)
                if a >= len(vals):
                    vals.extend([0] * (a + 1 - len(vals)))
                vals[a] = int(v)
    return vals


def build_context(snapshot: dict | None = None):
    n = 1000 if snapshot else 100
    di = _area(snapshot, "discrete_inputs", [0] * n)
    co = _area(snapshot, "coils", [0] * n)
    hr = _area(snapshot, "holding_registers", list(range(100)) + [0] * (n - 100))
    ir = _area(snapshot, "input_registers", [i * 10 for i in range(100)] + [0] * (n - 100))
    store = _Ctx(
        di=ModbusSequentialDataBlock(1, di),
        co=ModbusSequentialDataBlock(1, co),
        hr=ModbusSequentialDataBlock(1, hr),
        ir=ModbusSequentialDataBlock(1, ir),
    )
    return store, ModbusServerContext(**{_KW: store, "single": True})


def ticker(host: str, port: int):
    """Update live values by writing to our own server over Modbus TCP
    (works the same on every pymodbus version)."""
    import sys
    sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), ".."))
    from modlens.core import ConnSettings, Connection
    c = Connection()
    for _ in range(50):
        try:
            c.open(ConnSettings(host=host, port=port, timeout=1))
            break
        except Exception:
            time.sleep(0.2)
    hi, lo = struct.unpack(">HH", struct.pack(">f", 21.5))
    n = 0
    while True:
        try:
            c.write_registers(1, 10, [hi, lo])                     # HR10-11 float 21.5
            c.write_register(1, 0, n & 0xFFFF)                     # HR0 counter
            c.write_coils(1, 0, [(n >> i) & 1 for i in range(16)])  # coils
        except Exception:
            pass
        time.sleep(1)
        n += 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5020)
    ap.add_argument("--load", help="snapshot .json exported from ModLens (File > Export snapshot for simulator)")
    a = ap.parse_args()
    snap = None
    if a.load:
        import json
        with open(a.load, encoding="utf-8") as fh:
            snap = json.load(fh)
    store, ctx = build_context(snap)
    if snap is None:
        threading.Thread(target=ticker, args=(a.host, a.port), daemon=True).start()
    print(f"Modbus TCP simulator on {a.host}:{a.port}" + (f" serving {a.load}" if a.load else " (demo values)"))
    StartTcpServer(context=ctx, address=(a.host, a.port))
