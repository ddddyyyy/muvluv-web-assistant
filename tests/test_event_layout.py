from pathlib import Path
import unittest
import cv2
import numpy as np
from muvluv_assistant.vision import Vision
from muvluv_assistant.maze import MazeRun, Kind, Observation

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'muvluv_assistant/assets/defaults/maze/manifest.toml'

class EventLayoutTests(unittest.TestCase):
    def setUp(self):
        self.vision = Vision.load(MANIFEST)
        self.frame = cv2.imdecode(np.frombuffer((ROOT/'tests/fixtures/maze-event-layout.png').read_bytes(),np.uint8),cv2.IMREAD_COLOR)

    def shifted(self, *tops):
        frame = self.frame.copy()
        header = frame[238:283,585:1258].copy()
        frame[238:283,585:1258] = 0
        for top in tops:
            frame[top:top+45,585:1258] = header
        return frame

    def test_real_escape_result_is_recognized_after_choice(self):
        observation = self.vision.observe(self.frame)
        self.assertEqual(observation.scene.name,'event-result')
        self.assertEqual(observation.point,(1148.5,670.5))
        # This is the original failure: the old header search window misses it.
        self.assertIsNone(self.vision.templates['event_panel'].match(cv2.cvtColor(self.frame,cv2.COLOR_BGR2GRAY)))
        run = MazeRun(99,scenes=tuple(self.vision.scenes));run.phase=Kind.STEP;run.completed=1
        choice = next(s for s in self.vision.scenes if s.name=='event-first')
        run.observe(Observation(choice,(703,450)),0)
        self.assertEqual(run.observe(Observation(choice,(703,450)),1).detail,'event-first')
        self.assertEqual(run.observe(observation,4).action,'wait')
        self.assertEqual(run.observe(observation,5).detail,'event-result')
        for now in (8,11,14):self.assertEqual(run.observe(observation,now).detail,'event-result')
        self.assertEqual(run.observe(observation,18).action,'wait')
        self.assertEqual((run.completed,run.defeats),(1,0))
        route = next(s for s in self.vision.scenes if s.name=='route-confirm-default')
        run.observe(Observation(route,(1200,660)),19)
        self.assertEqual(run.observe(Observation(route,(1200,660)),20).detail,route.name)

    def test_layout_does_not_depend_on_event_art_text_or_header_y(self):
        rng = np.random.default_rng(21)
        for top in (35,86,171,239,325,410):
            with self.subTest(top=top):
                frame=self.shifted(top)
                frame[:,:500]=rng.integers(0,256,(720,500,3),dtype=np.uint8)
                cv2.putText(frame,'Different event',(620,top+28),cv2.FONT_HERSHEY_SIMPLEX,.6,(255,255,255),1)
                observation=self.vision.observe(frame)
                self.assertEqual(observation.scene.name,'event-result')
                self.assertEqual(observation.point,(1148.5,670.5))

    def test_missing_controls_dim_overlay_or_ambiguous_bars_do_not_click(self):
        header_only=self.frame.copy();header_only[638:706]=0
        next_only=self.frame.copy();next_only[238:283]=0
        narrow_header=next_only.copy();narrow_header[238:283,790:1258]=self.frame[238:283,790:1258]
        for frame in (header_only,next_only,narrow_header,self.frame//3,self.shifted(300,400)):
            observation=self.vision.observe(frame)
            self.assertIsNone(observation.scene)
            self.assertIsNone(observation.point)

if __name__=='__main__':unittest.main()
