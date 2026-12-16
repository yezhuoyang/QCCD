"""The project's videos: the list, the player, and the Videos page (`videos/`).

Pure data first: a new video is one entry of `VIDEOS` (newest first) and its cover in
`static/videos/`.  The newest one is on the home page and the one marked `physics` is at the top
of the Physics page; both are read from this list, so neither names a video itself.

The videos are YouTube's to serve.  `player()` writes the cover as a link to the video there, and
`JS` turns a press on it into YouTube's player in the same place: nothing is asked of YouTube
until the reader presses Play, and a page without scripts still has the link.
"""
from __future__ import annotations

import html

VIDEOS = [
    {"key": "history-of-qccd",
     "youtube": "8p492_C39gI",
     "title": "The History of QCCD quantum computer",
     "date": "2026-12-16",
     "seconds": 785,
     "by": "Made by John Ye with the help of Fable 5.2",
     "physics": True,
     "cover": "history-of-qccd.jpg",
     "alt": "The video's cover: a real ion-trap chip from NIST beside the same kind of racetrack in QCCD Studio",
     "short": "Why trapped-ion quantum computers carry their ions around a chip: the story from the first ion traps "
              "to the commercial machines of today.",
     "about": "What any quantum computer must be able to do, how a single trapped ion does almost all of it, and why "
              "one long chain of ions cannot scale. Then the idea proposed at NIST between 1998 and 2002, many small "
              "traps on one chip with ions moved between them, and the commercial machines built on it. It ends with "
              "one gate, and then Grover's search, on a QCCD machine.",
     # (second it starts at, its title): the chapters of the YouTube description
     "chapters": [(0, "The promise"), (54, "Overview"), (103, "What the machine must do"), (144, "A trapped ion"),
                  (196, "From a trap to a computer"), (322, "Three ways to build a qubit"), (373, "The wall"),
                  (419, "The idea"), (474, "How to carry an ion"), (565, "The machines"),
                  (631, "Run a quantum application on a QCCD machine"), (708, "Summary")]},
]


def clock(s: int) -> str:
    return f"{s // 60}:{s % 60:02d}"


def watch_url(v: dict, at: int = 0) -> str:
    return f'https://www.youtube.com/watch?v={v["youtube"]}' + (f"&t={at}s" if at else "")


def newest() -> dict:
    return max(VIDEOS, key=lambda v: v["date"])


def for_physics() -> dict | None:
    return next((v for v in VIDEOS if v.get("physics")), None)


def player(v: dict, root: str) -> str:
    """The cover with its Play button.  `root` is the way from the page to the site's root."""
    t = html.escape(v["title"])
    return (f'<div class="vid" data-yt="{v["youtube"]}" data-title="{t}">'
            f'<a class="vid-go" href="{html.escape(watch_url(v))}" data-hint="site:video" aria-label="Play the video: {t}">'
            f'<img src="{root}static/videos/{v["cover"]}" alt="{html.escape(v["alt"])}" width="1280" height="720">'
            f'<span class="vid-btn" aria-hidden="true"></span><span class="vid-len">{clock(v["seconds"])}</span></a></div>')


CSS = """
.vid{position:relative;aspect-ratio:16/9;border-radius:12px;overflow:hidden;background:#f6f3ec;border:1px solid #e4e2db;box-shadow:0 1px 2px rgba(18,16,28,.05),0 12px 34px rgba(18,16,28,.07)}
.vid .vid-go{display:block;position:absolute;inset:0;border:0}
.vid img,.vid iframe{display:block;position:absolute;inset:0;width:100%;height:100%;max-width:none;margin:0;border:0;border-radius:0;object-fit:cover}
.vid-btn{position:absolute;left:50%;top:50%;width:76px;height:54px;margin:-27px 0 0 -38px;border-radius:15px;background:rgba(21,20,26,.8);transition:background .15s}
.vid-btn::after{content:"";position:absolute;left:30px;top:15px;border-left:20px solid #fff;border-top:12px solid transparent;border-bottom:12px solid transparent}
.vid-go:hover .vid-btn,.vid-go:focus-visible .vid-btn{background:#d22}
.vid-go:focus-visible{outline:3px solid #1f5bb5;outline-offset:-3px}
.vid-len{position:absolute;right:10px;bottom:10px;padding:1px 7px;border-radius:5px;background:rgba(21,20,26,.82);color:#fff;font:600 12.5px/1.6 ui-sans-serif,system-ui,"Segoe UI",sans-serif}
"""

