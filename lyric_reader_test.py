import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from app import Window
from appearance import style
from lyric_reader import install_lyric_reader
from lyrics import FILE_LIMIT, TimedText
from music import MusicEngine
from paths import ROOT


APP = QApplication.instance() or QApplication([])
style(APP)


def wait_for(predicate, timeout=5):
    end = time.monotonic() + timeout
    while not predicate() and time.monotonic() < end:
        QTest.qWait(25)
    return bool(predicate())


class LrcFiles(unittest.TestCase):
    def test_encoding_and_duplicate_ticks(self):
        source = ("[ar:作者]\n[offset:+100]\n[00:01.20][00:03.200]鲸鱼\u200b\n"
                  "[00:01.20]翻译\n[00:01.200]鲸鱼\u200b\n[00:01.200]\n\n"
                  "[00:02]  \n[00:03.200]尾句\n")
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "词.lrc"
            for encoding in ("utf-8-sig", "utf-8", "utf-16", "utf-16-le", "utf-16-be", "gb18030"):
                with self.subTest(encoding=encoding):
                    f.write_bytes(source.encode(encoding))
                    text = TimedText.read(f)
                    self.assertEqual(text.times, [1100, 1900, 3100])
                    self.assertEqual(text.at(1099), "")
                    self.assertEqual(text.at(1100), "鲸鱼\u200b  /  翻译")
                    self.assertEqual(text.at(2000), "")
                    self.assertEqual(text.index_at(2000), 1)
                    self.assertEqual(text.at(3100), "鲸鱼\u200b  /  尾句")

    def test_reject_invalid_or_oversized(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.lrc"
            for data in (b"just words", b"\xff\xfe\xff", b"x" * (FILE_LIMIT+1)):
                f.write_bytes(data)
                with self.assertRaises(ValueError):
                    TimedText.read(f)


class ReaderWindow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        # Local playback is real. No Windows media sessions are queried by this test.
        self.engine = MusicEngine(backend_factory=lambda: None)
        self.w = Window(engine=self.engine, settings=QSettings(str(self.base / "test.ini"), QSettings.IniFormat))
        self.engine.output.setMuted(True)
        self.reader = install_lyric_reader(self.w)
        self.w.show()
        self.assertTrue(wait_for(lambda: self.engine.can_seek))
        self.w.resize(820, 590)

    def tearDown(self):
        self.reader.hide()
        self.w.close()
        self.engine.close()
        self.engine.player.setSource(QUrl())
        QTest.qWait(65)
        self.temp.cleanup()

    def test_dialogs_and_inactive_lyrics_are_readable_with_a_dark_system_palette(self):
        saved = APP.palette()
        self.addCleanup(APP.setPalette, saved)
        dark = QPalette(saved)
        dark.setColor(QPalette.Window, QColor("#202020"))
        dark.setColor(QPalette.WindowText, QColor("#ffffff"))
        dark.setColor(QPalette.Text, QColor("#ffffff"))
        APP.setPalette(dark)
        self.reader.open_button.click()
        self.w.card_button.click()
        APP.processEvents()
        for dialog in (self.reader, self.w.postcards):
            self.assertGreater(dialog.grab().toImage().pixelColor(2, 2).lightness(), 210)
        row = self.reader.model.index(2)
        self.assertNotEqual(self.reader.model.active, row.row())
        view = self.reader.lines
        image = view.viewport().grab(view.visualRect(row)).toImage()
        self.assertTrue(any(image.pixelColor(x, y).lightness() < 100
                            for y in range(2, image.height()-2) for x in range(3, image.width()-3)))
        self.assertLess(self.reader.follow.palette().color(QPalette.WindowText).lightness(), 100)

    def test_real_click_jump_follow_and_song_switch(self):
        QTest.mouseClick(self.reader.open_button, Qt.LeftButton)
        self.assertTrue(self.reader.isVisible())
        self.reader.resize(290, 250)
        QTest.qWait(80)
        m = self.reader.model
        self.assertGreater(m.rowCount(), 3)
        row = m.index(2)
        start = m.cues.times[2]
        self.reader.lines.scrollTo(row)
        pt = self.reader.lines.visualRect(row).center()
        QTest.mouseClick(self.reader.lines.viewport(), Qt.LeftButton, pos=pt)
        self.assertTrue(wait_for(lambda: self.engine.playing and start <= self.engine.position_ms < start + 1200))
        self.assertEqual(m.active, 2)
        self.engine.seek(m.cues.times[3] + 90)
        self.assertTrue(wait_for(lambda: m.active == 3))
        self.assertIsNotNone(m.data(m.index(3), Qt.BackgroundRole))
        self.w.room.next.click()
        self.assertTrue(wait_for(lambda: self.reader.title.text() == "码头晚班车"))
        self.assertTrue(self.reader.follow.isChecked())
        self.reader.hide()
        QTest.mouseClick(self.w.room.cue, Qt.LeftButton)
        self.assertTrue(self.reader.isVisible())
        self.assertIs(install_lyric_reader(self.w), self.reader)

    def test_manual_import_and_system_empty_state(self):
        song = self.base / "单独的歌.wav"
        shutil.copyfile(ROOT / "audio" / "潮汐来信.wav", song)
        self.engine.add_files([song])
        self.reader.show_reader()
        self.assertTrue(wait_for(lambda: self.engine.can_seek and self.reader.title.text() == song.stem))
        self.assertEqual(self.reader.model.rowCount(), 0)
        self.assertIn("还没有", self.reader.status.text())
        local_file = self.base / "选用的歌词.lrc"
        local_file.write_bytes("[00:00.00]起点\n[00:05.40]第二行".encode("gb18030"))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(local_file), "LRC")):
            self.reader.import_button.click()
        self.assertEqual(self.reader.model.cues.entries, [(0, "起点"), (5400, "第二行")])
        self.engine.set_mode("system")
        self.assertEqual(self.reader.model.rowCount(), 0)
        self.assertFalse(self.reader.import_button.isEnabled())
        self.assertIn("系统播放器", self.reader.status.text())
        self.engine.set_mode("local")
        self.assertEqual(self.reader.model.rowCount(), 2)
        self.engine.select(0)
        self.assertTrue(wait_for(lambda: self.reader.model.rowCount() > 3))
        self.engine.select(2)
        self.assertTrue(wait_for(lambda: self.reader.model.rowCount() == 2))


if __name__ == "__main__":
    unittest.main()
