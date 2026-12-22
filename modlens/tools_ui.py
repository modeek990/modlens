"""Test Center (raw frames), Address Scan and Slave Scan."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .core import Connection, ModbusError, add_crc, tcp_frame

MONO = QFont("Consolas, Menlo, DejaVu Sans Mono", 10)


def _need_link(parent, conn: Connection) -> bool:
    if not conn.connected:
        QMessageBox.warning(parent, "ModLens", "Not connected. Use Connection → Connect first.")
        return False
    return True


# ------------------------------------------------------------------ Test Center
class TestCenter(QDialog):
    """Send hand-made frames and see the raw answer."""

    def __init__(self, conn: Connection, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle("Test Center"); self.resize(620, 460)
        self.frame = QLineEdit("01 03 00 00 00 0A"); self.frame.setFont(MONO)
        self.frame.setToolTip("Hex bytes: unit/slave ID + function + data")
        self.add_check = QCheckBox("Add checksum / header automatically"); self.add_check.setChecked(True)
        self.wait = QSpinBox(); self.wait.setRange(50, 10000); self.wait.setValue(1000); self.wait.setSuffix(" ms")
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setFont(MONO)
        send = QPushButton("Send"); send.setDefault(True); send.clicked.connect(self.send)
        clear = QPushButton("Clear"); clear.clicked.connect(self.log.clear)
        self.preview = QLabel(); self.preview.setObjectName("hint"); self.preview.setFont(MONO)
        self.frame.textChanged.connect(self._preview); self.add_check.toggled.connect(self._preview)

        f = QFormLayout(); f.addRow("Frame (hex)", self.frame); f.addRow("", self.add_check)
        f.addRow("Sent as", self.preview); f.addRow("Wait for answer", self.wait)
        btns = QHBoxLayout(); btns.addStretch(1); btns.addWidget(clear); btns.addWidget(send)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(self.log, 1); v.addLayout(btns)
        self._preview()

    def _bytes(self) -> bytes:
        body = bytes.fromhex(self.frame.text().replace(",", " "))
        if not self.add_check.isChecked():
            return body
        mode = self.conn.settings.mode
        if mode in ("TCP", "UDP"):
            return tcp_frame(body)
        if mode == "ASCII":
            lrc = (-sum(body)) & 0xFF
            return b":" + (body.hex() + f"{lrc:02x}").upper().encode() + b"\r\n"
        return add_crc(body)       # RTU, RTU over TCP

    def _preview(self):
        try:
            self.preview.setText(self._bytes().hex(" ").upper())
        except ValueError:
            self.preview.setText("invalid hex")

    def send(self):
        if not _need_link(self, self.conn):
            return
        try:
            data = self._bytes()
        except ValueError:
            self.log.appendPlainText("Invalid hex input"); return
        self.log.appendPlainText(f"Tx: {data.hex(' ').upper()}")
        try:
            got = self.conn.raw(data, self.wait.value() / 1000)
        except Exception as e:
            self.log.appendPlainText(f"Error: {e}"); return
        self.log.appendPlainText(f"Rx: {got.hex(' ').upper()}" if got else "Rx: (no response)")


# ------------------------------------------------------------------ scanners
class _Sig(QObject):
    row = Signal(int, str, str)
    progress = Signal(int)
    done = Signal(str)


class _ScanBase(QDialog):
    def __init__(self, conn: Connection, title: str, cols: list[str], parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle(title); self.resize(560, 520)
        self.sig = _Sig(); self.sig.row.connect(self._add); self.sig.progress.connect(self._progress)
        self.sig.done.connect(self._done)
        self._stop = threading.Event()
        self.table = QTableWidget(0, len(cols)); self.table.setHorizontalHeaderLabels(cols)
        self.table.verticalHeader().setVisible(False); self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setFont(MONO); self.table.setAlternatingRowColors(True)
        self.bar = QProgressBar(); self.status = QLabel("Ready"); self.status.setObjectName("hint")
        self.start_btn = QPushButton("Start"); self.start_btn.setDefault(True); self.start_btn.clicked.connect(self.start)
        self.stop_btn = QPushButton("Stop"); self.stop_btn.setEnabled(False); self.stop_btn.clicked.connect(self._stop.set)
        self.form = QFormLayout()
        btns = QHBoxLayout(); btns.addWidget(self.status, 1); btns.addWidget(self.stop_btn); btns.addWidget(self.start_btn)
        v = QVBoxLayout(self); v.addLayout(self.form); v.addWidget(self.table, 1); v.addWidget(self.bar); v.addLayout(btns)

    def _add(self, n: int, a: str, b: str):
        r = self.table.rowCount(); self.table.insertRow(r)
        for c, txt in enumerate((str(n), a, b)[: self.table.columnCount()]):
            it = QTableWidgetItem(txt); it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(r, c, it)

    def _progress(self, v: int):
        self.bar.setValue(v)

    def _done(self, msg: str):
        self.status.setText(msg); self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False)

    def start(self):
        if not _need_link(self, self.conn):
            return
        self.table.setRowCount(0); self._stop.clear()
        self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True); self.status.setText("Scanning…")
        threading.Thread(target=self._run, daemon=True).start()

    def reject(self):
        self._stop.set()
        super().reject()


class AddressScan(_ScanBase):
    """Find which addresses of one slave answer, block by block."""

    def __init__(self, conn: Connection, slave: int = 1, parent=None):
        super().__init__(conn, "Address Scan", ["Address", "Value", "Result"], parent)
        self.slave = QSpinBox(); self.slave.setRange(0, 255); self.slave.setValue(slave)
        self.fc = QComboBox()
        for code, name in ((1, "01 Coils"), (2, "02 Discrete Inputs"), (3, "03 Holding Registers"),
                           (4, "04 Input Registers")):
            self.fc.addItem(name, code)
        self.fc.setCurrentIndex(2)
        self.first = QSpinBox(); self.first.setRange(0, 65535)
        self.last = QSpinBox(); self.last.setRange(0, 65535); self.last.setValue(99)
        self.only_ok = QCheckBox("List only addresses that answer"); self.only_ok.setChecked(True)
        for label, w in (("Slave ID", self.slave), ("Function", self.fc), ("From address", self.first),
                         ("To address", self.last), ("", self.only_ok)):
            self.form.addRow(label, w)

    def _run(self):
        slave, fc = self.slave.value(), self.fc.currentData()
        first, last = self.first.value(), max(self.first.value(), self.last.value())
        total, found, block = last - first + 1, 0, 10
        a = first
        while a <= last and not self._stop.is_set():
            n = min(block, last - a + 1)
            try:
                vals = self.conn.read(slave, fc, a, n)        # whole block answers
                for i, v in enumerate(vals):
                    self.sig.row.emit(a + i, str(v), "OK"); found += 1
            except ModbusError:
                for i in range(n):                            # find the good ones in this block
                    if self._stop.is_set():
                        break
                    try:
                        v = self.conn.read(slave, fc, a + i, 1)[0]
                        self.sig.row.emit(a + i, str(v), "OK"); found += 1
                    except ModbusError as e:
                        if not self.only_ok.isChecked():
                            self.sig.row.emit(a + i, "", str(e))
            a += n
            self.sig.progress.emit(int(100 * (a - first) / total))
        self.sig.done.emit(("Stopped. " if self._stop.is_set() else "Done. ") + f"{found} address(es) answered")


class SlaveScan(_ScanBase):
    """Find which slave IDs answer on the line."""

    def __init__(self, conn: Connection, parent=None):
        super().__init__(conn, "Slave Scan", ["Slave ID", "Answer", ""], parent)
        self.table.setColumnHidden(2, True)
        self.first = QSpinBox(); self.first.setRange(0, 255); self.first.setValue(1)
        self.last = QSpinBox(); self.last.setRange(0, 255); self.last.setValue(247)
        self.fc = QComboBox()
        for code, name in ((3, "03 Holding Registers"), (4, "04 Input Registers"), (1, "01 Coils"),
                           (2, "02 Discrete Inputs")):
            self.fc.addItem(name, code)
        self.addr = QSpinBox(); self.addr.setRange(0, 65535)
        for label, w in (("From slave ID", self.first), ("To slave ID", self.last),
                         ("Probe with", self.fc), ("Probe address", self.addr)):
            self.form.addRow(label, w)
        self.form.addRow("", QLabel("A slave that answers with an exception still counts as found."))

    def _run(self):
        first, last = self.first.value(), max(self.first.value(), self.last.value())
        fc, addr = self.fc.currentData(), self.addr.value()
        found = 0
        for n, sid in enumerate(range(first, last + 1)):
            if self._stop.is_set():
                break
            try:
                v = self.conn.read(sid, fc, addr, 1)[0]
                self.sig.row.emit(sid, f"value {v}", ""); found += 1
            except ModbusError as e:
                if "Exception" in str(e):            # device is there, just refused the request
                    self.sig.row.emit(sid, str(e), ""); found += 1
            self.sig.progress.emit(int(100 * (n + 1) / (last - first + 1)))
        self.sig.done.emit(("Stopped. " if self._stop.is_set() else "Done. ") + f"{found} slave(s) found")
