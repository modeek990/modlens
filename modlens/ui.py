"""ModLens main window, poll windows, dialogs."""
from __future__ import annotations

import csv
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from PySide6.QtCore import QObject, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
    QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QMainWindow, QMdiArea, QMessageBox, QPlainTextEdit, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__
from .core import FUNCTIONS, PYMODBUS_VERSION, ConnSettings, Connection, ModbusError
from .formats import FORMAT_MENU, FORMATS, decode, encode, number, width

APP = "ModLens"
COMPANY = "Energy Tracks"
DEVELOPER = "Eng. Mohammad Aldeek"
COPYRIGHT = f"© 2026 {COMPANY}"
_pool = ThreadPoolExecutor(max_workers=4)


def _list_serial_ports() -> list[str]:
    try:
        from serial.tools import list_ports
        return [p.device for p in list_ports.comports()]
    except Exception:
        return []


# ---------------------------------------------------------------- dialogs
CONN_TYPES = [("Serial Port", None), ("Modbus TCP/IP", "TCP"), ("Modbus UDP/IP", "UDP"),
              ("Modbus RTU Over TCP/IP", "RTU over TCP"), ("Modbus RTU Over UDP/IP", "RTU over UDP")]
BAUDS = [300, 600, 1200, 2400, 4800, 9600, 14400, 19200, 38400, 56000, 57600, 115200, 128000, 256000]
PARITIES = [("None Parity", "N"), ("Even Parity", "E"), ("Odd Parity", "O"), ("Mark Parity", "M"), ("Space Parity", "S")]


