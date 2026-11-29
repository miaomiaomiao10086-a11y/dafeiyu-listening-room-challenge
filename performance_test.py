import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from app import Window
from performance_tools import Beat, current_song, dedication, install_performance_tools


APP = QApplication.instance() or QApplication([])


def actor_point(stage, index):
    stage.grab()
    _, transform, rect, _ = next(s for s in stage._hit_shapes if s[0] == index)
    center = transform.map(rect.center()).toPoint()
    if stage.character_at(center) == index:
        return center
    raise AssertionError("The visible center of the portrait did not receive input")


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        prefs = QSettings(str(Path(self.tmp.name) / "prefs.ini"), QSettings.IniFormat)
        self.window = Window(settings=prefs)
        self.window.engine.output.setMuted(True)
        self.tools = install_performance_tools(self.window)
        self.window.show()
        APP.processEvents()

    def tearDown(self):
        self.window.close()
        self.tmp.cleanup()

    def test_only_clicking_fish_starts_her_contextual_replies(self):
        w = self.window
        QTest.mouseClick(w.stage, Qt.LeftButton, pos=QPoint(4, 4))
        self.assertFalse(w.stage.performance)
        w.stage.set_music(True, "潮汐来信")
        for pose, expected in (("front", "潮汐来信"), ("side", "小鱼干"), ("back", "小船")):
            QTest.mouseClick(w.stage, Qt.LeftButton, pos=actor_point(w.stage, 0))
            first = w.stage.beats[0]
            self.assertEqual((first.speaker, first.gesture), (0, pose))
            self.assertIn(expected, first.words)
            self.assertEqual(w.floating.beats, w.stage.beats)
        w.stage.set_scene("room")
        for _ in range(3):
            w.stage.tap_character(0)
        self.assertIn("桌边", w.stage.beats[0].words)
        w.room.reactions["snack"].click()
        self.assertFalse(w.stage.performance)
        self.assertEqual(w.floating.reaction, "snack")

    def test_slider_stage_and_floating_share_angles_and_ground_anchor(self):
        w = self.window
        t = self.tools
        self.assertTrue(t.yaw_slider.isVisible())
        t.yaw_slider.setValue(73)
        self.assertEqual(t.yaw_value.text(), "73°")
        for scene in ("harbor", "room"):
            for surface in (w.stage, w.floating):
                surface.set_scene(scene)
                surface.grab()
                self.assertEqual((surface.view_yaw, surface.display_yaw), (73, 73))
                self.assertEqual(len(surface._hit_shapes), 1)
                who, _, rect, image = surface._hit_shapes[0]
                self.assertEqual(who, 0)
                self.assertEqual(image.cacheKey(), surface.model.frame(73).cacheKey())
                self.assertEqual(rect.bottom(), 0)
                self.assertAlmostEqual(rect.center().x(), 0)
        w.stage.start_performance("tap", (Beat(0, "看看我的小围裙。", "back"),))
        for surface in (w.stage, w.floating):
            surface._sequence_start -= 1.1
            surface.grab()
            self.assertEqual(surface.display_yaw, 180)
            self.assertNotEqual(surface._hit_shapes[0][3].toImage(), surface.model.frame(73).toImage())
        w.floating.set_view_yaw(-10)
        self.assertEqual((w.stage.view_yaw, t.yaw_slider.value()), (350, 350))
        for surface in (w.stage, w.floating):
            surface.grab()
            self.assertEqual(surface.display_yaw, 350)
        t.yaw_reset.click()
        self.assertEqual((w.floating.view_yaw, t.yaw_value.text()), (0, "0°"))

    def test_solo_song_card_uses_real_song_and_stops_on_track_change(self):
        w = self.window
        self.assertIs(install_performance_tools(w), self.tools)
        self.assertTrue(self.tools.button.isVisible())
        self.tools.button.click()
        self.assertEqual(self.tools.button.text(), "收起点歌单")
        self.assertEqual(w.stage.performance, "dedication")
        self.assertEqual([b.speaker for b in w.stage.beats], [0, 0, 0])
        self.assertIn(w.engine.title, w.stage.beats[0].words)
        self.assertIn("1:33", dedication(w.stage.cast, "潮汐来信", 93000)[1].words)
        self.assertNotIn("0:00", dedication(w.stage.cast, "潮汐来信", None)[1].words)
        original = w.stage._sequence_start
        for i, beat in enumerate(w.stage.beats):
            self.assertEqual(w.stage._dialogue(original+(i+.4)*w.stage.beat_seconds), (0, beat.words))
        w.stage._sequence_start -= 12
        w.stage._tick()
        self.assertFalse(w.stage.performance or w.floating.performance)
        self.assertEqual(self.tools.button.text(), "给我点一首")
        for interrupt in (self.tools.button.click, w.room.next.click, lambda: w.stage.react("snack")):
            self.tools.button.click()
            self.assertEqual(w.stage.performance, "dedication")
            interrupt()
            self.assertFalse(w.stage.performance or w.floating.performance)
        self.assertFalse(dedication(w.stage.cast, "", None))

    def test_unavailable_song_disables_both_entry_points(self):
        w = self.window
        while w.engine.tracks:
            w.engine.remove_track(0)
        self.assertFalse(w.engine.current_path)
        self.assertFalse(self.tools.button.isEnabled())
        self.assertFalse(self.tools.menu_action.isEnabled())
        self.tools.toggle()
        self.assertFalse(w.stage.performance or w.floating.performance)
        system = SimpleNamespace(mode="system", current_path="", title="等待系统播放器", system_available=False)
        self.assertFalse(current_song(system))
        system.system_available = True
        self.assertFalse(current_song(system))
        system.title = "晚风"
        self.assertEqual(current_song(system), "晚风")

    def test_float_single_click_double_click_and_menu(self):
        w = self.window
        w.float_out()
        APP.processEvents()
        pt = actor_point(w.floating, 0)
        QTest.mouseClick(w.floating, Qt.LeftButton, pos=pt)
        QTest.qWait(QApplication.doubleClickInterval()+65)
        self.assertEqual(w.floating.beats[0], Beat(0, "嗯？你叫我呀。", "front"))
        self.assertEqual(w.stage.beats, w.floating.beats)
        w.stage.stop_performance()
        toggles = QSignalSpy(w.floating.toggleRequested)
        QTest.mouseClick(w.floating, Qt.LeftButton, pos=pt)
        QTest.mouseDClick(w.floating, Qt.LeftButton, pos=pt)
        self.assertEqual(toggles.count(), 1)
        QTest.qWait(QApplication.doubleClickInterval()+65)
        self.assertFalse(w.stage.performance or w.floating.performance)
        self.tools.menu_action.trigger()
        self.assertEqual(w.floating.performance, "dedication")
        self.tools.menu_action.trigger()
        self.assertFalse(w.stage.performance or w.floating.performance)


if __name__ == "__main__":
    unittest.main(verbosity=2)
