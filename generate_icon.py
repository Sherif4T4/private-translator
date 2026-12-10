"""Generate a crisp, cozy Forest-Peach-Sage multi-resolution Windows .ico & .png for Private Translator."""

from __future__ import annotations

import shutil
import struct
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
)

APP_DIR = Path(__file__).resolve().parent
ICON_PATH = APP_DIR / "assets" / "icon.ico"
ICON_V2_PATH = APP_DIR / "assets" / "icon_v2.ico"


def _speech_bubble_path(rect: QRectF, tail_side: str) -> QPainterPath:
    """Create a plump, friendly rounded speech bubble with a soft tail."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    r = min(w, h) * 0.44
    path = QPainterPath()
    path.addRoundedRect(rect, r, r)

    tail = QPainterPath()
    if tail_side == "left":
        tail.moveTo(x + w * 0.24, y + h * 0.84)
        tail.quadTo(x + w * 0.16, y + h * 1.03, x + w * 0.10, y + h * 1.05)
        tail.quadTo(x + w * 0.28, y + h * 1.02, x + w * 0.41, y + h * 0.89)
        tail.closeSubpath()
    else:
        tail.moveTo(x + w * 0.76, y + h * 0.84)
        tail.quadTo(x + w * 0.84, y + h * 1.03, x + w * 0.90, y + h * 1.05)
        tail.quadTo(x + w * 0.72, y + h * 1.02, x + w * 0.59, y + h * 0.89)
        tail.closeSubpath()

    return path.united(tail)


def render_master_image(size: int = 512) -> QImage:
    """Render the cozy Forest-green rounded icon with Peach 'A' and Sage 'ع' speech bubbles."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    s = float(size)
    pad = s * 0.04
    rect = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    radius = s * 0.23

    # 1. Outer deep forest-charcoal squircle
    bg_path = QPainterPath()
    bg_path.addRoundedRect(rect, radius, radius)
    p.fillPath(bg_path, QColor("#212D28"))

    cream = QColor("#FAF1E2")

    # 2. Bottom-Right Sage-Green Speech Bubble with 'ع' and cute smile
    sage_rect = QRectF(s * 0.30, s * 0.32, s * 0.56, s * 0.48)
    sage_path = _speech_bubble_path(sage_rect, tail_side="right")
    p.fillPath(sage_path, QColor("#92B394"))

    # Arabic 'ع'
    p.setPen(cream)
    ar_font = QFont("Segoe UI", int(s * 0.20), QFont.Weight.DemiBold)
    p.setFont(ar_font)
    p.drawText(
        QRectF(s * 0.47, s * 0.34, s * 0.34, s * 0.30),
        Qt.AlignmentFlag.AlignCenter,
        "ع",
    )

    # Cute curved smile in the lower part of the sage bubble
    smile_pen = QPen(cream, s * 0.026, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(smile_pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    smile_path = QPainterPath()
    smile_path.moveTo(s * 0.48, s * 0.69)
    smile_path.quadTo(s * 0.545, s * 0.75, s * 0.61, s * 0.69)
    p.drawPath(smile_path)

    # 3. Top-Left Warm Coral-Peach Speech Bubble with 'A'
    peach_rect = QRectF(s * 0.14, s * 0.16, s * 0.46, s * 0.42)
    peach_shadow = _speech_bubble_path(peach_rect.translated(s * 0.012, s * 0.02), tail_side="left")
    p.fillPath(peach_shadow, QColor(18, 28, 23, 55))

    peach_path = _speech_bubble_path(peach_rect, tail_side="left")
    p.fillPath(peach_path, QColor("#F7A88E"))

    p.setPen(cream)
    en_font = QFont("Segoe UI", int(s * 0.205), QFont.Weight.Bold)
    p.setFont(en_font)
    p.drawText(peach_rect.adjusted(0, -s * 0.005, 0, 0), Qt.AlignmentFlag.AlignCenter, "A")

    p.end()
    return img


def image_to_png_bytes(img: QImage, target_size: int) -> bytes:
    scaled = img.scaled(
        target_size,
        target_size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    scaled.save(buf, "PNG")
    return bytes(buf.data())


def write_ico(output_path: Path, sizes: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)) -> QImage:
    master = render_master_image(512)
    images = [(sz, image_to_png_bytes(master, sz)) for sz in sizes]
    output_path.parent.mkdir(parents=True, exist_ok=True)

    header = struct.pack("<HHH", 0, 1, len(images))
    entries = bytearray()
    payload = bytearray()
    offset = 6 + 16 * len(images)

    for sz, png_data in images:
        dim = 0 if sz >= 256 else sz
        entries += struct.pack(
            "<BBBBHHII",
            dim,
            dim,
            0,
            0,
            1,
            32,
            len(png_data),
            offset,
        )
        payload += png_data
        offset += len(png_data)

    output_path.write_bytes(header + entries + payload)
    master.scaled(
        256,
        256,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    ).save(str(output_path.with_suffix(".png")), "PNG")
    return master


def main() -> None:
    app = QGuiApplication([])
    write_ico(ICON_PATH)
    shutil.copy2(ICON_PATH, ICON_V2_PATH)
    print(f"Generated icon: {ICON_PATH} ({ICON_PATH.stat().st_size} bytes)")
    del app


if __name__ == "__main__":
    main()
