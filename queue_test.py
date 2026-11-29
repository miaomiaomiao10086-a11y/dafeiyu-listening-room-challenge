"""Exercise the queue through real, muted Qt playback and Qt drag events."""
import math
import os
from array import array
from pathlib import Path
import tempfile
import time
import unittest
import wave

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from appearance import style
from listening import Listening
from music import MusicEngine
from music_test import TestPlayer
from paths import ROOT
from queue_tools import install_queue_tools
from stage import Stage


APP = QApplication.instance() or QApplication([])
style(APP)


def wait_for(check,timeout=5):
    limit = time.monotonic()+timeout
    while not check() and time.monotonic()<limit:
        APP.processEvents()
        time.sleep(.012)
    return bool(check())


def make_wav(path, hz, seconds=.78):
    samples = array("h",(round(5800*math.sin(i*hz*math.tau/16000)) for i in range(round(16000*seconds))))
    with wave.open(str(path),"wb") as out:
        out.setparams((1,2,16000,0,"NONE","not compressed"))
        out.writeframes(samples.tobytes())


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a,self.b = (Path(self.tmp.name)/name for name in ("甲.wav","乙.wav"))
        make_wav(self.a,360)
        make_wav(self.b,480)
        self.backend = TestPlayer()
        self.m = MusicEngine(backend_factory=lambda:self.backend)
        self.m.output.setMuted(True)
        self.room = Listening(self.m,Stage(ROOT))
        self.controller = install_queue_tools(self.room)
        self.room.resize(802,570)
        self.room.show()
        QTest.qWait(45)

    def tearDown(self):
        self.m.close()
        self.room.close()
        self.room.deleteLater()
        QTest.qWait(90)
        self.tmp.cleanup()

    def drop(self, urls, action=Qt.DropAction.CopyAction):
        mime = QMimeData()
        mime.setUrls(urls)
        surface = self.room.queue.viewport()
        enter = QDragEnterEvent(QPoint(7,7),action,mime,Qt.LeftButton,Qt.NoModifier)
        QApplication.sendEvent(surface,enter)
        if not enter.isAccepted():
            return False
        release = QDropEvent(QPointF(7,7),action,mime,Qt.LeftButton,Qt.NoModifier)
        QApplication.sendEvent(surface,release)
        return release.isAccepted() and release.dropAction() == Qt.DropAction.CopyAction

    def test_external_multidrop_preserves_playback_and_rejects_nonfiles(self):
        m = self.m
        m.toggle()
        self.assertTrue(wait_for(lambda:m.position_ms>220))
        title, position = m.title,m.position_ms
        urls = [QUrl.fromLocalFile(str(p)) for p in (self.a,self.b,self.a)]
        urls.append(QUrl.fromLocalFile(str(self.a.with_suffix(".txt"))))
        self.assertTrue(self.drop(urls))
        self.assertEqual((m.title,m.index,len(m.tracks)),(title,0,4))
        self.assertTrue(m.playing and m.position_ms>=position)
        self.assertFalse(self.drop([QUrl("https://example.invalid/audio.mp3")]))
        self.assertFalse(self.drop(urls,Qt.DropAction.MoveAction))
        self.assertEqual(len(m.tracks),4)
        self.assertTrue(self.controller.mode.isVisible() and self.controller.remove.isVisible())
        self.assertTrue(self.room.rect().contains(self.controller.mode.mapTo(self.room,QPoint(5,5))))
        self.assertIs(install_queue_tools(self.room),self.controller)

    def test_reorder_and_remove_playing_paused_and_final_rows(self):
        m,c = self.m,self.controller
        m.append_files([self.a,self.b])
        m.toggle()
        self.assertTrue(wait_for(lambda:m.position_ms>220))
        old_source = m.player.source()
        old_pos = m.position_ms
        self.room.queue.setCurrentRow(0)
        c.down.click()
        self.assertEqual(m.player.source(),old_source)
        self.assertEqual((m.index,self.room.queue.currentRow()),(1,1))
        self.assertGreaterEqual(m.position_ms,old_pos)
        self.room.queue.setCurrentRow(0)
        c.remove.click()
        self.assertEqual(m.index,0)
        self.assertEqual(m.player.source(),old_source)
        self.room.queue.setCurrentRow(0)
        c.remove.click()
        self.assertTrue(wait_for(lambda:m.playing and Path(m.current_path)==self.a))
        m.toggle()
        self.assertTrue(wait_for(lambda:not m.playing))
        m.remove_track(0)
        self.assertEqual(Path(m.current_path),self.b)
        self.assertFalse(m.playing)
        m.remove_track(0)
        self.assertEqual((m.index,m.current_path,m.tracks),(-1,"",[]))
        self.assertFalse(m.transport_supported)
        self.assertTrue(self.drop([QUrl.fromLocalFile(str(self.b))]))
        self.assertEqual(m.index,0)
        self.assertFalse(m.playing)
        self.assertTrue(self.b.is_file() and self.a.is_file())

    def test_sequence_stops_at_end_and_manual_skip_wraps(self):
        m = self.m
        m.add_files([self.a,self.b])
        self.assertTrue(wait_for(lambda:Path(m.current_path)==self.b and m.playing))
        self.assertTrue(wait_for(lambda:m.player.mediaStatus()==QMediaPlayer.MediaStatus.EndOfMedia))
        QTest.qWait(120)
        self.assertFalse(m.playing)
        self.assertEqual(Path(m.current_path),self.b)
        m.next()
        self.assertTrue(wait_for(lambda:m.index==0 and m.playing))

    def test_repeat_one_and_stop_after_current(self):
        m,c = self.m,self.controller
        positions = []
        m.player.positionChanged.connect(positions.append)
        c.mode.setCurrentIndex(c.mode.findData("repeat_one"))
        m.add_files([self.a,self.b])
        self.assertTrue(wait_for(lambda:sum(p1-p2>300 for p1,p2 in zip(positions,positions[1:]))>=2
                                 and m.playing and m.position_ms>55,6))
        self.assertEqual(Path(m.current_path),self.a)
        c.mode.setCurrentIndex(c.mode.findData("stop_after_track"))
        self.assertTrue(wait_for(lambda:not m.playing and m.player.mediaStatus()==QMediaPlayer.MediaStatus.EndOfMedia))
        QTest.qWait(120)
        self.assertEqual(Path(m.current_path),self.a)
        m.toggle()
        self.assertTrue(wait_for(lambda:m.playing and 0<m.position_ms<500))

    def test_new_user_choice_wins_over_queued_end_callback(self):
        m = self.m
        m.add_files([self.a,self.b])
        triggered = []
        def choose_different(status):
            if status == QMediaPlayer.MediaStatus.EndOfMedia and not triggered:
                triggered.append(True)
                m.select(0)
        m.player.mediaStatusChanged.connect(choose_different)
        self.assertTrue(wait_for(lambda:triggered and m.index==0 and m.position_ms>160))
        self.assertTrue(m.playing)
        m.select(2)
        did_close = []
        def close_on_end(status):
            if status == QMediaPlayer.MediaStatus.EndOfMedia and not did_close:
                did_close.append(True)
                m.close()
        m.player.mediaStatusChanged.connect(close_on_end)
        self.assertTrue(wait_for(lambda:did_close))
        QTest.qWait(90)
        self.assertTrue(m.player.source().isEmpty())
        self.assertFalse(m.playing)

    def test_system_mode_blocks_queue_edits(self):
        m = self.m
        paths = m.track_paths
        m.set_mode("system")
        self.assertTrue(wait_for(lambda:"尚未发现" in m.error))
        m.move_track(0,1)
        m.remove_track(0)
        m.append_files([self.a])
        m.set_playback_mode("repeat_one")
        self.assertFalse(self.drop([QUrl.fromLocalFile(str(self.a))]))
        self.assertEqual(m.track_paths,paths)
        self.assertEqual(m.playback_mode,"sequence")
        self.assertFalse(self.controller.mode.isEnabled())
        self.assertEqual(self.backend.actions,[])
        m.set_mode("local")
        self.assertTrue(self.controller.mode.isEnabled())


if __name__ == "__main__":
    unittest.main()
