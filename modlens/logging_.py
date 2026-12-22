"""Value loggers for a poll window: Excel workbook (.xlsx) and text/CSV log."""
from __future__ import annotations

import csv
import time


class TextLogger:
    """Appends one line per successful poll: timestamp + every displayed value."""

    def __init__(self, path: str, headers: list[str]):
        self.path = path
        is_csv = path.lower().endswith(".csv")
        self.fh = open(path, "a", newline="", encoding="utf-8-sig" if is_csv else "utf-8")
        self.writer = csv.writer(self.fh, delimiter="," if is_csv else "\t")
        self.writer.writerow(["Timestamp"] + headers)
        self.fh.flush()
        self.rows = 0

    def write(self, values: list[str]):
        self.writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S")] + values)
        self.fh.flush()
        self.rows += 1

    def close(self):
        try:
            self.fh.close()
        except OSError:
            pass


class ExcelLogger:
    """Collects rows in an .xlsx workbook; saved every few seconds and on stop,
    so the file is always readable in Excel (open a copy while logging runs)."""

    SAVE_EVERY = 5.0

    def __init__(self, path: str, headers: list[str], title: str = "Log"):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        self.path = path
        self.wb = Workbook()
        self.ws = self.wb.active
        self.ws.title = title[:31] or "Log"
        self.ws.append(["Timestamp"] + headers)
        for cell in self.ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="4FA276")
        self.ws.freeze_panes = "B2"
        self.ws.column_dimensions["A"].width = 20
        self.rows = 0
        self._last_save = 0.0
        self.save()

    @staticmethod
    def _cell(text: str):
        """Store numbers as numbers so Excel can chart them."""
        t = text.strip()
        try:
            if t.lower().startswith("0x"):
                return t                      # keep hex as text
            return int(t)
        except ValueError:
            try:
                return float(t)
            except ValueError:
                return t

    def write(self, values: list[str]):
        self.ws.append([time.strftime("%Y-%m-%d %H:%M:%S")] + [self._cell(v) for v in values])
        self.rows += 1
        if time.monotonic() - self._last_save >= self.SAVE_EVERY:
            self.save()

    def save(self):
        try:
            self.wb.save(self.path)
            self._last_save = time.monotonic()
        except OSError:
            pass  # file open in Excel; retry on next save

    def close(self):
        self.save()