#: A press on a cover puts YouTube's player in its place; a press on a chapter plays from there.  YouTube's player
#: refuses a page that sends no referrer, so the frame says what it sends.
JS = """<script>
(function(){
  function play(box, at){
    var f = document.createElement('iframe');
    f.src = 'https://www.youtube-nocookie.com/embed/' + box.getAttribute('data-yt') + '?autoplay=1&rel=0' + (at ? '&start=' + at : '');
    f.title = box.getAttribute('data-title');
    f.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
    f.referrerPolicy = 'strict-origin-when-cross-origin';
    f.allowFullscreen = true;
    box.textContent = '';
    box.appendChild(f);
  }
  document.addEventListener('click', function(ev){
    if(ev.button || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;        // a new tab stays a new tab
    var a = ev.target.closest && ev.target.closest('a.vid-go, a.vid-at'); if(!a) return;
    var box = a.classList.contains('vid-go') ? a.parentNode : document.querySelector('.vid[data-yt="' + a.getAttribute('data-for') + '"]');
    if(!box) return;
    ev.preventDefault();
    play(box, +a.getAttribute('data-start') || 0);
    if(a.classList.contains('vid-at')) box.scrollIntoView({block: 'nearest'});
  });
  window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, {
    'site:video': { t: 'Play the video', d: 'plays the video here, in YouTube\\'s player; its Videos page lists the chapters' },
    'site:videochapter': { t: 'Play from this chapter', d: 'plays the video on this page from the chapter\\'s start' } });
})();
</script>"""

HOME_CSS = """
.film{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:30px;align-items:center;margin:0 0 22px;padding:18px;border:1px solid #e4e2db;border-radius:16px;background:#fff;box-shadow:var(--shadow)}
.film h2{font-family:var(--serif);font-size:27px;font-weight:600;line-height:1.2;letter-spacing:-.012em;margin:0 0 8px;color:#1a2540}
.film .k{font-size:12.5px;font-weight:600;color:#c2541f;margin:0 0 6px}
.film p{margin:0 0 12px;color:#56545e}
.film .cta{margin:0}
@media (max-width:900px){.film{grid-template-columns:minmax(0,1fr);gap:16px}}
"""


def home_block() -> str:
    """The newest video, for the home page (landing.html's __VIDEO__)."""
    v = newest()
    return (f'<section class="film" id="video">{player(v, "")}<div><p class="k">Video, {round(v["seconds"] / 60)} minutes</p>'
            f'<h2>{html.escape(v["title"])}</h2><p>{html.escape(v["short"])}</p>'
            f'<p class="cta"><a class="alt" href="videos/">All videos</a></p></div></section>')


def physics_block() -> str:
    """The video that tells the Physics page's story, under the page's opening."""
    v = for_physics()
    if v is None:
        return ""
    return (f'<figure class="film" id="video">{player(v, "../")}<figcaption><b>{html.escape(v["title"])}</b> '
            f'({round(v["seconds"] / 60)} minutes). The same hardware as a story, if you would rather watch first. '
            f'<a href="../videos/#{v["key"]}">Chapters and all videos</a></figcaption></figure>')


PHYSICS_CSS = CSS + ".film{margin:22px 0}.film figcaption{margin-top:10px}"

PAGE_CSS = CSS + """
.film{margin:26px 0 44px}
.film h2{margin:0 0 4px}
.film .vid{margin:0 0 18px}
.film .when{margin:0 0 14px;color:var(--ink-2,#56545e);font-size:14px}
.film .chap{columns:2;column-gap:32px;list-style:none;padding:0;margin:10px 0 0;font-size:15px}
.film .chap li{break-inside:avoid;padding:3px 0;display:flex;gap:12px}
.film .chap .at{flex:none;width:44px;text-align:right;font-variant-numeric:tabular-nums;color:var(--ink-2,#56545e)}
@media (max-width:640px){.film .chap{columns:1}}
"""


def body() -> str:
    """The Videos page: every video, newest first, with its chapters."""
    out = ["<h1>Videos</h1>",
           '<p class="sub">The project\'s videos, newest first. They play here, or on YouTube.</p>']
    for v in sorted(VIDEOS, key=lambda v: v["date"], reverse=True):
        chapters = "".join(
            f'<li><span class="at">{clock(s)}</span><a class="vid-at" href="{html.escape(watch_url(v, s))}" '
            f'data-for="{v["youtube"]}" data-start="{s}" data-hint="site:videochapter">{html.escape(t)}</a></li>'
            for s, t in v.get("chapters", ()))
        out.append(f'<section class="film"><h2 id="{v["key"]}">{html.escape(v["title"])}</h2>'
                   f'<p class="when">{v["date"]} &middot; {clock(v["seconds"])} &middot; {html.escape(v["by"])} &middot; '
                   f'<a href="{html.escape(watch_url(v))}">Watch on YouTube</a></p>'
                   f'{player(v, "../")}<p>{html.escape(v["about"])}</p>'
                   + (f'<h3>Chapters</h3><ul class="chap">{chapters}</ul>' if chapters else "") + "</section>")
    return "\n".join(out) + JS


def index_entries() -> list[dict]:
    """The site search's rows."""
    return ([{"t": "Videos", "d": "every video of the project, with its chapters", "u": "videos/", "k": "page"}]
            + [{"t": v["title"], "d": v["short"][:110], "u": f'videos/#{v["key"]}', "k": "video"} for v in VIDEOS])
