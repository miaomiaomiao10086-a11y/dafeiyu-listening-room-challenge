import tempfile
import unittest
from pathlib import Path

from integration_test import APP, wait_for
from app import Window
from desk_controls import DesktopControls, fit_top_left
from PySide6.QtCore import QPoint, QRect, QSettings


class DesktopDeckTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.settings = QSettings(str(Path(self.temp.name)/"prefs.ini"), QSettings.IniFormat)
        self.w = Window(settings=self.settings)
        self.w.engine.output.setMuted(True)
        self.deck = getattr(self.w, "desktop", None) or DesktopControls(self.w)
        self.w.show()

    def tearDown(self):
        self.w.close()
        self.temp.cleanup()

    def test_deck_transport_and_mark_share_window(self):
        w, d = self.w, self.deck
        w.float_btn.click()
        self.assertTrue(wait_for(d.panel.isVisible))
        d.next.click()
        self.assertTrue(wait_for(lambda: w.engine.index == 1 and w.engine.position_ms > 200))
        d.play.click()
        self.assertFalse(w.engine.playing)
        self.assertEqual([r["id"] for r in w.floating.cast], ["fish"])
        self.assertFalse(any("邀请" in a.text() for a in d.menu.actions()))
        d.seek.setValue(9000)
        self.assertTrue(wait_for(lambda: abs(w.engine.position_ms-9000)<200))
        d.mark.click()
        self.assertEqual(w.keepsakes.moments[-1].scene, "harbor")
        w.restore_room()
        self.assertFalse(d.panel.isVisible())
        self.assertTrue(w.isVisible())

    def test_hide_resize_and_remember(self):
        self.w.float_btn.click()
        self.deck.scale_actions["大"].trigger()
        self.assertEqual(self.w.floating.width(), 365)
        self.deck.fold.click()
        self.assertFalse(self.deck.panel.isVisible())
        self.deck.panel_action.trigger()
        self.assertTrue(self.deck.panel.isVisible())
        self.deck.save_preferences()
        self.assertEqual(self.settings.value("desktop/scale"), "大")
        self.assertIsInstance(self.settings.value("desktop/position"), QPoint)

    def test_panel_stays_on_negative_coordinate_monitor(self):
        area = QRect(-1280,0,1280,720)
        out = fit_top_left(QPoint(-120,-170),308,120,area)
        self.assertTrue(area.contains(QRect(out.x(),out.y(),308,120)))


if __name__ == "__main__":
    unittest.main()
