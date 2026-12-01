import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import Window
from appearance import style
from lyrics import TimedText


APP = QApplication.instance() or QApplication([])
style(APP)


def wait_for(condition, seconds=6):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        QTest.qWait(35)
    return bool(condition())


class IntegratedRoom(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.settings = QSettings(str(Path(self.dir.name) / "room.ini"), QSettings.IniFormat)
        self.w = Window(settings=self.settings)
        self.w.engine.output.setMuted(True)
        self.w.show()
        QTest.qWait(80)

    def tearDown(self):
        self.w.close()
        self.dir.cleanup()

    def test_room_walk_uses_shared_music_and_restores_the_listening_layout(self):
        w = self.w
        w.resize(820, 590)
        w.nav[1].click()
        w.explore_button.click()
        self.assertTrue(wait_for(lambda: w.stage.exploring and w.stage.width() > 700))
        self.assertTrue(w.room.walk_play.isVisible() and w.room.game_button.isVisible())
        self.assertFalse(w.room.queue.isVisible())
        w.room.walk_play.click()
        self.assertTrue(wait_for(lambda: w.engine.playing and w.engine.position_ms > 100))
        w.room.walk_next.click()
        self.assertTrue(wait_for(lambda: w.engine.index == 1 and w.engine.playing))
        w.room.game_button.click()
        self.assertTrue(w.stage.room_game_active)
        w.room.game_button.click()
        self.assertFalse(w.stage.room_game_active)
        w.nav[0].click()
        self.assertTrue(w.room.queue.isVisible() and w.room.play.isVisible())
        self.assertTrue(w.engine.playing)
        self.assertFalse(w.stage.exploring or w.explore_button.isChecked())

    def test_gallery_and_float_share_one_player(self):
        w = self.w
        self.assertEqual([r["id"] for r in w.stage.cast], ["fish"])
        w.room.play.click()
        self.assertTrue(wait_for(lambda: w.engine.position_ms > 350))
        start = w.engine.position_ms
        w.navigate(1)
        self.assertEqual(w.library.list.count(), 8)
        w.library.list.setCurrentRow(list(w.records).index("studio"))
        self.assertIn("大肥鱼", w.library.name.text())
        w.nav[0].click()
        self.assertEqual(w.pages.currentIndex(), 0)
        self.assertEqual([r["id"] for r in w.stage.cast], ["fish"])
        w.room.scene.setCurrentIndex(1)
        w.room.reactions["snack"].click()
        self.assertEqual(w.stage.reaction, "snack")
        w.float_btn.click()
        self.assertTrue(w.floating.isVisible() and not w.isVisible())
        self.assertEqual(w.floating.cast, w.stage.cast)
        self.assertEqual(w.floating.title, w.engine.title)
        self.assertTrue(wait_for(lambda: w.engine.position_ms >= start + 130))
        QTest.mouseDClick(w.floating, Qt.LeftButton)
        self.assertFalse(w.engine.playing)
        paused_pos = w.engine.position_ms
        w.floating.restoreRequested.emit()
        self.assertTrue(w.isVisible() and not w.floating.isVisible())
        self.assertLess(abs(paused_pos - w.engine.position_ms), 130)
        w.room.next.click()
        self.assertEqual(w.engine.index, 1)
        self.assertTrue(wait_for(lambda: w.engine.duration_ms > 45000))
        w.engine.seek(17500)
        self.assertTrue(wait_for(lambda: w.room.cue.text() == w.room.cues.at(w.engine.position_ms) and w.engine.position_ms >= 17000))

    def test_preferences_and_solo(self):
        w = self.w
        self.assertEqual(len(w.stage.cast), 1)
        w.room.scene.setCurrentIndex(1)
        w.stage.set_view_yaw(265)
        w.engine.set_volume(24)
        w.close()
        self.w = Window(settings=self.settings)
        self.assertEqual(len(self.w.stage.cast), 1)
        self.assertEqual(self.w.room.scene.currentData(), "room")
        self.assertEqual(self.w.engine.volume, 24)
        self.assertEqual(round(self.w.stage.view_yaw) % 360, 265)
        self.assertFalse(self.w.engine.playing)

    def test_return_to_bookmarked_song_and_room(self):
        w = self.w
        self.assertTrue(wait_for(lambda: w.engine.can_seek))
        w.room.scene.setCurrentIndex(1)
        w.engine.seek(12500)
        self.assertTrue(wait_for(lambda: w.engine.position_ms == 12500))
        w.room.save_moment.click()
        self.assertEqual(w.room.moments.count(), 1)
        w.room.next.click()
        self.assertTrue(wait_for(lambda: w.engine.playing and w.engine.index == 1))
        w.room.scene.setCurrentIndex(0)
        w.room.recall.click()
        self.assertTrue(wait_for(lambda: w.engine.index == 0 and 12000 <= w.engine.position_ms < 15000))
        self.assertEqual([r["id"] for r in w.stage.cast], ["fish"])
        self.assertEqual(w.room.scene.currentData(), "room")
        self.assertTrue(w.engine.playing)

    def test_local_lyrics(self):
        lines = TimedText.parse("[offset:100]\n[00:01.20][00:03.00]两次\n[00:02.30]中间")
        self.assertEqual([lines.at(ms) for ms in (1099,1100,2199,2200,2900)], ["","两次","两次","中间","两次"])


if __name__ == "__main__":
    unittest.main()
