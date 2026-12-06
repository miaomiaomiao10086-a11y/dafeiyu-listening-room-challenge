import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import Window
from appearance import style
from lyrics import TimedText
from room_walk import marker_center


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

    def finish_note_game(self):
        w = self.w
        for number in (1, 2, 3):
            self.assertFalse(w.room.melody_button.isVisible())
            pos = marker_center(w.stage.room_walk.note, w.stage._room_view()).toPoint()
            QTest.mouseClick(w.stage, Qt.LeftButton, pos=pos)
            for _ in range(650):
                w.stage._last_walk_tick -= .045
                w.stage._tick()
                if not w.stage.room_walk.path:
                    break
            self.assertEqual(w.stage.room_walk.collected, number)
        APP.processEvents()
        self.assertEqual(w.collected_notes, [1, 2, 3])
        self.assertTrue(w.room.melody_button.isVisible())

    def test_melody_replays_stops_and_resets_without_changing_the_player(self):
        w, room = self.w, self.w.room
        w.resize(820, 590)
        w.explore_button.click()
        room.game_button.click()
        self.assertTrue(wait_for(lambda: w.stage.width() > 700))
        self.finish_note_game()
        room.walk_play.click()
        self.assertTrue(wait_for(lambda: w.engine.playing and w.engine.position_ms > 100))
        start = w.engine.position_ms
        with patch.object(w, "play_room_note", wraps=w.play_room_note) as play_note:
            room.melody_button.click()
            APP.processEvents()
            self.assertEqual(room.melody_button.text(), "停止小曲")
            self.assertEqual(w.width(), 820)
            row = (room.game_button, room.melody_button, room.game_status, room.walk_play, room.walk_next)
            self.assertTrue(all(room.rect().contains(item.geometry()) for item in row))
            self.assertTrue(all(a.geometry().right() < b.geometry().left() for a, b in zip(row, row[1:])))
            self.assertLessEqual(room.game_status.heightForWidth(room.game_status.width()), room.game_status.height())
            self.assertTrue(wait_for(lambda: not w.melody_timer.isActive()))
            self.assertEqual([c.args[0] for c in play_note.call_args_list], [1, 2, 3, 2, 3, 1])
            self.assertEqual(room.melody_button.text(), "听小曲")
            self.assertTrue(w.engine.playing and w.engine.index == 0 and w.engine.position_ms > start)
            self.assertFalse(any(t.isPlaying() for t in w.note_sounds))
            room.melody_button.click()
            room.melody_button.click()
            self.assertFalse(w.melody_timer.isActive())
            room.melody_button.click()
            with patch.object(w.note_sounds[0], "stop") as stop:
                room.game_button.click()
                stop.assert_called()
            self.assertFalse(w.melody_timer.isActive() or room.melody_button.isVisible())
            self.assertEqual(w.collected_notes, [])
            QTest.qWait(350)
            self.assertEqual(play_note.call_count, 8)
            self.finish_note_game()
            room.melody_button.click()
            w.nav[0].click()
            self.assertFalse(w.melody_timer.isActive() or room.melody_button.isVisible())
            self.assertEqual(w.collected_notes, [])
            self.assertTrue(w.engine.playing)

    def test_note_effects_follow_volume_and_mute(self):
        w = self.w
        w.explore_button.click()
        w.room.game_button.click()
        w.engine.set_volume(40)
        self.assertEqual(len(w.note_sounds), 3)
        for tone in w.note_sounds:
            self.assertAlmostEqual(tone.volume(), .18, places=4)
        with patch.object(w.note_sounds[0], "play") as play, patch.object(w.note_sounds[0], "stop") as stop:
            w.play_room_note(1)
            play.assert_not_called()
            w.engine.output.setMuted(False)
            w.play_room_note(1)
            play.assert_called_once()
            w.engine.output.setMuted(True)
            stop.assert_called()
            w.engine.set_volume(0)
            w.engine.output.setMuted(False)
            w.play_room_note(1)
            play.assert_called_once()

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
