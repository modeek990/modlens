"""BACnet screens: connection dialog and device/object browser window."""
from __future__ import annotations

import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .bacnet import codec
from .bacnet.client import BACNET_PORT, BACnetClient, Device, IpTransport, MstpTransport
from .bacnet.codec import BACnetError, ObjectId, Route

_pool = ThreadPoolExecutor(max_workers=1)  # one request stream per app keeps MS/TP orderly

MSTP_BAUDS = [9600, 19200, 38400, 57600, 76800, 115200]


def network_cards() -> list[tuple[str, str, list[str]]]:
    """(label, bind ip, broadcast addresses) for each IPv4 network card that is up."""
    out = []
    try:
        from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
        for nic in QNetworkInterface.allInterfaces():
            f = nic.flags()
            if not (f & QNetworkInterface.IsUp) or (f & QNetworkInterface.IsLoopBack):
                continue
            for e in nic.addressEntries():
                ip = e.ip()
                if ip.protocol() != QAbstractSocket.IPv4Protocol:
                    continue
                bc = e.broadcast().toString() or "255.255.255.255"
                out.append((f"{nic.humanReadableName()} — {ip.toString()}/{e.prefixLength()}",
                            ip.toString(), [bc]))
    except Exception:
        pass
    return out


def timeout_hint(client: BACnetClient | None) -> str:
    """What to check when a device does not answer."""
    if client is None:
        return ""
    t = client.t
    if isinstance(t, MstpTransport):
        return "  " + t.node.diagnose()
    tips = []
    if getattr(t, "port_busy", False):
        tips.append(f"UDP {BACNET_PORT} is used by another program (close other BACnet tools)")
    if sys.platform.startswith("win"):
        tips.append("Windows Firewall may block incoming UDP 47808 (allow Python/ModLens)")
    tips.append("pick the network card that is on the BACnet network")
    tips.append("device on another subnet → use Add device with its IP, or a BBMD")
    if getattr(t, "fd_status", ""):
        tips.insert(0, t.fd_status)
    return "  Check: " + "; ".join(tips) + "."


