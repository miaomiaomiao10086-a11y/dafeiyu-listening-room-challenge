"""Run python gait_test.py. Set DAFEIYU_TEST_OPENGL=1 and QT_QPA_PLATFORM=windows for GPU parity."""
import hashlib
import math
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from gait import ANGLE_STEP, ANKLE, CONTACT, ELBOW, HALF_STEP, HIP, KNEE, PHASES, STRENGTHS
from gait import _point, foot_target, limb_pose
from model_renderer import MeshRenderer


ROOT = Path(__file__).resolve().parent
HARDWARE = os.environ.get("DAFEIYU_TEST_OPENGL") == "1"


def pixels(pixmap):
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    return bytes(image.constBits())


def shoe_bottom(image, start, end):
    for y in range(506, 444, -1):
        if any(image.pixelColor(x, y).alpha() > 127 for x in range(start, end, 2)):
            return y
    raise AssertionError("鞋底不可见")


class GaitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        with patch.dict(os.environ, {"DAFEIYU_MODEL_BACKEND": "fallback"}):
            cls.compat = MeshRenderer(ROOT)

    @classmethod
    def tearDownClass(cls):
        cls.compat.close()

    def test_support_foot_velocity_and_stance_overlap(self):
        for stride in (0.2, 0.5, 1.0):
            speed = 2 * HALF_STEP * stride / CONTACT
            for i in range(200):
                t = i / 200
                depth, rise, pitch = foot_target(t, stride)
                if t <= CONTACT:
                    self.assertAlmostEqual(depth + speed*t, HALF_STEP * stride)
                    self.assertEqual((rise, pitch), (0.0, 0.0))
                self.assertEqual(min(rise, foot_target(t+0.5, stride)[1]), 0.0)
                thigh, shin, shoe, sleeve, cuff = limb_pose(t, stride)
                ankle = _point(ANKLE, shoe)
                knee = _point(KNEE, thigh)
                self.assertAlmostEqual(math.dist(_point(HIP, thigh), knee), math.dist(HIP, KNEE))
                self.assertAlmostEqual(math.dist(knee, ankle), math.dist(KNEE, ANKLE))
                for idx in (0, 1):
                    self.assertAlmostEqual(_point(KNEE, shin)[idx], knee[idx])
                    self.assertAlmostEqual(_point(ANKLE, shin)[idx], ankle[idx])
                    self.assertAlmostEqual(_point(ELBOW, sleeve)[idx], _point(ELBOW, cuff)[idx])
                wrist = (0.293, 0.068)
                if abs(depth) > HALF_STEP * stride * .4:
                    self.assertLess((_point(wrist, cuff)[1]-wrist[1]) * depth, 0.0)

    def test_all_fallback_directions_have_two_complete_loops(self):
        self.assertEqual(self.compat.backend, "fallback")
        for yaw in range(0, 360, ANGLE_STEP):
            base = pixels(self.compat.frame(yaw))
            variants = set()
            for strength in STRENGTHS:
                for step in range(PHASES):
                    frame = self.compat.frame(yaw, step/PHASES, strength)
                    self.assertEqual((frame.width(), frame.height()), (512,512))
                    rgba = pixels(frame)
                    self.assertEqual(rgba[:240*512*4], base[:240*512*4])
                    variants.add(hashlib.sha256(rgba).digest())
            self.assertEqual(len(variants), len(STRENGTHS) * PHASES, f"{yaw}°")
            self.assertEqual(pixels(self.compat.frame(yaw, .4, 0)), base)
            self.assertEqual(pixels(self.compat.frame(yaw, 1)), pixels(self.compat.frame(yaw, 0)))

    def test_front_shoes_alternate_while_one_stays_on_floor(self):
        bottoms = []
        for step in range(PHASES):
            image = self.compat.frame(0, step/PHASES).toImage()
            bottoms.append((shoe_bottom(image, 214, 255), shoe_bottom(image, 273, 312)))
        floor = max(y for pair in bottoms for y in pair)
        self.assertTrue(all(abs(max(pair) - floor) <= 1 for pair in bottoms))
        self.assertGreaterEqual(floor - min(pair[1] for pair in bottoms[:8]), 14)
        self.assertGreaterEqual(floor - min(pair[0] for pair in bottoms[8:]), 14)
        for a, b in zip(bottoms[:8], bottoms[8:]):
            self.assertLessEqual(max(abs(a[0]-b[1]), abs(a[1]-b[0])), 1)

    @unittest.skipUnless(HARDWARE, "native OpenGL verification is opt-in")
    def test_opengl_matches_baked_silhouettes_and_static_pngs(self):
        with patch.dict(os.environ, {"DAFEIYU_MODEL_BACKEND": "opengl"}):
            native = MeshRenderer(ROOT)
        try:
            self.assertEqual(native.backend, "opengl", native.reason)
            for yaw in range(0, 360, 45):
                self.assertEqual(pixels(native.frame(yaw)), pixels(self.compat.frame(yaw)))
                for step in range(PHASES):
                    a = pixels(native.frame(yaw, step/PHASES))
                    b = pixels(self.compat.frame(yaw, step/PHASES))
                    self.assertEqual(a[3::4], b[3::4], f"{yaw}° frame {step}")
                    # Sample a grid across the moving part, including sleeves and shoes.
                    error = 0
                    samples = 0
                    for row in range(250, 501, 4):
                        for col in range(130, 385, 4):
                            at = 4*(512*row+col)
                            error += sum(abs(a[at+c]-b[at+c]) for c in (0,1,2))
                            samples += 3
                    self.assertLess(error / samples, 1.2)
        finally:
            native.close()


if __name__ == "__main__":
    unittest.main()
