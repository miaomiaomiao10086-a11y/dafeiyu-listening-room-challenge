"""Room navigation, actual Qt pointer controls, collection and scene cleanup."""
import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from gait import PHASES, foot_target
from room_lighting import RoomLighting, footprints
from room_walk import (HOME, NOTES, RoomWalk, body_height, clear_segment, distance,
                       marker_center, project, route, unproject, view_rect, walkable)
from stage import FloatingPet, Stage


ROOT = Path(__file__).resolve().parent
APP = QApplication.instance() or QApplication([])


class FloorTest(unittest.TestCase):
    def test_sideways_contact_foot_stays_planted_across_quantized_poses(self):
        walker = RoomWalk(90)
        walker.position = QPointF(461,640)
        self.assertTrue(walker.go(QPointF(245,640)))
        contacts = []
        for _ in range(120):
            walker.step(1/30)
            # Only this shoe supports the body in the middle of this stance.
            if walker.stride == 1 and .12 < walker.phase < .48:
                shown = round(walker.phase*PHASES)/PHASES
                offset = foot_target(shown, walker.stride)[0]
                contacts.append(walker.position.x() - offset * body_height(walker.position)/1.032)
            elif contacts:
                self.assertLess(max(contacts)-min(contacts),1.8)
                self.assertGreater(len(contacts),3)
                return
        self.fail("Never reached a full planted-foot interval")

    def test_views_keep_floor_visible_and_map_clicks_back_to_photo(self):
        for w,h in ((250,185),(410,430),(700,340),(880,200),(820,1550),(2100,380)):
            view = view_rect(w,h)
            for foot in [HOME, *[point for point, _ in NOTES]]:
                screen = project(foot,view)
                self.assertTrue(0 < screen.x() < w and 0 < screen.y() < h)
                self.assertLess(distance(foot, unproject(screen,view)), 1e-7)
        self.assertGreater(body_height(NOTES[2][0]),body_height(NOTES[0][0]))

    def test_reverse_before_moving_again(self):
        walker = RoomWalk(90)
        walker.position = QPointF(390, 640)
        walker.go(QPointF(250, 640))
        for _ in range(24):
            walker.step(1/30)
        self.assertGreater(walker.speed, 0)
        here = QPointF(walker.position)
        self.assertTrue(walker.go(QPointF(460, 640)))
        walker.step(1/30)
        self.assertEqual(walker.position, here)
        self.assertEqual(walker.stride, 0.)

    def test_shadow_follows_separate_shoes_and_baked_angles(self):
        for fallback in (False, True):
            for step in range(PHASES):
                phase = step / PHASES
                _, _, feet = footprints(0, phase, 1, fallback)
                self.assertAlmostEqual(min(foot[3] for foot in feet), 0.)
                self.assertLess(feet[0][0], feet[1][0])
                self.assertAlmostEqual(feet[1][3], foot_target(phase + .5, 1)[1])
        self.assertEqual(footprints(13, .31, .61, True), footprints(15, .3125, .5, True))

    def test_furniture_is_blocked_and_routes_join_all_three_pieces(self):
        for item in (QPointF(236,558),QPointF(603,613),QPointF(538,729),
                     QPointF(890,701),QPointF(730,886)):
            self.assertFalse(walkable(item))
            self.assertFalse(route(HOME,item))
        walker = RoomWalk()
        for goal,name in NOTES:
            points = route(walker.position,goal)
            self.assertTrue(points, name)
            before = walker.position
            for after in points:
                self.assertTrue(clear_segment(before, after))
                before = after
            self.assertTrue(walker.go(goal))
            speeds, phases = [], []
            for _ in range(750):
                walker.step(.032)
                speeds.append(walker.speed)
                phases.append(round(walker.phase,3))
                self.assertTrue(walkable(walker.position))
                if not walker.path:
                    break
            self.assertEqual(walker.position,goal)
            self.assertFalse(walker.path)
            self.assertLess(speeds[0],max(speeds))
            self.assertEqual(speeds[-1],0.)
            self.assertGreater(len(set(phases)),10)


