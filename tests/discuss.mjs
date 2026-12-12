// THE DISCUSS WALKTHROUGH (qccd/site/discuss.py, discuss.js, discuss_md.js over comments_api.py).
//
//   node tests/discuss.mjs <site dir> --policy anyone|members --figure <a.png>
//                          [--python <exe>] [--shots <dir>]
//
// The site directory is what tests/test_site_discuss.py builds: the Discuss page, the Studio
// page, a page that plays a design and two pages to cite.  With `anyone`, a visitor starts a
// discussion that holds an equation, a cited page, a figure, a design of the site and a design
// of their own, and it is read back; a reply that tries to carry markup stays text; the visitor
// edits and deletes what is theirs; an admin pins.  With `members`, a visitor reads and is
// asked to sign in before writing.  Real mouse clicks and real typing (browser_harness.mjs).
import path from 'path';
import { start, ADMIN } from './browser_harness.mjs';

const args = process.argv.slice(2);
const opt = (k) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const site = path.resolve(args[0] || 'site');
const POLICY = opt('--policy') || 'anyone';
const FIGURE = path.resolve(opt('--figure') || path.join(site, 'figure.png'));
const h = await start({ site, python: opt('--python') || undefined, serve: ['--discuss', POLICY], shots: opt('--shots') });
const { BASE, open, evaluate, until, press, type, step, shot, sleep, apiCall } = h;
const AUTOSAVE = 'qccd.studio.autosave';
const TITLE = 'Does the logical error rate hold on a ring?';
const J = JSON.stringify;

// the toolbar button with this label, of the editor inside `scope`
async function tool(label, scope = '') {
  const n = await evaluate(`(function(){ var bar = document.querySelector(${J(scope + ' .dq-bar')}); if(!bar) return 0;
    for (var i = 0; i < bar.children.length; i++) if (bar.children[i].textContent === ${J(label)}) return i + 1; return 0; })()`);
  if (!n) throw new Error('no toolbar button ' + label);
  await press(`${scope} .dq-bar > :nth-child(${n})`);
}
const text = (scope = '') => evaluate(`document.querySelector(${J(scope + ' .dq-ta')}).value`);
const toEnd = (scope = '') => evaluate(`(function(){ var t = document.querySelector(${J(scope + ' .dq-ta')}); t.focus(); t.setSelectionRange(t.value.length, t.value.length); })()`);
// the button, among those matching `sel`, that says `label`
async function button(sel, label) {
  const ok = await evaluate(`(function(){ var l = document.querySelectorAll(${J(sel)}); for (var i = 0; i < l.length; i++) { l[i].removeAttribute('data-probe'); }
    for (i = 0; i < l.length; i++) if (l[i].textContent.trim() === ${J(label)}) { l[i].setAttribute('data-probe', '1'); return true; } return false; })()`);
  if (!ok) throw new Error(`no ${label} among ${sel}`);
  await press(`${sel}[data-probe="1"]`);
}
const has = (sel, label) => evaluate(`Array.prototype.some.call(document.querySelectorAll(${J(sel)}), function(e){ return e.textContent.trim() === ${J(label)}; })`);
const thread = () => until("!!document.querySelector('.dq-post.dq-first')", 'the discussion');