# ------------------------------------------------------------------ connect dialog
class BACnetConnectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QSettings
        self.st = QSettings("ModLens", "ModLens")
        self.setWindowTitle("BACnet connection")
        self.mode = QComboBox(); self.mode.addItems(["BACnet/IP", "BACnet MS/TP (RS-485)"])
        self.mode.setCurrentIndex(int(self.st.value("bac/mode", 0)))

        # -- BACnet/IP
        ip = QWidget(); f = QFormLayout(ip)
        self.card = QComboBox()
        cards = network_cards()
        all_bc = sorted({b for _, _, bcs in cards for b in bcs} | {"255.255.255.255"})
        self.card.addItem("All network cards", ("0.0.0.0", all_bc))
        for label, bind, bcs in cards:
            self.card.addItem(label, (bind, bcs))
        last = self.st.value("bac/card", "")
        i = self.card.findText(last)
        self.card.setCurrentIndex(max(0, i))
        self.udp = QSpinBox(); self.udp.setRange(1, 65535); self.udp.setValue(int(self.st.value("bac/udp", BACNET_PORT)))
        f.addRow("Network card", self.card); f.addRow("UDP port", self.udp)
        self.fd = QGroupBox("Register as foreign device (BBMD)"); self.fd.setCheckable(True)
        self.fd.setChecked(self.st.value("bac/fd", "false") == "true")
        ff = QFormLayout(self.fd)
        self.bbmd = QLineEdit(self.st.value("bac/bbmd", "")); self.bbmd.setPlaceholderText("BBMD IP address")
        self.bbmd_port = QSpinBox(); self.bbmd_port.setRange(1, 65535); self.bbmd_port.setValue(BACNET_PORT)
        self.ttl = QSpinBox(); self.ttl.setRange(30, 65535); self.ttl.setValue(300); self.ttl.setSuffix(" s")
        ff.addRow("BBMD", self.bbmd); ff.addRow("Port", self.bbmd_port); ff.addRow("Time to live", self.ttl)
        f.addRow(self.fd)
        f.addRow(QLabel("Use a BBMD when the devices are on another subnet (broadcasts do not cross routers)."))

        # -- MS/TP
        ms = QWidget(); g = QFormLayout(ms)
        from .ui import _list_serial_ports
        self.sport = QComboBox(); self.sport.setEditable(True)
        self.sport.addItems(_list_serial_ports() or ["COM1"])
        self.sport.setCurrentText(self.st.value("bac/serial", self.sport.currentText()))
        self.baud = QComboBox(); self.baud.addItem("Auto-detect", 0)
        for b in MSTP_BAUDS:
            self.baud.addItem(str(b), b)
        self.baud.setCurrentIndex(max(0, self.baud.findData(int(self.st.value("bac/baud", 0)))))
        self.mac = QSpinBox(); self.mac.setRange(0, 127); self.mac.setValue(int(self.st.value("bac/mac", 3)))
        self.auto_mac = QCheckBox("Auto (pick a free MAC)"); self.auto_mac.setChecked(self.st.value("bac/automac", "true") == "true")
        self.auto_mac.toggled.connect(lambda on: self.mac.setEnabled(not on)); self.mac.setEnabled(not self.auto_mac.isChecked())
        macrow = QHBoxLayout(); macrow.addWidget(self.mac); macrow.addWidget(self.auto_mac)
        self.maxm = QSpinBox(); self.maxm.setRange(1, 127); self.maxm.setValue(127)
        g.addRow("Serial port", self.sport); g.addRow("Baud rate", self.baud)
        g.addRow("This PC's MAC", macrow); g.addRow("Max master", self.maxm)
        g.addRow(QLabel("ModLens listens first and joins the token ring without disturbing it.\n"
                        "Auto-detect tries each baud rate and picks the one with valid traffic."))

        self.stack = QStackedWidget(); self.stack.addWidget(ip); self.stack.addWidget(ms)
        self.mode.currentIndexChanged.connect(self.stack.setCurrentIndex)
        self.stack.setCurrentIndex(self.mode.currentIndex())
        lay = QVBoxLayout(self); top = QFormLayout(); top.addRow("Network", self.mode)
        lay.addLayout(top); lay.addWidget(self.stack)
        self.info = QLabel(); self.info.setWordWrap(True); lay.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); lay.addWidget(bb)

    def _save(self):
        s = self.st
        s.setValue("bac/mode", self.mode.currentIndex()); s.setValue("bac/card", self.card.currentText())
        s.setValue("bac/udp", self.udp.value()); s.setValue("bac/fd", "true" if self.fd.isChecked() else "false")
        s.setValue("bac/bbmd", self.bbmd.text().strip()); s.setValue("bac/serial", self.sport.currentText())
        s.setValue("bac/baud", self.baud.currentData()); s.setValue("bac/mac", self.mac.value())
        s.setValue("bac/automac", "true" if self.auto_mac.isChecked() else "false")

    def make_client(self, on_log) -> tuple[BACnetClient, str]:
        self._save()
        if self.mode.currentIndex() == 0:
            bind, bcs = self.card.currentData()
            bbmd = (self.bbmd.text().strip(), self.bbmd_port.value()) if self.fd.isChecked() and self.bbmd.text().strip() else None
            t = IpTransport(bind, self.udp.value(), bcs, bbmd=bbmd, ttl=self.ttl.value())
            desc = f"BACnet/IP {bind}:{t.local_port}"
            if t.port_busy:
                desc += f" (port {self.udp.value()} busy)"
            if bbmd:
                desc += f"  via BBMD {bbmd[0]}"
            return BACnetClient(t, on_log=on_log), desc
        # MS/TP: optionally listen first to find baud rate and a free MAC
        from .bacnet.mstp import pick_mac, probe_line
        port = self.sport.currentText().strip()
        baud, mac, note = self.baud.currentData(), self.mac.value(), ""
        if baud == 0 or self.auto_mac.isChecked():
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                bauds = MSTP_BAUDS if baud == 0 else [baud]
                bauds = sorted(bauds, key=lambda b: b != 38400)
                res = probe_line(port, bauds)
            except Exception as e:
                QApplication.restoreOverrideCursor()
                raise BACnetError(f"Cannot open {port}: {e}") from e
            QApplication.restoreOverrideCursor()
            if baud == 0:
                baud = res["baud"] or 38400
                note += f"  baud {baud} " + ("detected" if res["baud"] else "(nothing heard, default)")
            if self.auto_mac.isChecked():
                mac = pick_mac(res["peers"], res["masters"])
                note += f"  MAC {mac} chosen"
            if res["peers"]:
                note += f"  · stations heard: {sorted(res['peers'])}"
        t = MstpTransport(port, baud, mac, self.maxm.value(), on_log=lambda m: on_log("MSTP", m))
        return BACnetClient(t, on_log=on_log), f"BACnet MS/TP {port} @ {baud} MAC {mac}{note}"


