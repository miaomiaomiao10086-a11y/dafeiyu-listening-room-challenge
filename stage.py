"""The listening room and its independent, transparent desktop companion."""

from __future__ import annotations

import math
import os
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction, QColor, QFont, QFontDatabase, QFontMetrics, QImage, QLinearGradient,
    QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)
from PySide6.QtWidgets import QApplication, QMenu, QSizePolicy, QWidget
from model_renderer import model_renderer
from performance_tools import Beat
from room_lighting import RoomLighting, footprints
from room_walk import (FRONT_MASK, RoomWalk, body_height, note_hit,
                       paint_markers, project, unproject, view_rect, walkable)


DIALOGUE = {
    "hello": ("欸，你来啦。", "坐这儿，窗边正好有空。"),
    "snack": ("小鱼干？给我的呀？", "咔嚓。还有一半，我留着慢慢吃。"),
    "cheer": ("跟我来，一、二……", "三！这次踩准了。"),
}


class Stage(QWidget):
    performanceChanged = Signal()
    viewYawChanged = Signal(float)
    room_status_changed = Signal(str)
    room_activity_changed = Signal()
    room_note_collected = Signal(int)
    beat_seconds = 2.9

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self._init_scene(root)
        self.setMinimumSize(190, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("大肥鱼的听歌舞台")

    def _init_scene(self, root: Path):
        self.root = Path(root)
        if os.name == "nt" and not QFontMetrics(QFont("Microsoft YaHei UI")).inFont("鱼"):
            fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            for filename in ("msyh.ttc", "msyhbd.ttc"):
                if (fonts / filename).is_file():
                    QFontDatabase.addApplicationFont(str(fonts / filename))
        self.cast = [{"id": "fish", "name": "大肥鱼"}]
        self.model = model_renderer(self.root)
        self.view_yaw = 0.0
        self.display_yaw = 0.0
        self._contact_key = None
        self._contact = (.5, 1.0, .14)
        self._manual_view = False
        self._drag_yaw = 0.0
        self._orbit_drag = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._tap_count = 0
        self._backdrop = QPixmap()
        self._backdrop_key = None
        self.scene = "harbor"
        self._room_photo = QPixmap()
        self.playing = False
        self.title = ""
        self.mode = "local"
        self.level = 0.0
        self.reaction = ""
        self.performance = ""
        self.beats = ()
        self._hit_shapes = []
        self._tap_press = None
        self._sequence_start = time.monotonic()
        self._playback_message = ""
        self._playback_until = 0.0
        self._floating = False
        self.room_walk = None
        self._last_walk_tick = 0.
        self._room_lighting = RoomLighting()
        self._hover_floor = None
        self._clock = QTimer(self, interval=42)
        self._clock.timeout.connect(self._tick)

    def sizeHint(self):
        return QSize(680, 330)

    def set_scene(self, scene: str):
        if scene not in {"harbor", "room"} or scene == self.scene:
            return
        self.scene = scene
        if scene != "room":
            self.set_exploring(False)
        if scene == "room" and not self._floating and self._room_photo.isNull():
            self._room_photo.load(str(self.root / "assets" / "room.jpg"))
        self.update()

    @property
    def exploring(self):
        return self.room_walk is not None

    @property
    def room_game_active(self):
        return bool(self.room_walk and self.room_walk.game)

    @property
    def room_game_complete(self):
        return bool(self.room_walk and self.room_walk.collected == 3)

    @property
    def room_status(self):
        return self.room_walk.status if self.room_walk else ""

    def _room_state(self):
        return self.exploring, self.room_game_active, self.room_game_complete

    def _publish_room(self, before):
        if before != self._room_state():
            self.room_activity_changed.emit()
        self.room_status_changed.emit(self.room_status)
        self._sync_timer()
        self.update()

    def set_exploring(self, enabled):
        enabled = bool(enabled)
        if enabled and (self._floating or self.scene != "room" or self._room_photo.isNull()):
            return False
        if self.exploring != enabled:
            before = self._room_state()
            self.room_walk = RoomWalk(self.view_yaw) if enabled else None
            self.setMouseTracking(enabled)
            self._clear_hover()
            self._last_walk_tick = time.monotonic()
            self._backdrop_key = None
            self._tap_press = None
            self._publish_room(before)
        return True

    def start_room_game(self):
        if not self.set_exploring(True):
            return False
        before = self._room_state()
        self.room_walk.start_game()
        self._publish_room(before)
        return True

    def stop_room_game(self):
        if not self.exploring:
            return False
        before = self._room_state()
        self.room_walk.stop_game()
        self._publish_room(before)
        return True

    def _room_view(self):
        return view_rect(self.width(), self.height())

    def _room_click(self, point):
        walk = self.room_walk
        view = self._room_view()
        target = unproject(QPointF(point), view)
        note = walk.note
        self._clear_hover()
        if note_hit(note, point, view):
            target = note
        elif self.character_at(point) == 0:
            walk.cancel_walk()
            self.tap_character(0)
            return
        if walkable(target) and walk.go(target):
            self._last_walk_tick = time.monotonic()
            self.stop_performance()
            if self.reaction:
                self.reaction = ""
                self.performanceChanged.emit()
            walk.status = walk.guidance()
        else:
            walk.status = walk.guidance() if walk.game or self.room_game_complete else "这里不能落脚。试试厨房和电视柜前的空地。"
        self.room_status_changed.emit(self.room_status)
        self._sync_timer()
        self.update()

    def set_cast(self, main: dict, partner=None):
        """Accept a catalog record from existing callers. The stage has one resident."""
        if main and main.get("id") == "fish":
            self.cast = [dict(main)]

    def set_music(self, playing: bool, title: str, level: float = 0.0, mode: str = "local"):
        old_playing, old_title = self.playing, self.title
        self.playing, self.title, self.mode = bool(playing), str(title or ""), str(mode)
        level = float(level)
        self.level = min(1.0, max(0.0, level)) if self.playing and math.isfinite(level) else 0.0
        if self.playing and (not old_playing or old_title != self.title):
            self._playback_message = "一起听《" + self.title + "》" if self.title else "一起听一会儿吧。"
            self._playback_until = time.monotonic() + 3.5
        elif old_playing and not self.playing:
            self._playback_message = "歇一会儿，我在这里。"
            self._playback_until = time.monotonic() + 3.5
        self._sync_timer()
        self.update()

    def react(self, kind: str):
        if kind not in DIALOGUE:
            return
        if self.room_walk:
            self.room_walk.cancel_walk()
        self._manual_view = False
        self.reaction = kind
        self.performance = ""
        self.beats = ()
        self._sequence_start = time.monotonic()
        self._sync_timer()
        self.update()
        self.performanceChanged.emit()

    def start_performance(self, name, beats):
        if not beats or any(b.speaker < 0 or b.speaker >= len(self.cast) for b in beats):
            return
        if self.room_walk:
            self.room_walk.cancel_walk()
        self._manual_view = False
        self.reaction = ""
        self.performance = name
        self.beats = tuple(beats)
        self._sequence_start = time.monotonic()
        self._playback_until = 0
        self._sync_timer()
        self.update()
        self.performanceChanged.emit()

    def stop_performance(self):
        if not self.performance:
            return
        self.performance, self.beats = "", ()
        self._sync_timer()
        self.update()
        self.performanceChanged.emit()

    def copy_performance(self, source):
        self.performance, self.beats = source.performance, source.beats
        self.reaction, self._sequence_start = source.reaction, source._sequence_start
        self._tap_count = source._tap_count
        self._manual_view = source._manual_view
        if self.performance:
            self._playback_until = 0
        self._sync_timer()
        self.update()

    def current_beat(self, now):
        i = int((now - self._sequence_start) // self.beat_seconds)
        return self.beats[i] if 0 <= i < len(self.beats) else None

    def tap_character(self, index):
        if index != 0:
            return
        turn = self._tap_count % 3
        self._tap_count += 1
        if turn == 0:
            words = "嗯？你叫我呀。"
            if self.playing and self.title:
                words = f"我在陪你听《{self.title}》呀。"
            beats = (Beat(0, words, "front"),)
        elif turn == 1:
            beats = (Beat(0, "嘘，小鱼干藏在围裙口袋里。", "side"),)
        else:
            view = "灯塔那边，是不是又来了一艘小船？" if self.scene == "harbor" else "你看，光都挪到桌边了。"
            beats = (Beat(0, view, "back"), Beat(0, "回来啦。刚刚看到哪儿了？", "front"))
        self.start_performance("tap", beats)

    def character_at(self, position):
        if self.room_walk and FRONT_MASK.contains(unproject(QPointF(position), self._room_view())):
            return None
        for i, transform, target, face in reversed(self._hit_shapes):
            inverse, ok = transform.inverted()
            if not ok:
                continue
            point = inverse.map(QPointF(position))
            if not target.contains(point):
                continue
            x = int((point.x() - target.left()) / target.width() * face.width())
            y = int((point.y() - target.top()) / target.height() * face.height())
            if 0 <= x < face.width() and 0 <= y < face.height() and face.toImage().pixelColor(x, y).alpha() > 32:
                return i
        return None

    def set_view_yaw(self, degrees):
        if not math.isfinite(degrees):
            return
        yaw = float(degrees) % 360.0
        if self.room_walk is not None:
            self.room_walk.cancel_walk()
            self.room_walk.yaw = yaw
            self._sync_timer()
            self.update()
        if self._manual_view and yaw == self.view_yaw:
            return
        self.view_yaw = yaw
        self._manual_view = True
        self.viewYawChanged.emit(yaw)
        self.update()

    def _clear_hover(self):
        if self._hover_floor is not None:
            self._hover_floor = None
            self.update()
        self.unsetCursor()

    def leaveEvent(self, event):
        self._clear_hover()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta:
            self.set_view_yaw(self.view_yaw + delta / 120 * 15)
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        step = 5 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 15
        if event.key() == Qt.Key.Key_Left:
            self.set_view_yaw(self.view_yaw - step)
        elif event.key() == Qt.Key.Key_Right:
            self.set_view_yaw(self.view_yaw + step)
        elif event.key() == Qt.Key.Key_Home:
            self.set_view_yaw(0)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._tap_press = event.position()
            self._drag_yaw = self.room_walk.yaw if self.exploring else self.view_yaw
            self._orbit_drag = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.exploring and not event.buttons():
            point = event.position()
            view = self._room_view()
            floor = unproject(point, view)
            if note_hit(self.room_walk.note, point, view) or self.character_at(point) == 0:
                self._clear_hover()
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            elif walkable(floor):
                self._hover_floor = floor
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.update()
            else:
                self._clear_hover()
        if self._tap_press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            offset = event.position().x() - self._tap_press.x()
            if self._orbit_drag or abs(offset) >= QApplication.startDragDistance():
                self._orbit_drag = True
                self.set_view_yaw(self._drag_yaw + offset * 270 / max(1, self.width()))
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._tap_press is not None:
            if not self._orbit_drag and (event.position() - self._tap_press).manhattanLength() < QApplication.startDragDistance():
                if self.exploring:
                    self._room_click(event.position())
                else:
                    self.tap_character(self.character_at(event.position()))
            self._tap_press = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _dialogue(self, now: float):
        elapsed = now - self._sequence_start
        beat = self.current_beat(now)
        if beat:
            return beat.speaker, beat.words
        if self.reaction and elapsed < 4.6:
            return 0, DIALOGUE[self.reaction][0 if elapsed < 2.1 else 1]
        if now < self._playback_until:
            return 0, self._playback_message
        return None

    def _sync_timer(self):
        moving = self.room_walk and self.room_walk.path
        active = self.isVisible() and (self.playing or self.reaction or self.performance or moving or time.monotonic() < self._playback_until)
        if active and not self._clock.isActive():
            self._clock.start()
        elif not active and self._clock.isActive():
            self._clock.stop()

    def _tick(self):
        if self.room_walk and self.room_walk.path:
            now = time.monotonic()
            before = self._room_state()
            previous = self.room_status
            collected = self.room_walk.collected
            self.room_walk.step(now - self._last_walk_tick)
            self._last_walk_tick = now
            if self.room_walk.collected != collected:
                self.room_note_collected.emit(self.room_walk.collected)
            if self.room_status != previous:
                self._publish_room(before)
        if self.performance and self.current_beat(time.monotonic()) is None:
            self.stop_performance()
        if self.reaction and time.monotonic() - self._sequence_start >= 4.6:
            self.reaction = ""
        self._sync_timer()
        self.update()

    def hideEvent(self, event):
        self.set_exploring(False)
        self._clear_deferred_click()
        self._clock.stop()
        super().hideEvent(event)

    def _clear_deferred_click(self):
        if self._floating:
            self._deferred_click.stop()
            self._pending_actor = None

    def showEvent(self, event):
        super().showEvent(event)
        self._tick()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        now = time.monotonic()
        if not self._floating:
            dpr = self.devicePixelRatioF()
            key = (self.width(), self.height(), dpr, self.scene, self.exploring)
            if key != self._backdrop_key:
                self._backdrop = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
                self._backdrop.setDevicePixelRatio(dpr)
                self._backdrop.fill(Qt.GlobalColor.transparent)
                background = QPainter(self._backdrop)
                background.setRenderHint(QPainter.RenderHint.Antialiasing)
                if self.scene == "room" and not self._room_photo.isNull():
                    self._paint_room(background)
                else:
                    self._paint_harbor(background)
                background.end()
                self._backdrop_key = key
            painter.drawPixmap(0, 0, self._backdrop)
            if self.exploring:
                paint_markers(painter, self.room_walk, self._room_view(), self._hover_floor)
            else:
                self._paint_record(painter, now)
        self._paint_cast(painter, now)
        painter.end()

    def _paint_room(self, p):
        p.save()
        w, h = self.width(), self.height()
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 18, 18)
        p.setClipPath(frame)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        photo = self._room_photo
        if self.exploring:
            p.fillRect(self.rect(), QColor("#e3dac9"))
            p.drawPixmap(self._room_view(), photo, QRectF(photo.rect()))
            p.restore()
            return
        scale = max(w / photo.width(), h / photo.height())
        sw, sh = w / scale, h / scale
        source = QRectF((photo.width()-sw)/2, (photo.height()-sh)/2, sw, sh)
        p.drawPixmap(QRectF(0, 0, w, h), photo, source)

        # The pet and the turntable share the same foreground tabletop.
        top = h * .765
        grain = QLinearGradient(0, top, 0, h)
        grain.setColorAt(0.00, QColor("#E4C59F"))
        grain.setColorAt(0.07, QColor("#EAD1AE"))
        grain.setColorAt(1.00, QColor("#D9B38C"))
        p.fillRect(QRectF(0, top, w, h - top), grain)
        p.setPen(QPen(QColor("#A68362"), max(1.0, h / 280)))
        p.drawLine(QPointF(0, top), QPointF(w, top))
        p.setPen(QPen(QColor(137, 98, 67, 50), max(.7, h / 530)))
        for x in (-.07, .23, .53, .83, 1.13):
            p.drawLine(QPointF((.50 + (x-.50)*.87)*w, top+2), QPointF(x*w, h))
        p.restore()

    def _paint_harbor(self, p):
        p.save()
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 18, 18)
        p.setClipPath(frame)
        p.scale(self.width() / 700, self.height() / 340)
        p.setPen(Qt.PenStyle.NoPen)
        sky = QLinearGradient(0, 0, 0, 195)
        sky.setColorAt(0, QColor("#F1D3B8"))
        sky.setColorAt(1, QColor("#FFF0CB"))
        p.fillRect(QRectF(0, 0, 700, 234), sky)
        p.setBrush(QColor("#FBE5BF"))
        p.drawEllipse(QPointF(545, 72), 46, 46)
        p.setBrush(QColor("#F9B570"))
        p.drawEllipse(QPointF(545, 72), 34, 34)

        hills = QPainterPath(QPointF(0, 168))
        hills.cubicTo(53, 152, 88, 139, 119, 150)
        hills.cubicTo(161, 164, 184, 161, 224, 173)
        hills.lineTo(0, 191)
        hills.closeSubpath()
        p.fillPath(hills, QColor("#B8BCA1"))
        coast = QPainterPath(QPointF(414, 178))
        coast.cubicTo(455, 159, 479, 163, 500, 155)
        coast.cubicTo(545, 137, 567, 146, 603, 130)
        coast.cubicTo(646, 117, 668, 128, 700, 105)
        coast.lineTo(700, 187)
        coast.closeSubpath()
        p.fillPath(coast, QColor("#A1AC91"))

        sea = QLinearGradient(0, 168, 0, 242)
        sea.setColorAt(0, QColor("#C3D3B9"))
        sea.setColorAt(1, QColor("#87B5A5"))
        p.fillRect(QRectF(0, 173, 700, 72), sea)
        p.setPen(QPen(QColor("#E3E3BF"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for x, y, width in ((25, 188, 38), (127, 206, 51), (207, 183, 21), (375, 199, 32),
                            (482, 182, 44), (550, 205, 59), (629, 187, 22)):
            p.drawLine(QPointF(x, y), QPointF(x + width, y))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#F1D8AB"))
        p.drawPolygon(QPolygonF([QPointF(592, 141), QPointF(594, 116), QPointF(601, 116), QPointF(604, 139)]))
        p.setBrush(QColor("#A86C50"))
        p.drawRect(QRectF(593, 116, 9, 4))
        p.drawPolygon(QPolygonF([QPointF(591, 115), QPointF(598, 109), QPointF(605, 115)]))
        p.fillRect(QRectF(0, 224, 700, 7), QColor("#B99270"))
        p.fillRect(QRectF(0, 231, 700, 6), QColor("#F1CE9C"))
        floor = QLinearGradient(0, 237, 0, 340)
        floor.setColorAt(0, QColor("#EBD4B3"))
        floor.setColorAt(1, QColor("#D7B48D"))
        p.fillRect(QRectF(0, 237, 700, 103), floor)
        p.setPen(QPen(QColor("#CCAA86"), 1))
        for x in (-98, 62, 226, 394, 558, 726):
            p.drawLine(QPointF(350 + (x - 350) * 0.80, 238), QPointF(x, 340))
        p.setPen(QPen(QColor("#DBBD99"), 1))
        p.drawLine(QPointF(0, 279), QPointF(700, 279))
        p.restore()

    def _paint_record(self, p, now):
        p.save()
        unit = min(self.width() / 700, self.height() / 340)
        p.translate(self.width() * .045, self.height() * .773)
        p.scale(unit, unit)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(97, 73, 50, 35))
        p.drawEllipse(QRectF(-3, 29, 83, 9))
        p.setBrush(QColor("#986D54"))
        p.drawRoundedRect(QRectF(0, 0, 77, 33), 6, 6)
        p.setBrush(QColor("#C7976D"))
        p.drawRoundedRect(QRectF(0, -3, 77, 29), 6, 6)
        p.setBrush(QColor("#42534C"))
        p.drawEllipse(QRectF(6, 0, 48, 23))
        p.save()
        p.translate(30, 11)
        p.scale(1, .48)
        if self.playing:
            p.rotate((now * 90) % 360)
        p.setPen(QPen(QColor("#83968A"), 1.8))
        p.drawArc(QRectF(-18, -18, 36, 36), 25 * 16, 108 * 16)
        p.drawArc(QRectF(-15, -15, 30, 30), 195 * 16, 55 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#E1AF79"))
        p.drawEllipse(QPointF(), 6, 6)
        p.restore()
        p.setPen(QPen(QColor("#665D50"), 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPolyline(QPolygonF([QPointF(63, 4), QPointF(61, 13), QPointF(48, 17)]))
        p.restore()

    @staticmethod
    def _turn_envelope(elapsed, duration):
        # Accelerate and decelerate into a turn, then settle at the selected view.
        t = max(0.0, min(1.0, elapsed / .72, (duration - elapsed) / .72))
        return t * t * (3 - 2 * t)

    def _turn_to(self, target, elapsed, duration):
        yaw = self.room_walk.yaw if self.room_walk else self.view_yaw
        shortest = (target - yaw + 180) % 360 - 180
        return shortest * self._turn_envelope(elapsed, duration)

    def _ground_contact(self, frame):
        # The framed camera leaves a small transparent margin below the shoes.
        # Read a thumbnail once per angle to keep the shadow under their soles.
        key = frame.cacheKey()
        if key != self._contact_key:
            thumbnail = frame.toImage().scaledToHeight(64).convertToFormat(QImage.Format.Format_RGBA8888)
            width, height = thumbnail.width(), thumbnail.height()
            pixels = thumbnail.constBits()
            self._contact_key, self._contact = key, (.5, 1.0, .14)
            for y in range(height - 1, height * 3 // 4, -1):
                start = y * thumbnail.bytesPerLine()
                row = pixels[start + 3:start + 4 * width:4]
                xs = [x for x, alpha in enumerate(row) if alpha >= 100]
                if len(xs) >= 2:
                    self._contact = ((xs[0] + xs[-1] + 1) / (2 * width), (y + 1) / height,
                                     (xs[-1] - xs[0] + 1) / width)
                    break
        return self._contact

    def _paint_cast(self, p, now):
        self._hit_shapes = []
        w, h = self.width(), self.height()
        floor = h * (.96 if self._floating else .90)
        cap = h * (.80 if self._floating else .70)
        elapsed = now - self._sequence_start
        beat = self.current_beat(now)
        dx = dy = tilt = turn = 0.0
        if self.playing:
            sway = math.sin(now * 2.55)
            if self.exploring:
                tilt = sway * (.35 + self.level * .65)
            else:
                dy = -abs(sway) * h * (.004 + self.level * .022)
                tilt = sway * (1.0 + self.level * 2)
        if self.reaction and 0 <= elapsed < 4.6:
            pulse = math.sin(math.pi * elapsed / 4.6)
            if self.reaction == "hello":
                tilt += pulse * math.sin(elapsed * 5) * 3.8
                turn = pulse * math.sin(elapsed * 2.6) * 14
            elif self.reaction == "snack":
                turn = self._turn_to(65, elapsed, 3.5)
                dx -= pulse * w * .017
                tilt -= pulse * 3
            elif self.reaction == "cheer":
                dy -= pulse * abs(math.sin(elapsed * 5)) * h * .06
        elif beat:
            phrase_time = elapsed % self.beat_seconds
            gesture_yaw = {"side": 76, "back": 180}.get(beat.gesture, 0)
            turn = self._turn_to(gesture_yaw, phrase_time, self.beat_seconds)
            tilt += 2.3 * math.sin(math.pi * phrase_time / self.beat_seconds)

        walk = self.room_walk
        origin_x = w / 2
        base_yaw = walk.yaw if walk else self.view_yaw
        self.display_yaw = (base_yaw + (0 if self._manual_view else turn)) % 360
        if walk:
            view = self._room_view()
            anchor = project(walk.position, view)
            origin_x, floor = anchor.x(), anchor.y()
            cap = body_height(walk.position) * view.width()/1400
        if walk and walk.path:
            dy = tilt = 0.
            face = self.model.frame(self.display_yaw, walk_phase=walk.phase, stride=walk.stride)
        else:
            face = self.model.frame(self.display_yaw)
        if face.isNull():
            return
        ratio = min(w * .82 / face.width(), cap / face.height())
        width, height = face.width() * ratio, face.height() * ratio
        local = QRectF(-width / 2, -height, width, height)
        artwork = face
        if walk:
            centre, sole_y, feet = footprints(self.display_yaw, walk.phase,
                                              walk.stride if walk.path else 0.,
                                              self.model.backend == "fallback")
            light = self._room_lighting
            light.prepare(face, walk.position, height*self.devicePixelRatioF())
            light.paint_floor(p, anchor + QPointF(dx, 0), height, feet, max(0., -dy/height))
            artwork = light.actor
            floor += (1 - sole_y)*height
            origin_x -= centre*width
        rect = local.translated(origin_x, floor)
        p.save()
        if not walk:
            foot_x, foot_y, span = self._ground_contact(face)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(92, 68, 48, 31))
            contact = QPointF(origin_x + dx + (foot_x - .5) * width, floor + (foot_y - 1) * height)
            p.drawEllipse(contact, width * (.045 + .72 * span), max(2.0, height * .012))
        p.translate(origin_x + dx, floor + dy)
        p.rotate(tilt)
        p.drawPixmap(local, artwork, QRectF(artwork.rect()))
        self._hit_shapes.append((0, p.worldTransform(), local, face))
        p.restore()

        if walk:
            p.save()
            p.setClipRect(rect.adjusted(-10,-14,10,.25*height), Qt.ClipOperation.IntersectClip)
            p.translate(view.topLeft())
            p.scale(view.width()/1400, view.height()/1000)
            p.setClipPath(FRONT_MASK, Qt.ClipOperation.IntersectClip)
            p.drawPixmap(0, 0, self._room_photo)
            p.restore()
        if self.reaction:
            self._paint_prop(p, rect, now)
        line = self._dialogue(now)
        if line:
            self._paint_speech(p, rect, line[1])

    def _paint_prop(self, p, fish, now):
        elapsed = now - self._sequence_start
        if not 0 <= elapsed < 4.6:
            return
        w, h = self.width(), self.height()
        x, y = fish.left() + fish.width() * .17, fish.center().y()
        if self.reaction == "snack":
            if elapsed > 2.65:
                return
            # Move the treat from the left edge towards her hands while she turns.
            progress = min(1.0, elapsed / 1.6)
            x -= (1 - progress) * w * .15
            y = fish.top() + fish.height() * .68 - math.sin(progress * math.pi) * h * .055
        radius = max(6.0, min(w, h) * .035)
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        if self.reaction == "snack":
            p.setBrush(QColor("#F0BC72"))
            p.setPen(QPen(QColor("#A56742"), max(1.4, radius * .12)))
            p.drawPolygon(QPolygonF([QPointF(x-radius*.62, y), QPointF(x-radius*1.47, y-radius*.54),
                                     QPointF(x-radius*1.47, y+radius*.54)]))
            p.drawEllipse(QPointF(x, y), radius, radius * .56)
            p.drawLine(QPointF(x+radius*.33, y-radius*.28), QPointF(x+radius*.33, y+radius*.28))
        elif self.reaction == "cheer":
            for side in (-1, 1):
                cx = x + side * radius * .9
                cy = y - radius * .45 * math.sin(elapsed * 5)
                points = [QPointF(cx + math.cos(k * math.pi / 4) * radius * (1 if k % 2 == 0 else .34),
                                  cy + math.sin(k * math.pi / 4) * radius * (1 if k % 2 == 0 else .34)) for k in range(8)]
                p.setBrush(QColor("#C77542") if side == -1 else QColor("#F4CA79"))
                p.drawPolygon(QPolygonF(points))
        else:
            p.setPen(QPen(QColor("#42877B"), max(1.8, radius * .20), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for ring in (1, 1.55):
                r = radius * ring
                p.drawArc(QRectF(x - r, y - r, 2*r, 2*r), -41 * 16, 82 * 16)
        p.restore()

    def _paint_speech(self, p, speaker, text):
        w, h = self.width(), self.height()
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(max(11, min(16, round(h * (.065 if self._floating else .047)))))
        font.setWeight(QFont.Weight.Medium)
        p.setFont(font)
        metrics = QFontMetrics(font)
        width = min(w - 12, max(46, metrics.horizontalAdvance(text) + 24))
        height = metrics.height() + 12
        center = speaker.center().x()
        x = min(max(6, center - width / 2), w - width - 6)
        y = max(4, speaker.top() - height - 13)
        bubble = QRectF(x, y, width, height)
        p.setPen(QPen(QColor("#C9B394"), 1))
        p.setBrush(QColor("#FFF9EA"))
        p.drawRoundedRect(bubble, 12, 12)
        tail_x = min(max(x + 12, center), x + width - 12)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(tail_x - 5, bubble.bottom() - 1), QPointF(tail_x, bubble.bottom() + 5),
                                  QPointF(tail_x + 5, bubble.bottom() - 1)]))
        p.setPen(QColor("#493E34"))
        p.drawText(bubble, Qt.AlignmentFlag.AlignCenter, metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(width - 16)))


class FloatingPet(Stage):
    restoreRequested = Signal()
    toggleRequested = Signal()

    def __init__(self, root: Path, parent=None):
        QWidget.__init__(self, parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self._init_scene(root)
        self._floating = True
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("大肥鱼同听室 · 桌面浮宠")
        self.setAccessibleName("大肥鱼浮宠，轻点互动，双击播放或暂停，右键或 Esc 返回同听室")
        self.setToolTip("轻点互动 · 双击播放或暂停 · 拖动换位置 · 滚轮转向 · 右键返回")
        self._press_at = None
        self._dragging = False
        self._offset = QPoint()
        self._deferred_click = QTimer(self, singleShot=True)
        self._deferred_click.timeout.connect(self._finish_click)
        self._pending_actor = None
        self._double_click = False
        self.resize(285, 188)
        screen = self.screen()
        if screen:
            area = screen.availableGeometry()
            self.move(area.right() - self.width() - 34, area.bottom() - self.height() - 42)
        self._menu = QMenu(self)
        restore = QAction("返回同听室", self._menu)
        restore.triggered.connect(self.close)
        self._menu.addAction(restore)
        toggle = QAction("播放 / 暂停", self._menu)
        toggle.triggered.connect(self.toggleRequested.emit)
        self._menu.addAction(toggle)
        self._menu.addSeparator()
        self._menu.addAction("向左转 30°", lambda: self.set_view_yaw(self.view_yaw - 30))
        self._menu.addAction("向右转 30°", lambda: self.set_view_yaw(self.view_yaw + 30))
        self._menu.addAction("回到正面", lambda: self.set_view_yaw(0))


    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._double_click = False
            self._press_at = event.globalPosition().toPoint()
            self._offset = self._press_at - self.frameGeometry().topLeft()
            self._dragging = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_at is not None and event.buttons() & Qt.MouseButton.LeftButton:
            where = event.globalPosition().toPoint()
            if (where - self._press_at).manhattanLength() >= QApplication.startDragDistance():
                self._dragging = True
            if self._dragging:
                self._deferred_click.stop()
                self.move(where - self._offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._press_at is not None and not self._dragging and not self._double_click:
                actor = self.character_at(event.position())
                if actor is not None:
                    self._pending_actor = self.cast[actor].get("id")
                    self._deferred_click.start(QApplication.doubleClickInterval())
            self._press_at = None
            self._dragging = False
            self._double_click = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _finish_click(self):
        actor = self._pending_actor
        self._pending_actor = None
        if self.isVisible() and actor is not None:
            for i, pet in enumerate(self.cast):
                if pet.get("id") == actor:
                    self.tap_character(i)
                    break

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self._dragging:
            self._deferred_click.stop()
            self._double_click = True
            self._press_at = None
            self.toggleRequested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        self._menu.popup(event.globalPos())
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        user_closed_visible_pet = self.isVisible() and not QApplication.closingDown()
        super().closeEvent(event)
        if user_closed_visible_pet:
            self.restoreRequested.emit()
