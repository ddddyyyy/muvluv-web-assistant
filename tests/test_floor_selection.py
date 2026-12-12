from pathlib import Path
from types import SimpleNamespace
import unittest
import cv2
import numpy as np
from muvluv_assistant.floors import FloorSelection,FloorReader,floor_number
from muvluv_assistant.maze import Kind
from muvluv_assistant.__main__ import start_profiles

ROOT=Path(__file__).resolve().parents[1]

class FloorTests(unittest.TestCase):
    def test_floor_validation_and_generic_profile(self):
        for value in ('0','-1','x','1.5','10000'):
            with self.assertRaises(ValueError):floor_number(value)
        self.assertEqual(floor_number('040'),40)
        profile=SimpleNamespace(scenes=[SimpleNamespace(kind=Kind.READY,floor=None)])
        self.assertEqual(start_profiles([profile],'40'),[(profile,None)])

    def test_real_area_digits_are_read_offline(self):
        reader=FloorReader()
        frame=np.full((720,1280,3),255,np.uint8)
        path=ROOT/'muvluv_assistant/assets/floors/reference_040.png'
        frame[215:304,885:1172]=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
        self.assertEqual(reader.read(frame),40)
        self.assertIsNone(reader.read(np.zeros_like(frame)))

    def test_switches_toward_target_and_requires_confirmation(self):
        reader=SimpleNamespace(read=lambda _:40)
        selector=FloorSelection('41',reader)
        frame=np.zeros((720,1280,3),np.uint8)
        right=selector.templates['right'].image
        frame[233:233+right.shape[0],1240:1240+right.shape[1]]=right[:,:,None]
        scene=SimpleNamespace(kind=Kind.ENTRY)
        self.assertEqual(selector.observe(frame,scene,0)[0],'wait')
        self.assertEqual(selector.observe(frame,scene,1)[0],'click')
        self.assertEqual(selector.observe(frame,scene,2)[0],'wait')
        reader.read=lambda _:41
        self.assertEqual(selector.observe(frame,scene,3)[0],'wait')
        self.assertEqual(selector.observe(frame,scene,4)[0],'done')
        # Unavailable/unresponsive floors cannot silently become the requested floor.
        reader.read=lambda _:40
        selector=FloorSelection('41',reader)
        for now in range(6):selector.observe(frame,scene,now)
        with self.assertRaises(ValueError):selector.observe(frame,scene,7)

    def test_ready_screen_backs_out_before_selection_and_unknown_never_clicks(self):
        selector=FloorSelection('40',SimpleNamespace(read=lambda _:None))
        frame=np.zeros((720,1280,3),np.uint8)
        image=selector.templates['back'].image
        frame[13:13+image.shape[0],19:19+image.shape[1]]=image[:,:,None]
        ready=SimpleNamespace(kind=Kind.READY)
        selector.observe(frame,ready,0)
        self.assertEqual(selector.observe(frame,ready,1)[0],'click')
        self.assertEqual(selector.observe(frame,SimpleNamespace(kind=Kind.ENTRY),3)[0],'wait')
        with self.assertRaises(ValueError):selector.observe(frame,SimpleNamespace(kind=Kind.STEP),5)

if __name__=='__main__':unittest.main()
