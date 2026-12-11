"""Explicit game endpoints; switching never navigates another edition's tab."""

GAME_URLS = {
    "fanza": "https://play.games.dmm.co.jp/game/muvluv_ggx_538269",
    "general": "https://play.games.dmm.com/game/muvluv_gg_879524",
}
EDITION_LABELS = {"FANZA（R18）": "fanza", "普通版（全年龄）": "general"}


def game_url(edition="fanza"):
    return GAME_URLS[edition]
