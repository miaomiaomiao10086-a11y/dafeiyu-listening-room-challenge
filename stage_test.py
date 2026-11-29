"""Run with python stage_test.py. No window or audio device is required."""
import json
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QImage, QMouseEvent, QPainter
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QWidget

from stage import FloatingPet, Stage


ROOT = Path(__file__).resolve().parent


class ListeningRoomTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        with (ROOT / "catalog.json").open(encoding="utf-8-sig") as data:
            cls.pets = {p["id"]: p for p in json.load(data)}

    def setUp(self):
        self.stage = Stage(ROOT)
        self.stage.resize(700, 340)
        self.stage.set_cast(self.pets["fish"])
        self.stage.show()
        self.app.processEvents()

    def tearDown(self):
        self.stage.close()

    def test_only_fish_draws_at_small_width_in_both_scenes(self):
        self.stage.resize(250, 185)
        self.stage.set_cast(self.pets["fish"], {"id": "legacy-selection"})
        self.stage.set_cast({"id": "legacy-selection", "image": "missing.png"})
        for scene in ("harbor", "room"):
            self.stage.set_scene(scene)
            frame = self.stage.grab().toImage()
            self.assertEqual(frame.deviceIndependentSize().toSize(), self.stage.size())
            self.assertEqual([pet["id"] for pet in self.stage.cast], ["fish"])
            self.assertEqual(len(self.stage._hit_shapes), 1)
            self.assertFalse(self.stage._hit_shapes[0][3].isNull())
            self.assertNotEqual(frame.pixelColor(10, 10), frame.pixelColor(10, 170))

    def test_three_gestures_have_distinct_motion_and_two_solo_lines(self):
        pictures = []
        lines = []
        for action in ("hello", "snack", "cheer"):
            self.stage.react(action)
            self.stage._sequence_start -= .8
            pictures.append(self.stage.grab().toImage())
            start = self.stage._sequence_start
            self.assertEqual(self.stage._dialogue(start + .8)[0], 0)
            who, reply = self.stage._dialogue(start + 2.2)
            self.assertEqual(who, 0)
            lines.append(reply)
        self.assertEqual(len(set(lines)), 3)
        for i, frame in enumerate(pictures):
            for other in pictures[i+1:]:
                # Crop out speech so the comparison also checks the stage action.
                self.assertNotEqual(frame.copy(95, 155, 470, 145), other.copy(95, 155, 470, 145))
        self.stage._sequence_start -= 6
        self.stage._tick()
        self.assertFalse(self.stage.reaction)
        self.assertFalse(self.stage._clock.isActive())

    def test_room_keeps_cast_and_harbor_restores(self):
        before = self.stage.grab().toImage()
        self.stage.set_scene("room")
        self.assertFalse(self.stage._room_photo.isNull())
        room = self.stage.grab().toImage()
        self.assertNotEqual(room.copy(5, 10, 100, 90), before.copy(5, 10, 100, 90))
        self.assertEqual([p["id"] for p in self.stage.cast], ["fish"])
        self.stage.set_scene("unknown")
        self.assertEqual(self.stage.scene, "room")
        self.stage.set_scene("harbor")
        self.assertEqual(self.stage.grab().toImage(), before)

    def test_continuous_turn_uses_one_model_and_returns_to_selected_view(self):
        self.stage.set_view_yaw(310)
        self.stage.react("snack")
        art = []
        for elapsed in (0, .2, .4, .8, 1.4, 3.45, 4.59):
            frame = QImage(self.stage.size(), QImage.Format.Format_ARGB32_Premultiplied)
            frame.fill(Qt.GlobalColor.transparent)
            painter = QPainter(frame)
            self.stage._paint_cast(painter, self.stage._sequence_start + elapsed)
            painter.end()
            expected = (310 + 115 * self.stage._turn_envelope(elapsed, 3.5)) % 360
            self.assertAlmostEqual(self.stage.display_yaw, expected, places=5)
            self.assertEqual(len(self.stage._hit_shapes), 1)
            pixmap = self.stage._hit_shapes[0][3]
            self.assertTrue(pixmap.hasAlphaChannel())
            art.append(pixmap.toImage())
        self.assertNotEqual(art[0], art[2])
        self.assertNotEqual(art[2], art[3])
        self.assertEqual(art[0], art[-1])
        self.stage.set_view_yaw(20)
        self.stage._sequence_start -= 1
        self.stage.grab()
        self.assertEqual(self.stage.display_yaw, 20)
        self.assertEqual(self.stage.reaction, "snack")

    def test_keyboard_and_drag_rotate_without_triggering_a_tap(self):
        stage = self.stage
        stage.set_view_yaw(355)
        QTest.keyClick(stage, Qt.Key.Key_Right)
        self.assertEqual(stage.view_yaw, 10)
        QTest.keyClick(stage, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(stage.view_yaw, 5)
        QTest.keyClick(stage, Qt.Key.Key_Home)
        self.assertEqual(stage.view_yaw, 0)
        point = QPoint(350, 200)
        end = point + QPoint(140, 1)
        QTest.mousePress(stage, Qt.MouseButton.LeftButton, pos=point)
        event = QMouseEvent(QEvent.Type.MouseMove, QPointF(end), QPointF(stage.mapToGlobal(end)),
                            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(stage, event)
        QTest.mouseRelease(stage, Qt.MouseButton.LeftButton, pos=end)
        stage.grab()
        self.assertAlmostEqual(stage.display_yaw, 54)
        self.assertFalse(stage.performance)

    def test_solo_reply_track_change_pause_and_resume(self):
        self.stage.set_cast(self.pets["fish"], None)
        self.stage.react("snack")
        self.assertEqual(self.stage._dialogue(self.stage._sequence_start + 2.5)[0], 0)
        self.stage._sequence_start -= 6
        self.stage._tick()
        self.stage.set_music(True, "浪花", 3)
        self.assertEqual(self.stage.level, 1.0)
        self.assertIn("浪花", self.stage._playback_message)
        self.stage.set_music(True, "晚风", .5, "system")
        self.assertEqual(self.stage.mode, "system")
        self.assertIn("晚风", self.stage._playback_message)
        deadline = self.stage._playback_until
        self.stage.set_music(True, "晚风", .4, "system")
        self.assertEqual(self.stage._playback_until, deadline)
        self.stage.set_music(False, "晚风", .5)
        self.assertEqual(self.stage.level, 0)
        self.assertIn("歇", self.stage._playback_message)
        self.stage.set_music(True, "晚风")
        self.assertIn("晚风", self.stage._playback_message)
        self.assertTrue(self.stage._clock.isActive())
        self.stage.hide()
        self.assertFalse(self.stage._clock.isActive())

    def test_floating_controls_transparency_drag_and_close(self):
        owner = QWidget()
        floating = FloatingPet(ROOT, owner)
        try:
            floating.set_cast(self.pets["fish"])
            floating.react("hello")
            floating.set_music(True, "海边")
            floating.show()
            self.app.processEvents()
            self.assertTrue(floating.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
            self.assertTrue(floating.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
            self.assertEqual(floating.grab().toImage().pixelColor(1, 1).alpha(), 0)
            toggles, restores = QSignalSpy(floating.toggleRequested), QSignalSpy(floating.restoreRequested)
            QTest.mouseDClick(floating, Qt.MouseButton.LeftButton)
            self.assertEqual(toggles.count(), 1)
            before = floating.pos()
            local = QPoint(80, 75)
            start = floating.mapToGlobal(local)
            drag = QPoint(38, 19)
            QTest.mousePress(floating, Qt.MouseButton.LeftButton, pos=local)
            event = QMouseEvent(QEvent.Type.MouseMove, QPointF(local + drag), QPointF(start + drag),
                                Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(floating, event)
            QTest.mouseRelease(floating, Qt.MouseButton.LeftButton, pos=local)
            self.assertEqual(floating.pos(), before + drag)
            self.assertEqual(toggles.count(), 1)
            menu_event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, local, floating.mapToGlobal(local))
            QApplication.sendEvent(floating, menu_event)
            self.assertTrue(floating._menu.isVisible())
            floating._menu.actions()[0].trigger()
            self.assertEqual(restores.count(), 1)
            self.assertFalse(floating.isVisible())
            floating._menu.close()
            floating.show()
            QTest.keyClick(floating, Qt.Key.Key_Escape)
            self.assertEqual(restores.count(), 2)
            self.assertFalse(floating.isVisible())
            floating.show()
            floating.close()
            self.assertEqual(restores.count(), 3)
            self.assertFalse(floating.isVisible())
            self.assertFalse(floating._clock.isActive())
            floating.show()
            floating.hide()
            floating.close()
            self.assertEqual(restores.count(), 3, "Closing the owner must not reopen its main window")
        finally:
            floating.close()
            owner.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
