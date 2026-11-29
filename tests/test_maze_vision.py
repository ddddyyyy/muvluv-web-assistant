from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from muvluv_assistant.maze import Kind, Scene
from muvluv_assistant.vision import HEIGHT, WIDTH, Template, Vision


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
        rng = np.random.default_rng(42)
        self.icon = rng.integers(20, 240, (12, 28), dtype=np.uint8)
        self.frame[30:42, 90:118] = self.icon[:, :, None]
        self.template = Template(self.icon, (20, 20, 200, 50), 0.9)

    def test_manifest_loads_and_maps_the_center_of_a_local_match(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        (directory / "icon.png").write_bytes(cv2.imencode(".png", self.icon)[1].tobytes())
        manifest = directory / "manifest.toml"
        manifest.write_text("""
[templates.icon]
file = "icon.png"
region = [20, 20, 200, 50]
[templates.victory]
file = "unused.png"
region = [300, 20, 200, 50]
[templates.loss]
file = "unused.png"
region = [600, 20, 200, 50]
[[scenes]]
id = "ready"
kind = "ready"
floor = "01"
require = ["icon"]
click = "icon"
next = ["victory"]
[[scenes]]
id = "victory"
kind = "victory"
require = ["victory"]
[[scenes]]
id = "loss"
kind = "stop"
require = ["loss"]
""", encoding="utf-8")
        (directory / "unused.png").write_bytes((directory / "icon.png").read_bytes())
        found = Vision.load(manifest).observe(self.frame)
        self.assertEqual(found.scene.floor, "01")
        self.assertEqual(found.point, (104, 36))

    def test_duplicate_buttons_are_rejected(self):
        self.frame[30:42, 150:178] = self.icon[:, :, None]
        self.assertIsNone(self.template.match(cv2.cvtColor(self.frame, cv2.COLOR_BGR2GRAY)))

    def test_topmost_option_is_chosen_even_when_the_lower_option_also_matches(self):
        self.frame[55:67, 90:118] = self.icon[:, :, None]
        options = replace(self.template, topmost=True)
        self.assertEqual(options.match(cv2.cvtColor(self.frame, cv2.COLOR_BGR2GRAY)), (104, 36))

    def test_same_button_shape_does_not_match_as_enabled_when_grey(self):
        grey = cv2.cvtColor(self.frame, cv2.COLOR_BGR2GRAY)
        local = Template(self.icon, self.template.region, 0.9, min_light=100)
        self.assertIsNotNone(local.match(grey))
        self.assertIsNone(local.match(grey // 2))

    def test_stop_screen_preempts_underlying_buttons(self):
        route = Scene("route", Kind.STEP, ("icon",), click="icon")
        failed = Scene("failed", Kind.STOP, ("icon",))
        vision = Vision({"icon": self.template}, [route, failed])
        self.assertEqual(vision.observe(self.frame).scene, failed)

    def test_only_original_floor_is_an_actionable_return(self):
        original = Scene("original", Kind.RETURN, ("icon",), click="icon", floor="01")
        other = Scene("other", Kind.RETURN, ("icon",), click="icon", floor="02")
        vision = Vision({"icon": self.template}, [original, other])
        self.assertEqual(vision.observe(self.frame, floor="01").scene, original)
        self.assertIsNone(vision.observe(self.frame, floor="03").scene)

    def test_click_offset_moves_from_label_to_target(self):
        scene = Scene("label", Kind.STEP, ("icon",), click="icon", click_offset=(7, 55))
        vision = Vision({"icon": self.template}, [scene])
        self.assertEqual(vision.observe(self.frame).point, (111, 91))
