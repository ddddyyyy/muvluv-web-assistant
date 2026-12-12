from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
import numpy as np
from muvluv_assistant.__main__ import run_maze
from muvluv_assistant.maze import Kind,Scene,Observation
from muvluv_assistant.shop import ShopProfile

class ShopStartupTests(unittest.TestCase):
    def test_unfinished_shop_is_drained_before_new_round_without_counting_it(self):
        navigation=Scene('navigate-maze-menu',Kind.NAVIGATE,('nav',),'nav',('entry',))
        shop=Scene('final-shop',Kind.SHOP,('shop',),following=('entry',))
        entry=Scene('entry',Kind.ENTRY,('entry',),'prepare',('ready',))
        ready=Scene('ready',Kind.READY,('ready',),'explore',('stop',))
        stop=Scene('stop',Kind.STOP,('stop',))
        shop_observation=Observation(shop,shop_matches={'zero':(5,5),'done':(20,20)})
        for resume in (False,True):
            with self.subTest(resume=resume):
                initial=[] if resume else [Observation(navigation,(10,10))]*2
                # Two stable startup observations, then drain the old shop and enter a fresh attempt.
                observations=initial+[shop_observation]*5+[Observation(entry,(30,30))]*2+[Observation(ready,(40,40))]*2+[Observation(stop)]
                profile=SimpleNamespace(scenes=[navigation,shop,entry,ready,stop],finish_shop=True,
                    shop_profile=ShopProfile((), 'zero','done'),observe=Mock(side_effect=observations))
                browser=SimpleNamespace(page=SimpleNamespace(wait_for_timeout=Mock()))
                frame=SimpleNamespace(image=np.zeros((720,1280,3),np.uint8))
                module='muvluv_assistant.__main__'
                with (patch(module+'._capture_maze_frame',return_value=(frame,0)),
                      patch(module+'._click_maze_frame',return_value=True) as click,
                      patch(module+'.sleep'),patch(module+'.print') as log):
                    self.assertEqual(run_maze(browser,profile,99,None,auto_enter=not resume,resume=resume),1)
                texts=[str(c.args[0]) for c in log.call_args_list]
                self.assertIn('Resume unfinished settlement shop before maze rounds',texts)
                self.assertIn('0/99 click ore cleared',texts)
                self.assertIn('0/99 click ready',texts)
                self.assertFalse(any('unexpected navigation' in s for s in texts),texts)
                self.assertTrue(any('victories=0 defeats=0' in s for s in texts),texts)
                points=[c.args[2] for c in click.call_args_list]
                self.assertEqual(points,([] if resume else [(10,10)])+[(20,20),(30,30),(40,40)])

if __name__=='__main__':unittest.main()