async function anyone() {
  // the visitor has a design of their own in this browser's Studio: lesson B2's machine and programme
  await open(BASE + 'studio.html');
  await until('window.EDITOR && EDITOR.ready && EDITOR.ready()', 'the Studio', 30000);
  const mine = await evaluate(`(function(){ EDITOR.lessonLoad('B2'); var s = JSON.stringify(EDITOR.snapshot()); localStorage.setItem(${J(AUTOSAVE)}, s); return s; })()`);
  const design = JSON.parse(mine);
  step('the visitor has a design in their Studio', design.kind === 'qccd.studio' && design.edits.length > 0 && design.program.calls.length > 0,
       { edits: design.edits.length, calls: design.program.calls.length });

  await open(BASE + 'discuss/');
  await until("!!document.querySelector('.dq-empty')", 'the empty list');
  step('a visitor: the list is empty and offers a new discussion', await evaluate("!!document.querySelector('a.dq-new') && !!document.getElementById('qc-signin')"));
  await shot('01_empty');

  // ---- writing it
  await press('a.dq-new');
  await until("!!document.querySelector('.dq-form .dq-editor')", 'the editor');
  step('the new-discussion page has its own address', await evaluate("/[?&]new=/.test(location.search)"));
  await evaluate("(function(){ var s = document.querySelector('.dq-form select'); s.value = 'architecture'; s.dispatchEvent(new Event('change')); })()");
  await press('.dq-tin'); await type(TITLE);
  await press('.dq-field input[autocomplete="name"]'); await type('Vera Visitor');
  await press('.dq-ta'); await type('The logical error rate falls as ');
  await tool('∑ x²');                      // an equation in the line, its sample selected
  await toEnd(); await type(' with the distance.');
  await tool('∑ block');
  await until("document.querySelectorAll('.dq-preview .katex').length >= 2 && !document.querySelector('.dq-preview .dq-raw')", 'the equations in the preview', 15000);
  step('the toolbar wrote an equation and the preview drew it with KaTeX',
       /\$p_L = /.test(await text()) && /\$\$\n/.test(await text()) && await evaluate("!!document.querySelector('.dq-preview .katex-display') && !!document.querySelector('link[href*=\"static/katex/\"]')"));

  await toEnd(); await type('See ');
  await tool('Cite a page');
  await until("!!document.querySelector('.dq-dlg input[type=search]')", 'the page finder');
  await type('rules machine');
  await until("document.querySelectorAll('.dq-hit').length === 1", 'the one page that matches');
  await shot('02_cite');
  await button('.dq-hit .dq-btn', 'Cite');
  await until("!document.querySelector('.dq-dlg')", 'the dialog to close');
  step('Cite a page: the search found the page and wrote a link to it', (await text()).includes('[The rules of a QCCD machine](/rules/)'));
  await type(' for the rule.');

  await h.chooseFile('.dq-form .dq-editor > input[type=file]', FIGURE);
  await until("/\\]\\(\\/api\\/discuss\\/file\\/[0-9a-f]{20}\\)/.test(document.querySelector('.dq-ta').value)", 'the figure in the text', 15000);
  await until("(function(){ var i = document.querySelector('.dq-preview .dq-fig img'); return !!i && i.complete && i.naturalWidth > 0; })()", 'the figure in the preview', 15000);
  step('Figure: the image was uploaded and shows in the preview', /!\[figure\]\(/.test(await text()));

  await toEnd();
  await tool('Animation');
  await until("document.querySelectorAll('.dq-hit').length >= 1", 'the list of designs');
  step('Animation: the list holds the pages that play, and not the blank Design page',
       await evaluate("document.querySelectorAll('.dq-hit').length === 1 && /A ring that plays/.test(document.querySelector('.dq-hit').textContent)"));
  await button('.dq-hit .dq-btn', 'Add');
  step('Animation: a design of the site was added from the list of designs', (await text()).includes('{{studio: /examples/ring.html | A ring that plays}}'));

  await toEnd();
  await tool('My design');
  await until("!!document.querySelector('.dq-choice .dq-btn.dq-primary')", 'the design this browser holds');
  await shot('03_my_design');
  await button('.dq-choice .dq-btn', 'Use it');
  await until("/\\{\\{design: [0-9a-f]{20} \\| my design\\}\\}/.test(document.querySelector('.dq-ta').value)", 'the design in the text', 15000);
  step('My design: the design in this browser\'s Studio was uploaded', await evaluate("!document.querySelector('.dq-dlg')"));
  await until("document.querySelectorAll('.dq-preview .dq-embed').length === 2", 'both designs in the preview');
  await shot('04_written');
  step('a draft is kept as it is written', await evaluate("(localStorage.getItem('qccd.discuss.draft.new') || '').indexOf('{{design: ') > 0"));

  // ---- posting it
  await press('.dq-form button[type=submit]');
  await until("/[?&]d=\\d+/.test(location.search) && !!document.querySelector('.dq-post.dq-first')", 'the discussion', 15000);
  const id = await evaluate("parseInt(/[?&]d=(\\d+)/.exec(location.search)[1], 10)");
  step('posted: the discussion opens at its own address',
       await evaluate(`document.querySelector('h1.dq-h1').textContent === ${J(TITLE)} && document.title.indexOf(${J(TITLE)}) === 0`)
       && await evaluate("/Vera Visitor/.test(document.querySelector('.dq-post .dq-by').textContent) && /visitor/.test(document.querySelector('.dq-post .dq-by').textContent)")
       && await evaluate("localStorage.getItem('qccd.discuss.draft.new') === null"));

  // ---- reading it back
  await until("document.querySelectorAll('.dq-post.dq-first .katex').length >= 2 && !document.querySelector('.dq-post.dq-first .dq-raw')", 'the equations', 15000);
  step('read back: the equations are drawn, in the line and on their own',
       await evaluate("!!document.querySelector('.dq-post.dq-first p .katex') && !!document.querySelector('.dq-post.dq-first .dq-display .katex-display')"));
  step('the cited page is a link into the site',
       await evaluate("(function(){ var a = document.querySelector('.dq-post.dq-first a[href$=\"/rules/\"]'); return !!a && a.pathname === '/rules/' && a.host === location.host && a.textContent === 'The rules of a QCCD machine'; })()"));
  await until("(function(){ var i = document.querySelector('.dq-post.dq-first .dq-fig img'); return !!i && i.complete && i.naturalWidth === 240; })()", 'the figure', 15000);
  const figure = await evaluate("new URL(document.querySelector('.dq-post.dq-first .dq-fig img').src).pathname");
  const served = await apiCall('GET', figure);
  step('the figure is served by the site and shows', /^\/api\/discuss\/file\/[0-9a-f]{20}$/.test(figure) && served.status === 200
       && served.headers['content-type'] === 'image/png' && served.headers['x-content-type-options'] === 'nosniff', { headers: served.headers });
  step('nothing plays until the reader asks', await evaluate("document.querySelectorAll('.dq-post.dq-first .dq-embed').length === 2 && !document.querySelector('.dq-post iframe')"));
  await shot('05_posted');

  // the reader's own Studio holds something else by now; a design playing here must not replace it
  const theirs = J({ ...design, saved_at_frame: 3, note: 'the reader\'s own' });
  await evaluate(`localStorage.setItem(${J(AUTOSAVE)}, ${J(theirs)})`);

  await evaluate("Array.prototype.forEach.call(document.querySelectorAll('.dq-post.dq-first .dq-embed'), function(e, i){ e.setAttribute('data-n', String(i + 1)); })");
  await press('.dq-post.dq-first .dq-embed[data-n=\"1\"] .dq-play');
  await until("(function(){ var f = document.querySelector('.dq-post.dq-first .dq-embed[data-n=\"1\"] iframe'); try { return !!f && f.contentDocument.body.getAttribute('data-embed') === '1'; } catch(e) { return false; } })()", 'the page in embed mode', 40000);
  step('Play: the site\'s design plays in its frame, in embed mode',
       await evaluate("(function(){ var f = document.querySelector('.dq-post.dq-first .dq-embed[data-n=\"1\"] iframe'), d = f.contentDocument; return /\\/examples\\/ring\\.html$/.test(f.contentWindow.location.pathname) && getComputedStyle(d.getElementById('sitenav')).display === 'none' && f.getBoundingClientRect().height > 300; })()"));

  // a page of the site keeps its design in this browser as it changes: the reader's own is put back
  await evaluate("document.querySelector('.dq-post.dq-first .dq-embed[data-n=\"1\"] iframe').contentWindow.EDITOR.autosave()");
  await sleep(600);
  step('the reader\'s own unsaved design is still theirs', await evaluate(`localStorage.getItem(${J(AUTOSAVE)})`) === theirs);

  const second = '.dq-post.dq-first .dq-embed[data-n="2"]';
  await press(second + ' .dq-play');
  await until(`(function(){ var f = document.querySelector(${J(second + ' iframe')}); return !!f && f.style.visibility === 'visible'; })()`, 'the design in the Studio frame', 60000);
  const n = design.geom.length + design.edits.length, k = design.program.calls.length;
  const said = await evaluate(`document.querySelector(${J(second + ' .dq-esize')}).textContent`);
  step('Play: the visitor\'s own design opens in the Studio\'s frame as it was saved',
       said === `${n} machine statement${n === 1 ? '' : 's'}, ${k} programme step${k === 1 ? '' : 's'}` && n > 1
       && await evaluate(`!document.querySelector(${J(second + ' .dq-wait')})`), { said });
  // a stranger's design runs apart from the site: this page cannot reach into its frame, nor it into this page
  step('the Studio that opens a stranger\'s design is sandboxed',
       await evaluate(`(function(){ var f = document.querySelector(${J(second + ' iframe')}); var doc = 'none'; try { doc = f.contentDocument; } catch(e) { doc = null; }
         return f.getAttribute('sandbox') === 'allow-scripts' && doc === null && f.src.slice(-18) === '/studio.html#embed'; })()`)
       && await evaluate(`localStorage.getItem(${J(AUTOSAVE)})`) === theirs);
  await shot('06_playing');

  // ---- a reply that tries to carry markup
  const HOSTILE = '<script>window.PWNED=1</script> <img src=x onerror="window.PWNED=2"> [press](javascript:window.PWNED=3) '
    + '<iframe src="https://evil.example/"></iframe> ![far](https://evil.example/x.png) <a href="//evil.example" onclick="window.PWNED=4">x</a>';
  await press('.dq-reply .dq-ta'); await type(HOSTILE + '\n\n{{studio: https://evil.example/a.html | nope}}');
  step('the name a visitor gave is kept for the next post', await evaluate("document.querySelector('.dq-reply input[autocomplete=\"name\"]').value === 'Vera Visitor'"));
  await button('.dq-reply .dq-btn', 'Reply');
  await until("document.querySelectorAll('.dq-post[id^=\"reply-\"]').length === 1", 'the reply', 15000);
  const rid = await evaluate("document.querySelector('.dq-post[id^=\"reply-\"]').id");
  const R = '#' + rid;
  await sleep(400);
  step('a reply that carries markup is read as the text it is',
       await evaluate(`(function(){ var r = document.querySelector(${J(R)}); var bad = r.querySelectorAll('script, iframe, img, [onclick], [onerror], a[href^="javascript"], a[href^="//"]').length;
         var far = r.querySelector('a[href="https://evil.example/x.png"]');
         return window.PWNED === undefined && bad === 0 && r.textContent.indexOf('<script>window.PWNED=1</script>') >= 0 && !!far && far.rel.indexOf('noopener') >= 0
                && r.textContent.indexOf('{{studio: https://evil.example/a.html | nope}}') >= 0 && !r.querySelector('.dq-embed'); })()`));
  step('the count of replies is said', await evaluate("document.querySelector('.dq-rcount').textContent === '1 reply'"));

  // ---- what is theirs
  await button(R + ' .dq-act', 'Edit');
  await until(`!!document.querySelector(${J(R + ' .dq-ta')})`, 'the reply in its editor');
  await evaluate(`(function(){ var t = document.querySelector(${J(R + ' .dq-ta')}); t.focus(); t.select(); })()`);
  await type('Euler: $e^{i\\pi} + 1 = 0$, and a table:\n\n| trap | ions |\n|---|---:|\n| ring | 24 |');
  await button(R + ' .dq-actions .dq-btn', 'Save');
  await until(`!!document.querySelector(${J(R + ' .dq-edited')}) && !!document.querySelector(${J(R + ' .katex')})`, 'the edited reply', 15000);
  step('the visitor edits their reply, and it says so', await evaluate(`document.querySelectorAll(${J(R + ' table td')}).length === 2 && document.querySelector(${J(R)}).textContent.indexOf('PWNED') < 0`));

  const here = await evaluate('location.href');
  await open(here); await thread();
  step('after a reload the visitor still owns what they wrote', await has(R + ' .dq-act', 'Edit') && await has('.dq-post.dq-first .dq-act', 'Delete')
       && await has('.dq-admin-row .dq-act', 'Close to replies') && !(await has('.dq-admin-row .dq-act', 'Pin to the top')));

  // another visitor: the same page without the keys this browser holds
  const keys = await evaluate("(function(){ var k = localStorage.getItem('qccd.discuss.keys'); localStorage.removeItem('qccd.discuss.keys'); return k; })()");
  await open(here); await thread();
  const refused = await apiCall('POST', `/api/discuss/${id}/edit`, { body: 'not mine', key: 'a-guess' });
  const refusedDelete = await apiCall('DELETE', `/api/discuss/${id}`, { key: 'a-guess' });
  step('another visitor is offered no Edit or Delete', !(await has('.dq-post .dq-act', 'Edit')) && !(await has('.dq-post .dq-act', 'Delete'))
       && await has('.dq-post .dq-act', 'Quote') && refused.status === 403 && refusedDelete.status === 403, { edit: refused.status, del: refusedDelete.status });
  await button('.dq-post.dq-first .dq-act', 'Quote');
  step('Quote puts the post in the reply, quoted', (await text('.dq-reply')).indexOf('> The logical error rate falls as') === 0);
  await evaluate("(function(){ var t = document.querySelector('.dq-reply .dq-ta'); t.value = ''; t.dispatchEvent(new Event('input')); })()");

  // a second discussion, newer, so that a pin has something to lead
  const other = await apiCall('POST', '/api/discuss', { category: 'questions', title: 'How hot is a chain after a junction?', body: 'About $\\bar n$ after a corner.', name: 'Otto Other' });
  step('a second visitor starts a discussion of their own', other.status === 200 || other.status === 201, { status: other.status });

  // ---- the admin
  await h.signIn(ADMIN);
  await until("Array.prototype.some.call(document.querySelectorAll('.dq-admin-row .dq-act'), function(e){ return e.textContent === 'Pin to the top'; })", 'the admin\'s controls');
  step('signing in redraws the page as the admin\'s', await has('.dq-post .dq-act', 'Delete') && await evaluate("!document.querySelector('.dq-reply input[autocomplete=\"name\"]')"));
  await button('.dq-admin-row .dq-act', 'Pin to the top');
  await until("!!document.querySelector('.dq-crumbs .dq-pin')", 'the pinned mark');
  await press('.dq-backlink');
  await until("document.querySelectorAll('.dq-row').length === 2", 'the list');
  step('the admin pins the discussion and it leads the list',
       await evaluate(`(function(){ var r = document.querySelectorAll('.dq-row'); return r[0].querySelector('.dq-title').textContent === ${J(TITLE)} && !!r[0].querySelector('.dq-pin') && r[0].querySelector('.dq-n b').textContent === '1' && /Otto Other/.test(r[1].textContent); })()`));
  await shot('07_list');
  await h.signOut();
  await until("document.querySelectorAll('.dq-row').length === 2", 'the list, signed out');

  // ---- finding it
  await press('.dq-find input'); await type('logical error'); await h.key('Enter');
  await until("/[?&]q=logical/.test(location.search) && document.querySelectorAll('.dq-row').length === 1", 'the search');
  const byWord = await evaluate(`document.querySelector('.dq-row .dq-title').textContent === ${J(TITLE)}`);
  await button('.dq-chip', 'All');
  await until("document.querySelectorAll('.dq-row').length === 1 && /[?&]q=/.test(location.search)", 'All, with the words kept');
  await open(BASE + 'discuss/?category=architecture');
  await until("document.querySelectorAll('.dq-row').length === 1", 'the category');
  step('the list finds it by a word and by its category', byWord
       && await evaluate(`document.querySelector('.dq-row .dq-title').textContent === ${J(TITLE)} && document.querySelector('.dq-chip[aria-current="true"]').textContent.indexOf('Architecture') === 0`));
  await evaluate('history.back()');                    // the browser's Back is the page's Back
  await sleep(500);

  // ---- theirs to delete
  await evaluate(`localStorage.setItem('qccd.discuss.keys', ${J(keys)})`);
  await open(here); await thread();
  await evaluate('window.confirm = function(){ return true; }');
  await button('.dq-post.dq-first .dq-act', 'Delete');
  await until("!document.querySelector('.dq-post') && document.querySelectorAll('.dq-row').length === 1", 'the list without it', 15000);
  const gone = await apiCall('GET', `/api/discuss/${id}`);
  const fileGone = await apiCall('GET', figure);
  step('the visitor deletes their discussion', gone.status === 404 && await evaluate("/Otto Other/.test(document.querySelector('.dq-row').textContent)"), { status: gone.status, figure: fileGone.status });
}

async function members() {
  await open(BASE + 'discuss/?new=');
  await until("!!document.querySelector('.dq-gate')", 'the request to sign in');
  const refused = await apiCall('POST', '/api/discuss', { category: 'questions', title: 'May I write here?', body: 'A visitor asks.', name: 'Vera Visitor' });
  step('a visitor is asked to sign in before writing', await evaluate("!document.querySelector('.dq-editor') && /by invitation/.test(document.querySelector('.dq-gate').textContent)") && refused.status === 401, { status: refused.status });
  await shot('m1_gate');
  await press('.dq-gate .dq-btn');
  await until("!!document.getElementById('qc-auth')", 'the sign-in dialog, opened from the page');
  await evaluate("document.getElementById('qc-email').focus()"); await type(ADMIN.email);
  await evaluate("document.getElementById('qc-pass').focus()"); await type(ADMIN.password);
  await evaluate("document.getElementById('qc-submit').click()");
  await until("!!document.querySelector('.dq-form .dq-editor')", 'the editor, once signed in', 15000);
  step('signed in, the page is the editor and asks for no name', await evaluate("!document.querySelector('.dq-form input[autocomplete=\"name\"]')"));
  await press('.dq-tin'); await type('A rule for junction corners');
  await press('.dq-ta'); await type('Propose: a corner costs $2\\,\\bar n$ quanta.');
  await press('.dq-form button[type=submit]');
  await thread();
  step('a member starts a discussion under their own name',
       await evaluate(`/${ADMIN.name}/.test(document.querySelector('.dq-post .dq-by').textContent) && !/visitor/.test(document.querySelector('.dq-post .dq-by').textContent)`));
  const here = await evaluate('location.href');
  await h.signOut();
  await until("!!document.querySelector('.dq-reply .dq-gate')", 'the reply box asking to sign in');
  await until("!!document.querySelector('.dq-post.dq-first .katex')", 'the equation', 15000);
  step('a visitor reads the discussion a member started', await evaluate("document.querySelector('h1.dq-h1').textContent === 'A rule for junction corners' && !document.querySelector('.dq-post .dq-act')"));
  await shot('m2_read');
  await h.signIn(ADMIN);
  await until("!!document.querySelector('.dq-reply .dq-editor')", 'the reply editor');
  await press('.dq-reply .dq-ta'); await type('Agreed, with the heating rate of the rules page.');
  await button('.dq-reply .dq-btn', 'Reply');
  await until("document.querySelectorAll('.dq-post[id^=\"reply-\"]').length === 1", 'the reply', 15000);
  step('signed in, the member replies under their own name',
       await evaluate(`/${ADMIN.name}/.test(document.querySelector('.dq-post[id^="reply-"] .dq-by').textContent) && location.href === ${J(here)}`));
  await button('.dq-admin-row .dq-act', 'Close to replies');
  await until("!!document.querySelector('.dq-crumbs .dq-tag')", 'the closed mark');
  await h.signOut();
  await until("/closed to replies/.test((document.querySelector('.dq-reply') || {}).textContent || '')", 'the closed notice');
  step('a closed discussion says so and takes no reply', await evaluate("!document.querySelector('.dq-reply .dq-editor')"));
}

try { await (POLICY === 'members' ? members() : anyone()); }
catch (e) { step('story', false, { error: String(e.message || e), api: h.apiLog().slice(-1500) }); await shot('zz_failed'); }
await h.finish();
