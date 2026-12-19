from pathlib import Path
from contextlib import chdir
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from muvluv_assistant.editions import GAME_URLS
from muvluv_assistant.__main__ import _find_or_open_game_page, _wait_for_open_game, parse_args
from muvluv_assistant.maze import maze_manifests
from muvluv_assistant.vision import Vision
from muvluv_assistant.training import TrainingVision
from muvluv_assistant.notices import NoticeVision

class ReleaseReadinessTests(unittest.TestCase):
    def test_other_edition_tab_is_preserved_and_selected_edition_reused(self):
        fanza=SimpleNamespace(url=GAME_URLS['fanza'])
        general=SimpleNamespace(url=GAME_URLS['general']+'/?source=test')
        new=Mock()
        self.assertIs(_find_or_open_game_page([fanza,general],new,GAME_URLS['general']),general)
        new.assert_not_called()
        created=Mock()
        self.assertIs(_find_or_open_game_page([fanza],lambda:created,GAME_URLS['general']),created)
        created.goto.assert_called_once_with(GAME_URLS['general'],wait_until='domcontentloaded')

    def test_wait_filters_edition_before_canvas_selection(self):
        context=SimpleNamespace(pages=[SimpleNamespace(url=url) for url in GAME_URLS.values()])
        ready=object()
        with patch('muvluv_assistant.__main__.find_ready_game',return_value=ready) as find:
            self.assertIs(_wait_for_open_game(context,game_url=GAME_URLS['general']),ready)
        find.assert_called_once_with([context.pages[1]],game_url=GAME_URLS['general'])
        for command in ['browser','maze','training','progress','capture']:
            self.assertEqual(parse_args([command,'--game-version','general']).game_version,'general')

    def test_clean_workspace_has_loadable_default_templates(self):
        assets=Path(__file__).resolve().parents[1]/'muvluv_assistant/assets/defaults'
        with TemporaryDirectory() as temp,chdir(temp):
            manifests=maze_manifests(None)
            self.assertEqual(manifests,[assets/'maze/manifest.toml'])
            Vision.load(manifests[0])
            TrainingVision.load(assets/'training/manifest.toml')
            self.assertTrue({
                'confirmation', 'achievement', 'item_detail', 'close',
                'level_up', 'rank_label', 'sale_heading', 'sale_close',
            } <= NoticeVision().templates.keys())
        for manifest in assets.rglob('*.toml'):
            text=manifest.read_text(encoding='utf-8')
            self.assertNotIn('C:/Users/',text)

if __name__=='__main__':unittest.main()
