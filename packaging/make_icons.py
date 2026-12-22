"""Make icon.ico (Windows) and icon_256.png (Linux) from modlens/assets/icon.png."""
import os
import struct
import sys

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "modlens", "assets", "icon.png")
OUT = os.path.join(ROOT, "packaging", "build")


def png_bytes(img: QImage, size: int) -> bytes:
    s = img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly); s.save(buf, "PNG")
    return bytes(ba)


def main():
    QApplication.instance() or QApplication(sys.argv[:1] + ["-platform", "offscreen"])
    os.makedirs(OUT, exist_ok=True)
    img = QImage(SRC)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    blobs = [png_bytes(img, s) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for s, b in zip(sizes, blobs):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(b), offset)
        offset += len(b)
    with open(os.path.join(OUT, "icon.ico"), "wb") as fh:
        fh.write(head + entries + b"".join(blobs))
    with open(os.path.join(OUT, "icon_256.png"), "wb") as fh:
        fh.write(blobs[-1])
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
