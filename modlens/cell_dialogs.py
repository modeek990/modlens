"""Small dialogs used from the poll window's right-click menu."""
from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
)


def _range_box(value: float) -> QDoubleSpinBox:
    b = QDoubleSpinBox(); b.setRange(-1e12, 1e12); b.setDecimals(4); b.setValue(value)
    return b


class ColorsDialog(QDialog):
    """Text and background color for the selected cells."""

    def __init__(self, fg: str | None, bg: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Colors")
        self.fg, self.bg = fg, bg
        self.fg_btn = QPushButton(); self.bg_btn = QPushButton()
        self.fg_btn.clicked.connect(lambda: self._pick("fg")); self.bg_btn.clicked.connect(lambda: self._pick("bg"))
        reset = QPushButton("Default colors"); reset.clicked.connect(self._reset)
        f = QFormLayout(); f.addRow("Text color", self.fg_btn); f.addRow("Background", self.bg_btn); f.addRow("", reset)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(bb)
        self._show()

    def _show(self):
        for btn, col in ((self.fg_btn, self.fg), (self.bg_btn, self.bg)):
            btn.setText(col or "Default")
            btn.setStyleSheet(f"background:{col};" if col else "")

    def _pick(self, which: str):
        cur = QColor(getattr(self, which) or ("#000000" if which == "fg" else "#ffffff"))
        c = QColorDialog.getColor(cur, self, "Choose color")
        if c.isValid():
            setattr(self, which, c.name()); self._show()

    def _reset(self):
        self.fg = self.bg = None; self._show()


class ScalingDialog(QDialog):
    """Two-point linear scaling: raw X1..X2 shown as Y1..Y2."""

    def __init__(self, cur: list | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Scaling")
        x1, y1, x2, y2 = cur or (0, 0, 65535, 65535)
        self.enable = QCheckBox("Use scaling"); self.enable.setChecked(cur is not None)
        self.x1, self.y1, self.x2, self.y2 = (_range_box(v) for v in (x1, y1, x2, y2))
        f = QFormLayout(); f.addRow(self.enable)
        r1 = QHBoxLayout(); r1.addWidget(QLabel("Raw")); r1.addWidget(self.x1); r1.addWidget(QLabel("→ shown")); r1.addWidget(self.y1)
        r2 = QHBoxLayout(); r2.addWidget(QLabel("Raw")); r2.addWidget(self.x2); r2.addWidget(QLabel("→ shown")); r2.addWidget(self.y2)
        f.addRow("Point 1", r1); f.addRow("Point 2", r2)
        f.addRow(QLabel("Example: raw 0…4000 shown as 0…100 %."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(bb)

    def result_value(self) -> list | None:
        if not self.enable.isChecked() or self.x1.value() == self.x2.value():
            return None
        return [self.x1.value(), self.y1.value(), self.x2.value(), self.y2.value()]


class ValueNamesDialog(QDialog):
    """Show text instead of numbers, e.g. 0 = Stopped."""

    def __init__(self, cur: dict | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Value Names"); self.resize(340, 300)
        self.edit = QPlainTextEdit("\n".join(f"{k} = {v}" for k, v in (cur or {}).items()))
        self.edit.setPlaceholderText("0 = Stopped\n1 = Running\n2 = Fault")
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addWidget(QLabel("One per line:  value = name")); v.addWidget(self.edit); v.addWidget(bb)

    def result_value(self) -> dict:
        out = {}
        for line in self.edit.toPlainText().splitlines():
            if "=" in line:
                k, _, name = line.partition("=")
                try:
                    k = str(int(k.strip(), 0))
                except ValueError:
                    continue
                out[k] = name.strip()
        return out


SIM_MODES = ("Increment", "Decrement", "Random", "Sine", "Toggle")


class WriteSimDialog(QDialog):
    """Write a changing value to the selected cells on a timer."""

    def __init__(self, cur: dict | None, running: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Write Simulation")
        c = cur or {}
        self.mode = QComboBox(); self.mode.addItems(SIM_MODES); self.mode.setCurrentText(c.get("mode", "Increment"))
        self.lo = _range_box(c.get("min", 0)); self.hi = _range_box(c.get("max", 100))
        self.step = _range_box(c.get("step", 1))
        self.ms = QSpinBox(); self.ms.setRange(100, 3_600_000); self.ms.setSingleStep(100)
        self.ms.setValue(c.get("ms", 1000)); self.ms.setSuffix(" ms")
        f = QFormLayout()
        for label, w in (("Mode", self.mode), ("Minimum", self.lo), ("Maximum", self.hi),
                         ("Step", self.step), ("Write every", self.ms)):
            f.addRow(label, w)
        self.stop = False
        bb = QDialogButtonBox()
        bb.addButton("Start", QDialogButtonBox.AcceptRole)
        if running:
            stop = bb.addButton("Stop", QDialogButtonBox.DestructiveRole)
            stop.clicked.connect(self._stop)
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(bb)

    def _stop(self):
        self.stop = True; self.accept()

    def result_value(self) -> dict:
        return dict(mode=self.mode.currentText(), min=self.lo.value(), max=self.hi.value(),
                    step=self.step.value(), ms=self.ms.value())


class StringsDialog(QDialog):
    """Show the selected registers as a text string, live."""

    def __init__(self, poll, idxs: list[int], parent=None):
        super().__init__(parent)
        from PySide6.QtGui import QFont
        self.poll, self.idxs = poll, idxs or list(range(poll.defn["quantity"]))
        self.setWindowTitle("Strings"); self.resize(460, 220)
        self.order = QComboBox(); self.order.addItems(["High byte first", "Low byte first"])
        self.text = QPlainTextEdit(); self.text.setReadOnly(True); self.text.setFont(QFont("Consolas, Menlo", 11))
        self.info = QLabel()
        f = QFormLayout(); f.addRow("Byte order", self.order)
        bb = QDialogButtonBox(QDialogButtonBox.Close); bb.rejected.connect(self.reject)
        v = QVBoxLayout(self); v.addLayout(f); v.addWidget(self.info); v.addWidget(self.text, 1); v.addWidget(bb)
        self.order.currentIndexChanged.connect(self.refresh); poll.updated.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        p, lo_first = self.poll, self.order.currentIndex() == 1
        out = bytearray()
        regs = p.values if not p.enron_active() else []
        for i in self.idxs:
            if i < len(regs):
                hi, lo = regs[i] >> 8 & 0xFF, regs[i] & 0xFF
                out += bytes((lo, hi) if lo_first else (hi, lo))
        a = p.defn["address"]
        self.info.setText(f"Addresses {a + self.idxs[0]}–{a + self.idxs[-1]}  ({len(self.idxs)} registers)")
        self.text.setPlainText(out.split(b"\0")[0].decode("latin-1", "replace") if out else "")

    def done(self, r):
        try:
            self.poll.updated.disconnect(self.refresh)
        except (RuntimeError, TypeError):
            pass
        super().done(r)


class ErrorCountersDialog(QDialog):
    """Errors on the link, counted by type."""

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QTableWidget
        from .core import ERROR_KINDS
        self.conn, self.kinds = conn, ERROR_KINDS
        self.setWindowTitle("Error Counters"); self.resize(380, 470)
        self.table = QTableWidget(len(ERROR_KINDS) + 3, 2)
        self.table.setHorizontalHeaderLabels(["Counter", "Count"]); self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True); self.table.setColumnWidth(0, 250)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        reset = QPushButton("Reset"); reset.clicked.connect(self.reset)
        close = QPushButton("Close"); close.clicked.connect(self.reject)
        h = QHBoxLayout(); h.addStretch(1); h.addWidget(reset); h.addWidget(close)
        v = QVBoxLayout(self); v.addWidget(self.table); v.addLayout(h)
        self.timer = QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(500)
        self.refresh()

    def refresh(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QTableWidgetItem
        st = self.conn.stats
        with st.lock:
            rows = [("Requests sent", st.tx), ("Valid responses", st.rx), ("Total errors", st.errors)]
            rows += [(k, st.by_type.get(k, 0)) for k in self.kinds]
        for r, (name, n) in enumerate(rows):
            a = QTableWidgetItem(name); b = QTableWidgetItem(str(n)); b.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 0, a); self.table.setItem(r, 1, b)

    def reset(self):
        st = self.conn.stats
        with st.lock:
            st.tx = st.rx = st.errors = 0; st.by_type.clear()
        self.refresh()