# ------------------------------------------------------------------ add device dialog
class AddDeviceDialog(QDialog):
    def __init__(self, mstp: bool, parent=None):
        super().__init__(parent)
        self.mstp = mstp
        self.setWindowTitle("Add device")
        self.addr = QLineEdit(); self.addr.setPlaceholderText("MAC 0-254" if mstp else "192.168.1.50  or  192.168.1.50:47808")
        self.inst = QLineEdit(); self.inst.setPlaceholderText("leave empty to detect it")
        self.net = QLineEdit(); self.net.setPlaceholderText("only for devices behind a BACnet router")
        self.dmac = QLineEdit(); self.dmac.setPlaceholderText("MAC on that network, e.g. 05")
        f = QFormLayout()
        f.addRow("Address", self.addr); f.addRow("Device instance", self.inst)
        f.addRow("Network number", self.net); f.addRow("MAC on network", self.dmac)
        f.addRow(QLabel("ModLens asks the address who it is, so the instance is optional."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(bb)

    def parsed(self):
        a = self.addr.text().strip()
        if not a:
            raise ValueError("enter an address")
        if self.mstp:
            addr = int(a, 0)
        else:
            host, _, port = a.partition(":")
            addr = (host.strip(), int(port or BACNET_PORT))
        inst = int(self.inst.text()) if self.inst.text().strip() else None
        route = None
        if self.net.text().strip():
            route = Route(int(self.net.text()), bytes.fromhex(self.dmac.text().replace(" ", "")))
        return addr, inst, route


# ------------------------------------------------------------------ device window
class _Sig(QObject):
    devices = Signal(object)
    device = Signal(object)                # one I-Am arrived
    objects = Signal(object, object)       # device, list[ObjectId]
    row = Signal(object, int, object)      # device, row, dict
    status = Signal(str)
    found = Signal(object)                 # device added manually


COLS = ["Object", "Name", "Present value", "Units", "Status", "Description"]


class BACnetWindow(QWidget):
    def __init__(self, client: BACnetClient, desc: str, number: int):
        super().__init__()
        self.client = client
        self.desc = desc
        self.number = number
        self.device: Device | None = None
        self.objects: list[ObjectId] = []
        self.state_text: dict = {}
        self.busy = False
        self._closed = False
        self._stop = threading.Event()
        self.sig = _Sig()
        self.sig.devices.connect(self._show_devices)
        self.sig.device.connect(self._device_seen)
        self.sig.objects.connect(self._show_objects)
        self.sig.row.connect(self._show_row)
        self.sig.status.connect(self._set_status)
        self.sig.found.connect(self._added)
        client.on_device = lambda d: self.sig.device.emit(d)

        self.status = QLabel(desc); self.status.setObjectName("pollStatus"); self.status.setProperty("state", "idle")
        self.status.setWordWrap(True)
        b_disc = QPushButton("Discover (Who-Is)"); b_disc.clicked.connect(self.discover)
        self.lo = QLineEdit(); self.hi = QLineEdit()
        for w, ph in ((self.lo, "from"), (self.hi, "to")):
            w.setPlaceholderText(ph); w.setFixedWidth(70); w.setToolTip("Optional device instance range")
        b_add = QPushButton("Add device…"); b_add.clicked.connect(self.add_device)
        b_read = QPushButton("Read objects"); b_read.clicked.connect(self.load_objects)
        b_diag = QPushButton("Diagnose"); b_diag.clicked.connect(self.diagnose)
        b_csv = QPushButton("Export CSV…"); b_csv.clicked.connect(self.export_csv_dialog)
        self.rate = QSpinBox(); self.rate.setRange(0, 3600); self.rate.setValue(5); self.rate.setSuffix(" s poll")
        self.rate.setToolTip("0 = no automatic polling"); self.rate.valueChanged.connect(self._set_rate)

        self.devlist = QListWidget(); self.devlist.currentItemChanged.connect(self._pick_device)
        self.table = QTableWidget(0, len(COLS)); self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setFont(QFont("Consolas, Menlo, DejaVu Sans Mono", 10))
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setAlternatingRowColors(True); self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.cellDoubleClicked.connect(self._write)
        for i, w in enumerate((150, 180, 110, 60, 110)):
            self.table.setColumnWidth(i, w)

        split = QSplitter(); split.addWidget(self.devlist); split.addWidget(self.table)
        split.setSizes([220, 640])
        bar = QHBoxLayout()
        for w in (b_disc, QLabel("Instances"), self.lo, self.hi, b_add, b_read, b_diag, b_csv, self.rate):
            bar.addWidget(w)
        bar.addStretch(1)
        lay = QVBoxLayout(self); lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar); lay.addWidget(split, 1); lay.addWidget(self.status)

        self.timer = QTimer(self); self.timer.timeout.connect(self.refresh_values)
        self._set_rate(self.rate.value())
        QTimer.singleShot(300, self.discover)        # find devices right away

    def title(self) -> str:
        return f"BACnet {self.number}"

    def _set_status(self, text: str):
        if not self._closed:
            self.status.setText(text)

    def _set_rate(self, s: int):
        self.timer.stop()
        if s:
            self.timer.start(s * 1000)

    def _run(self, fn):
        def job():
            if self._closed:
                return
            try:
                fn()
            except BACnetError as e:
                msg = f"Error: {e}."
                if "timeout" in str(e):
                    msg += timeout_hint(self.client)
                self.sig.status.emit(msg)
            except Exception as e:  # keep the UI alive
                self.sig.status.emit(f"Error: {type(e).__name__}: {e}")
            finally:
                self.busy = False
        self.busy = True
        _pool.submit(job)

    # -- devices
    def _range(self):
        lo, hi = self.lo.text().strip(), self.hi.text().strip()
        if not lo and not hi:
            return None, None
        lo = int(lo or 0); hi = int(hi or 4194302)
        return min(lo, hi), max(lo, hi)

    def discover(self):
        try:
            lo, hi = self._range()
        except ValueError:
            self._set_status("Instance range must be numbers."); return
        self._set_status("Discovering… (Who-Is sent, devices appear as they answer)")
        mstp = isinstance(self.client.t, MstpTransport)

        def job():
            before = self.client.stats["iam"]
            devs = self.client.who_is(lo, hi, wait=5.0 if mstp else 3.0, repeat=2, stop=self._stop)
            self.sig.devices.emit(devs)
            if self.client.stats["iam"] == before and not devs:
                self.sig.status.emit("No device answered Who-Is." + timeout_hint(self.client)
                                     + "  You can still Add device… by address.")
            else:
                self.sig.status.emit(f"{len(devs)} device(s) found.")
        self._run(job)

    def _device_seen(self, dev):
        for i in range(self.devlist.count()):
            if self.devlist.item(i).data(Qt.UserRole) == dev.instance:
                self.devlist.item(i).setText(dev.label()); return
        it = QListWidgetItem(dev.label()); it.setData(Qt.UserRole, dev.instance)
        self.devlist.addItem(it)
        self._set_status(f"Found device {dev.instance} at {dev.where()} …")
        if self.devlist.currentItem() is None:
            self.devlist.setCurrentItem(it)

    def add_device(self):
        d = AddDeviceDialog(isinstance(self.client.t, MstpTransport), self)
        if not d.exec():
            return
        try:
            addr, inst, route = d.parsed()
        except ValueError as e:
            QMessageBox.warning(self, "BACnet", f"Could not read the address: {e}"); return
        self._set_status(f"Asking {addr} who it is…")

        def job():
            dev = self.client.identify(addr, route, inst)
            self.sig.found.emit(dev)
        self._run(job)

    def _added(self, dev):
        self._show_devices(sorted(self.client.devices.values(), key=lambda d: d.instance))
        self._select(dev)
        self._set_status(f"Device {dev.instance} answered at {dev.where()}.")

    def diagnose(self):
        t, st = self.client.t, self.client.stats
        lines = [self.desc, "",
                 f"Requests sent: {st['tx']}   answers: {st['rx']}   errors: {st['errors']}   I-Am received: {st['iam']}"]
        if isinstance(t, MstpTransport):
            n = t.node
            lines += [f"Frames received: {n.stats['frames_rx']}   bad frames: {n.stats['bad']}   "
                      f"tokens held: {n.stats['tokens']}",
                      f"Stations heard: {sorted(n.peers) or 'none'}   masters: {sorted(n.masters) or 'none'}",
                      "", n.diagnose()]
        else:
            lines += [f"Bound to UDP port {t.local_port}" + (" (47808 busy)" if t.port_busy else ""),
                      f"Broadcasting to: {', '.join(t.broadcast_ips)}"]
            if t.bbmd:
                lines.append(f"BBMD {t.bbmd[0]}:{t.bbmd[1]} — {t.fd_status or 'waiting for answer'}")
            lines += ["", "If nothing answers:" + timeout_hint(self.client)]
        QMessageBox.information(self, "BACnet diagnostics", "\n".join(lines))

    def _show_devices(self, devs):
        cur = self.device.instance if self.device else None
        self.devlist.blockSignals(True)
        self.devlist.clear()
        for d in devs:
            it = QListWidgetItem(d.label()); it.setData(Qt.UserRole, d.instance)
            self.devlist.addItem(it)
            if d.instance == cur:
                self.devlist.setCurrentItem(it)
        self.devlist.blockSignals(False)
        if self.devlist.currentItem() is None and self.devlist.count():
            self.devlist.setCurrentRow(0)

    def _select(self, dev):
        for i in range(self.devlist.count()):
            if self.devlist.item(i).data(Qt.UserRole) == dev.instance:
                self.devlist.setCurrentRow(i)

    def _pick_device(self, item, _prev=None):
        if item is None:
            return
        dev = self.client.devices.get(item.data(Qt.UserRole))
        if dev is self.device and self.objects:
            return
        self.device = dev
        self.objects = []
        self.load_objects()

    # -- objects
    def load_objects(self):
        dev = self.device
        if not dev:
            return
        self._set_status(f"Reading object list of device {dev.instance}…")

        def job():
            try:
                name = self.client.read(dev, ObjectId(8, dev.instance), 77)
                dev.name = str(name[0]) if name else ""
            except BACnetError as e:
                if "timeout" in str(e):
                    raise
            objs = self.client.object_list(dev)
            self.sig.objects.emit(dev, objs)
            self._read_rows(dev, objs, full=True)
            self.sig.status.emit(f"Device {dev.instance}: {len(objs)} objects")
        self._run(job)

    def _show_objects(self, dev, objs):
        if dev is not self.device:
            return
        self.objects = objs
        self.table.setRowCount(len(objs))
        for r, oid in enumerate(objs):
            self.table.setItem(r, 0, QTableWidgetItem(str(oid)))
            for c in range(1, len(COLS)):
                self.table.setItem(r, c, QTableWidgetItem(""))
        cur = self.devlist.currentItem()
        if cur:
            cur.setText(dev.label())
        self._set_status(f"Device {dev.instance}: {len(objs)} objects, reading values…")

    def _read_rows(self, dev, objs, full: bool):
        """Read the table in batches (ReadPropertyMultiple when the device supports it)."""
        batch = 12 if full else 25
        for start in range(0, len(objs), batch):
            if dev is not self.device or self._closed:
                return
            part = list(enumerate(objs))[start:start + batch]
            items = []
            for _, oid in part:
                if oid.type == 8:
                    props = [77, 70, 121] if full else []
                else:
                    props = [77, 85, 117, 111, 28] if full else [85, 111]
                    if full and oid.type in (13, 14, 19):
                        props.append(110)               # state texts for multi-state values
                if props:
                    items.append((oid, props))
            res = self.client.read_many(dev, items) if items else {}
            for r, oid in part:
                info = {}
                for (o, p), v in res.items():
                    if o != oid:
                        continue
                    if p == 110 and not isinstance(v, BACnetError):
                        self.state_text[oid] = [str(x) for x in v]
                    elif not isinstance(v, BACnetError):
                        info[p] = codec.format_value(v, p, oid.type)
                if 85 in info and oid in self.state_text:
                    try:
                        n = int(info[85])
                        info[85] = f"{n} ({self.state_text[oid][n - 1]})"
                    except (ValueError, IndexError):
                        pass
                self.sig.row.emit(dev, r, info)

    def _show_row(self, dev, r, info):
        if dev is not self.device or r >= self.table.rowCount() or r >= len(self.objects):
            return
        oid = self.objects[r]
        if oid.type == 8:
            if not info:
                return
            info = {77: info.get(77, ""), 28: f"{info.get(121, '')} {info.get(70, '')}".strip()}
        for col, p in ((1, 77), (2, 85), (3, 117), (4, 111), (5, 28)):
            if p in info:
                self.table.item(r, col).setText(str(info[p]))

    def refresh_values(self):
        if self.busy or not self.device or not self.objects:
            return
        dev, objs = self.device, list(self.objects)
        self._run(lambda: self._read_rows(dev, objs, full=False))

    def _write(self, row, col):
        if col != 2 or not self.device:
            return
        oid = self.objects[row]
        if oid.type in (0, 3, 8):
            QMessageBox.information(self, "BACnet", "Inputs and the device object are read-only.\n"
                                    "(Set out-of-service first if you must override an input.)")
            return
        hint = "active / inactive" if oid.type in (3, 4, 5) else "number"
        text, ok = QInputDialog.getText(self, f"Write {oid}",
                                        f"New present-value ({hint}, or 'null' to relinquish):",
                                        text=self.table.item(row, 2).text())
        if not ok:
            return
        prio, ok = QInputDialog.getInt(self, "Priority", "Write priority (1 = highest, 16 = lowest):", 8, 1, 16)
        if not ok:
            return
        try:
            data = codec.encode_for_write(text, oid.type)
        except ValueError as e:
            QMessageBox.warning(self, "BACnet", str(e)); return
        dev = self.device

        def job():
            self.client.write(dev, oid, 85, data, priority=prio)
            v = self.client.read(dev, oid, 85)
            self.sig.row.emit(dev, row, {85: codec.format_value(v, 85, oid.type)})
            self.sig.status.emit(f"Wrote {oid} = {text} @ priority {prio}")
        self._run(job)

    # -- export
    def export_csv(self, path: str) -> int:
        import csv
        import time as _t
        dev = self.device
        ts = _t.strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:   # BOM: Excel shows °C, m³ correctly
            w = csv.writer(fh)
            w.writerow(["Timestamp", "Device", "Device name", "Object", "Name", "Present value",
                        "Units", "Status", "Description"])
            for r in range(self.table.rowCount()):
                cells = [self.table.item(r, c).text() if self.table.item(r, c) else "" for c in range(len(COLS))]
                w.writerow([ts, dev.instance if dev else "", dev.name if dev else ""] + cells)
        return self.table.rowCount()

    def export_csv_dialog(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QFileDialog
        import os
        if not self.device or not self.table.rowCount():
            QMessageBox.information(self, "BACnet", "Select a device and read its objects first."); return
        st = QSettings("ModLens", "ModLens")
        name = f"bacnet_device_{self.device.instance}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", os.path.join(st.value("lastDir", ""), name), "CSV (*.csv)")
        if not path:
            return
        try:
            n = self.export_csv(path)
        except OSError as e:
            QMessageBox.warning(self, "BACnet", f"Could not save: {e}"); return
        st.setValue("lastDir", os.path.dirname(path))
        self._set_status(f"Exported {n} objects to {path}")

    def closeEvent(self, e):
        self._closed = True
        self._stop.set()
        self.timer.stop()
        self.client.on_device = None
        try:
            self.client.close()
        finally:
            super().closeEvent(e)
