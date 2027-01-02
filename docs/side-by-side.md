# Side by side: two programmes on one clock

`/battle/` plays two Studio pages next to each other under one transport. Both sides follow the
same physical clock, each programme's own time per step, so the faster one finishes first and the
strips over the two sides show where the other spends its time. It answers "why is this machine
faster on this task" by looking: the same memory on two architectures, the same logical operation on
two machines, two compilers on one machine.

The page is `qccd/site/battlepage.py` with `qccd/site/battle/{battle.js,battle.css,pick.js}`.
Nothing in the Studio template is edited for it, so no page's stamp moves and any Studio page
already on the site can be put beside any other.

## The address

```
battle/?a=<page>&b=<page>&an=<name>&bn=<name>&view=programs
```

- `a`, `b`: a page of this site that shows a programme on a machine. A path from the site's
  root (`board/goal3/p/surface3/c2lr5x4.html`), a path from the server's root (`/board/...`) or
  the page's whole address. Anything that is not this site's own page is refused.
- `an`, `bn`: optional short names shown over each side (the page's title otherwise).
- `view=programs`: optional; the two sides one above the other at full width, where a Studio
  page also shows its Program column.

## What a board does to offer "compare"

1. Each row's link (or any element of the row) says which page the row opens:

   ```html
   <a href="p/surface3/c2lr5x4.html"
      data-compare-page="p/surface3/c2lr5x4.html"
      data-compare-name="C2LR c2lr5x4"
      data-compare-group="goal3_surface3_mem">c2lr5x4</a>
   ```

   `data-compare-page` is an href as written from the board's own page. `data-compare-group` is
   optional: the task the row runs; two rows of different groups can still be compared, and the
   bar says "different tasks".

2. The page ends with the picker: `battlepage.picker(depth)` in a site page, or by hand
   `<script src="<site root>battle/pick.js"></script>`.

Every such element gets a small **compare** control. Two rows are kept for the browser tab,
across pages, so one can come from one board and one from another. A bar at the foot of the window then offers **Compare side by
side**. Rows a page writes later (another tab of the board, a "Show all") are found as they
appear.

The Goal 3 page (`qccd/site/goal3.py`, `named(p)`) is the first board to do this.
The leaderboards of Fault-tolerant Hamiltonian Simulation do it too (`qccd/site/hamsim.py`,
`offer_compare`): a page that plays one round of error correction and a page that plays a segment of a
Trotter step are named as different tasks.

## What the page shows

- **Same clock** (the default): at clock time *t* each side shows the step its programme is in
  at *t*. The side that finishes first rests on its last step, marked *finished*.
- **Step by step**: both advance one instruction at a time, whatever each takes.
- **The strip** over each side: its whole run left to right, coloured by what each step is
  (moving ions, swapping ions in a trap, cooling, gates, readout and reset), both on the scale of
  the longer programme. The totals of each kind are written under it.
- **The result line**: both totals, which finishes sooner and by what factor, and the kind of
  step the other spends the most more time on.
- **With programs**: the two sides stacked at full width; a Studio page wide enough shows its
  Program column (the hardware program against the circuit) by itself.

## The VS between the two

Between the two sides (a band between them when they are stacked) stands a "VS" on two crossed
swords, one in each side's colour. It is drawn in the page: an inline SVG, no image file, a grid
track of its own, so it never lies over a stage, the transport or a clock.

| when | what it does |
|---|---|
| Play from zero on the shared clock | the swords swing in and meet once (0.7 s) |
| while the clock runs | it leans toward the side that is further through its own run |
| one side has finished first | that side's sword goes up, the other's down and pale; an arrow and the side's letter point to the winner, with the factor ("3.41x sooner") |
| equal times, at the end | "draw" |
| step by step | it stays still |

It is a picture of what the page already says, never the only place it is said:

- the result line at the top has the totals and the factor from the moment both pages are loaded;
- the emblem's text alternative is "<left> versus <right>", then the result once it shows it;
- `QCCD_BATTLE.state().versus` is `{winner: "a" | "b" | "draw" | null, ratio, shown, lean, text}`;
- `#sbVs[data-shown]` is `""`, `"a"`, `"b"` or `"draw"`.

It takes no focus (nothing on it can be pressed) and has a hint like every control
(`battle:versus`). For a reader who asked for no motion (`prefers-reduced-motion`) there is no
clash and no lean; the finished pose, the arrow and the words are the same. Who is further through
its run is also what the two strips show.

## Where the clock comes from, and its limits

The time of a step is the Studio page's own price for it: `EDITOR.price().perFrame[i][2]`,
microseconds, under the physics that page declares. The page checks that the price covers
exactly the steps the page animates and that they add up to the page's own total
(`totals.us`); otherwise it draws no clock for that side, shows the two step by step and says
why. It never estimates a time.

- The total is the whole programme's (preparation, every round, readout), not a time per round.
- Two pages built under different physics versions are compared as they are: each on its own.
- A page that animates only the first part of a long programme (`truncated`): the clock and the
  strip cover that part. The time compared is the whole run's, read from the page's own
  evaluation (its runtime, `T`); the result line gives both ("3.710 s (the first 2.312 s is
  animated)"), and names no kind of step, since a part's kinds are not the run's. A page with no
  such value says "at least" its part, and no ratio is given.
- A step of zero duration (a virtual Z, a frame change) is passed at once on the clock.

## The adapter, and the page API that would replace it

Everything that reaches into a frame is in one place in `battle.js` (THE ADAPTER). A Studio
page keeps its tables in page-scope bindings, so an inline script run in the frame hands out
what is needed, as the Debug page's bridge does: the number of steps, each step's type, whether
the page cut the programme short, and `show(step, part)`, which goes through the template's own
`seek` and then draws the step `part` of the way through. Every name is feature-detected.

The declared way replaces the bridge page by page. A page whose template has
`window.QCCD_PLAYER` (it comes with the template's present mode, at a new page stamp) is driven
through that alone, and nothing is injected into it; a page built before it keeps the bridge.
`adapt(win)` in `battle.js` picks, and gives the rest of the page one shape for both:

```js
window.QCCD_PLAYER = {
  ready(),            // {ready, priced, steps}: the page has booted; every step has its time
  steps(),            // how many steps the page animates
  times(),            // microseconds per step, or null when the page cannot price
  types(),            // each step's instruction type
  show(step, part),   // a second entry of the transport funnel: the step, `part` of the way through
  halt(), busy(),     // the page's own playback: stop it; is it running
  at(),               // [step, part] as drawn
  title, truncated,
  whole               // microseconds of the whole run
};
```

The bridge goes when no page older than that stamp is left on the site.

## Present

**Present** gives the whole screen to the two machines, the shared clock, the strips and the VS,
for a talk. The mode is the Studio's own: `qccd/viz/js/present_host.js` is the half for a page
that frames design pages, and this page hands it the two frames and its one transport (Space,
the step keys, Home, End and the speed keys act on the shared clock; the view keys go to the
frame under the pointer). The build inlines that file when the tree has it; the button is shown
only then, and only when at least one of the two pages was built with the present mode. A page
built before it stays as it is beside the other. Presenting from the stacked view puts the two
next to each other and gives the stacked view back on leaving.

## Checked in a browser

`tests/test_battle.py` covers the declarations, the address check and the adoption by Goal 3.
The behaviour was checked by hand in headless Chrome on pages already live: both sides load in
view-only mode; the totals equal the pages' own; the faster side finishes first; pause, the
slider, Restart, speed, the event buttons, step by step, Swap and Change; a page with no price
falls back to step by step with the reason shown; a page that is not a Studio page is refused
with a reason; pages of two different page stamps against each other; a page cut short at 20,000 steps beside
a whole one (the whole run's time equals the page's own runtime); the stacked view and a narrow
window; the Goal 3 picker opens the chosen pair; the VS at the start, in the clash, mid-run, with
the left side winning, the right side winning, a draw, stacked, in a narrow window and with
reduced motion, and that its box overlaps no side, transport or clock in any of them; two pages
with `QCCD_PLAYER` (no bridge injected, the totals equal the pages' own, each page at the step
and part the clock put it); such a page beside an older one; Present with both frames in the
mode, the keys reaching the shared clock, and leaving.
