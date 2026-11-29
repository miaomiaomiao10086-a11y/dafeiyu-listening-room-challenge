import json
from pathlib import Path
import shutil
import tempfile
import unittest

from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from integration_test import APP, wait_for
from app import Window
from postcards import Card, CARD_KEY, LEGACY_KEY, Postcards, read_card, write_card


class PostcardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.settings = QSettings(str(self.folder/"settings.ini"), QSettings.IniFormat)
        self.w = Window(settings=self.settings)
        self.w.engine.output.setMuted(True)
        self.w.show()
        self.dialog = getattr(self.w, "postcards", None) or Postcards(self.w)
        self.assertTrue(wait_for(lambda: self.w.engine.can_seek))

    def tearDown(self):
        self.dialog.close()
        self.w.close()
        QTest.qWait(200)
        self.temp.cleanup()

    def test_save_reopen_and_recall_in_new_window(self):
        w = self.w
        w.room.scene.setCurrentIndex(1)
        w.stage.set_view_yaw(115)
        QTest.qWait(80)
        w.engine.seek(12800)
        self.assertTrue(wait_for(lambda: w.engine.position_ms == 12800))
        self.dialog.capture()
        png = self.folder/"听歌.png"
        write_card(png,self.dialog.image)
        card, image = read_card(png)
        self.assertEqual((card.position,card.scene),(12800,"room"))
        self.assertEqual(card.yaw, 115)
        self.assertEqual(card.title,w.engine.title)
        self.assertEqual((image.width(), image.height()), (1100, 766))
        self.assertNotIn(str(w.engine.current_path), image.text(CARD_KEY))
        w.close()
        self.w = Window(settings=self.settings)
        self.w.engine.output.setMuted(True)
        self.w.show()
        self.w.stage.set_view_yaw(0)
        self.w.room.scene.setCurrentIndex(0)
        self.w.engine.next()
        self.dialog = getattr(self.w, "postcards", None) or Postcards(self.w)
        self.assertTrue(self.dialog.load(png))
        self.assertTrue(self.dialog.recall())
        self.assertTrue(wait_for(lambda: self.w.engine.index==0 and 12500<=self.w.engine.position_ms<=15000))
        self.assertEqual([r["id"] for r in self.w.stage.cast], ["fish"])
        self.assertEqual(self.w.room.scene.currentData(), "room")
        self.assertEqual(round(self.w.stage.view_yaw) % 360, 115)

    def test_external_renamed_file_requires_matching_content(self):
        old = self.folder/"个人试听.wav"
        original = Path(self.w.engine.current_path)
        shutil.copyfile(original,old)
        self.w.engine.add_files([old])
        self.assertTrue(wait_for(lambda: self.w.engine.can_seek and self.w.engine.duration_ms>48000))
        self.dialog.capture()
        self.assertTrue(self.dialog.card.audio.startswith("match/"))
        self.assertNotIn(str(self.folder),self.dialog.image.text(CARD_KEY))
        self.w.engine.select(1)
        self.assertFalse(self.dialog.recall(file=Path(self.w.engine.current_path)))
        self.assertEqual(self.w.engine.index,1)
        new = self.folder/"改过名字.wav"
        shutil.copyfile(old,new)
        self.assertTrue(self.dialog.recall(file=new))
        self.assertEqual(Path(self.w.engine.current_path),new)

    def test_sample_previews_then_recalls_without_a_file_picker(self):
        w = self.w
        w.engine.select(1)
        w.room.scene.setCurrentIndex(w.room.scene.findData("room"))
        w.stage.set_view_yaw(180)
        w.card_button.click()
        self.dialog.sample_button.click()
        sample = self.dialog.card
        self.assertEqual((sample.audio, sample.position, sample.scene, sample.yaw),
                         ("demo/0", 12310, "harbor", 30))
        self.assertEqual((w.engine.index, w.room.scene.currentData(), w.stage.view_yaw), (1, "room", 180))
        self.dialog.recall_button.click()
        self.assertTrue(wait_for(lambda: w.engine.playing and w.engine.index == 0 and
                                 sample.position <= w.engine.position_ms < sample.position + 2000))
        self.assertEqual((w.room.scene.currentData(), w.stage.view_yaw), ("harbor", 30))

    def test_legacy_solo_allowed_and_group_photo_rejected_before_preview(self):
        img = QImage(24, 24, QImage.Format_RGB32)
        img.fill(0xffffff)
        fields = dict(title="旧留念", audio="demo/0", position=1200, scene="room", partner="")
        path = self.folder/"旧版.png"
        img.setText(LEGACY_KEY, json.dumps(fields))
        write_card(path, img)
        self.assertTrue(self.dialog.load(path))
        fields["partner"] = "previous-companion"
        img.fill(0xc0ffee)
        img.setText(LEGACY_KEY, json.dumps(fields))
        write_card(path, img)
        self.assertFalse(self.dialog.load(path))
        self.assertEqual(self.dialog.image.pixelColor(1, 1).name(), "#ffffff")

    def test_plain_and_bad_cards_leave_player_untouched(self):
        pic = QImage(32,32,QImage.Format_RGB32)
        pic.fill(0xffffff)
        bad = self.folder/"普通图片.png"
        pic.save(str(bad))
        self.assertFalse(self.dialog.load(bad))
        values = dict(title="不完整",audio="demo/0",position=-5,scene="room")
        with self.assertRaises(ValueError):
            Card.decode(json.dumps(values))
        self.assertFalse(self.w.engine.playing)


if __name__ == "__main__":
    unittest.main()
