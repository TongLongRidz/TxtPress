"""Crisp, zero-dependency monochrome vector icons drawn with QPainter (no emojis, no QtSvg required)."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


@lru_cache(maxsize=128)
def make_icon(name: str, color: str = "#1F2937", size: int = 18) -> QIcon:
    """Render a crisp HiDPI vector QIcon using QPainter."""
    dpr = 2
    px = size * dpr
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(dpr)

    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    c = QColor(color)
    pen = QPen(c, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Normalize coordinate system to 24x24 viewbox
    scale = size / 24.0
    p.scale(scale, scale)

    if name == "home":
        roof = QPainterPath()
        roof.moveTo(3, 10.5)
        roof.lineTo(12, 3)
        roof.lineTo(21, 10.5)
        p.drawPath(roof)
        body = QPainterPath()
        body.moveTo(5.5, 9.5)
        body.lineTo(5.5, 20)
        body.lineTo(18.5, 20)
        body.lineTo(18.5, 9.5)
        p.drawPath(body)
        door = QPainterPath()
        door.moveTo(9.5, 20)
        door.lineTo(9.5, 14)
        door.lineTo(14.5, 14)
        door.lineTo(14.5, 20)
        p.drawPath(door)

    elif name == "mic":
        p.drawRoundedRect(QRectF(9, 3, 6, 11), 3, 3)
        arc = QPainterPath()
        arc.moveTo(5.5, 11.5)
        arc.cubicTo(5.5, 16.2, 18.5, 16.2, 18.5, 11.5)
        p.drawPath(arc)
        p.drawLine(QPointF(12, 16.5), QPointF(12, 20.5))
        p.drawLine(QPointF(8.5, 20.5), QPointF(15.5, 20.5))

    elif name == "film":
        p.drawRoundedRect(QRectF(3, 4.5, 18, 15), 2, 2)
        p.drawLine(QPointF(7.5, 4.5), QPointF(7.5, 19.5))
        p.drawLine(QPointF(16.5, 4.5), QPointF(16.5, 19.5))
        p.drawLine(QPointF(3, 9.5), QPointF(7.5, 9.5))
        p.drawLine(QPointF(3, 14.5), QPointF(7.5, 14.5))
        p.drawLine(QPointF(16.5, 9.5), QPointF(21, 9.5))
        p.drawLine(QPointF(16.5, 14.5), QPointF(21, 14.5))

    elif name == "subtitles":
        p.drawRoundedRect(QRectF(3, 5, 18, 14), 2.5, 2.5)
        p.drawLine(QPointF(6.5, 13), QPointF(11.5, 13))
        p.drawLine(QPointF(14.5, 13), QPointF(17.5, 13))
        p.drawLine(QPointF(6.5, 16), QPointF(9.5, 16))
        p.drawLine(QPointF(12.5, 16), QPointF(17.5, 16))

    elif name == "record":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(c))
        p.drawEllipse(QPointF(12, 12), 6.5, 6.5)

    elif name == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(c))
        p.drawRoundedRect(QRectF(6.5, 5, 3.8, 14), 1.2, 1.2)
        p.drawRoundedRect(QRectF(13.7, 5, 3.8, 14), 1.2, 1.2)

    elif name == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(c))
        tri = QPainterPath()
        tri.moveTo(7, 4.8)
        tri.lineTo(19, 12)
        tri.lineTo(7, 19.2)
        tri.closeSubpath()
        p.drawPath(tri)

    elif name == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(c))
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 2, 2)

    elif name == "refresh":
        arc = QPainterPath()
        arc.arcMoveTo(QRectF(4.5, 4.5, 15, 15), 35)
        arc.arcTo(QRectF(4.5, 4.5, 15, 15), 35, 290)
        p.drawPath(arc)
        arrow = QPainterPath()
        arrow.moveTo(15.5, 5)
        arrow.lineTo(19.5, 5.5)
        arrow.lineTo(18.5, 9.5)
        p.drawPath(arrow)

    elif name == "autoscroll":
        p.drawLine(QPointF(12, 4.5), QPointF(12, 15.5))
        head = QPainterPath()
        head.moveTo(7.5, 11.5)
        head.lineTo(12, 16)
        head.lineTo(16.5, 11.5)
        p.drawPath(head)
        p.drawLine(QPointF(5.5, 19.5), QPointF(18.5, 19.5))

    elif name == "folder":
        folder = QPainterPath()
        folder.moveTo(3, 7)
        folder.lineTo(3, 18.5)
        folder.quadTo(3, 19.5, 4.5, 19.5)
        folder.lineTo(19.5, 19.5)
        folder.quadTo(21, 19.5, 21, 18.5)
        folder.lineTo(21, 9)
        folder.quadTo(21, 8, 19.5, 8)
        folder.lineTo(12, 8)
        folder.lineTo(10, 5.5)
        folder.lineTo(4.5, 5.5)
        folder.quadTo(3, 5.5, 3, 7)
        p.drawPath(folder)

    elif name == "close":
        p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5))
        p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))

    elif name == "copy":
        p.drawRoundedRect(QRectF(9, 8, 11, 12), 1.8, 1.8)
        back = QPainterPath()
        back.moveTo(6, 16)
        back.lineTo(5, 16)
        back.quadTo(4, 16, 4, 15)
        back.lineTo(4, 5)
        back.quadTo(4, 4, 5, 4)
        back.lineTo(14, 4)
        back.quadTo(15, 4, 15, 5)
        back.lineTo(15, 6)
        p.drawPath(back)

    elif name == "save":
        box = QPainterPath()
        box.moveTo(5, 4)
        box.lineTo(16, 4)
        box.lineTo(20, 8)
        box.lineTo(20, 19)
        box.quadTo(20, 20, 19, 20)
        box.lineTo(5, 20)
        box.quadTo(4, 20, 4, 19)
        box.lineTo(4, 5)
        box.quadTo(4, 4, 5, 4)
        p.drawPath(box)
        p.drawRect(QRectF(7.5, 4, 7.5, 5))
        p.drawRect(QRectF(7, 13.5, 10, 6.5))

    elif name == "edit":
        pen_path = QPainterPath()
        pen_path.moveTo(15.5, 4.5)
        pen_path.lineTo(19.5, 8.5)
        pen_path.lineTo(8.5, 19.5)
        pen_path.lineTo(4.5, 19.5)
        pen_path.lineTo(4.5, 15.5)
        pen_path.closeSubpath()
        p.drawPath(pen_path)

    elif name == "trash":
        p.drawLine(QPointF(4, 6.5), QPointF(20, 6.5))
        p.drawLine(QPointF(9.5, 4), QPointF(14.5, 4))
        bin_path = QPainterPath()
        bin_path.moveTo(6, 6.5)
        bin_path.lineTo(7, 19.5)
        bin_path.quadTo(7.1, 20.5, 8.2, 20.5)
        bin_path.lineTo(15.8, 20.5)
        bin_path.quadTo(16.9, 20.5, 17, 19.5)
        bin_path.lineTo(18, 6.5)
        p.drawPath(bin_path)
        p.drawLine(QPointF(10, 10.5), QPointF(10, 16.5))
        p.drawLine(QPointF(14, 10.5), QPointF(14, 16.5))

    elif name == "chevron_right":
        chev = QPainterPath()
        chev.moveTo(9.5, 6)
        chev.lineTo(15.5, 12)
        chev.lineTo(9.5, 18)
        p.drawPath(chev)

    p.end()
    return QIcon(pixmap)
