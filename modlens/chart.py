"""Live trend chart fed by poll window cells."""
from __future__ import annotations

import time

from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QVBoxLayout, QWidget

MAX_POINTS = 600
PALETTE = ("#4FA276", "#403F3D", "#C0392B", "#2F7A52", "#E67E22", "#8E44AD", "#16A085", "#7F8C8D")


class ChartWindow(QWidget):
    def __init__(self, number: int):
        super().__init__()
        self.number = number
        self.t0 = time.monotonic()
        self.lines: list[tuple[object, int, QLineSeries]] = []   # (poll window, index, series)
        self.chart = QChart(); self.chart.legend().setAlignment(Qt.AlignBottom)
        self.ax = QValueAxis(); self.ax.setTitleText("seconds"); self.ax.setLabelFormat("%d")
        self.ay = QValueAxis()
        self.chart.addAxis(self.ax, Qt.AlignBottom); self.chart.addAxis(self.ay, Qt.AlignLeft)
        view = QChartView(self.chart); view.setRenderHint(QPainter.Antialiasing)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.addWidget(view)

    def title(self) -> str:
        return f"Chart {self.number}"

    def has(self, poll, index: int) -> bool:
        return any(p is poll and i == index for p, i, _ in self.lines)

    def link(self, poll, index: int):
        if self.has(poll, index):
            return
        s = QLineSeries(); s.setName(f"{poll.title().split('  ·')[0]} · {poll._addr_label(index)}")
        pen = s.pen(); pen.setWidth(2); pen.setColor(PALETTE[len(self.lines) % len(PALETTE)]); s.setPen(pen)
        self.chart.addSeries(s); s.attachAxis(self.ax); s.attachAxis(self.ay)
        self.lines.append((poll, index, s))
        poll.updated.connect(self.sample)

    def sample(self):
        t = time.monotonic() - self.t0
        lo = hi = None
        for poll, i, s in self.lines:
            v = poll.cell_number(i)
            if v is not None:
                s.append(t, float(v))
                if s.count() > MAX_POINTS:
                    s.removePoints(0, s.count() - MAX_POINTS)
            for p in s.points():
                lo = p.y() if lo is None else min(lo, p.y()); hi = p.y() if hi is None else max(hi, p.y())
        if lo is not None:
            pad = (hi - lo) * 0.1 or 1
            self.ay.setRange(lo - pad, hi + pad)
            first = min((s.at(0).x() for _, _, s in self.lines if s.count()), default=0)
            self.ax.setRange(first, max(t, first + 10))

    def closeEvent(self, e):
        for poll, _, _ in self.lines:
            try:
                poll.updated.disconnect(self.sample)
            except (RuntimeError, TypeError):
                pass
        super().closeEvent(e)
