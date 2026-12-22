"""Dialogs for sending one-off Modbus function requests (FC05/06/15/16/17/22/23)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QSpinBox, QVBoxLayout,
)

from .core import Connection, ModbusError
from .formats import FORMATS, encode, width

FUNCTION_INFO = {
    5: "Write Single Coil",
    6: "Write Single Register",
    8: "Diagnostics",
    11: "Get Comm Event Counter",
    15: "Write Multiple Coils",
    16: "Write Multiple Registers",
    17: "Report Server ID",
    22: "Mask Write Register",
    23: "Read/Write Multiple Registers",
    43: "Read Device Identification",
}
FUNCTION_LABEL = {fc: f"{fc:02d}" for fc in FUNCTION_INFO}
FUNCTION_LABEL[43] = "43/14"
FUNCTION_SHORTCUT = {5: "Alt+F5", 6: "Alt+F6", 15: "Alt+F7", 16: "Alt+F8"}


def _int(text: str) -> int:
    t = text.strip().lower()
    if t.startswith("0x"):
        return int(t, 16)
    if t.startswith("0b"):
        return int(t, 2)
    return int(t)


def _split(text: str) -> list[str]:
    return [p for p in text.replace(";", ",").replace("\n", ",").replace(" ", ",").split(",") if p.strip()]


class FunctionDialog(QDialog):
    def __init__(self, conn: Connection, fc: int, slave: int = 1, address: int = 0, parent=None):
        super().__init__(parent)
        self.conn, self.fc = conn, fc
        self.setWindowTitle(f"{FUNCTION_LABEL[fc]}  {FUNCTION_INFO[fc]}")
        self.setMinimumWidth(380)
        f = QFormLayout()
        self.slave = QSpinBox(); self.slave.setRange(0, 255); self.slave.setValue(slave)
        f.addRow("Slave ID", self.slave)
        self.addr = QSpinBox(); self.addr.setRange(0, 65535); self.addr.setValue(address)
        self.result = QPlainTextEdit(); self.result.setReadOnly(True); self.result.setMaximumHeight(110)
        self.result.setPlaceholderText("Response appears here")

        if fc not in (8, 11, 17, 43):
            f.addRow("Address (0-based)" if fc != 23 else "Write address", self.addr)
        if fc == 8:
            from .core import DIAG_SUBFUNCTIONS
            self.sub = QComboBox()
            for code, (name, _) in DIAG_SUBFUNCTIONS.items():
                self.sub.addItem(f"{code:02d}  {name}", code)
            self.data = QLineEdit("0000"); self.data.setToolTip("Hex data, e.g. 1234 (Return Query Data) or FF00")
            f.addRow("Sub-function", self.sub); f.addRow("Data (hex)", self.data)
        if fc == 43:
            self.read_code = QComboBox()
            for code, name in ((1, "Basic"), (2, "Regular"), (3, "Extended"), (4, "Specific object")):
                self.read_code.addItem(f"{code:02d}  {name}", code)
            self.obj = QSpinBox(); self.obj.setRange(0, 255)
            f.addRow("Read device ID code", self.read_code); f.addRow("Object ID", self.obj)
        if fc == 5:
            self.value = QComboBox(); self.value.addItems(["ON (FF00)", "OFF (0000)"])
            f.addRow("Value", self.value)
        elif fc == 6:
            self.value = QLineEdit("0"); self.value.setToolTip("Decimal, 0x hex or 0b binary")
            f.addRow("Value", self.value)
        elif fc == 15:
            self.value = QLineEdit("1,0,1,1"); self.value.setToolTip("List of 0/1 separated by commas or spaces")
            f.addRow("Coil values", self.value)
        elif fc in (16, 23):
            self.fmt = QComboBox(); self.fmt.addItems(list(FORMATS)); self.fmt.setCurrentText("Signed")
            self.value = QLineEdit("1, 2, 3")
            self.value.setToolTip("Values in the chosen format, separated by commas")
            f.addRow("Values", self.value); f.addRow("Value format", self.fmt)
            if fc == 23:
                self.raddr = QSpinBox(); self.raddr.setRange(0, 65535); self.raddr.setValue(address)
                self.rcount = QSpinBox(); self.rcount.setRange(1, 125); self.rcount.setValue(10)
                f.addRow("Read address", self.raddr); f.addRow("Read quantity", self.rcount)
        elif fc == 22:
            self.and_mask = QLineEdit("0xFFFF"); self.or_mask = QLineEdit("0x0000")
            f.addRow("AND mask", self.and_mask); f.addRow("OR mask", self.or_mask)
            hint = QLabel("Result = (current AND and_mask) OR (or_mask AND NOT and_mask)")
            hint.setWordWrap(True); hint.setObjectName("hint"); f.addRow(hint)

        bb = QDialogButtonBox()
        send = bb.addButton("Send", QDialogButtonBox.AcceptRole); send.setDefault(True)
        bb.addButton(QDialogButtonBox.Close)
        bb.accepted.connect(self.send); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(self.result); v.addWidget(bb)

    def _regs(self) -> list[int]:
        fmt = self.fmt.currentText()
        regs: list[int] = []
        for part in _split(self.value.text()):
            regs += encode(part, fmt)
        if not regs:
            raise ValueError("enter at least one value")
        if len(regs) > 123:
            raise ValueError("too many registers (max 123)")
        return regs

    def send(self):
        if not self.conn.connected:
            QMessageBox.warning(self, "ModLens", "Not connected. Use Connection → Connect first.")
            return
        s, a, fc = self.slave.value(), self.addr.value(), self.fc
        try:
            if fc == 5:
                self.conn.write_coil(s, a, self.value.currentIndex() == 0)
                msg = f"Coil {a} written {'ON' if self.value.currentIndex() == 0 else 'OFF'}"
            elif fc == 6:
                v = _int(self.value.text())
                if not -0x8000 <= v <= 0xFFFF:
                    raise ValueError("value out of 16-bit range")
                self.conn.write_register(s, a, v & 0xFFFF)
                msg = f"Register {a} = {v & 0xFFFF}"
            elif fc == 15:
                bits = [_int(p) != 0 for p in _split(self.value.text())]
                if not bits:
                    raise ValueError("enter at least one coil value")
                self.conn.write_coils(s, a, bits)
                msg = f"{len(bits)} coils written from {a}"
            elif fc == 16:
                regs = self._regs()
                self.conn.write_registers(s, a, regs)
                msg = f"{len(regs)} registers written from {a}: {regs}"
            elif fc == 17:
                msg = self.conn.report_id(s)
            elif fc == 8:
                data = bytes.fromhex(self.data.text().replace(" ", "") or "0000")
                msg = self.conn.diagnostics(s, self.sub.currentData(), data)
            elif fc == 11:
                status, count = self.conn.comm_event_counter(s)
                msg = f"Status: 0x{status:04X} ({'busy' if status else 'ready'})\nEvent count: {count}"
            elif fc == 43:
                from .core import DEVICE_ID_OBJECTS
                info = self.conn.device_identification(s, self.read_code.currentData(), self.obj.value())
                msg = "\n".join(f"{k:02X} {DEVICE_ID_OBJECTS.get(k, 'Object')}: {v}" for k, v in sorted(info.items())) \
                    or "Device returned no objects"
            elif fc == 22:
                am, om = _int(self.and_mask.text()), _int(self.or_mask.text())
                if not (0 <= am <= 0xFFFF and 0 <= om <= 0xFFFF):
                    raise ValueError("masks must be 0..0xFFFF")
                self.conn.mask_write(s, a, am, om)
                msg = f"Mask write on {a}: AND 0x{am:04X}, OR 0x{om:04X}"
            else:  # 23
                regs = self._regs()
                got = self.conn.read_write(s, self.raddr.value(), self.rcount.value(), a, regs)
                msg = f"Wrote {len(regs)} at {a}\nRead {len(got)} from {self.raddr.value()}: {got}"
        except (ValueError, TypeError) as e:
            self.result.setPlainText(f"Input error: {e}")
            return
        except ModbusError as e:
            self.result.setPlainText(f"Failed: {e}")
            return
        self.result.setPlainText("OK\n" + msg)


__all__ = ["FunctionDialog", "FUNCTION_INFO", "width", "Qt"]