class RoomWalkTest(unittest.TestCase):
    def setUp(self):
        self.stage = Stage(ROOT)
        self.stage.resize(700,340)
        self.stage.show()
        APP.processEvents()
        self.stage.set_scene("room")

    def tearDown(self):
        self.stage.close()

    def click(self, position):
        QTest.mouseClick(self.stage,Qt.LeftButton,pos=position.toPoint())

    def finish(self):
        # Advance the same monotonic timer tick that a visible stage uses; no wall-clock waits.
        for _ in range(650):
            self.stage._last_walk_tick -= .045
            self.stage._tick()
            if not self.stage.room_walk.path:
                break
        self.assertFalse(self.stage.room_walk.path)

    def test_room_light_uses_local_tint_and_preserves_source(self):
        light = RoomLighting()
        frame = self.stage.model.frame(0)
        original = frame.toImage().copy()
        light.prepare(frame, NOTES[0][0], 240)
        near_window = light.actor.toImage()
        key = light.actor.cacheKey()
        light.prepare(frame, NOTES[0][0], 240)
        self.assertEqual(light.actor.cacheKey(), key)
        light.prepare(frame, NOTES[1][0], 240)
        self.assertNotEqual(near_window, light.actor.toImage())
        self.assertEqual(light.actor.toImage().pixelColor(0, 0).alpha(), 0)
        self.assertEqual(original, frame.toImage())

    def test_hover_preview_clears_on_furniture_and_exit(self):
        s = self.stage
        s.set_exploring(True)
        s.grab()
        floor = project(NOTES[0][0], s._room_view()).toPoint()
        # Deliver to this stage explicitly. The offscreen plugin shares one cursor
        # across windows and suppresses repeated moves at the same global pixel.
        def hover(pos):
            event = QMouseEvent(QEvent.MouseMove, QPointF(pos), QPointF(s.mapToGlobal(pos)),
                                Qt.NoButton, Qt.NoButton, Qt.NoModifier)
            APP.sendEvent(s, event)
        hover(floor)
        self.assertIsNotNone(s._hover_floor)
        self.assertFalse(s.room_walk.path)
        hover(project(QPointF(540, 730), s._room_view()).toPoint())
        self.assertIsNone(s._hover_floor)
        hover(floor)
        s.set_exploring(False)
        self.assertIsNone(s._hover_floor)
        self.assertFalse(s.hasMouseTracking())

    def test_free_walk_goal_image_and_cancel_do_not_change_listening_scene(self):
        s=self.stage
        idle=s.grab().toImage()
        notices=QSignalSpy(s.room_note_collected)
        self.assertFalse(s.exploring)
        self.assertTrue(s.set_exploring(True))
        self.assertNotEqual(idle,s.grab().toImage())
        s.set_music(True,"潮汐来信",.5)
        v=s._room_view()
        self.click(project(QPointF(921,708),v))
        self.assertFalse(s.room_walk.path)
        self.click(project(NOTES[0][0],v))
        self.assertTrue(s.room_walk.path)
        self.assertEqual(notices.count(),0)
        before=QPointF(s.room_walk.position)
        for _ in range(18):
            s._last_walk_tick -= .045
            s._tick()
        self.assertGreater(distance(before,s.room_walk.position),1)
        s.grab()
        self.assertEqual(len(s._hit_shapes),1)
        self.assertGreater(s.room_walk.stride,0)
        self.finish()
        self.assertEqual(notices.count(),0)
        self.assertTrue(s.playing)
        s.set_music(False,"")
        s._playback_until=0.
        s.set_exploring(False)
        self.assertEqual(s.grab().toImage(),idle)

    def test_three_actual_marker_clicks_collect_only_on_arrival_and_can_replay(self):
        s=self.stage
        collected=QSignalSpy(s.room_note_collected)
        activity=QSignalSpy(s.room_activity_changed)
        self.assertTrue(s.start_room_game())
        for number in (1,2,3):
            s.grab()
            self.click(marker_center(s.room_walk.note,s._room_view()))
            self.assertEqual(collected.count(),number-1)
            self.assertTrue(s.room_walk.path)
            self.finish()
            self.assertEqual(list(collected.at(number-1)),[number])
        self.assertEqual(collected.count(),3)
        self.assertFalse(s.room_game_active)
        self.assertTrue(s.room_game_complete)
        self.assertTrue(s.exploring)
        self.assertIn("3/3",s.room_status)
        self.assertGreaterEqual(activity.count(),2)
        s.start_room_game()
        self.assertFalse(s.room_game_complete)
        self.assertEqual(s.room_walk.collected,0)
        self.click(marker_center(s.room_walk.note,s._room_view()))
        s.stop_room_game()
        self.assertFalse(s.room_game_active)
        self.assertFalse(s.room_walk.path)
        self.assertEqual(collected.count(),3)
        self.assertTrue(s.exploring)

    def test_hide_and_scene_change_clear_pending_game_and_float_remains_standalone(self):
        s=self.stage
        s.start_room_game()
        self.click(marker_center(s.room_walk.note,s._room_view()))
        s.set_scene("harbor")
        self.assertFalse(s.exploring or s.room_game_active)
        self.assertFalse(s.start_room_game())
        s.set_scene("room")
        s.start_room_game()
        s.hide()
        s.show()
        self.assertFalse(s.exploring)
        f=FloatingPet(ROOT)
        try:
            f.set_scene("room")
            self.assertFalse(f.set_exploring(True))
            self.assertFalse(f.start_room_game())
        finally:
            f.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
