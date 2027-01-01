import unittest
from datetime import date, timedelta
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
import cv2
import numpy as np

from muvluv_assistant.maze import MazeRun, Kind, Observation, Scene
from muvluv_assistant.maze_tasks import MazeTaskState, TARGETS, RelicTaskRoute, task_event_point
from muvluv_assistant.shop import ShopProfile, ShopPage, Slot, Tab, ShopSweep


class MazeTaskTests(unittest.TestCase):
    def test_unlocks_are_persisted_individually_and_goal_descriptions_are_not_completion(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            state = MazeTaskState(path)
            self.assertFalse(state.record_notice([(f"新レリック解放 {TARGETS[0]} 0/1", .99)]))
            self.assertFalse(state.record_notice([(f"実績解除 以下が解放されました {TARGETS[0]}", .7)]))
            for name in TARGETS:
                self.assertEqual(state.record_notice([(f"実績解除 以下が解放されました 新レリック解放 {name}", .99)]), {name})
                state = MazeTaskState(path)
            self.assertTrue(state.done)
            state.mark_overflow()
            self.assertTrue(MazeTaskState(path).overflow)
            state.data["daily_sold_out_date"] = (date.today()-timedelta(days=1)).isoformat()
            state.save()
            restored = MazeTaskState(path)
            self.assertFalse(restored.overflow)
            self.assertTrue(restored.done)

    def test_restarting_task_can_take_over_a_current_dynamic_route(self):
        from muvluv_assistant.__main__ import run_maze
        ready=Scene("ready",Kind.READY,(),"start",("step",))
        step=Scene("route-confirm-default",Kind.STEP,(),"confirm",("stop",))
        stop=Scene("stop",Kind.STOP,())
        profile=SimpleNamespace(templates={},scenes=[ready,step,stop],finish_shop=True,
            shop_profile=ShopProfile((ShopPage("skill_i",(Tab("daily_on"),),()),),"zero","done"),
            observe=Mock(side_effect=[Observation(step,(10,10))]*4+[Observation(stop)]))
        frame=SimpleNamespace(image=np.zeros((720,1280,3),np.uint8))
        with TemporaryDirectory() as d, patch("muvluv_assistant.__main__._capture_maze_frame",return_value=(frame,0)), patch(
                "muvluv_assistant.__main__._click_maze_frame",return_value=True) as click, patch(
                "muvluv_assistant.__main__.sleep"):
            self.assertEqual(run_maze(object(),profile,99,None,unlock_relics=True,
                task_state=MazeTaskState(Path(d)/"s.json")),1)
            self.assertEqual([c.args[2] for c in click.call_args_list],[(10,10)])

    def test_objectives_stop_after_current_settlement_without_starting_another_round(self):
        from muvluv_assistant.__main__ import run_maze
        ready=Scene("ready",Kind.READY,(),"start",("results",))
        results=Scene("results",Kind.RESULTS,(),"next",("shop",))
        popup=Scene("achievement-unlock",Kind.POPUP,())
        shop=Scene("shop",Kind.SHOP,(),following=("entry",))
        entry=Scene("entry",Kind.ENTRY,(),"prepare",("ready",))
        observations=([Observation(ready,(10,10))]*6+[Observation(results,(20,20))]*2+
            [Observation(popup,(30,30))]*2+
            [Observation(shop,shop_matches={"zero":(1,1),"done":(40,40)})]*3+
            [Observation(entry,(50,50))]*2)
        profile=SimpleNamespace(templates={},scenes=[ready,results,popup,shop,entry],finish_shop=True,
            shop_profile=ShopProfile((ShopPage("skill_i",(Tab("daily_on"),),()),),"zero","done"),observe=Mock(side_effect=observations))
        frame=SimpleNamespace(image=np.zeros((720,1280,3),np.uint8))
        with TemporaryDirectory() as d, patch("muvluv_assistant.__main__._capture_maze_frame",return_value=(frame,0)), patch(
                "muvluv_assistant.__main__._click_maze_frame",return_value=True) as click, patch(
                "muvluv_assistant.__main__.select_maze_floor"), patch("muvluv_assistant.__main__.sleep"), patch(
                "muvluv_assistant.maze_tasks.MazeText") as text:
            state=MazeTaskState(Path(d)/"state.json")
            text.return_value.notice.return_value=[("実績解除 以下が解放されました 新レリック解放"+TARGETS[0]+" 新レリック解放"+TARGETS[1],.99)]
            self.assertEqual(run_maze(object(),profile,99,None,unlock_relics=True,task_state=state),0)
            self.assertTrue(state.done)
            self.assertEqual([c.args[2] for c in click.call_args_list],[(10,10),(20,20),(30,30),(40,40)])

    def test_daily_grey_with_remaining_quota_is_not_sold_out(self):
        profile=ShopProfile((ShopPage("skill_i",(Tab("daily_on"),),(Slot(("buy",),("grey",)),)),),
            "zero","done",daily_only=True)
        matches={"daily_on":(1,1),"zero":None,"done":(1200,650),"buy":None,"grey":(2,2)}
        sweep=ShopSweep(profile)
        actions=[sweep.observe(matches,t) for t in range(6)]
        self.assertEqual(next(a for a in actions if a.kind=="finish").name,"daily unavailable; retry next round")
        self.assertFalse(sweep.full_pages)
        sweep=ShopSweep(profile)
        matches["task_daily_quota_empty"]=(0,0)
        actions=[sweep.observe(matches,t) for t in range(8)]
        self.assertEqual(next(a for a in actions if a.kind=="finish").name,"daily fully purchased")
        self.assertEqual(sweep.full_pages,{"skill_i"})

    def test_failed_purchase_skips_this_page_only_for_this_round(self):
        profile=ShopProfile((ShopPage("skill_i",(Tab("daily"),),(Slot(("buy",),("grey",)),)),),
            "zero","done",daily_only=True)
        matches={"daily":(1,1),"zero":None,"done":(1200,650),"buy":(600,220),"grey":None}
        sweep=ShopSweep(profile)
        sweep.observe(matches,0)
        self.assertEqual(sweep.observe(matches,1).kind,"buy")
        matches["task_insufficient_ore"]=(0,0)
        matches["buy"]=None
        matches["grey"]=(1,1)
        actions=[sweep.observe(matches,t) for t in range(2,8)]
        self.assertTrue(any(a.name=="daily unavailable; retry next round" and a.kind=="finish" for a in actions))
        self.assertFalse(sweep.full_pages)
        matches.update(buy=(600,220),grey=None,task_insufficient_ore=None)
        fresh=ShopSweep(profile)
        fresh.observe(matches,10)
        self.assertEqual(fresh.observe(matches,11).kind,"buy")

    def test_max_purchase_buttons_match_without_confusing_disabled_button(self):
        from muvluv_assistant.vision import Vision
        vision=Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        def load(name):
            return cv2.cvtColor(cv2.imdecode(np.frombuffer((Path(__file__).parent/"fixtures"/name).read_bytes(),np.uint8),1),cv2.COLOR_BGR2GRAY)
        frame=load("shop-max-buttons.png")
        for index in range(6):
            self.assertIsNotNone(vision.templates[f"buy_{index}"].match(frame))
            self.assertIsNone(vision.templates[f"grey_{index}"].match(frame))
        disabled=load("shop-max-disabled-button.png")
        self.assertIsNone(vision.templates["buy_0"].match(disabled))
        self.assertIsNotNone(vision.templates["grey_0"].match(disabled))

    def test_item_detail_closes_then_pending_shop_accepts_lobby(self):
        from muvluv_assistant.vision import Vision
        vision=Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        f=Path(__file__).parent/"fixtures/notice-item-detail.png"
        image=cv2.imdecode(np.frombuffer(f.read_bytes(),np.uint8),1)
        popup=vision.observe(image)
        self.assertEqual(popup.scene.name,"common-notice")
        self.assertEqual(popup.point,(949.5,60.))
        shop=Scene("final-shop",Kind.SHOP,(),following=("entry",))
        entry=Scene("entry",Kind.ENTRY,(),"prepare",("ready",))
        run=MazeRun(99)
        run.phase=Kind.RETURN
        run.completed=7
        run.pending=shop
        run.deadline=30
        self.assertEqual(run.observe(popup,60).action,"wait")
        self.assertEqual(run.observe(popup,61).action,"click")
        self.assertEqual(run.observe(Observation(entry,(100,100)),62).action,"wait")
        result=run.observe(Observation(entry,(100,100)),63)
        self.assertEqual((result.action,result.detail),("click","entry"))
        self.assertEqual(run.completed,7)
        image[28:95,500:800]=0
        self.assertIsNone(vision.notices.observe(image))

    def test_forced_escape_result_counts_retreat_and_continues_after_settlement(self):
        from muvluv_assistant.vision import Vision
        vision=Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixture=Path(__file__).parent/"fixtures/maze-forced-exit.png"
        image=cv2.imdecode(np.frombuffer(fixture.read_bytes(),np.uint8),1)
        observation=vision.observe(image)
        self.assertEqual(observation.scene.kind,Kind.RETREAT)
        self.assertEqual(observation.point,(703.5,448.))
        shop=next(s for s in vision.scenes if s.name=="final-shop")
        entry=next(s for s in vision.scenes if s.name=="maze-entry")
        run=MazeRun(99,shop_profile=ShopProfile((),"zero","done"))
        run.phase=Kind.STEP
        run.completed=12
        run.pending=Scene("event-result",Kind.STEP,(),"next",("event-first",))
        run.deadline=30
        self.assertEqual(run.observe(observation,31).action,"wait")
        self.assertEqual(run.observe(observation,32).detail,"forced-escape")
        self.assertEqual((run.completed,run.defeats,run.retreats),(13,0,1))
        self.assertEqual(run.observe(observation,33).action,"wait")
        next_fixture=fixture.with_name("maze-forced-exit-next.png")
        next_image=cv2.imdecode(np.frombuffer(next_fixture.read_bytes(),np.uint8),1)
        next_page=vision.observe(next_image)
        self.assertEqual(next_page.scene.name,"forced-escape-result")
        self.assertEqual(next_page.point,(1148.5,670.5))
        self.assertEqual(run.observe(next_page,33.2).action,"wait")
        self.assertEqual(run.observe(next_page,33.6).detail,"forced-escape-result")
        self.assertEqual((run.completed,run.defeats,run.retreats),(13,0,1))
        shop_obs=Observation(shop,shop_matches={"zero":(1,1),"done":(1100,650)})
        run.observe(shop_obs,34)
        run.observe(shop_obs,35)
        self.assertEqual(run.observe(shop_obs,36).action,"click")
        run.observe(Observation(entry,(100,100)),37)
        self.assertEqual(run.observe(Observation(entry,(100,100)),38).action,"click")
        self.assertEqual(run.completed-run.defeats-run.retreats,12)
        image[302:364,648:1168]=0
        self.assertNotEqual(vision.observe(image).scene.kind,Kind.RETREAT)

    def test_legacy_overflow_memory_does_not_skip_daily_after_upgrade(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"s.json"
            path.write_text('{"overflow_date":"'+date.today().isoformat()+'"}')
            self.assertFalse(MazeTaskState(path).overflow)

    def test_overflow_exits_and_next_shop_skips_multiplier_and_purchases(self):
        profile = ShopProfile((ShopPage("skill_i",(Tab("daily_on"),),()),), "zero", "done", maximize_multiplier=True, daily_only=True)
        scene = Scene("shop", Kind.SHOP, (), following=("entry",))
        run = MazeRun(10, shop_profile=profile)
        run.phase = Kind.RETURN
        matches = {"zero": None, "done": (1200,650), "shop_multiplier_max": (1180,120),
            "daily_on":(1,1), "task_daily_quota_empty":(0,0)}
        for now in range(12):
            result = run.observe(Observation(scene, shop_matches=matches), now)
            if result.action=="click":
                break
        self.assertEqual((result.action,result.point), ("click",(1200,650)))
        self.assertTrue(run.overflow_detected)
        run.pending = None
        matches.pop("shop_multiplier_max")
        result = run.observe(Observation(scene, shop_matches=matches), 13)
        if result.action == "wait":
            result = run.observe(Observation(scene, shop_matches=matches), 14)
        self.assertIn("skip settlement", result.detail)
        self.assertIsNone(run.shop.selected_by)

    def test_overflow_warning_overrides_generic_notice_only_with_proof(self):
        from muvluv_assistant.vision import Vision
        from muvluv_assistant.maze_tasks import overflow_observation
        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        frame = np.zeros((720,1280,3), np.uint8)
        patch = vision.templates["ore_warning"].image
        h,w = patch.shape
        frame[380:380+h,380:380+w] = cv2.cvtColor(patch,cv2.COLOR_GRAY2BGR)
        patch = cv2.imread("muvluv_assistant/assets/maze_tasks/exit_ok.png")
        h,w=patch.shape[:2]
        frame[529:529+h,713:713+w]=patch
        observation=Observation(Scene("common-notice",Kind.POPUP,()),(950,162))
        with TemporaryDirectory() as d:
            state=MazeTaskState(Path(d)/"s.json")
            self.assertEqual(overflow_observation(vision,observation,frame,state),observation)
            insufficient = overflow_observation(vision,observation,frame,state,allow_discard=True)
            self.assertEqual(insufficient.scene.name,"discard-overflow-ore")
            self.assertFalse(state.overflow)
            state.mark_overflow()
            after=overflow_observation(vision,observation,frame,state)
            self.assertEqual(after.scene.name,"discard-overflow-ore")
            self.assertEqual(after.point,(752.5,546.))
            frame[380:420,380:900]=0
            self.assertEqual(overflow_observation(vision,observation,frame,state),observation)

    def test_unknown_is_preferred_only_in_the_current_selectable_column(self):
        frame = np.zeros((720,1280,3), np.uint8)
        frame[50:570,:900] = cv2.imdecode(np.frombuffer((Path(__file__).parent/"fixtures/routes/rest-available.png").read_bytes(),np.uint8),1)
        text = Mock()
        route = RelicTaskRoute(text)
        gray = cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        marker = route.fallback.templates["column"]
        _,_,_,(cx,_) = cv2.minMaxLoc(cv2.matchTemplate(gray[50:100,:900],marker,cv2.TM_CCOEFF_NORMED))
        left = max(0, round(cx+marker.shape[1]/2-120))
        box = [[359-left,408-80],[430-left,408-80],[430-left,425-80],[359-left,425-80]]
        text.read.return_value = SimpleNamespace(txts=["UNKNOWN"],scores=[.99],boxes=[box])
        self.assertEqual(route.choose(frame),(459.,483.))
        # A selected UNKNOWN must be confirmed, not replaced by another EVENT.
        frame[474:498,415:512]=frame[152:176,415:512].copy()
        self.assertIsNone(route.choose(frame))
        text.read.return_value = SimpleNamespace(txts=[],scores=[],boxes=[])
        self.assertEqual(route.choose(frame), (459,322))

    def test_ordinary_event_keeps_first_option_even_when_leave_is_available(self):
        text=Mock()
        text.read.return_value=SimpleNamespace(txts=["巨大な毒翼","リスクを取る","この場を立ち去る"],
            scores=[.99]*3,boxes=[[[0,20],[200,20],[200,40],[0,40]],
                [[0,320],[120,320],[120,350],[0,350]],[[0,430],[200,430],[200,460],[0,460]]])
        self.assertIsNone(task_event_point(text,np.zeros((720,1280,3),np.uint8)))
        text.read.return_value.txts.append("脱出の危険がある")
        text.read.return_value.scores.append(.99)
        text.read.return_value.boxes.append([[0,200],[200,200],[200,230],[0,230]])
        self.assertIsNone(task_event_point(text,np.zeros((720,1280,3),np.uint8)))

    def test_fading_event_option_waits_for_visible_control(self):
        from muvluv_assistant.vision import Vision
        vision=Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixture=Path(__file__).parent/"fixtures/maze-event-option-fade.png"
        faded=cv2.imdecode(np.frombuffer(fixture.read_bytes(),np.uint8),0)
        self.assertIsNone(vision.templates["event_option"].match(faded))
        # The original fully lit control remains detectable.
        visible=np.zeros_like(faded)
        template=vision.templates["event_option"].image
        h,w=template.shape
        visible[400:400+h,590:590+w]=template
        self.assertIsNotNone(vision.templates["event_option"].match(visible))

    def test_target_hole_chooses_enter_and_never_falls_back_to_leave(self):
        text=Mock()
        text.read.return_value=SimpleNamespace(txts=["怪しい竪穴","穴に飛び込む","この場を立ち去る"],
            scores=[.99]*3,boxes=[[[0,20],[200,20],[200,40],[0,40]],
                [[0,320],[120,320],[120,350],[0,350]],[[0,430],[200,430],[200,460],[0,460]]])
        self.assertIsNone(task_event_point(text,np.zeros((720,1280,3),np.uint8)))
        text.read.return_value.scores[1]=.5
        self.assertIsNone(task_event_point(text,np.zeros((720,1280,3),np.uint8)))

    def test_escape_event_uses_continue_instead_of_first_exit_choice(self):
        text=Mock()
        text.read.return_value=SimpleNamespace(txts=["脱出","脱出準備を行う","探索を続ける"],
            scores=[.99]*3, boxes=[[[0,10],[30,10],[30,30],[0,30]],
                [[0,320],[120,320],[120,350],[0,350]],[[0,430],[120,430],[120,460],[0,460]]])
        text.read.return_value.boxes=np.asarray(text.read.return_value.boxes,dtype=np.float32)
        point=task_event_point(text,np.zeros((720,1280,3),np.uint8))
        self.assertEqual(point,(645.,485.))
        self.assertTrue(all(type(value) is float for value in point))


class MazeEventBattleTests(unittest.TestCase):
    def test_locked_skip_with_pause_waits_for_unlock_after_event(self):
        from muvluv_assistant.vision import Vision

        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixtures = Path(__file__).parent / "fixtures"
        frame = cv2.imdecode(np.frombuffer((fixtures / "maze-event-battle-locked.png").read_bytes(), np.uint8), 1)
        locked = vision.observe(frame)
        self.assertEqual(locked.scene.name, "battle")
        self.assertIsNone(locked.point)
        for region in (np.s_[41:90, 1078:1125], np.s_[46:87, 1155:1251]):
            partial = frame.copy()
            partial[region] = 0
            self.assertIsNone(vision.observe(partial).scene)

        run = MazeRun(99, scenes=tuple(vision.scenes))
        run.phase = Kind.STEP
        run.pending, run.deadline = run.scenes["event-result"], 30
        for now in (27, 29, 31, 45):
            self.assertEqual(run.observe(locked, now).action, "wait")
        self.assertEqual(run.deadline, 269)
        unlocked = vision.observe(cv2.imdecode(np.frombuffer(
            (fixtures / "maze-event-battle-bright.png").read_bytes(), np.uint8), 1))
        self.assertEqual(run.observe(unlocked, 46).action, "wait")
        self.assertEqual(run.observe(unlocked, 47).detail, "battle-skip")

    def test_event_boss_can_be_skipped_after_original_event_deadline(self):
        from muvluv_assistant.vision import Vision
        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixture = Path(__file__).parent / "fixtures/maze-event-boss-skip.png"
        frame = cv2.imdecode(np.frombuffer(fixture.read_bytes(), np.uint8), 1)
        actionable = vision.observe(frame)
        self.assertEqual(actionable.scene.name, "battle-skip")
        self.assertEqual(actionable.point, (1201.5, 66.5))
        waiting_frame = frame.copy()
        waiting_frame[46:88, 1130:1270] = 0
        waiting = vision.observe(waiting_frame)
        self.assertEqual(waiting.scene.name, "battle")
        run = MazeRun(99, scenes=tuple(vision.scenes))
        run.phase = Kind.STEP
        run.pending = run.scenes["event-result"]
        run.deadline = 30
        run.observe(waiting, 28)
        self.assertEqual(run.observe(waiting, 29).action, "wait")
        self.assertEqual(run.deadline, 269)
        self.assertEqual(run.observe(waiting, 31).action, "wait")
        self.assertEqual(run.deadline, 269)
        stopped = deepcopy(run)
        self.assertEqual(stopped.observe(waiting, 269).action, "stop")
        self.assertEqual(run.observe(actionable, 32).action, "wait")
        self.assertEqual(run.observe(actionable, 33).detail, "battle-skip")

    def test_event_battle_controls_confirm_hud_when_turn_title_is_unreadable(self):
        from muvluv_assistant.vision import Vision
        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixture = Path(__file__).parent / "fixtures/maze-event-battle-bright.png"
        frame = cv2.imdecode(np.frombuffer(fixture.read_bytes(), np.uint8), 1)
        self.assertIsNone(vision.templates["battle_display"].match(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)))
        observation = vision.observe(frame)
        self.assertEqual(observation.scene.name, "battle-skip")
        self.assertEqual(observation.point, (1201.5, 66.5))
        frame[41:90,1078:1125] = 0
        self.assertIsNone(vision.observe(frame).scene)


class MazeCraftSkipTests(unittest.TestCase):
    def test_craft_confirmation_only_accepts_right_ok_after_exit(self):
        from muvluv_assistant.vision import Vision

        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixture = Path(__file__).parent / "fixtures/maze-craft-skip.png"
        frame = cv2.imdecode(np.frombuffer(fixture.read_bytes(), np.uint8), 1)
        craft = vision.observe(frame)
        # Reconstruct a two-button dialog from the game's shared controls.
        frame //= 2
        frame[195:585, 300:980] = 235
        for marker, x, y in ((vision.notices.templates["confirmation"], 640, 163),
                             (vision.notices.templates["close"], 950, 163),
                             (vision.craft_ok.image, 753, 546)):
            h, w = marker.shape
            frame[y-h//2:y-h//2+h, x-w//2:x-w//2+w] = marker[:, :, None]
        dialog = vision.observe(frame)
        self.assertEqual(dialog.scene.name, "common-notice")
        self.assertEqual(dialog.craft_exit_ok, (753.5, 546.))
        run = MazeRun(99, scenes=tuple(vision.scenes))
        run.phase = Kind.STEP
        run.observe(dialog, 1)
        self.assertEqual(run.observe(dialog, 2).point, dialog.point)
        run.observe(craft, 3)
        self.assertEqual(run.observe(craft, 4).detail, "craft-skip")
        self.assertEqual(run.observe(dialog, 5).action, "wait")
        decision = run.observe(dialog, 6)
        self.assertEqual((decision.detail, decision.point), ("craft-exit-confirm", dialog.craft_exit_ok))
        route = Observation(run.scenes["route-confirm-default"], (1150., 659.))
        run.observe(route, 7)
        self.assertEqual(run.observe(route, 8).detail, "route-confirm-default")
        self.assertEqual(run.completed, 0)
        for region in (np.s_[620:675, 878:1052], np.s_[510:580, 700:820], np.s_[16:82, 540:739]):
            other = frame.copy()
            other[region] = 0
            self.assertIsNone(vision.observe(other).craft_exit_ok)

    def test_light_support_after_route_skips_and_requires_both_controls(self):
        from muvluv_assistant.vision import Vision

        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixture = Path(__file__).parent / "fixtures/maze-support-light.png"
        frame = cv2.imdecode(np.frombuffer(fixture.read_bytes(), np.uint8), 1)
        support = vision.observe(frame)
        self.assertEqual(support.scene.name, "support-skip")
        self.assertEqual(support.point, (1150., 669.5))
        run = MazeRun(99, scenes=tuple(vision.scenes))
        run.phase = Kind.STEP
        route = run.scenes["route-confirm-default"]
        run.pending, run.deadline = route, 240
        self.assertEqual(run.observe(support, 1).action, "wait")
        self.assertEqual(run.observe(support, 2).detail, "support-skip")
        self.assertEqual(run.observe(support, 3).action, "wait")
        self.assertEqual(run.observe(support, 5).detail, "support-skip")
        next_route = Observation(route, (1150., 659.))
        run.observe(next_route, 6)
        self.assertEqual(run.observe(next_route, 7).detail, route.name)
        self.assertEqual(run.completed, 0)
        for region in (np.s_[155:230, 475:767], np.s_[638:699, 1074:1227]):
            incomplete = frame.copy()
            incomplete[region] = 0
            self.assertIsNone(vision.observe(incomplete).scene)

    def test_craft_after_route_selection_uses_exit_and_returns_to_route(self):
        from muvluv_assistant.vision import Vision

        vision = Vision.load(Path("muvluv_assistant/assets/defaults/maze/manifest.toml"))
        fixture = Path(__file__).parent / "fixtures/maze-craft-skip.png"
        frame = cv2.imdecode(np.frombuffer(fixture.read_bytes(), np.uint8), 1)
        craft = vision.observe(frame)
        self.assertEqual(craft.scene.name, "craft-skip")
        self.assertEqual(craft.point, (968., 649.5))
        run = MazeRun(99, scenes=tuple(vision.scenes))
        run.phase = Kind.STEP
        route = run.scenes["route-confirm-default"]
        run.pending = route
        run.deadline = 30
        self.assertEqual(run.observe(craft, 1).action, "wait")
        decision = run.observe(craft, 2)
        self.assertEqual((decision.action, decision.detail), ("click", "craft-skip"))
        route_observation = Observation(route, (1150., 659.))
        self.assertEqual(run.observe(route_observation, 3).action, "wait")
        self.assertEqual(run.observe(route_observation, 4).detail, "route-confirm-default")
        self.assertEqual(run.completed, 0)

        frame[28:70, 554:727] = 0
        self.assertIsNone(vision.observe(frame).scene)
