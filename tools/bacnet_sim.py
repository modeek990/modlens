"""Tiny simulated BACnet device for testing ModLens without hardware.

    python tools/bacnet_sim.py ip   [--port 47809] [--instance 1001]
    python tools/bacnet_sim.py mstp --serial COM5 --baud 38400 --mac 5

It answers Who-Is, ReadProperty and WriteProperty for a handful of
objects whose values drift over time.
"""
from __future__ import annotations

import argparse
import math
import os
import socket
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from modlens.bacnet import codec  # noqa: E402
from modlens.bacnet.codec import ObjectId  # noqa: E402


class SimDevice:
    def __init__(self, instance: int = 1001, max_apdu_code: int = 5):
        self.instance = instance
        self.max_apdu_code = max_apdu_code
        self.t0 = time.time()
        self.objects = {
            ObjectId(8, instance): {77: "ModLens Sim Device", 70: "SIM-1", 121: "ModLens", 120: 999},
            ObjectId(0, 1): {77: "Supply Air Temp", 117: 62, 28: "AHU-1 supply"},
            ObjectId(0, 2): {77: "Room Humidity", 117: 29, 28: "Zone 3"},
            ObjectId(1, 1): {77: "Valve Command", 117: 98, 85: 35.0, 28: "CHW valve"},
            ObjectId(2, 1): {77: "Setpoint", 117: 62, 85: 22.5, 28: "Zone setpoint"},
            ObjectId(3, 1): {77: "Fan Status", 85: 1, 28: "Supply fan"},
            ObjectId(4, 1): {77: "Fan Command", 85: 0, 28: "Start/stop"},
            ObjectId(19, 1): {77: "Mode", 85: 2, 28: "Operating mode", 110: ["Off", "Auto", "Hand"]},
            ObjectId(2, 2): {77: "Energy Total", 117: 19, 85: 1234567.25, 28: "Main meter"},
        }

    def present_value(self, oid: ObjectId):
        t = time.time() - self.t0
        if oid == ObjectId(0, 1):
            return 18.0 + 2.0 * math.sin(t / 10)
        if oid == ObjectId(0, 2):
            return 45.0 + 5.0 * math.cos(t / 15)
        return self.objects[oid].get(85)

    def encode_prop(self, oid: ObjectId, prop: int, index):
        objs = self.objects
        if oid not in objs:
            return None, (1, 31)
        if prop == 75:
            return codec._tag(12, False, oid.encode()), None
        if prop == 79:
            return codec.app_enum(oid.type), None
        if prop == 76 and oid.type == 8:
            lst = list(objs)
            if index == 0:
                return codec.app_uint(len(lst)), None
            if index is not None:
                if not 1 <= index <= len(lst):
                    return None, (2, 42)
                return codec._tag(12, False, lst[index - 1].encode()), None
            return b"".join(codec._tag(12, False, o.encode()) for o in lst), None
        if prop == 111:
            return codec._tag(8, False, b"\x04\x00"), None
        if prop == 85:
            v = self.present_value(oid)
            if oid.type in (0, 1, 2):
                return codec.app_real(float(v)), None
            if oid.type in (3, 4, 5):
                return codec.app_enum(int(v)), None
            return codec.app_uint(int(v)), None
        val = objs[oid].get(prop)
        if val is None:
            return None, (2, 32)
        if isinstance(val, str):
            return codec.app_string(val), None
        if isinstance(val, list):
            return b"".join(codec.app_string(x) for x in val), None
        if prop == 117:
            return codec.app_enum(val), None
        return codec.app_uint(val), None

    def handle(self, npdu: bytes) -> tuple[bytes | None, bool]:
        """Return (reply_npdu, is_broadcast)."""
        info = codec.parse_npdu(npdu)
        apdu = info.apdu
        if not apdu:
            return None, False
        ptype = apdu[0] >> 4
        if ptype == 1 and apdu[1] == codec.SVC_WHO_IS:
            pos = 2
            if len(apdu) > 2:
                t1, pos = codec.read_tag(apdu, pos)
                t2, pos = codec.read_tag(apdu, pos)
                lo, hi = int.from_bytes(t1.data, "big"), int.from_bytes(t2.data, "big")
                if not lo <= self.instance <= hi:
                    return None, False
            iam = bytes([0x10, codec.SVC_I_AM]) + codec._tag(12, False, ObjectId(8, self.instance).encode()) \
                + codec.app_uint(480 if self.max_apdu_code == 3 else 1476) + codec.app_enum(3) + codec.app_uint(999)
            return codec.build_npdu(iam, False), True
        if ptype != 0:
            return None, False
        invoke, svc = apdu[2], apdu[3]
        pos = 4
        if svc == codec.SVC_READ_PROPERTY_MULTIPLE and getattr(self, "rpm", True):
            body = b""
            while pos < len(apdu):
                t, pos = codec.read_tag(apdu, pos)
                raw = struct.unpack(">I", t.data)[0]
                oid = ObjectId(raw >> 22, raw & 0x3FFFFF)
                if oid.type == 8 and oid.instance == 4194303:
                    oid = ObjectId(8, self.instance)
                _, pos = codec.read_tag(apdu, pos)          # open 1
                body += codec.ctx_objid(0, oid) + codec.opening(1)
                while True:
                    t, pos = codec.read_tag(apdu, pos)
                    if t.kind == "close":
                        break
                    prop = int.from_bytes(t.data, "big")
                    data, err = self.encode_prop(oid, prop, None)
                    body += codec.ctx_uint(2, prop)
                    if err:
                        body += codec.opening(5) + codec.app_enum(err[0]) + codec.app_enum(err[1]) + codec.closing(5)
                    else:
                        body += codec.opening(4) + data + codec.closing(4)
                body += codec.closing(1)
            return codec.build_npdu(bytes([0x30, invoke, svc]) + body, False), False
        t0, pos = codec.read_tag(apdu, pos)
        oid_raw = struct.unpack(">I", t0.data)[0]
        oid = ObjectId(oid_raw >> 22, oid_raw & 0x3FFFFF)
        if oid.type == 8 and oid.instance == 4194303:      # wildcard: "this device"
            oid = ObjectId(8, self.instance)
        t1, pos = codec.read_tag(apdu, pos)
        prop = int.from_bytes(t1.data, "big")
        index = None
        if pos < len(apdu):
            t, p2 = codec.read_tag(apdu, pos)
            if t.context and t.number == 2 and t.kind == "data":
                index = int.from_bytes(t.data, "big")
                pos = p2
        if svc == codec.SVC_READ_PROPERTY:
            data, err = self.encode_prop(oid, prop, index)
            if err:
                reply = bytes([0x50, invoke, svc]) + codec.app_enum(err[0]) + codec.app_enum(err[1])
            else:
                body = codec.ctx_objid(0, oid) + codec.ctx_uint(1, prop)
                if index is not None:
                    body += codec.ctx_uint(2, index)
                reply = bytes([0x30, invoke, svc]) + body + codec.opening(3) + data + codec.closing(3)
            return codec.build_npdu(reply, False), False
        if svc == codec.SVC_WRITE_PROPERTY:
            t, pos = codec.read_tag(apdu, pos)          # opening 3
            vals, pos = codec.decode_values(apdu, pos, 3)
            if oid not in self.objects or prop != 85 or oid.type in (0, 3, 8):
                reply = bytes([0x50, invoke, svc]) + codec.app_enum(2) + codec.app_enum(40)
            else:
                v = vals[0]
                if v is not None:
                    self.objects[oid][85] = v
                reply = bytes([0x20, invoke, svc])
            return codec.build_npdu(reply, False), False
        return codec.build_npdu(bytes([0x60, invoke, 9]), False), False


