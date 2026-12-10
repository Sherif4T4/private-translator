"""Generate a crisp, modern multi-resolution Windows .ico file for Private Translator."""

from __future__ import annotations

import struct
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

APP_DIR = Path(__file__).resolve().parent
ICON_PATH = APP_DIR / "assets" / "icon.ico"


def render_master_image(size: int = 512) -> QImage:
    """Render a high-resolution modern dual-card translate icon."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    s = float(size)
    pad = s * 0.055
    rect = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    radius = s * 0.225

    # 1. Outer squircle background (deep obsidian-cobalt with subtle luminous top-left glow)
    bg_path = QPainterPath()
    bg_path.addRoundedRect(rect, radius, radius)

    base_grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    base_grad.setColorAt(0.0, QColor("#1D4ED8"))
    base_grad.setColorAt(0.5, QColor("#1E293B"))
    base_grad.setColorAt(1.0, QColor("#0B1120"))
    p.fillPath(bg_path, base_grad)

    # Soft cyan-blue ambient glow in top-left corner
    glow = QRadialGradient(QPointF(s * 0.25, s * 0.20), s * 0.65)
    glow.setColorAt(0.0, QColor(56, 189, 248, 125))
    glow.setColorAt(0.5, QColor(59, 130, 246, 40))
    glow.setColorAt(1.0, QColor(15, 23, 42, 0))
    p.fillPath(bg_path, glow)

    # Subtle purple-indigo glow in bottom-right corner
    glow2 = QRadialGradient(QPointF(s * 0.80, s * 0.82), s * 0.55)
    glow2.setColorAt(0.0, QColor(129, 140, 248, 95))
    glow2.setColorAt(1.0, QColor(15, 23, 42, 0))
    p.fillPath(bg_path, glow2)

    # Crisp glass rim highlight
    rim_pen = QPen(QColor(255, 255, 255, 42), s * 0.012)
    p.setPen(rim_pen)
    p.drawPath(bg_path)

    # 2. Subtle bidirectional curved arrows (top-left and bottom-right)
    arrow_pen = QPen(QColor(147, 197, 253, 190), s * 0.028, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(arrow_pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Top-left curved arrow pointing right toward Arabic card
    arc1 = QPainterPath()
    arc1.moveTo(s * 0.21, s * 0.34)
    arc1.quadTo(s * 0.21, s * 0.21, s * 0.34, s * 0.21)
    p.drawPath(arc1)
    # Arrowhead 1
    ah1 = QPainterPath()
    ah1.moveTo(s * 0.305, s * 0.175)
    ah1.lineTo(s * 0.355, s * 0.21)
    ah1.lineTo(s * 0.305, s * 0.245)
    p.drawPath(ah1)

    # Bottom-right curved arrow pointing left toward English card
    arc2 = QPainterPath()
    arc2.moveTo(s * 0.79, s * 0.66)
    arc2.quadTo(s * 0.79, s * 0.79, s * 0.66, s * 0.79)
    p.drawPath(arc2)
    # Arrowhead 2
    ah2 = QPainterPath()
    ah2.moveTo(s * 0.695, s * 0.755)
    ah2.lineTo(s * 0.645, s * 0.79)
    ah2.lineTo(s * 0.695, s * 0.825)
    p.drawPath(ah2)

    # 3. Back card (Top-Right): Vibrant Sky-to-Blue card with crisp Arabic 'ع'
    back_rect = QRectF(s * 0.42, s * 0.17, s * 0.41, s * 0.41)
    back_radius = s * 0.095
    back_shadow_rect = back_rect.translated(0, s * 0.022)
    shadow_path = QPainterPath()
    shadow_path.addRoundedRect(back_shadow_rect, back_radius, back_radius)
    p.fillPath(shadow_path, QColor(0, 0, 0, 85))

    back_path = QPainterPath()
    back_path.addRoundedRect(back_rect, back_radius, back_radius)
    back_grad = QLinearGradient(back_rect.topLeft(), back_rect.bottomRight())
    back_grad.setColorAt(0.0, QColor("#38BDF8"))
    back_grad.setColorAt(0.55, QColor("#2563EB"))
    back_grad.setColorAt(1.0, QColor("#4F46E5"))
    p.fillPath(back_path, back_grad)
    p.setPen(QPen(QColor(255, 255, 255, 75), s * 0.008))
    p.drawPath(back_path)

    # Arabic glyph 'ع' on back card (positioned cleanly clear of the overlapping front card)
    p.setPen(QColor("#FFFFFF"))
    ar_font = QFont("Segoe UI", int(s * 0.195), QFont.Weight.Bold)
    p.setFont(ar_font)
    p.drawText(back_rect.adjusted(s * 0.06, -s * 0.045, 0, 0), Qt.AlignmentFlag.AlignCenter, "ع")

    # 4. Front card (Bottom-Left): Crisp Pure White tile with deep cobalt 'A'
    front_rect = QRectF(s * 0.17, s * 0.42, s * 0.41, s * 0.41)
    front_radius = s * 0.095

    # Soft layered shadow under front card
    for dy, alpha in ((0.030, 55), (0.015, 70)):
        sp = QPainterPath()
        sp.addRoundedRect(front_rect.translated(0, s * dy), front_radius, front_radius)
        p.fillPath(sp, QColor(2, 6, 23, alpha))

    front_path = QPainterPath()
    front_path.addRoundedRect(front_rect, front_radius, front_radius)
    front_grad = QLinearGradient(front_rect.topLeft(), front_rect.bottomRight())
    front_grad.setColorAt(0.0, QColor("#FFFFFF"))
    front_grad.setColorAt(1.0, QColor("#E2E8F0"))
    p.fillPath(front_path, front_grad)
    p.setPen(QPen(QColor(255, 255, 255, 220), s * 0.008))
    p.drawPath(front_path)

    # Geometric bold 'A' on front card
    p.setPen(QColor("#1D4ED8"))
    en_font = QFont("Segoe UI", int(s * 0.21), QFont.Weight.Bold)
    p.setFont(en_font)
    p.drawText(front_rect.adjusted(0, -s * 0.01, 0, 0), Qt.AlignmentFlag.AlignCenter, "A")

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
    # Also save a crisp PNG copy for Qt high-DPI widgets & tray icon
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
    print(f"Generated icon: {ICON_PATH} ({ICON_PATH.stat().st_size} bytes)")
    del app


if __name__ == "__main__":
    main()
