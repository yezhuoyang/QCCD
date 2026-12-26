# The Present mode

The machine alone on the whole screen, for a talk. Every design page has it (it is part of the
template, `qccd/viz/render.py` with `qccd/viz/js/present.js`), on the flat stage and on the 3-D
stage alike; the gadget town viewer has its own with the same keys (`qccd/gadget/web/app.js`).

## For whoever presents

Enter with the **Present** button in the stage bar, with `alt+Enter`, or by opening a page with
`#present` in its address (a link fills the window; `F` then takes the screen). Nothing can be
edited while presenting. `Esc` leaves and puts back the view, the panels, the speed and whether
the page could be edited.

| Key | What it does |
| --- | --- |
| `W A S D`, arrows | move across the machine; hold to keep moving, with shift three times as fast |
| `Q` `E` | turn the machine (in 3D: go round it) |
| `+` `−` | zoom |
| `0` | the whole machine, upright (in 3D: the corner view) |
| `1` `2` `3` | 3D: corner, top, front |
| space | play / pause |
| `.` `PgDn`, `,` `PgUp` | next / previous instruction (a presenter's clicker sends these) |
| `Home` `End` | first / last instruction |
| `[` `]` | slower / faster |
| `P` | the program: nothing, the instruction being executed, the whole Program column beside the machine |
| `T` | flat or 3D, on a machine built in layers |
| `L` | the names on the machine |
| `F` | full screen, or back into the window |
| `?` | every key, on a card |
| `B` | on the website: the debugger beside the machine |

Mouse: a drag turns the machine (flat: about the middle of the screen, and its names stay
upright), a right-drag moves it, the wheel zooms at the pointer. Moving the pointer brings a
bar with the transport (play, position, speed, Program, 3D, Keys, Full screen, Exit); it goes
away with the pointer.

In the gadget viewer the same keys apply, with `Enter` to go into the selected gadget, `U` to
go up a level, and `I` / `C` for the resting ions and the classical wires.

## For whoever works on the pages

**One mode, both stages.** `present.js` computes no position. It calls the stage that is on:

| verb | flat stage (`window.VIEW`) | 3-D stage (`STAGE3D`) |
| --- | --- | --- |
| move | `panBy` | `move` |
| turn | `turnBy` | `orbit` |
| zoom | `zoomAt` | `dolly` |

The flat turn is `TURN` in the template: every child of the `<svg>` is rotated about the
middle of the view box, text is counter-rotated in CSS, the canvas that paints ions on machines
of 4,000 ions and more turns the same way, and `EDITOR.toModel` / `toClient` read a pointer
through it. `TURN` is zero outside the mode, so a page that is not presented draws as before.

**One key table.** `KEYS` in `present.js` is the only reading of a key while presenting (the
page's one `keydown` listener hands over to `PRESENT.press`), and the key card is written from
the same rows. A held key acts in `PRESENT.step(ms)`, so a test holds a key for a known time
without a clock.

**State is attributes** on `<body>`: `data-present`, `data-present-prog` (`off`, `now`, `col`),
`data-present-bar`, `data-present-idle`, `data-present-framed`.

**For an agent** (`editor_api.json`): `EDITOR.present(on)`, `presentState()`,
`presentProgram(which)`, `viewMove(right, up)`, `viewTurn(degrees)`, `viewZoom(factor)`.

**An add-on beside the page** (the site's debugger) is put away with everything else. It asks
for a switch in the bar and a key with
`PRESENT.addon({id, keys, label, text, hint, doc, on(), set(on), present(on)})`, and shows
itself beside the machine when switched on (`qccd/site/debugpage.py`, `debug/inpage.css`).

## A page that frames design pages

A frame may present itself when its `<iframe>` has `allowfullscreen`; without it the page fills
its frame.

A page that drives several frames from one transport (two machines side by side) presents
them together with `qccd/viz/js/present_host.js`, which it inlines itself (the file is not part
of a design page or of its stamp):

```js
QCCD_PRESENT_HOST.enter({
  root: pair,                    // takes the screen: the frames, and what the host keeps
  frames: [frameA, frameB],      // same origin as the host
  program: 'off',
  verbs: { 'toggle-play': play, 'seek-next': next, 'seek-prev': prev,
           'seek-first': first, 'seek-last': last, 'faster': faster, 'slower': slower },
});
QCCD_PRESENT_HOST.leave();
```

Each frame is put in the mode as a framed page (`PRESENT.enter({framed: true})`: no bar and no
screen of its own). A held key goes to the frame under the pointer, or to all of them; the
verbs in `verbs` are the host's, so its clock stays the only transport; the rest (`P`, `T`,
`L`, `0`, `F`, `?`, `Esc`) the helper handles. A key pressed inside a frame arrives the same
way: the frame posts `{qccd: 'present', what: 'key', key, verb}` to its parent. The host's own
stylesheet says what it hides under `body[data-present="1"]`. A frame whose page was drawn
before the mode existed has no `window.PRESENT` and is skipped.

A host reads a framed page through `window.QCCD_PLAYER` (version `v: 1`): `ready()` →
`{ready, priced, steps, why}`, `steps()`, `times()` (microseconds per step, one array per
price, or null), `total()`, `show(step, part)` (the transport funnel's second entry, `showAt`),
`halt()`, `busy()`, `types()`, `at()`, `title`, `truncated`, `whole`.

## Tests

`tests/test_present_mode.py` (headless Chrome): entering and leaving give the page back; the
keys on both stages; the turn with upright text; the program three ways; the framed page, the
add-on, the player; two frames presented by a host.