def run_ip(dev: SimDevice, port: int):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("0.0.0.0", port))
    print(f"BACnet/IP sim device {dev.instance} on UDP {port}")
    while True:
        data, addr = s.recvfrom(2048)
        if len(data) < 4 or data[0] != 0x81 or data[1] not in (0x0A, 0x0B):
            continue
        reply, _ = dev.handle(data[4:])
        if reply:
            s.sendto(struct.pack(">BBH", 0x81, 0x0A, len(reply) + 4) + reply, addr)


def run_mstp(dev: SimDevice, port_obj, mac: int, stop: threading.Event | None = None):
    from modlens.bacnet.mstp import BROADCAST, MstpMaster
    node: MstpMaster | None = None

    def on_npdu(src, npdu):
        reply, bcast = dev.handle(npdu)
        if reply:
            node.send(BROADCAST if bcast else src, reply, False)

    node = MstpMaster(port_obj, mac, on_npdu=on_npdu)
    node.start()
    return node


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["ip", "mstp"])
    ap.add_argument("--port", type=int, default=47809)
    ap.add_argument("--instance", type=int, default=1001)
    ap.add_argument("--serial", default="COM5")
    ap.add_argument("--baud", type=int, default=38400)
    ap.add_argument("--mac", type=int, default=5)
    a = ap.parse_args()
    if a.mode == "ip":
        run_ip(SimDevice(a.instance), a.port)
    else:
        import serial
        sp = serial.Serial(a.serial, a.baud, timeout=0.005)
        run_mstp(SimDevice(a.instance, 3), sp, a.mac)
        print(f"MS/TP sim device {a.instance} MAC {a.mac} on {a.serial} @ {a.baud}")
        while True:
            time.sleep(1)