class SerialAdvancedDialog(QDialog):
    def __init__(self, s: ConnSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Advanced")
        self.echo = QCheckBox("Ignore local echo (2-wire RS-485 adapters)"); self.echo.setChecked(s.local_echo)
        self.retries = QSpinBox(); self.retries.setRange(0, 10); self.retries.setValue(s.retries)
        f = QFormLayout(); f.addRow(self.echo); f.addRow("Retries on timeout", self.retries)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(bb)


class TlsDialog(QDialog):
    def __init__(self, s: ConnSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Modbus/TCP Security"); self.resize(460, 0)
        self.enable = QCheckBox("Use TLS (Modbus/TCP Security, usually port 802)"); self.enable.setChecked(s.tls)
        self.ca, self.cert, self.key = QLineEdit(s.tls_ca), QLineEdit(s.tls_cert), QLineEdit(s.tls_key)
        self.pw = QLineEdit(s.tls_password); self.pw.setEchoMode(QLineEdit.Password)
        f = QFormLayout(); f.addRow(self.enable)
        for label, w in (("CA certificate", self.ca), ("Client certificate", self.cert), ("Private key", self.key)):
            row = QHBoxLayout(); row.addWidget(w, 1)
            from PySide6.QtWidgets import QPushButton
            b = QPushButton("..."); b.setFixedWidth(32)
            b.clicked.connect(lambda _=False, e=w: self._browse(e)); row.addWidget(b)
            f.addRow(label, row)
        f.addRow("Key password", self.pw)
        f.addRow(QLabel("Leave CA empty to accept any server certificate."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(bb)

    def _browse(self, edit: QLineEdit):
        path, _ = QFileDialog.getOpenFileName(self, "Choose file", edit.text(), "Certificates (*.pem *.crt *.key);;All files (*)")
        if path:
            edit.setText(path)


class ConnectionDialog(QDialog):
    """Connection Setup."""

    def __init__(self, s: ConnSettings, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QButtonGroup, QGridLayout, QGroupBox, QPushButton, QRadioButton
        self.s = ConnSettings.from_dict(asdict(s))
        self.setWindowTitle("Connection Setup")

        # -- Connection
        g_conn = QGroupBox("Connection"); lc = QVBoxLayout(g_conn)
        self.ctype = QComboBox()
        for label, mode in CONN_TYPES:
            self.ctype.addItem(label, mode)
        serial = s.mode in ("RTU", "ASCII")
        self.ctype.setCurrentIndex(0 if serial else max(0, [m for _, m in CONN_TYPES].index(s.mode)
                                                        if s.mode in [m for _, m in CONN_TYPES] else 1))
        lc.addWidget(self.ctype)

        # -- Serial Settings
        self.g_ser = QGroupBox("Serial Settings"); gs = QGridLayout(self.g_ser)
        self.sport = QComboBox(); self.sport.setEditable(True)
        self.sport.addItems(_list_serial_ports() or [s.serial_port]); self.sport.setCurrentText(s.serial_port)
        self.baud = QComboBox()
        for b in BAUDS:
            self.baud.addItem(f"{b} Baud", b)
        self.custom = QCheckBox("Custom Baud Rate")
        self.custom_baud = QSpinBox(); self.custom_baud.setRange(50, 4_000_000); self.custom_baud.setValue(s.baudrate)
        self.custom_baud.setButtonSymbols(QSpinBox.NoButtons); self.custom_baud.setFixedWidth(90)
        if s.baudrate in BAUDS:
            self.baud.setCurrentIndex(BAUDS.index(s.baudrate))
        else:
            self.baud.setCurrentIndex(BAUDS.index(9600)); self.custom.setChecked(True)
        self.bits = QComboBox(); self.bits.addItems(["7 Data bits", "8 Data bits"])
        self.bits.setCurrentIndex(0 if s.bytesize == 7 else 1)
        self.parity = QComboBox()
        for label, code in PARITIES:
            self.parity.addItem(label, code)
        self.parity.setCurrentIndex([c for _, c in PARITIES].index(s.parity) if s.parity in "NEOMS" else 0)
        self.stop = QComboBox(); self.stop.addItems(["1 Stop Bit", "2 Stop Bits"])
        self.stop.setCurrentIndex(1 if s.stopbits == 2 else 0)
        self.adv = QPushButton("Advanced..."); self.adv.clicked.connect(self._advanced)
        gs.addWidget(self.sport, 0, 0, 1, 3)
        gs.addWidget(self.baud, 1, 0); gs.addWidget(self.custom, 1, 1, 1, 2)
        gs.addWidget(self.bits, 2, 0); gs.addWidget(self.custom_baud, 2, 1, Qt.AlignLeft)
        gs.addWidget(self.parity, 3, 0)
        gs.addWidget(self.stop, 4, 0); gs.addWidget(self.adv, 4, 2)
        gs.setColumnStretch(1, 1)

        # -- right column: buttons, Mode, timeouts
        ok = QPushButton("OK"); ok.setDefault(True); ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel"); cancel.clicked.connect(self.reject)
        self.g_mode = QGroupBox("Mode"); lm = QHBoxLayout(self.g_mode)
        self.rtu = QRadioButton("RTU"); self.ascii = QRadioButton("ASCII")
        grp = QButtonGroup(self); grp.addButton(self.rtu); grp.addButton(self.ascii)
        (self.ascii if s.mode == "ASCII" else self.rtu).setChecked(True)
        lm.addWidget(self.rtu); lm.addWidget(self.ascii)

        def ms_box(title, value, lo, hi):
            g = QGroupBox(title); h = QHBoxLayout(g)
            sp = QSpinBox(); sp.setRange(lo, hi); sp.setValue(value); sp.setButtonSymbols(QSpinBox.NoButtons)
            h.addWidget(sp, 1); h.addWidget(QLabel("[ms]"))
            return g, sp
        g_to, self.timeout = ms_box("Response Timeout", int(round(s.timeout * 1000)), 10, 60000)
        g_dl, self.delay = ms_box("Delay Between Polls", s.poll_delay_ms, 0, 60000)
        right = QVBoxLayout(); right.addSpacing(8); right.addWidget(ok); right.addWidget(cancel); right.addSpacing(30)
        right.addWidget(self.g_mode); right.addWidget(g_to); right.addWidget(g_dl); right.addStretch(1)

        # -- Remote Modbus Server
        self.g_net = QGroupBox("Remote Modbus Server"); gn = QGridLayout(self.g_net)
        self.host = QComboBox(); self.host.setEditable(True)
        hist = QSettings_list("hostHistory")
        self.host.addItems(hist or [s.host]); self.host.setCurrentText(s.host)
        self.port = QSpinBox(); self.port.setRange(1, 65535); self.port.setValue(s.port)
        self.port.setButtonSymbols(QSpinBox.NoButtons)
        self.ctimeout = QSpinBox(); self.ctimeout.setRange(100, 60000); self.ctimeout.setValue(int(s.connect_timeout * 1000))
        self.ctimeout.setButtonSymbols(QSpinBox.NoButtons)
        self.v4 = QRadioButton("IPv4"); self.v6 = QRadioButton("IPv6")
        g2 = QButtonGroup(self); g2.addButton(self.v4); g2.addButton(self.v6)
        (self.v6 if s.ipv6 else self.v4).setChecked(True)
        self.sec = QPushButton("Modbus/TCP Security"); self.sec.clicked.connect(self._security)
        gn.addWidget(QLabel("IP Address or Node Name"), 0, 0, 1, 5)
        gn.addWidget(self.host, 1, 0, 1, 5)
        gn.addWidget(QLabel("Server Port:"), 2, 0); gn.addWidget(QLabel("Connect Timeout:"), 2, 1, 1, 2)
        gn.addWidget(self.v4, 2, 3)
        gn.addWidget(self.port, 3, 0); gn.addWidget(self.ctimeout, 3, 1); gn.addWidget(QLabel("[ms]"), 3, 2)
        gn.addWidget(self.v6, 3, 3); gn.addWidget(self.sec, 3, 4)
        gn.setColumnStretch(4, 1)

        for w in (self.port, self.ctimeout):
            w.setFixedWidth(84)
        gn.setHorizontalSpacing(12)
        left = QVBoxLayout(); left.addWidget(g_conn); left.addWidget(self.g_ser); left.addStretch(1)
        top = QHBoxLayout(); top.addLayout(left, 1); top.addLayout(right)
        lay = QVBoxLayout(self); lay.addLayout(top); lay.addWidget(self.g_net)

        self.ctype.currentIndexChanged.connect(self._sync)
        self.custom.toggled.connect(self._sync)
        self._sync()

    def _sync(self, *_):
        serial = self.ctype.currentData() is None
        self.g_ser.setEnabled(serial); self.g_mode.setEnabled(serial); self.g_net.setEnabled(not serial)
        self.baud.setEnabled(not self.custom.isChecked()); self.custom_baud.setEnabled(self.custom.isChecked())
        self.sec.setEnabled(self.ctype.currentData() == "TCP")
        default = 802 if self.s.tls else 502
        if not serial and self.port.value() in (502, 802):
            self.port.setValue(default if self.ctype.currentData() == "TCP" else 502)

    def _advanced(self):
        d = SerialAdvancedDialog(self.s, self)
        if d.exec():
            self.s.local_echo = d.echo.isChecked(); self.s.retries = d.retries.value()

    def _security(self):
        d = TlsDialog(self.s, self)
        if d.exec():
            self.s.tls = d.enable.isChecked()
            self.s.tls_ca, self.s.tls_cert, self.s.tls_key = d.ca.text(), d.cert.text(), d.key.text()
            self.s.tls_password = d.pw.text()
            self._sync()

    def settings(self) -> ConnSettings:
        s = self.s
        mode = self.ctype.currentData()
        s.mode = mode if mode else ("ASCII" if self.ascii.isChecked() else "RTU")
        s.host = self.host.currentText().strip(); s.port = self.port.value()
        s.serial_port = self.sport.currentText().strip()
        s.baudrate = self.custom_baud.value() if self.custom.isChecked() else self.baud.currentData()
        s.bytesize = 7 if self.bits.currentIndex() == 0 else 8
        s.parity = self.parity.currentData(); s.stopbits = 2 if self.stop.currentIndex() else 1
        s.timeout = self.timeout.value() / 1000; s.poll_delay_ms = self.delay.value()
        s.connect_timeout = self.ctimeout.value() / 1000; s.ipv6 = self.v6.isChecked()
        if mode:
            hist = [s.host] + [h for h in QSettings_list("hostHistory") if h != s.host]
            from PySide6.QtCore import QSettings
            QSettings(APP, APP).setValue("hostHistory", hist[:10])
        return s


def QSettings_list(key: str) -> list[str]:
    from PySide6.QtCore import QSettings
    v = QSettings(APP, APP).value(key, [])
    return [v] if isinstance(v, str) and v else list(v or [])


class DefinitionDialog(QDialog):
    """Read/Write Definition: what to poll, how often, and how to show it."""

    ROW_CHOICES = (("10", 10), ("20", 20), ("50", 50), ("100", 100), ("Fit to quantity", 0))

    def __init__(self, window: "PollWindow", parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QButtonGroup, QGridLayout, QGroupBox, QPushButton, QRadioButton
        from .core import ascii_frame, rtu_frame
        self._rtu, self._ascii = rtu_frame, ascii_frame
        self.window_ = window
        d = window.defn
        self.setWindowTitle("Read/Write Definition")

        def num(lo, hi, val, w=72):
            sp = QSpinBox(); sp.setRange(lo, hi); sp.setValue(val); sp.setButtonSymbols(QSpinBox.NoButtons)
            sp.setFixedWidth(w); return sp

        self.slave = num(0, 255, d["slave"])
        self.slave.setToolTip("Serial Mode:\nSlave address. (1 to 255)\nTCP/IP Mode:\nUnit ID. Some PLC devices will ignore this.")
        self.fc = QComboBox()
        for code, (label, _) in FUNCTIONS.items():
            self.fc.addItem(label, code)
        self.fc.setCurrentIndex(list(FUNCTIONS).index(d["fc"]))
        self.dec = QRadioButton("Dec"); self.hex = QRadioButton("Hex")
        mode = QButtonGroup(self); mode.addButton(self.dec); mode.addButton(self.hex)
        (self.hex if d.get("hex_addr") else self.dec).setChecked(True)
        g_mode = QGroupBox("Address mode"); hm = QHBoxLayout(g_mode); hm.addWidget(self.dec); hm.addWidget(self.hex)
        self.addr = num(0, 65535, d["address"])
        self.plc = QLabel()
        self.qty = num(1, 2000, d["quantity"])
        self.rate = num(20, 3_600_000, d["scan_ms"])

        ok = QPushButton("OK"); ok.setDefault(True); ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel"); cancel.clicked.connect(self.reject)
        apply_btn = QPushButton("Apply"); apply_btn.clicked.connect(self.apply)
        for btn in (ok, cancel, apply_btn):
            btn.setFixedWidth(92)

        top = QGridLayout(); top.setHorizontalSpacing(10); top.setColumnStretch(2, 1)
        top.addWidget(QLabel("Slave ID:"), 0, 0); top.addWidget(self.slave, 0, 1); top.addWidget(ok, 0, 3)
        top.addWidget(QLabel("Function:"), 1, 0); top.addWidget(self.fc, 1, 1, 1, 2); top.addWidget(cancel, 1, 3)
        top.addWidget(g_mode, 2, 0, 1, 2)
        top.addWidget(QLabel("Address:"), 3, 0); top.addWidget(self.addr, 3, 1); top.addWidget(self.plc, 3, 2)
        top.addWidget(QLabel("Quantity:"), 4, 0); top.addWidget(self.qty, 4, 1)
        top.addWidget(QLabel("Scan Rate:"), 5, 0); top.addWidget(self.rate, 5, 1)
        top.addWidget(QLabel("[ms]"), 5, 2); top.addWidget(apply_btn, 5, 3)

        # ---- Disable
        g_dis = QGroupBox("Disable"); dv = QVBoxLayout(g_dis)
        self.disabled = QCheckBox("Read/Write Disabled"); self.disabled.setChecked(window.paused)
        self.disable_err = QCheckBox("Disable on error"); self.disable_err.setChecked(d.get("disable_on_error", False))
        dv.addWidget(self.disabled); dv.addWidget(self.disable_err)
        self.once = QPushButton("Read/Write Once"); self.once.clicked.connect(self._once)
        once_col = QVBoxLayout(); once_col.addStretch(1); once_col.addWidget(self.once); once_col.addSpacing(10)
        dis_row = QHBoxLayout(); dis_row.addWidget(g_dis, 2); dis_row.addLayout(once_col, 1)

        # ---- View
        g_view = QGroupBox("View"); vv = QVBoxLayout(g_view)
        g_rows = QGroupBox("Rows"); hr = QHBoxLayout(g_rows)
        self.rows = QButtonGroup(self)
        cur_rows = d.get("rows", 10)
        for label, val in (("10", 10), ("20", 20), ("50", 50), ("100", 100), ("Fit to Quantity", 0)):
            rb = QRadioButton(label); self.rows.addButton(rb, val); hr.addWidget(rb)
            rb.setChecked(val == cur_rows)
        if self.rows.checkedButton() is None:
            self.rows.button(10).setChecked(True)
        self.hide_names = QCheckBox("Hide Name Columns"); self.hide_names.setChecked(d.get("hide_names", False))
        self.base1 = QCheckBox("PLC Addresses (Base 1)"); self.base1.setChecked(d["base1"])
        self.in_cell = QCheckBox("Address in Cell"); self.in_cell.setChecked(d.get("addr_in_cell", False))
        self.enron = QCheckBox("Enron/Daniel Mode"); self.enron.setChecked(d.get("enron", False))
        cg = QGridLayout(); cg.addWidget(self.hide_names, 0, 0); cg.addWidget(self.base1, 0, 1)
        cg.addWidget(self.in_cell, 1, 0); cg.addWidget(self.enron, 1, 1)
        vv.addWidget(g_rows); vv.addLayout(cg)

        # ---- Request
        g_req = QGroupBox("Request"); rv = QVBoxLayout(g_req)
        self.rtu_view = QLineEdit(); self.ascii_view = QLineEdit()
        for label, w in (("RTU", self.rtu_view), ("ASCII", self.ascii_view)):
            w.setReadOnly(True); w.setFont(QFont("Consolas, Menlo, DejaVu Sans Mono", 9))
            sub = QGroupBox(label); sl = QVBoxLayout(sub); sl.addWidget(w); rv.addWidget(sub)

        v = QVBoxLayout(self)
        v.addLayout(top); v.addLayout(dis_row); v.addWidget(g_view); v.addWidget(g_req)
        self.setMinimumWidth(470)

        for sig in (self.slave.valueChanged, self.addr.valueChanged, self.qty.valueChanged):
            sig.connect(self._refresh)
        self.fc.currentIndexChanged.connect(self._refresh)
        self.dec.toggled.connect(self._refresh); self.enron.toggled.connect(self._refresh)
        self.disabled.toggled.connect(self._refresh)
        self._refresh()

    def _refresh(self, *_):
        fc = self.fc.currentData()
        bits = FUNCTIONS[fc][1]
        self.addr.setDisplayIntegerBase(16 if self.hex.isChecked() else 10)
        self.qty.setRange(1, 2000 if bits else (62 if self.enron.isChecked() else 125))
        prefix = {1: 0, 2: 1, 3: 4, 4: 3}[fc]
        self.plc.setText(f"PLC address = {prefix}{self.addr.value() + 1:04d}")
        self.qty.setValue(min(self.qty.value(), self.qty.maximum()))
        self.enron.setEnabled(not bits)
        self.once.setEnabled(self.disabled.isChecked())
        args = (self.slave.value(), fc, self.addr.value(), self.qty.value())
        self.rtu_view.setText(self._rtu(*args).hex(" ").upper())
        self.ascii_view.setText(self._ascii(*args).hex(" ").upper())
        self.rtu_view.setCursorPosition(0); self.ascii_view.setCursorPosition(0)

    def values(self) -> dict:
        return dict(slave=self.slave.value(), fc=self.fc.currentData(), address=self.addr.value(),
                    quantity=self.qty.value(), scan_ms=self.rate.value(), base1=self.base1.isChecked(),
                    hex_addr=self.hex.isChecked(), rows=self.rows.checkedId(),
                    hide_names=self.hide_names.isChecked(), addr_in_cell=self.in_cell.isChecked(),
                    enron=self.enron.isChecked() and not FUNCTIONS[self.fc.currentData()][1],
                    disable_on_error=self.disable_err.isChecked())

    def apply(self):
        self.window_.apply_definition(self.values())
        self.window_.paused = self.disabled.isChecked()
        self.window_._update_status()

    def accept(self):
        self.apply()
        super().accept()

    def _once(self):
        self.apply()
        self.window_.poll(force=True)


# ------------------------------------------------------------ poll window
def default_definition() -> dict:
    """Definition for new poll windows ('Use as Default' stores it)."""
    from PySide6.QtCore import QSettings
    base = dict(slave=1, fc=3, address=0, quantity=10, scan_ms=1000, base1=False)
    raw = QSettings(APP, APP).value("defaultDefinition", "")
    try:
        base.update(json.loads(raw) if raw else {})
    except ValueError:
        pass
    return base


def _set_state(w, kind: str):
    w.setProperty("state", kind)
    w.style().unpolish(w); w.style().polish(w)


def _chip(kind: str = "info") -> QLabel:
    lab = QLabel(); lab.setObjectName("chip"); lab.setProperty("state", kind)
    return lab


class _ElideLabel(QLabel):
    """One-line label that shortens long text with '…' instead of wrapping."""

    def __init__(self):
        super().__init__()
        self._full = ""
        self.setMinimumWidth(40)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text):
        self._full = text
        self._elide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        fm = self.fontMetrics()
        super().setText(fm.elidedText(self._full, Qt.ElideRight, max(10, self.width() - 4)))


class _Bridge(QObject):
    done = Signal(object, object)  # (values or None, error text or None)


class PollWindow(QWidget):
    COLS = ["Address", "Name", "Value"]
    updated = Signal()          # emitted after every successful read (charts listen)

    def __init__(self, conn: Connection, number: int, defn: dict | None = None):
        super().__init__()
        self.conn = conn
        self.number = number
        self.defn = defn or default_definition()
        self.fmt = self.defn.pop("format", "Signed")
        self.names: dict[str, str] = self.defn.pop("names", {})
        # per-cell settings, keyed by offset from the start address
        self.cell_fmt = {int(k): v for k, v in self.defn.pop("cell_formats", {}).items() if v in FORMATS}
        self.cell_colors = {int(k): v for k, v in self.defn.pop("cell_colors", {}).items()}
        self.scaling = {int(k): v for k, v in self.defn.pop("scaling", {}).items()}
        self.value_names = {int(k): v for k, v in self.defn.pop("value_names", {}).items()}
        self.table_font = self.defn.pop("font", "")
        self.sims: dict[int, dict] = {}
        self._lay: dict[int, tuple[str, int]] = {}
        self.values: list[int] = []
        self.tx = self.err = 0
        self.busy = False
        self.paused = False
        self.path: str | None = None
        self.excel_log = None
        self.text_log = None

        self.chip_id = _chip(); self.chip_fc = _chip(); self.chip_sr = _chip()
        self.chip_tx = _chip("count"); self.chip_err = _chip("count")
        self.status = _ElideLabel(); self.status.setObjectName("pollStatus"); self.status.setMinimumWidth(64)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(True)
        self.table.verticalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(True)
        self.table.verticalHeader().setDefaultSectionSize(24)
        f = QFont("Consolas, Menlo, DejaVu Sans Mono", 10)
        if self.table_font:
            f.fromString(self.table_font)
        self.table.setFont(f)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self._build_cell_actions()
        self.table.cellDoubleClicked.connect(self._edit_cell)
        self.table.itemChanged.connect(self._name_changed)

        self.fmt_box = QComboBox(); self.fmt_box.addItems(list(FORMATS)); self.fmt_box.setCurrentText(self.fmt)
        self.fmt_box.currentTextChanged.connect(self._set_format)
        self.fmt_box.setToolTip("Display format"); self.fmt_box.hide()   # format is set from the Display menu
        header = QWidget(); header.setObjectName("pollHeader")
        top = QVBoxLayout(header); top.setContentsMargins(6, 3, 6, 3); top.setSpacing(0)
        self.counters = QLabel(); self.counters.setObjectName("pollCounters")
        top.addWidget(self.counters); top.addWidget(self.status)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        lay.addWidget(header); lay.addWidget(self.table)

        self.bridge = _Bridge(); self.bridge.done.connect(self._on_result)
        self.timer = QTimer(self); self.timer.timeout.connect(self.poll)
        self._rebuild()
        self.timer.start(self.defn["scan_ms"])

    # -- layout
    def title(self) -> str:
        return os.path.basename(self.path) if self.path else f"{APP}{self.number}"

    def is_bits(self) -> bool:
        return FUNCTIONS[self.defn["fc"]][1]

    # -- cell layout: value i sits at row i % R in column group i // R (3 columns each)
    def rows_per_col(self) -> int:
        r = int(self.defn.get("rows", 10) or 0)
        return max(1, r if r > 0 else self.defn["quantity"])

    def enron_active(self) -> bool:
        return bool(self.defn.get("enron")) and not self.is_bits()

    def fmt_of(self, i: int) -> str:
        return self.cell_fmt.get(i, self.fmt)

    def _layout(self) -> dict[int, tuple[str, int]]:
        """index -> (format, first index of the value it belongs to)."""
        out, n, i = {}, self.defn["quantity"], 0
        single = self.enron_active() or self.is_bits()
        while i < n:
            f = self.fmt_of(i)
            w = 1 if single else width(f)
            for k in range(i, min(n, i + w)):
                out[k] = (f, i)
            i += w
        return out

    def _regs(self, i: int, f: str) -> list[int]:
        if self.enron_active():
            return self.values[2 * i: 2 * i + 2]
        return self.values[i: i + width(f)]

    def cell_number(self, i: int):
        """Numeric (scaled) value of cell i, or None."""
        if self.is_bits():
            return self.values[i] if i < len(self.values) else None
        f, start = self._lay.get(i, (self.fmt, i))
        if start != i:
            return None
        regs = self._regs(i, f)
        if self.enron_active():
            if width(f) > 2 or len(regs) < 2:
                return None
            regs = regs if width(f) == 2 else regs[:1]
        elif len(regs) < width(f):
            return None
        try:
            v = number(regs, f)
        except Exception:
            return None
        sc = self.scaling.get(i)
        if v is not None and sc:
            x1, y1, x2, y2 = sc
            v = y1 + (v - x1) * (y2 - y1) / (x2 - x1)
        return v

    def cell_pos(self, i: int) -> tuple[int, int]:
        R = self.rows_per_col()
        return i % R, (i // R) * 3

    def index_at(self, row: int, col: int) -> int | None:
        i = (col // 3) * self.rows_per_col() + row
        return i if i < self.defn["quantity"] else None

    def _addr_label(self, i: int) -> str:
        a = self.defn["address"] + i
        if self.defn["base1"]:
            prefix = {1: 0, 2: 1, 3: 4, 4: 3}[self.defn["fc"]]
            return f"{prefix}{a + 1:04d}"
        if self.defn.get("hex_addr"):
            return f"{a:04X}"
        return str(a)

    def value_text(self, i: int) -> str:
        if self.is_bits():
            txt = str(self.values[i]) if i < len(self.values) else "—"
            return self.value_names.get(i, {}).get(txt, txt)
        f, start = self._lay.get(i, (self.fmt, i))
        if start != i:
            return ""                                   # covered by a 32/64-bit value above
        regs = self._regs(i, f)
        if self.enron_active():
            if width(f) > 2 or len(regs) < 2:
                return "—"
            regs = regs if width(f) == 2 else regs[:1]
        elif len(regs) < width(f):
            return "—"
        raw = number(regs, f)
        names = self.value_names.get(i)
        if names and raw is not None and float(raw).is_integer() and str(int(raw)) in names:
            return names[str(int(raw))]
        if raw is not None and i in self.scaling:
            return f"{self.cell_number(i):.6g}"
        return decode(regs, f)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_status()

    def _rebuild(self):
        t = self.table
        t.blockSignals(True)
        n, R = self.defn["quantity"], self.rows_per_col()
        groups = (n + R - 1) // R
        t.clear()
        t.setColumnCount(groups * 3); t.setRowCount(min(n, R))
        labels = []
        for g in range(groups):
            labels += ["Address", "Name", self._addr_label(g * R)]   # value column titled with its first address
        t.setHorizontalHeaderLabels(labels)
        t.setVerticalHeaderLabels([str(r) for r in range(min(n, R))])
        hide_names = self.defn.get("hide_names", False)
        for g in range(groups):
            t.setColumnHidden(g * 3, True)          # address shown in header + row number
            t.setColumnHidden(g * 3 + 1, hide_names)
            t.setColumnWidth(g * 3 + 1, 120); t.setColumnWidth(g * 3 + 2, 110)
        for c in range(t.columnCount()):
            t.horizontalHeaderItem(c).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        for i in range(n):
            r, c = self.cell_pos(i)
            a = QTableWidgetItem(self._addr_label(i)); a.setFlags(Qt.ItemIsEnabled)
            nm = QTableWidgetItem(self.names.get(str(self.defn["address"] + i), ""))
            v = QTableWidgetItem("—"); v.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            v.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t.setItem(r, c, a); t.setItem(r, c + 1, nm); t.setItem(r, c + 2, v)
        t.blockSignals(False)
        self.fmt_box.setEnabled(not self.is_bits())
        self._render()

    def _render(self):
        self._lay = self._layout()
        self.table.blockSignals(True)
        in_cell = self.defn.get("addr_in_cell", False)
        for i in range(self.defn["quantity"]):
            r, c = self.cell_pos(i)
            item = self.table.item(r, c + 2)
            if item is None:
                continue
            txt = self.value_text(i)
            item.setText(f"{self._addr_label(i)} = {txt}" if in_cell and txt else txt)
            fg, bg = (self.cell_colors.get(i) or [None, None])
            item.setForeground(QColor(fg) if fg else self.table.palette().text())
            item.setBackground(QColor(bg) if bg else QColor(0, 0, 0, 0))
        self.table.blockSignals(False)
        self._update_status()

    def rows_data(self) -> list[tuple[str, str, str]]:
        """(address, name, value) for every value, in address order."""
        out = []
        for i in range(self.defn["quantity"]):
            r, c = self.cell_pos(i)
            out.append((self._addr_label(i), self.table.item(r, c + 1).text(), self.value_text(i)))
        return out

    def _update_status(self, error: str | None = None):
        d = self.defn
        self.counters.setText(f"Tx = {self.tx}:  Err = {self.err}:  ID = {d['slave']}:  "
                              f"F = {d['fc']:02d}:  SR = {d['scan_ms']} ms")
        if error:
            state, kind = error, "bad"
        elif self.paused:
            state, kind = "Read/Write disabled", "idle"
        elif not self.conn.connected:
            state, kind = "No connection", "bad"
        else:
            state, kind = "", "good"
        self.status.setText(state)
        self.status.setVisible(bool(state))
        self.status.setToolTip(state)
        _set_state(self.status, kind)
        if self.parentWidget():
            self.parentWidget().setWindowTitle(self.title())

    # -- polling
    def poll(self, force: bool = False):
        if self.busy or (self.paused and not force) or not self.conn.connected:
            if not self.conn.connected:
                self._update_status()
            return
        self.busy = True
        self.tx += 1
        d = dict(self.defn)
        enron = self.enron_active()

        def job():
            try:
                return self.conn.read(d["slave"], d["fc"], d["address"], d["quantity"], enron=enron), None
            except ModbusError as e:
                return None, str(e)

        fut = _pool.submit(job)
        fut.add_done_callback(lambda f: self.bridge.done.emit(*f.result()))

    def log_headers(self) -> list[str]:
        return [f"{a} {n}".strip() for a, n, _ in self.rows_data()]

    def _write_logs(self):
        vals = [v for _, _, v in self.rows_data()]
        for lg in (self.excel_log, self.text_log):
            if lg is not None:
                lg.write(vals)

    def stop_logs(self):
        for attr in ("excel_log", "text_log"):
            lg = getattr(self, attr)
            if lg is not None:
                lg.close(); setattr(self, attr, None)

    def reset_counters(self):
        self.tx = self.err = 0
        self._update_status()

    def closeEvent(self, e):
        self.stop_logs()
        for c in self.sims.values():
            c["timer"].stop()
        super().closeEvent(e)

    def _on_result(self, values, error):
        self.busy = False
        if error:
            self.err += 1
            if self.defn.get("disable_on_error"):
                self.paused = True
                error = f"{error} — disabled"
            self._update_status(error)
            return
        self.values = values
        self._render()
        self._write_logs()
        self.updated.emit()

    def apply_definition(self, d: dict):
        self.defn.update(d)
        self.values = []
        self.timer.start(self.defn["scan_ms"])
        self._rebuild()
        QTimer.singleShot(0, self.poll)   # show new values right away

    def _set_format(self, fmt: str):
        self.fmt = fmt
        self.cell_fmt.clear()
        self._render()

    def _name_changed(self, item: QTableWidgetItem):
        if item.column() % 3 == 1:
            i = self.index_at(item.row(), item.column())
            if i is not None:
                self.names[str(self.defn["address"] + i)] = item.text()

    # -- writing
    def _edit_cell(self, row: int, col: int):
        if col % 3 != 2:
            return
        i = self.index_at(row, col)
        if i is None:
            return
        row = i  # from here on 'row' is the value index
        fc = self.defn["fc"]
        if fc in (2, 4):
            QMessageBox.information(self, APP, "Discrete inputs and input registers are read-only.")
            return
        addr = self.defn["address"] + row
        slave = self.defn["slave"]
        try:
            if fc == 1:
                cur = self.values[row] if row < len(self.values) else 0
                choice, ok = QInputDialog.getItem(self, "Write single coil (FC05)",
                                                  f"Coil {addr}:", ["ON", "OFF"], 0 if not cur else 1, False)
                if ok:
                    self.conn.write_coil(slave, addr, choice == "ON")
            else:
                f, start = self._lay.get(row, (self.fmt, row))
                cur = self.cell_number(start)
                cur = self.value_text(start) if cur is None else f"{cur:.6g}"
                text, ok = QInputDialog.getText(self, "Write register(s)",
                                                f"Address {self.defn['address'] + start}  ({f}):", text=cur)
                if ok:
                    regs = self._encode_cell(start, text)
                    a = self.defn["address"] + start
                    if len(regs) == 1:
                        self.conn.write_register(slave, a, regs[0])   # FC06
                    else:
                        self.conn.write_registers(slave, a, regs)      # FC16
        except (ValueError, ModbusError) as e:
            QMessageBox.warning(self, APP, f"Write failed: {e}")
        self.poll(force=True)

    # -- persistence
    def to_dict(self) -> dict:
        s = lambda d: {str(k): v for k, v in d.items()}  # noqa: E731
        return {**self.defn, "format": self.fmt, "names": self.names, "cell_formats": s(self.cell_fmt),
                "cell_colors": s(self.cell_colors), "scaling": s(self.scaling),
                "value_names": s(self.value_names), "font": self.table_font}

    # -- per-cell editing helpers
    def _encode_cell(self, i: int, text: str) -> list[int]:
        f = self.fmt_of(i)
        sc = self.scaling.get(i)
        t = text.strip()
        names = {v.lower(): k for k, v in self.value_names.get(i, {}).items()}
        if t.lower() in names:
            t = names[t.lower()]
        if sc and FORMATS[f][1] not in ("hex", "bin", "binl", "ascii"):
            x1, y1, x2, y2 = sc
            raw = x1 + (float(t) - y1) * (x2 - x1) / (y2 - y1)
            t = repr(raw) if FORMATS[f][1] in ("f32", "f64") else str(round(raw))
        return encode(t, f)

    def write_cell(self, i: int, text: str):
        """Write one cell's value to the device (used by paste and simulation)."""
        a, slave = self.defn["address"] + i, self.defn["slave"]
        if self.defn["fc"] == 1:
            self.conn.write_coil(slave, a, str(text).strip().upper() in ("1", "ON", "TRUE"))
            return
        regs = self._encode_cell(i, text)
        if len(regs) == 1:
            self.conn.write_register(slave, a, regs[0])
        else:
            self.conn.write_registers(slave, a, regs)

    def selected_indices(self) -> list[int]:
        out = set()
        for it in self.table.selectedItems():
            if it.column() % 3 in (1, 2):
                i = self.index_at(it.row(), it.column())
                if i is not None:
                    out.add(i)
        if not out and self.table.currentItem() is not None:
            i = self.index_at(self.table.currentRow(), self.table.currentColumn())
            if i is not None:
                out.add(i)
        return sorted(out)

    def apply_format(self, fmt: str, idxs: list[int] | None = None):
        idxs = idxs if idxs is not None else self.selected_indices()
        if not idxs or self.is_bits():
            return
        if len(idxs) >= self.defn["quantity"]:
            self._set_format(fmt); self.fmt_box.blockSignals(True)
            self.fmt_box.setCurrentText(fmt); self.fmt_box.blockSignals(False)
            return
        for i in idxs:
            self.cell_fmt[i] = fmt
            for k in range(i + 1, i + width(fmt)):
                if k not in idxs:
                    self.cell_fmt.pop(k, None)
        self._render()

    # -- right-click menu
    def _build_cell_actions(self):
        def act(text, slot, key=None):
            a = QAction(text, self); a.triggered.connect(slot)
            if key:
                a.setShortcut(QKeySequence(key)); a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
                self.addAction(a)
            return a
        self.fmt_actions = {}
        for e in FORMAT_MENU:
            if e and e[1]:
                self.fmt_actions[e[2]] = act(e[0], lambda _=False, f=e[2]: self.apply_format(f), e[1])
        self.a_cut = act("Cut", self.cut, "Ctrl+X")
        self.a_copy = act("Copy", self.copy, "Ctrl+C")
        self.a_paste = act("Paste", self.paste, "Ctrl+V")
        self.a_all = act("Select All", self.table.selectAll, "Ctrl+A")
        self.a_colors = act("Colors...", self.edit_colors, "Alt+Shift+C")
        self.a_font = act("Font...", self.edit_font, "Alt+Shift+F")
        self.a_scaling = act("Scaling...", self.edit_scaling, "Ctrl+Shift+S")
        self.a_vnames = act("Value Names...", self.edit_value_names, "Ctrl+Shift+V")
        self.a_wsim = act("Write Simulation...", self.edit_write_sim, "Ctrl+Shift+W")

    def build_format_menu(self, menu):
        from PySide6.QtGui import QActionGroup
        cur = self.fmt_of(self.selected_indices()[0]) if self.selected_indices() else self.fmt
        grp = QActionGroup(menu)
        for e in FORMAT_MENU:
            if e is None:
                menu.addSeparator(); continue
            label, key, target = e
            if isinstance(target, list):
                sub = menu.addMenu(label)
                for sl, f in target:
                    a = sub.addAction(sl); a.setCheckable(True); a.setChecked(f == cur); grp.addAction(a)
                    a.triggered.connect(lambda _=False, f=f: self.apply_format(f))
                if any(f == cur for _, f in target):
                    sub.menuAction().setCheckable(True); sub.menuAction().setChecked(True)
            else:
                a = self.fmt_actions[target]; a.setCheckable(True); a.setChecked(target == cur)
                grp.addAction(a); menu.addAction(a)
        for a in menu.actions():
            a.setEnabled(not self.is_bits())

    def _context_menu(self, pos):
        from PySide6.QtWidgets import QMenu
        it = self.table.itemAt(pos)
        if it is not None and not it.isSelected():
            self.table.setCurrentItem(it)
        m = QMenu(self); m.setSeparatorsCollapsible(False)
        fm = m.addMenu("Format"); self.build_format_menu(fm)
        m.addSeparator()
        mw = self.window()
        if hasattr(mw, "a_def"):
            m.addAction(mw.a_def)
        m.addSeparator()
        for a in (self.a_cut, self.a_copy, self.a_paste, self.a_all):
            m.addAction(a)
        m.addSeparator()
        for a in (self.a_colors, self.a_font, self.a_scaling, self.a_vnames, self.a_wsim):
            m.addAction(a)
        self.a_wsim.setEnabled(self.defn["fc"] in (1, 3))
        m.addSeparator()
        ch = m.addMenu("Link to Chart")
        if hasattr(mw, "fill_chart_menu"):
            mw.fill_chart_menu(ch, self)
        m.exec(self.table.viewport().mapToGlobal(pos))
        m.deleteLater()

    # -- clipboard
    def _selection_grid(self) -> list[list[QTableWidgetItem]]:
        items = [i for i in self.table.selectedItems() if not self.table.isColumnHidden(i.column())]
        if not items:
            return []
        rows = sorted({i.row() for i in items}); cols = sorted({i.column() for i in items})
        sel = {(i.row(), i.column()) for i in items}
        return [[self.table.item(r, c) if (r, c) in sel else None for c in cols] for r in rows]

    def copy(self):
        grid = self._selection_grid()
        QApplication.clipboard().setText("\n".join("\t".join(i.text() if i else "" for i in row) for row in grid))

    def cut(self):
        self.copy()
        for it in self.table.selectedItems():
            if it.column() % 3 == 1:
                it.setText("")                          # names can be cut; values come from the device

    def paste(self):
        text = QApplication.clipboard().text().rstrip("\n")
        if not text:
            return
        r0, c0 = self.table.currentRow(), self.table.currentColumn()
        if r0 < 0:
            return
        writes = []
        for dr, line in enumerate(text.split("\n")):
            c = c0
            for cell in line.rstrip("\r").split("\t"):
                while c < self.table.columnCount() and self.table.isColumnHidden(c):
                    c += 1
                r = r0 + dr
                if r < self.table.rowCount() and c < self.table.columnCount():
                    i = self.index_at(r, c)
                    if i is not None and c % 3 == 1:
                        self.table.item(r, c).setText(cell)
                    elif i is not None and c % 3 == 2 and cell.strip():
                        writes.append((i, cell))
                c += 1
        if not writes:
            return
        if self.defn["fc"] in (2, 4):
            QMessageBox.information(self, APP, "Discrete inputs and input registers are read-only."); return
        if QMessageBox.question(self, APP, f"Write {len(writes)} value(s) to slave {self.defn['slave']}?") \
                != QMessageBox.Yes:
            return
        try:
            for i, v in writes:
                self.write_cell(i, v)
        except (ValueError, ModbusError) as e:
            QMessageBox.warning(self, APP, f"Write failed: {e}")
        self.poll(force=True)

    # -- cell settings
    def edit_colors(self):
        from .cell_dialogs import ColorsDialog
        idxs = self.selected_indices()
        if not idxs:
            return
        fg, bg = self.cell_colors.get(idxs[0]) or [None, None]
        d = ColorsDialog(fg, bg, self)
        if d.exec():
            for i in idxs:
                if d.fg or d.bg:
                    self.cell_colors[i] = [d.fg, d.bg]
                else:
                    self.cell_colors.pop(i, None)
            self._render()

    def edit_font(self):
        from PySide6.QtWidgets import QFontDialog
        ok, f = QFontDialog.getFont(self.table.font(), self, "Font")
        if isinstance(ok, QFont):                    # PySide returns (font, ok) or (ok, font) by version
            ok, f = f, ok
        if ok:
            self.table.setFont(f); self.table_font = f.toString()
            self.table.verticalHeader().setDefaultSectionSize(max(22, f.pointSize() * 2 + 6))

    def edit_scaling(self):
        from .cell_dialogs import ScalingDialog
        idxs = self.selected_indices()
        if not idxs:
            return
        d = ScalingDialog(self.scaling.get(idxs[0]), self)
        if d.exec():
            v = d.result_value()
            for i in idxs:
                if v:
                    self.scaling[i] = v
                else:
                    self.scaling.pop(i, None)
            self._render()

    def edit_value_names(self):
        from .cell_dialogs import ValueNamesDialog
        idxs = self.selected_indices()
        if not idxs:
            return
        d = ValueNamesDialog(self.value_names.get(idxs[0]), self)
        if d.exec():
            v = d.result_value()
            for i in idxs:
                if v:
                    self.value_names[i] = v
                else:
                    self.value_names.pop(i, None)
            self._render()

    def edit_write_sim(self):
        from .cell_dialogs import WriteSimDialog
        idxs = self.selected_indices()
        if not idxs or self.defn["fc"] not in (1, 3):
            return
        cur = self.sims.get(idxs[0])
        d = WriteSimDialog(cur, any(i in self.sims for i in idxs), self)
        if not d.exec():
            return
        for i in idxs:
            old = self.sims.pop(i, None)
            if old:
                old["timer"].stop(); old["timer"].deleteLater()
            if d.stop:
                continue
            cfg = d.result_value(); cfg["value"] = cfg["min"]; cfg["t"] = 0
            t = QTimer(self); t.timeout.connect(lambda i=i: self._sim_tick(i)); t.start(cfg["ms"])
            cfg["timer"] = t; self.sims[i] = cfg
        self._update_status()

    def _sim_tick(self, i: int):
        import math, random
        c = self.sims.get(i)
        if not c or not self.conn.connected:
            return
        lo, hi, mode = c["min"], c["max"], c["mode"]
        if mode == "Increment":
            v = c["value"] + c["step"]; v = lo if v > hi else v
        elif mode == "Decrement":
            v = c["value"] - c["step"]; v = hi if v < lo else v
        elif mode == "Random":
            v = random.uniform(lo, hi)
        elif mode == "Sine":
            c["t"] += 1
            period = max(2, round((hi - lo) / (c["step"] or 1)) or 20)
            v = lo + (hi - lo) * (1 + math.sin(2 * math.pi * c["t"] / period)) / 2
        else:
            v = hi if c["value"] == lo else lo
        c["value"] = v
        f = self.fmt_of(i)
        text = f"{v:.6g}" if FORMATS[f][1] in ("f32", "f64") or i in self.scaling else str(round(v))

        def job():
            try:
                self.write_cell(i, text)
            except (ValueError, ModbusError):
                pass
        _pool.submit(job)

    def export_csv(self, path: str):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["timestamp", "address", "name", "raw", "value"])
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            for i, (addr, name, val) in enumerate(self.rows_data()):
                raw = self.values[i] if i < len(self.values) else ""
                w.writerow([ts, addr, name, raw, val])


# ------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    traffic = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP} {__version__}  —  {COMPANY}")
        self.resize(1100, 720)
        self.conn = Connection()
        self.conn.on_traffic = lambda d, t: self.traffic.emit(d, t)
        self.count = 0

        self.mdi = QMdiArea(); self.mdi.setViewMode(QMdiArea.SubWindowView)
        from PySide6.QtCore import QSettings
        from PySide6.QtGui import QBrush
        _k = DARK_COLORS if QSettings(APP, APP).value("theme", "Light") == "Dark" else LIGHT_COLORS
        self.mdi.setBackground(QBrush(QColor(_k["desk"])))
        self.setCentralWidget(self.mdi)

        # traffic monitor dock
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(5000)
        self.log.setFont(QFont("Consolas, Menlo, DejaVu Sans Mono", 9))
        self.log_on = True
        dock = QDockWidget("Communication", self); dock.setWidget(self.log); dock.setObjectName("traffic")
        self.traffic_dock = dock
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)
        dock.hide()          # opened from View → Traffic monitor or the toolbar
        self.traffic.connect(self._append_traffic)

        self.conn_label = QLabel("Disconnected")
        self.stats_label = QLabel("")
        self.statusBar().addWidget(self.conn_label, 1)
        self.statusBar().addPermanentWidget(self.stats_label)
        credit = QLabel(f"  {COPYRIGHT}  ·  {DEVELOPER}  "); credit.setObjectName("credit")
        self.statusBar().addPermanentWidget(credit)
        self._build_actions(dock)

        self.stat_timer = QTimer(self); self.stat_timer.timeout.connect(self._refresh_stats); self.stat_timer.start(500)
        self.new_poll()
        self._update_conn_actions()
        QTimer.singleShot(0, self.startup_auto_connect)

    # -- menus / toolbar
    def _act(self, text, slot, shortcut=None, tip=None):
        a = QAction(text, self); a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setStatusTip(tip)
        return a

    def _build_actions(self, dock):
        A = self._act
        self.a_new = A("New", lambda: self.new_poll(), "Ctrl+N")
        self.a_open = A("Open...", self.open_poll, "Ctrl+O")
        self.a_close = A("Close", self.close_active)
        self.a_save = A("Save", self.save_poll, "Ctrl+S")
        self.a_save_as = A("Save As...", self.save_poll_as)
        self.a_csv = A("Export to CSV...", self.export_csv)
        self.a_sim = A("Export to Simulator...", self.export_sim,
                       tip="Save current values so tools/modbus_sim.py can serve them")
        self.a_ws_open = A("Open Workspace...", self.open_project)
        self.a_ws_save = A("Save Workspace...", self.save_project)
        self.a_print = A("Print...", self.print_doc, "Ctrl+P")
        self.a_preview = A("Print Preview", self.print_preview)
        self.a_page = A("Print Setup...", self.page_setup)
        self.a_quit = A("Exit", self.close)
        self.a_connect = A("Connect...", self.connect_dialog, "F3")
        self.a_disconnect = A("Disconnect", self.disconnect, "F4")
        self.a_quick = A("Quick Connect", self.quick_connect, "F5")
        self.a_auto_on = A("Enable", lambda: self.set_auto_connect(True))
        self.a_auto_off = A("Disable", lambda: self.set_auto_connect(False))
        self.a_def = A("Read/Write Definition...", self.edit_definition, "F8")
        self.a_once = A("Read/Write Once", self.read_once, "F6")
        self.a_pause = A("Read/Write Disabled", self.toggle_pause, "Shift+F6")
        self.a_pause.setCheckable(True)
        self.a_slave_all = A("Set Slave ID for all...", self.set_slave_all, "Shift+F8")
        self.a_rate_all = A("Set Scan Rate for all...", self.set_rate_all, "Ctrl+F8")
        self.a_xl = A("Excel Log...", self.start_excel_log, "Alt+X")
        self.a_xl_off = A("Excel Logging Off", self.stop_excel_log, "Alt+Q")
        self.a_tlog = A("Log...", self.start_text_log, "Alt+L")
        self.a_tlog_off = A("Logging Off", self.stop_text_log, "Alt+O")
        self.a_reset = A("Reset Counters", self.reset_counters, "F12")
        self.a_reset_all = A("Reset All Counters", self.reset_all_counters, "Shift+F12")
        self.a_default = A("Use as Default", self.use_as_default)
        self.a_clear = A("Clear traffic log", self.log.clear)
        self.a_tile = A("Tile windows", self.mdi.tileSubWindows)
        self.a_cascade = A("Cascade windows", self.mdi.cascadeSubWindows)
        self.a_about = A(f"About {APP}", self.about)
        self.a_bacnet = A("New BACnet connection…", self.new_bacnet, "Ctrl+B",
                          "Discover and read BACnet/IP or MS/TP devices")
        self.a_tabs = A("Show windows as tabs", self.toggle_tabs, "Ctrl+T")
        self.a_tabs.setCheckable(True)
        self.a_monitor = dock.toggleViewAction(); self.a_monitor.setText("Traffic monitor")

        from .functions import FUNCTION_INFO, FUNCTION_LABEL, FUNCTION_SHORTCUT
        self.fc_actions = {}
        for fc, name in FUNCTION_INFO.items():
            act = QAction(f"{FUNCTION_LABEL[fc]}: {name}...", self)
            act.triggered.connect(lambda _=False, c=fc: self.function_dialog(c))
            if fc in FUNCTION_SHORTCUT:
                act.setShortcut(QKeySequence(FUNCTION_SHORTCUT[fc]))
            act.setIconText(FUNCTION_LABEL[fc] if fc != 43 else "43"); act.setToolTip(f"FC{FUNCTION_LABEL[fc]}  {name}")
            self.fc_actions[fc] = act
        self.a_test = A("Test Center...", self.test_center, "Alt+T")
        self.a_addr_scan = A("Address Scan...", self.address_scan, "Alt+A")
        self.a_slave_scan = A("Slave Scan...", self.slave_scan)
        self.a_strings = A("Strings...", self.show_strings, "Alt+Shift+T")
        self.a_comm = A("Communication...", self.show_communication)
        self.a_rtchart = A("Real Time Charting...", lambda: self.link_to_chart(self.active(), None) if self.active() else None, "Alt+R")
        self.a_errcount = A("Error Counters...", self.show_error_counters, "F11")
        self.a_statusbar = A("Status Bar", lambda on: self.statusBar().setVisible(on)); self.a_statusbar.setCheckable(True)
        self.a_statusbar.setChecked(True)
        self.a_ontop = A("Always On Top", self.set_on_top); self.a_ontop.setCheckable(True)
        self.a_arrange = A("Arrange Icons", self.arrange_icons)
        self.a_resize = A("Resize Window", lambda: self.resize_sub(self.mdi.activeSubWindow()))
        self.a_resize_all = A("Resize all Windows", lambda: [self.resize_sub(x) for x in self.mdi.subWindowList()])
        self.a_tile.setText("Tile"); self.a_cascade.setText("Cascade")
        self.a_labels = A("Show toolbar labels", self.toggle_labels)
        self.a_labels.setCheckable(True)

        m = self.menuBar()
        self.file_menu = m.addMenu("&File")
        self.file_menu.aboutToShow.connect(self._fill_recent)
        self._fill_recent()
        c = m.addMenu("&Connection"); c.setSeparatorsCollapsible(False)
        c.addAction(self.a_connect); c.addAction(self.a_disconnect); c.addSeparator()
        auto = c.addMenu("Auto Connect"); auto.addAction(self.a_auto_on); auto.addAction(self.a_auto_off)
        c.addAction(self.a_quick)
        c.aboutToShow.connect(self._update_conn_actions)
        s = m.addMenu("&Setup"); s.setSeparatorsCollapsible(False)
        for group in ((self.a_def, self.a_once, self.a_pause, self.a_slave_all, self.a_rate_all),
                      (self.a_xl, self.a_xl_off), (self.a_tlog, self.a_tlog_off),
                      (self.a_reset, self.a_reset_all)):
            for a in group:
                s.addAction(a)
            s.addSeparator()
        s.addAction(self.a_default)
        s.aboutToShow.connect(self._update_setup_actions)
        fn = m.addMenu("F&unctions"); fn.setSeparatorsCollapsible(False)
        for act in self.fc_actions.values():
            fn.addAction(act)
        fn.addSeparator()
        for act in (self.a_test, self.a_addr_scan, self.a_slave_scan):
            fn.addAction(act)
        self.display_menu = m.addMenu("&Display")
        self.display_menu.aboutToShow.connect(self._fill_display_menu)
        b = m.addMenu("&BACnet"); b.addAction(self.a_bacnet)
        v = m.addMenu("&View")
        self.view_menu = v
        w = m.addMenu("&Window"); self.window_menu = w
        w.aboutToShow.connect(self._fill_window_menu)
        h = m.addMenu("&Help"); h.addAction(self.a_about)

        from . import icons as I
        for a, ic, short in ((self.a_new, "new", "New"), (self.a_open, "open", "Open"),
                             (self.a_save, "save", "Save"), (self.a_csv, "csv", "Export"),
                             (self.a_connect, "connect", "Connect"), (self.a_disconnect, "disconnect", "Disconnect"),
                             (self.a_def, "setup", "Setup"), (self.a_once, "read", "Read once"),
                             (self.a_pause, "pause", "Disable"), (self.a_bacnet, "bacnet", "BACnet"),
                             (self.a_tile, "tile", "Tile"), (self.a_tabs, "tabs", "Tabs"),
                             (self.a_monitor, "monitor", "Monitor"), (self.a_about, "help", "About")):
            a.setIcon(I.icon(ic)); a.setIconText(short)
            tip = a.text().replace("…", "")
            if a.shortcut().toString():
                tip += f"  ({a.shortcut().toString()})"
            a.setToolTip(tip)

        # compact single-row toolbar: small icons, function-code quick buttons
        from PySide6.QtWidgets import QToolButton
        self.tb = tb = self.addToolBar("Main"); tb.setObjectName("main"); tb.setMovable(False)
        tb.setIconSize(QSize(18, 18)); tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        layout = ((self.a_new, self.a_open, self.a_save, self.a_csv),
                  (self.a_connect, self.a_disconnect),
                  (self.a_def, self.a_once, self.a_pause),
                  tuple(self.fc_actions[c] for c in (5, 6, 15, 16, 17, 22, 23)),
                  (self.a_bacnet,),
                  (self.a_tile, self.a_tabs, self.a_monitor),
                  (self.a_about,))
        for i, acts in enumerate(layout):
            if i:
                tb.addSeparator()
            for a in acts:
                if a.icon().isNull():  # function codes: bold numeric buttons
                    btn = QToolButton(); btn.setDefaultAction(a); btn.setObjectName("fcButton")
                    btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
                    tb.addWidget(btn)
                else:
                    tb.addAction(a)
        self.a_toolbar = tb.toggleViewAction(); self.a_toolbar.setText("Toolbar")
        for a in (self.a_toolbar, self.a_statusbar, self.a_ontop):
            self.view_menu.addAction(a)
        labels = QSettings(APP, APP).value("toolbarLabels", "false") == "true"
        self.a_labels.setChecked(labels); self.toggle_labels(labels)

    def toggle_labels(self, on: bool):
        from PySide6.QtCore import QSettings
        self.tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if on else Qt.ToolButtonIconOnly)
        self.tb.setIconSize(QSize(22, 22) if on else QSize(18, 18))
        QSettings(APP, APP).setValue("toolbarLabels", "true" if on else "false")

    def function_dialog(self, fc: int):
        from .functions import FunctionDialog
        w = self.active()
        slave, addr = (w.defn["slave"], w.defn["address"]) if w else (1, 0)
        FunctionDialog(self.conn, fc, slave, addr, self).exec()
        for p in self.polls():
            p.poll(force=True)

    def test_center(self):
        from .tools_ui import TestCenter
        TestCenter(self.conn, self).exec()

    def address_scan(self):
        from .tools_ui import AddressScan
        w = self.active()
        AddressScan(self.conn, w.defn["slave"] if w else 1, self).exec()

    def slave_scan(self):
        from .tools_ui import SlaveScan
        SlaveScan(self.conn, self).exec()

    def _fill_display_menu(self):
        menu = self.display_menu; menu.clear(); menu.setSeparatorsCollapsible(False)
        w = self.active()
        if w:
            w.build_format_menu(menu)
        menu.addSeparator(); menu.addAction(self.a_strings)
        menu.addSeparator(); menu.addAction(self.a_comm)
        menu.addSeparator(); menu.addAction(self.a_rtchart)
        ch = menu.addMenu("Link to Chart")
        if w:
            self.fill_chart_menu(ch, w)
        menu.addSeparator()
        if w:
            for a in (w.a_colors, w.a_font, w.a_scaling, w.a_vnames, w.a_wsim):
                menu.addAction(a)
            w.a_wsim.setEnabled(w.defn["fc"] in (1, 3))
        menu.addSeparator(); menu.addAction(self.a_errcount)
        for a in (self.a_strings, self.a_rtchart):
            a.setEnabled(w is not None)
        ch.setEnabled(w is not None)

    def fill_chart_menu(self, ch, poll):
        new = ch.addAction("New Chart"); new.triggered.connect(lambda: self.link_to_chart(poll, None))
        charts = self.charts()
        if charts:
            ch.addSeparator()
        for c in charts:
            a = ch.addAction(c.title()); a.triggered.connect(lambda _=False, c=c: self.link_to_chart(poll, c))

    def show_strings(self):
        from .cell_dialogs import StringsDialog
        w = self.active()
        if w and not w.is_bits():
            StringsDialog(w, w.selected_indices() if len(w.selected_indices()) > 1 else [], self).show()

    def show_communication(self):
        self.traffic_dock.show(); self.traffic_dock.raise_()

    def show_error_counters(self):
        from .cell_dialogs import ErrorCountersDialog
        ErrorCountersDialog(self.conn, self).show()

    def set_on_top(self, on: bool):
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on); self.show()

    # -- Window menu
    def _fill_window_menu(self):
        m = self.window_menu; m.clear(); m.setSeparatorsCollapsible(False)
        for a in (self.a_cascade, self.a_tile, self.a_arrange, self.a_resize, self.a_resize_all):
            m.addAction(a)
        subs = self.mdi.subWindowList()
        if subs:
            m.addSeparator()
        active = self.mdi.activeSubWindow()
        for n, sub in enumerate(subs, 1):
            a = m.addAction(f"&{n} {sub.windowTitle()}"); a.setCheckable(True); a.setChecked(sub is active)
            a.triggered.connect(lambda _=False, x=sub: (x.showNormal() if x.isMinimized() else None,
                                                         self.mdi.setActiveSubWindow(x)))

    def arrange_icons(self):
        x, h = 0, self.mdi.viewport().height()
        for sub in self.mdi.subWindowList():
            if sub.isMinimized():
                sub.move(x, h - sub.height()); x += sub.width()

    def resize_sub(self, sub):
        """Shrink or grow a window to fit its table."""
        if sub is None or sub.isMinimized():
            return
        w = sub.widget()
        if sub.isMaximized():
            sub.showNormal()
        t = getattr(w, "table", None)
        if t is None:
            return
        width = t.verticalHeader().width() + sum(t.columnWidth(c) for c in range(t.columnCount())
                                                 if not t.isColumnHidden(c)) + 2 * t.frameWidth() + 4
        height = t.horizontalHeader().height() + sum(t.rowHeight(r) for r in range(t.rowCount())) + 2 * t.frameWidth() + 4
        extra_w = sub.width() - w.width(); extra_h = sub.height() - w.height() + (w.height() - t.height())
        vp = self.mdi.viewport().size()
        sub.resize(min(vp.width(), max(220, width + extra_w)), min(vp.height(), height + extra_h))

    # -- charts
    def charts(self):
        from .chart import ChartWindow
        return [s.widget() for s in self.mdi.subWindowList() if isinstance(s.widget(), ChartWindow)]

    def link_to_chart(self, poll, chart=None):
        from .chart import ChartWindow
        if chart is None:
            chart = ChartWindow(len(self.charts()) + 1)
            self._add_sub(chart, (520, 340))
        for i in poll.selected_indices():
            chart.link(poll, i)
        chart.sample()

    def toggle_tabs(self, on: bool):
        if on:
            self.mdi.setViewMode(QMdiArea.TabbedView)
            self.mdi.setTabsMovable(True); self.mdi.setTabsClosable(True); self.mdi.setDocumentMode(True)
        else:
            self.mdi.setViewMode(QMdiArea.SubWindowView)
            self.mdi.tileSubWindows()

    def _add_sub(self, w, size):
        from .icons import doc_icon
        sub = self.mdi.addSubWindow(w)
        sub.setWindowIcon(doc_icon())
        sub.setWindowTitle(w.title()); sub.resize(*size); sub.show()
        return sub

    # -- polls
    def new_poll(self, defn: dict | None = None):
        self.count += 1
        w = PollWindow(self.conn, self.count, dict(defn) if defn else None)
        self._add_sub(w, (480, 360))
        w._update_status()
        return w

    def active(self) -> PollWindow | None:
        sub = self.mdi.activeSubWindow()
        if sub and isinstance(sub.widget(), PollWindow):
            return sub.widget()
        polls = self.polls()
        return polls[0] if polls else None

    def polls(self) -> list[PollWindow]:
        return [s.widget() for s in self.mdi.subWindowList() if isinstance(s.widget(), PollWindow)]

    def new_bacnet(self):
        from .bacnet_ui import BACnetConnectDialog, BACnetWindow
        dlg = BACnetConnectDialog(self)
        if not dlg.exec():
            return
        try:
            client, desc = dlg.make_client(lambda d, t: self.traffic.emit(d, "BACnet " + t))
        except Exception as e:
            QMessageBox.critical(self, APP, f"Could not open BACnet connection:\n{e}")
            return
        self.bac_count = getattr(self, "bac_count", 0) + 1
        w = BACnetWindow(client, desc, self.bac_count)
        sub = self._add_sub(w, (980, 520))
        sub.setAttribute(Qt.WA_DeleteOnClose)

    def edit_definition(self):
        w = self.active()
        if not w:
            return
        DefinitionDialog(w, self).exec()
        self._update_setup_actions()

    def toggle_pause(self):
        w = self.active()
        if w:
            w.paused = not w.paused; w._update_status()
        self._update_setup_actions()

    def _update_setup_actions(self):
        w = self.active()
        has = w is not None
        paused = bool(w and w.paused)
        self.a_pause.setChecked(paused)
        self.a_once.setEnabled(has and paused)
        for a in (self.a_def, self.a_pause, self.a_reset, self.a_default, self.a_xl, self.a_tlog):
            a.setEnabled(has)
        self.a_xl_off.setEnabled(bool(w and w.excel_log))
        self.a_tlog_off.setEnabled(bool(w and w.text_log))

    def set_slave_all(self):
        polls = self.polls()
        if not polls:
            return
        v, ok = QInputDialog.getInt(self, "Set Slave ID for all", "Slave ID:", polls[0].defn["slave"], 0, 255)
        if ok:
            for w in polls:
                w.apply_definition({"slave": v})

    def set_rate_all(self):
        polls = self.polls()
        if not polls:
            return
        v, ok = QInputDialog.getInt(self, "Set Scan Rate for all", "Scan rate [ms]:",
                                    polls[0].defn["scan_ms"], 20, 3_600_000, 100)
        if ok:
            for w in polls:
                w.apply_definition({"scan_ms": v})

    def reset_counters(self):
        w = self.active()
        if w:
            w.reset_counters()

    def reset_all_counters(self):
        for w in self.polls():
            w.reset_counters()
        st = self.conn.stats
        with st.lock:
            st.tx = st.rx = st.errors = 0
            st.by_type.clear()

    def use_as_default(self):
        w = self.active()
        if w:
            d = {k: w.defn[k] for k in ("slave", "fc", "address", "quantity", "scan_ms", "base1")}
            self._settings().setValue("defaultDefinition", json.dumps(d))
            self.statusBar().showMessage("New windows will use this window's definition", 4000)

    def _log_path(self, title: str, default: str, flt: str) -> str:
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._last_dir(), default), flt)
        return path

    def start_excel_log(self):
        from .logging_ import ExcelLogger
        w = self.active()
        if not w:
            return
        path = self._log_path("Excel Log", f"poll{w.number}_log.xlsx", "Excel workbook (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        if w.excel_log:
            w.excel_log.close()
        try:
            w.excel_log = ExcelLogger(path, w.log_headers(), f"Poll {w.number}")
        except Exception as e:
            QMessageBox.critical(self, APP, f"Could not start Excel log:\n{e}"); return
        self.statusBar().showMessage(f"Excel logging to {path}", 5000)

    def stop_excel_log(self):
        w = self.active()
        if w and w.excel_log:
            path, n = w.excel_log.path, w.excel_log.rows
            w.excel_log.close(); w.excel_log = None
            self.statusBar().showMessage(f"Excel log saved: {path} ({n} rows)", 6000)

    def start_text_log(self):
        from .logging_ import TextLogger
        w = self.active()
        if not w:
            return
        path = self._log_path("Log", f"poll{w.number}_log.txt", "Text log (*.txt);;CSV (*.csv)")
        if not path:
            return
        if w.text_log:
            w.text_log.close()
        try:
            w.text_log = TextLogger(path, w.log_headers())
        except OSError as e:
            QMessageBox.critical(self, APP, f"Could not start log:\n{e}"); return
        self.statusBar().showMessage(f"Logging to {path}", 5000)

    def stop_text_log(self):
        w = self.active()
        if w and w.text_log:
            path, n = w.text_log.path, w.text_log.rows
            w.text_log.close(); w.text_log = None
            self.statusBar().showMessage(f"Log saved: {path} ({n} rows)", 6000)

    def read_once(self):
        w = self.active()
        if w:
            w.poll(force=True)

    # -- connection
    def connect_dialog(self):
        dlg = ConnectionDialog(self._last_conn() or self.conn.settings, self)
        if dlg.exec():
            self._open_link(dlg.settings())

    def disconnect(self):
        self.conn.close()
        self.conn_label.setText("Disconnected")
        for w in self.polls():
            w._update_status()
        self._update_conn_actions()

    # -- saved connection, quick connect, auto connect
    def _save_conn(self, s: ConnSettings):
        self._settings().setValue("lastConnection", json.dumps(asdict(s)))

    def _last_conn(self) -> ConnSettings | None:
        raw = self._settings().value("lastConnection", "")
        try:
            return ConnSettings.from_dict(json.loads(raw)) if raw else None
        except (ValueError, TypeError):
            return None

    def _open_link(self, s: ConnSettings, quiet: bool = False) -> bool:
        try:
            self.conn.open(s)
        except Exception as e:
            self.conn_label.setText("Disconnected")
            if not quiet:
                QMessageBox.critical(self, APP, str(e))
            else:
                self.statusBar().showMessage(f"Auto connect failed: {e}", 6000)
            self._update_conn_actions()
            return False
        where = f"{s.host}:{s.port}" if s.mode not in ("RTU", "ASCII") else \
            f"{s.serial_port} {s.baudrate} {s.bytesize}{s.parity}{s.stopbits}"
        self.conn_label.setText(f"Connected — {s.mode}  {where}")
        self._save_conn(s)
        for w in self.polls():
            w.poll()
        self._update_conn_actions()
        return True

    def quick_connect(self):
        """Connect at once with the last used settings (asks for settings if there are none)."""
        s = self._last_conn()
        if s is None:
            return self.connect_dialog()
        self._open_link(s)

    def auto_connect_enabled(self) -> bool:
        return self._settings().value("autoConnect", "false") == "true"

    def set_auto_connect(self, on: bool):
        self._settings().setValue("autoConnect", "true" if on else "false")
        self._update_conn_actions()

    def _update_conn_actions(self):
        on = self.conn.connected
        self.a_disconnect.setEnabled(on)
        auto = self.auto_connect_enabled()
        self.a_auto_on.setEnabled(not auto)
        self.a_auto_off.setEnabled(auto)

    def startup_auto_connect(self):
        if self.auto_connect_enabled():
            s = self._last_conn()
            if s is not None:
                self._open_link(s, quiet=True)

    def _refresh_stats(self):
        st = self.conn.stats
        self.stats_label.setText(f"TX {st.tx}   RX {st.rx}   Errors {st.errors}")

    def _append_traffic(self, direction: str, text: str):
        stamp = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
        self.log.appendPlainText(f"{stamp}  {direction:<3}  {text}")

    # -- poll files (.mlpoll) -----------------------------------------
    POLL_FILTER = "ModLens poll file (*.mlpoll)"
    WS_FILTER = "ModLens workspace (*.mlp)"

    def open_poll(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open poll file", self._last_dir(),
                                              f"{self.POLL_FILTER};;{self.WS_FILTER}")
        if path:
            self.open_path(path)

    def open_path(self, path: str):
        if not os.path.exists(path):
            QMessageBox.warning(self, APP, f"File not found:\n{path}")
            self._forget_recent(path); return
        try:
            if path.lower().endswith(".mlp"):
                self.load_project(path)
            else:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                w = self.new_poll(data.get("poll", data))
                w.path = path; w._update_status()
        except (OSError, ValueError, KeyError, TypeError) as e:
            QMessageBox.critical(self, APP, f"Could not open {os.path.basename(path)}:\n{e}"); return
        self._remember(path)

    def close_active(self):
        sub = self.mdi.activeSubWindow()
        if sub:
            sub.close()

    def save_poll(self):
        w = self.active()
        if not w:
            return
        if not w.path:
            return self.save_poll_as()
        self._write_poll(w, w.path)

    def save_poll_as(self):
        w = self.active()
        if not w:
            return
        default = w.path or os.path.join(self._last_dir(), f"poll{w.number}.mlpoll")
        path, _ = QFileDialog.getSaveFileName(self, "Save poll file", default, self.POLL_FILTER)
        if path:
            if not path.lower().endswith(".mlpoll"):
                path += ".mlpoll"
            self._write_poll(w, path)

    def _write_poll(self, w, path: str):
        data = {"app": APP, "version": __version__, "type": "poll", "poll": w.to_dict()}
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        except OSError as e:
            QMessageBox.critical(self, APP, f"Could not save:\n{e}"); return
        w.path = path; w._update_status()
        self._remember(path)
        self.statusBar().showMessage(f"Saved {path}", 4000)

    # -- recent files ---------------------------------------------------
    def _settings(self):
        from PySide6.QtCore import QSettings
        return QSettings(APP, APP)

    def _recent(self) -> list[str]:
        v = self._settings().value("recent", [])
        return [v] if isinstance(v, str) else list(v or [])

    def _remember(self, path: str):
        path = os.path.abspath(path)
        items = [path] + [p for p in self._recent() if os.path.normcase(p) != os.path.normcase(path)]
        self._settings().setValue("recent", items[:8])
        self._settings().setValue("lastDir", os.path.dirname(path))

    def _forget_recent(self, path: str):
        self._settings().setValue("recent", [p for p in self._recent() if p != path])

    def _last_dir(self) -> str:
        return self._settings().value("lastDir", os.path.expanduser("~"))

    def _fill_recent(self):
        """(Re)build the File menu; recent files are listed inline, or a greyed 'Recent File'."""
        f = self.file_menu
        f.clear()
        for group in ((self.a_new, self.a_open, self.a_close, self.a_save, self.a_save_as),
                      (self.a_csv, self.a_sim),
                      (self.a_ws_open, self.a_ws_save),
                      (self.a_print, self.a_preview, self.a_page)):
            for a in group:
                f.addAction(a)
            f.addSeparator()
        items = self._recent()
        if not items:
            f.addAction("Recent File").setEnabled(False)
        for i, p in enumerate(items, 1):
            a = f.addAction(f"&{i} {p}"); a.setStatusTip(p)
            a.triggered.connect(lambda _=False, path=p: self.open_path(path))
        f.addSeparator()
        f.addAction(self.a_quit)

    # -- printing -------------------------------------------------------
    def _printer(self):
        from PySide6.QtPrintSupport import QPrinter
        if not hasattr(self, "_printer_obj"):
            self._printer_obj = QPrinter(QPrinter.HighResolution)
        return self._printer_obj

    def _print_document(self):
        """Printable report of the active poll window (or all windows)."""
        from html import escape
        from PySide6.QtGui import QTextDocument
        polls = [self.active()] if self.active() else []
        s = self.conn.settings
        link = f"{s.mode} {s.host}:{s.port}" if s.mode not in ("RTU", "ASCII") else \
            f"{s.mode} {s.serial_port} {s.baudrate} {s.bytesize}{s.parity}{s.stopbits}"
        parts = [f"<h2 style='color:#2F7A52;margin:0'>{APP} report</h2>",
                 f"<p style='color:#555;margin:2px 0 10px 0'>{COMPANY} · {time.strftime('%Y-%m-%d %H:%M:%S')}"
                 f" · {escape(link)}</p>"]
        for w in polls:
            d = w.defn
            parts.append(f"<h3 style='margin:12px 0 4px 0'>{escape(w.title())}</h3>"
                         f"<p style='margin:0 0 6px 0'>Slave {d['slave']} · {escape(FUNCTIONS[d['fc']][0])} · "
                         f"start {d['address']} · qty {d['quantity']} · format {escape(w.fmt)} · "
                         f"Tx {w.tx} · Err {w.err}</p>")
            rows = "".join(
                f"<tr><td>{escape(a)}</td><td>{escape(n)}</td><td align='right'>{escape(v)}</td></tr>"
                for a, n, v in w.rows_data())
            parts.append("<table border='1' cellspacing='0' cellpadding='4' width='100%' "
                         "style='border-collapse:collapse;border-color:#ccc'>"
                         "<tr style='background:#EEF2EF'><th align='left'>Address</th><th align='left'>Name</th>"
                         f"<th align='right'>Value</th></tr>{rows}</table>")
        parts.append(f"<p style='color:#888;font-size:8pt;margin-top:14px'>{COPYRIGHT} · {DEVELOPER}</p>")
        doc = QTextDocument(); doc.setHtml("".join(parts))
        return doc

    def print_doc(self):
        from PySide6.QtPrintSupport import QPrintDialog
        if not self.active():
            return
        dlg = QPrintDialog(self._printer(), self)
        if dlg.exec():
            self._print_document().print_(self._printer())

    def print_preview(self):
        from PySide6.QtPrintSupport import QPrintPreviewDialog
        if not self.active():
            return
        dlg = QPrintPreviewDialog(self._printer(), self)
        dlg.setWindowTitle("Print preview"); dlg.resize(900, 760)
        dlg.paintRequested.connect(lambda pr: self._print_document().print_(pr))
        dlg.exec()

    def page_setup(self):
        from PySide6.QtPrintSupport import QPageSetupDialog
        QPageSetupDialog(self._printer(), self).exec()

    # -- export for simulator ---------------------------------------------
    def export_sim(self):
        """Save values of all poll windows as a snapshot the simulator can load."""
        polls = [w for w in self.polls() if w.values]
        if not polls:
            QMessageBox.information(self, APP, "Nothing to export yet: connect and read some values first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export snapshot for simulator",
                                              os.path.join(self._last_dir(), "snapshot.json"), "JSON (*.json)")
        if not path:
            return
        table = {1: "coils", 2: "discrete_inputs", 3: "holding_registers", 4: "input_registers"}
        snap: dict = {"app": APP, "type": "simulator-snapshot", "slaves": {}}
        for w in polls:
            d = w.defn
            area = snap["slaves"].setdefault(str(d["slave"]), {}).setdefault(table[d["fc"]], {})
            for i, v in enumerate(w.values):
                area[str(d["address"] + i)] = int(v)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(snap, fh, indent=2)
        self.statusBar().showMessage(f"Snapshot saved: {path}  —  run: python tools/modbus_sim.py --load \"{path}\"", 8000)

    # -- workspaces (.mlp = all windows + connection) ---------------------
    def save_project(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save workspace", os.path.join(self._last_dir(), "workspace.mlp"),
                                              self.WS_FILTER)
        if not path:
            return
        data = {"app": APP, "version": __version__, "connection": asdict(self.conn.settings),
                "polls": [w.to_dict() for w in self.polls()]}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        self._remember(path)
        self.statusBar().showMessage(f"Saved {path}", 4000)

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open workspace", self._last_dir(), self.WS_FILTER)
        if path:
            self.open_path(path)

    def load_project(self, path: str):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.mdi.closeAllSubWindows()
        self.count = 0
        self.conn.settings = ConnSettings.from_dict(data.get("connection", {}))
        for d in data.get("polls", []):
            self.new_poll(d)
        self.mdi.tileSubWindows()

    def export_csv(self):
        sub = self.mdi.activeSubWindow()
        if sub and hasattr(sub.widget(), "export_csv_dialog"):      # BACnet window
            sub.widget().export_csv_dialog(); return
        w = self.active()
        if not w:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", os.path.join(self._last_dir(), f"poll{w.number}.csv"),
                                              "CSV (*.csv)")
        if path:
            w.export_csv(path)

    def about(self):
        from .icons import logo_pixmap
        dlg = QDialog(self); dlg.setWindowTitle(f"About {APP}")
        v = QVBoxLayout(dlg); v.setContentsMargins(28, 24, 28, 20); v.setSpacing(10)
        logo = QLabel(); logo.setPixmap(logo_pixmap(72)); logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet("background: white; border-radius: 8px; padding: 10px;")
        v.addWidget(logo)
        text = QLabel(
            f"<div style='text-align:center'>"
            f"<p style='font-size:15pt; font-weight:700; margin:6px 0 0 0'>{APP} {__version__}</p>"
            f"<p style='margin:2px 0 12px 0'>Modbus RTU / ASCII / TCP and BACnet IP / MS/TP master tool</p>"
            f"<p style='margin:0'>Developed by <b>{DEVELOPER}</b></p>"
            f"<p style='margin:0'>{COMPANY}</p>"
            f"<p style='margin:12px 0 0 0'>{COPYRIGHT}. Released under the MIT License.</p>"
            f"<p style='margin:2px 0 0 0; color:gray'>Built with Qt (PySide6) and pymodbus {PYMODBUS_VERSION}</p>"
            f"</div>")
        text.setAlignment(Qt.AlignCenter); text.setTextFormat(Qt.RichText)
        v.addWidget(text)
        bb = QDialogButtonBox(QDialogButtonBox.Ok); bb.accepted.connect(dlg.accept); v.addWidget(bb)
        dlg.exec()

    def set_theme(self, name: str):
        from PySide6.QtCore import QSettings
        apply_theme(QApplication.instance(), name)
        QSettings(APP, APP).setValue("theme", name)

    def closeEvent(self, e):
        for w in self.polls():
            w.stop_logs()
        self.conn.close()
        super().closeEvent(e)


_CSS = '''
QMainWindow, QDialog {{ background: {win}; color: {text}; }}
QWidget {{ color: {text}; font-size: 9.5pt; }}
QMdiArea {{ background: {desk}; }}
QMdiSubWindow {{ background: {base}; }}
QTableWidget, QTableView {{ background: {base}; alternate-background-color: {alt}; border: 0;
    selection-background-color: {sel}; selection-color: {seltext}; }}
QHeaderView::section {{ background: {head}; color: {muted}; border: 0; border-bottom: 1px solid {line};
    padding: 5px 6px; font-weight: 600; }}
QWidget#pollHeader {{ background: {head}; border-bottom: 1px solid {line}; }}
QLabel#chip {{ background: {chip}; color: {chiptext}; border-radius: 9px; padding: 2px 8px; font-weight: 600; }}
QLabel#chip[state="count"] {{ background: transparent; color: {muted}; font-weight: 500; padding: 2px 4px; }}
QLabel#chip[state="bad"] {{ background: {badbg}; color: {bad}; }}
QLabel#pollCounters {{ font-size: 10pt; }}
QLabel#pollStatus {{ font-size: 10pt; padding: 0; }}
QLabel#pollStatus[state="good"] {{ color: {good}; }}
QLabel#pollStatus[state="bad"] {{ color: {bad}; }}
QLabel#pollStatus[state="idle"] {{ color: {muted}; }}
QTableWidget {{ gridline-color: {line}; }}
QHeaderView::section:vertical {{ padding: 0 6px; border-right: 1px solid {line}; }}
QPlainTextEdit, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget {{
    background: {base}; border: 1px solid {line}; border-radius: 5px; padding: 3px 6px; }}
QComboBox:hover, QLineEdit:focus, QSpinBox:focus {{ border-color: {accent}; }}
QListWidget::item {{ padding: 5px; }}
QListWidget::item:selected {{ background: {sel}; color: {seltext}; }}
QToolBar {{ background: {bar}; border: 0; border-bottom: 1px solid {line}; padding: 2px 4px; spacing: 1px; }}
QToolButton {{ padding: 3px; border-radius: 4px; color: {text}; }}
QToolButton:hover {{ background: {hover}; }}
QToolButton:checked {{ background: {sel}; }}
QLabel#groupCaption {{ color: {muted}; font-size: 7.5pt; padding-bottom: 2px; }}
QToolBar::separator {{ background: {line}; width: 1px; margin: 4px 6px; }}
QToolButton#fcButton {{ font-family: Consolas, Menlo, monospace; font-weight: 700; color: {good};
    padding: 3px 5px; min-width: 18px; }}
QToolButton#fcButton:hover {{ background: {goodbg}; }}
QPushButton {{ background: {base}; border: 1px solid {line}; border-radius: 6px; padding: 5px 12px; }}
QPushButton:hover {{ background: {hover}; border-color: {accent}; }}
QPushButton:default {{ background: {accent}; color: white; border-color: {accent}; }}
QMenuBar {{ background: {bar}; }}
QMenuBar::item {{ padding: 4px 10px; }}
QMenu {{ background: {base}; border: 1px solid {line}; padding: 4px; }}
QMenu::item {{ padding: 5px 24px 5px 24px; border-radius: 4px; }}
QMenu::separator {{ height: 1px; background: {line}; margin: 4px 6px; }}
QMenu::item:disabled {{ color: {scroll}; }}
QGroupBox {{ border: 1px solid {line}; border-radius: 6px; margin-top: 12px; padding: 8px 6px 6px 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {muted}; font-weight: 600; }}
QLabel#hint {{ color: {muted}; }}
QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled, QComboBox:disabled, QSpinBox:disabled,
QLineEdit:disabled, QPushButton:disabled, QGroupBox:disabled {{ color: {scroll}; }}
QMenu::item:selected, QMenuBar::item:selected {{ background: {sel}; color: {seltext}; }}
QStatusBar {{ background: {bar}; border-top: 1px solid {line}; color: {muted}; }}
QLabel#credit {{ color: {muted}; }}
QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {head}; padding: 5px 8px; border-top: 1px solid {line}; }}
QToolTip {{ background: {text}; color: {base}; border: 0; padding: 4px 6px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {scroll}; border-radius: 4px; min-height: 24px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {scroll}; border-radius: 4px; min-width: 24px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QTabBar::tab {{ background: {head}; padding: 6px 14px; border: 1px solid {line}; border-bottom: 0;
    border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; color: {muted}; }}
QTabBar::tab:selected {{ background: {base}; color: {text}; border-top: 2px solid {accent}; }}
'''

LIGHT_COLORS = {'win': '#F6F7F6', 'desk': '#E7EAE8', 'base': '#FFFFFF', 'alt': '#F7F9F8', 'text': '#2B2A29', 'muted': '#6B6A67', 'head': '#F1F3F2', 'line': '#DADEDB', 'bar': '#FFFFFF', 'hover': '#EAF5EF', 'sel': '#D8EFE2', 'seltext': '#1F5A3B', 'accent': '#4FA276', 'chip': '#E6E8E6', 'chiptext': '#403F3D', 'good': '#2F7A52', 'goodbg': '#DDF1E5', 'bad': '#B42318', 'badbg': '#FBE4E1', 'scroll': '#C9CECB'}
DARK_COLORS = {'win': '#1B1B1A', 'desk': '#131312', 'base': '#232322', 'alt': '#282827', 'text': '#ECEDEB', 'muted': '#A3A29E', 'head': '#2A2A29', 'line': '#3A3A38', 'bar': '#232322', 'hover': '#2E3A33', 'sel': '#2F5C44', 'seltext': '#E6F5EC', 'accent': '#5DBB89', 'chip': '#353533', 'chiptext': '#D9DAD7', 'good': '#6FD39C', 'goodbg': '#1C3A2A', 'bad': '#F2867A', 'badbg': '#43201C', 'scroll': '#4A4A47'}
LIGHT = _CSS.format(**LIGHT_COLORS)
DARK = _CSS.format(**DARK_COLORS)

THEMES = {"Light": LIGHT, "Dark": DARK}


def apply_theme(app, name: str):
    """Set palette + stylesheet so the theme wins over the OS dark/light mode."""
    from PySide6.QtGui import QPalette
    pal = QPalette()
    k = DARK_COLORS if name == "Dark" else LIGHT_COLORS
    c = dict(win=k["win"], base=k["base"], alt=k["alt"], text=k["text"], btn=k["base"],
             hl=k["accent"], hltext="#ffffff", mid=k["line"], dis=k["muted"])
    R = QPalette.ColorRole
    for role, key in ((R.Window, "win"), (R.Base, "base"), (R.AlternateBase, "alt"), (R.Button, "btn"),
                      (R.WindowText, "text"), (R.Text, "text"), (R.ButtonText, "text"), (R.ToolTipText, "text"),
                      (R.ToolTipBase, "base"), (R.Highlight, "hl"), (R.HighlightedText, "hltext"),
                      (R.Mid, "mid"), (R.PlaceholderText, "dis")):
        pal.setColor(role, QColor(c[key]))
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["dis"]))
    app.setPalette(pal)
    app.setStyleSheet(THEMES.get(name, LIGHT))
    from PySide6.QtGui import QBrush
    for w in app.topLevelWidgets():
        for mdi in w.findChildren(QMdiArea):
            mdi.setBackground(QBrush(QColor(k["desk"])))
STYLE = LIGHT  # default


def app_icon():
    from .icons import app_icon as _ai
    return _ai()


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP)
    app.setOrganizationName(COMPANY)
    app.setAttribute(Qt.AA_DontShowIconsInMenus, True)
    app.setStyle("Fusion")
    apply_theme(app, "Light")
    app.setWindowIcon(app_icon())
    win = MainWindow()
    if len(argv) > 1 and argv[1].lower().endswith((".mlp", ".mlpoll")):
        win.open_path(argv[1])
    win.show()
    return app.exec()
