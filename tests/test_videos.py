"""The Videos page, and the videos on the home and Physics pages (the user, 2026-12-16).  Under a second."""
from __future__ import annotations

import re
from pathlib import Path

from qccd.site import access, boardrows, homepage, physicspage, videos

SITE = Path(__file__).resolve().parents[1] / "qccd" / "site"
NAV = (SITE / "shell" / "nav.html").read_text(encoding="utf-8")


def test_every_entry_is_complete():
    assert len({v["key"] for v in videos.VIDEOS}) == len(videos.VIDEOS)
    for v in videos.VIDEOS:
        assert re.fullmatch(r"[\w-]{11}", v["youtube"]), v["key"]
        assert (SITE / "static" / "videos" / v["cover"]).stat().st_size < 400_000, v["cover"]
        starts = [s for s, _ in v["chapters"]]
        assert starts[0] == 0 and starts == sorted(set(starts)) and starts[-1] < v["seconds"], v["key"]


def test_the_page_lists_every_video_with_its_chapters():
    page = videos.body()
    for v in videos.VIDEOS:
        assert f'id="{v["key"]}"' in page and videos.watch_url(v) in page
        assert page.count(f'data-for="{v["youtube"]}"') == len(v["chapters"])


def test_the_home_page_shows_the_newest_and_physics_its_own():
    v = videos.newest()
    home = homepage.landing(boardrows.tasks())
    assert home.count(f'data-yt="{v["youtube"]}"') == 1 and 'href="videos/"' in home and "__VIDEO" not in home
    phys = physicspage.physics_page(physicspage.render_physics(), {k: {"page": k + ".html"} for k in physicspage.PHYS_RUNS})
    p = videos.for_physics()
    assert phys.count(f'data-yt="{p["youtube"]}"') == 1 and "../videos/#" + p["key"] in phys
    assert phys.index('class="film"') < phys.index('id="trapping-a-single-ion"')


def test_youtube_is_asked_only_after_a_press():
    for page in (videos.body(), videos.home_block(), videos.physics_block()):
        assert not re.search(r'<(?:iframe|img|script)[^>]+src="https?:', page)
        assert 'href="https://www.youtube.com/watch?v=' in page             # without scripts it is still a link
    assert "referrerPolicy" in videos.JS                                     # YouTube's player refuses a page without one


def test_the_bar_the_search_and_agents_know_it():
    assert NAV.count('<a href="__ROOT__videos/" data-part="videos">Videos</a>') == 1
    assert access.guard_of("videos/") is None                                # every visitor's
    assert [r["u"] for r in videos.index_entries()][0] == "videos/"
    for hint in set(re.findall(r'data-hint="([^"]+)"', videos.body())):
        assert f"'{hint}'" in videos.JS, hint
