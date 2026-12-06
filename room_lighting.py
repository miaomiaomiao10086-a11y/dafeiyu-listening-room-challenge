"""Local light and floor contact for the 002 character in the walkable room."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QRadialGradient, QTransform

from gait import ANGLE_STEP, PHASES, STRENGTHS, foot_target


def footprints(yaw, phase, stride, fallback):
    # Match the quantization used by MeshRenderer, including half-length baked steps.
    yaw = round(yaw)
    if fallback:
        yaw = round(yaw / ANGLE_STEP) * ANGLE_STEP
        stride = min((0.,) + STRENGTHS, key=lambda s: abs(s - stride))
    else:
        stride = round(stride*12) / 12
    phase = round(phase*PHASES) / PHASES
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    # Measured centres of the two shoe soles in the original mesh. Projection
    # uses the same 1.032 viewport and camera elevation as the GLB renderer.
    centre = (.016*c - .074*s) / 1.032
    baseline = .5 + (.491 + .0175*(.016*s + .074*c)) / 1.032
    feet = []
    for side in (-1, 1):
        depth, lift, _ = foot_target(phase, stride)
        lateral = side * .056
        feet.append(((lateral*c - depth*s) / 1.032, .0175*(lateral*s + depth*c) / 1.032,
                     .050 + .022*abs(s), lift))
        phase += .5
    return centre, baseline, feet


def _pool(p, x, y, radius_x, radius_y, density):
    p.save()
    p.translate(x, y)
    p.scale(radius_x, radius_y)
    gradient = QRadialGradient(QPointF(), 1.)
    gradient.setColorAt(0, QColor(50, 29, 15, round(density)))
    gradient.setColorAt(.45, QColor(59, 35, 20, round(density*.56)))
    gradient.setColorAt(1., QColor(73, 49, 28, 0))
    p.setBrush(gradient)
    p.drawEllipse(QPointF(), 1., 1.)
    p.restore()


class RoomLighting:
    """One cached actor layer and soft silhouette, independent of the room photo."""
    def __init__(self):
        self.key = None

    def prepare(self, frame, position, pixel_height):
        # The window is above the sink, around x=395 in the 1400px photograph.
        # Quantize light changes spatially so an idle pose needs no new raster work.
        x = round(position.x() / 8) * 8
        y = round(position.y() / 10) * 10
        edge = min(frame.height(), max(64, round(pixel_height * .88)))
        key = frame.cacheKey(), x, y, edge
        if key == self.key:
            return
        self.key = key
        delta = (x - 395) / 215
        side = delta / math.sqrt(1 + delta*delta)
        window = math.exp(-delta*delta*.62 - ((y-605)/190)**2)
        screen = math.exp(-((x-800)/180)**2)
        self.shadow_opacity = .15 + .09*window

        # Prefilter at the displayed scale, then apply the room's warm bounce
        # and a restrained screen reflection through the existing alpha mask.
        self.actor = frame.scaledToHeight(edge, Qt.TransformationMode.SmoothTransformation)
        light = QLinearGradient(edge*(.5-.27*side), edge*.14, edge*(.5+.27*side), edge*.93)
        light.setColorAt(0, QColor(237, 215, 182, round(26 + 25*window)))
        light.setColorAt(.55, QColor(165, 143, 118, 35))
        light.setColorAt(1, QColor(145, 106, 77, 44))
        painter = QPainter(self.actor)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        painter.fillRect(self.actor.rect(), light)
        if screen > .015:
            spill = QLinearGradient(edge*.33, 0, edge*.82, 0)
            spill.setColorAt(0, QColor(73, 60, 51, round(33*screen)))
            spill.setColorAt(1, QColor(151, 179, 157, round(32*screen)))
            painter.fillRect(self.actor.rect(), spill)
        painter.end()

        # Flatten the actual animated silhouette onto the floor. Filtering the
        # small matte gives the penumbra of a broad window without a widget blur.
        matte = QPixmap(64, 20)
        matte.fill(Qt.GlobalColor.transparent)
        painter = QPainter(matte)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setTransform(QTransform(.65, 0., -.27*side, -.14, 32., 5.))
        painter.drawPixmap(QRectF(-32, -62.5, 64, 64), self.actor, QRectF(self.actor.rect()))
        painter.resetTransform()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(matte.rect(), QColor(74, 47, 27))
        painter.end()
        self.shadow = matte.scaled(19, 7, Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)

    def paint_floor(self, p, anchor, size, feet, jump):
        p.save()
        p.translate(anchor)
        p.scale(size, size)
        p.setPen(Qt.PenStyle.NoPen)
        p.setOpacity(self.shadow_opacity)
        p.drawPixmap(QRectF(-.5, -5/64, 1., 20/64), self.shadow, QRectF(self.shadow.rect()))
        p.setOpacity(1.)
        _pool(p, 0, .006, .218, .046, 53)
        for x, y, radius, lift in feet:
            pressure = math.exp(-68 * (lift + jump))
            _pool(p, x, y+.004, radius*1.33, .019, 32 + 47*pressure)
            _pool(p, x, y+.001, radius, .009, 118*pressure)
        p.restore()
