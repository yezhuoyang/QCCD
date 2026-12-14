// The Markdown of a discussion (qccd/site/discuss_md.js): what a post becomes, and above all
// what it cannot become.  The parser returns a tree; the page builds elements from the tree,
// so the only way a post reaches the page as an address is a node's `href` or `src`.  This
// walks every tree for exactly those and holds each to what the page may open.
//
//   node tests/discuss_md.mjs        exit 1 on any failed check; one line per failure
import { createRequire } from 'module';
import path from 'path';
import { fileURLToPath } from 'url';

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const MD = require(path.join(HERE, '..', 'qccd', 'site', 'discuss_md.js'));

let failed = 0, checks = 0;
const eq = (got, want, what) => {
  checks++;
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a !== b) { failed++; console.log(`FAIL ${what}\n   got  ${a}\n   want ${b}`); }
};
const ok = (cond, what) => { checks++; if (!cond) { failed++; console.log(`FAIL ${what}`); } };

// every node of a tree, depth first
function* nodes(tree) {
  for (const x of tree) {
    if (typeof x === 'string') continue;
    yield x;
    if (x.c) yield* nodes(x.c);
    if (x.items) for (const it of x.items) yield* nodes(it);
    if (x.head) for (const c of x.head) yield* nodes(c);
    if (x.rows) for (const r of x.rows) for (const c of r) yield* nodes(c);
  }
}
const addresses = (text) => [...nodes(MD.parse(text))].flatMap(x => [x.href, x.src].filter(Boolean));
const kinds = (text) => MD.parse(text).map(b => b.t);

// ---- the blocks ---------------------------------------------------------------------------
eq(kinds('# Title\n\nA paragraph.\n\n- one\n- two\n\n1. first\n2. second\n\n> quoted\n\n---\n\n```py\nx = 1\n```'),
   ['h', 'p', 'ul', 'ol', 'quote', 'hr', 'code'], 'the block kinds, in order');
eq(MD.parse('## Two\n#### Four\n##### five is a paragraph')[0], { t: 'h', level: 2, c: ['Two'] }, 'a heading');
eq(MD.parse('##### five')[0].t, 'p', 'five hashes are text');
eq(MD.parse('```tsir\nshuttle 3 a b\n**not bold**\n```')[0], { t: 'code', lang: 'tsir', text: 'shuttle 3 a b\n**not bold**' }, 'a fence keeps its text');
eq(MD.parse('line one\nline two')[0].c, ['line one', { t: 'br' }, 'line two'], 'a line break is a line break');
eq(MD.parse('- a\n  - b\n  - c\n- d')[0].items.map(it => it.map(b => b.t)), [['p', 'ul'], ['p']], 'a nested list');
eq(MD.parse('3. three\n4. four')[0].start, 3, 'an ordered list starts where it says');
eq(MD.parse('| a | b |\n|---|:-:|\n| 1 | 2 |\n| 3 |')[0],
   { t: 'table', head: [['a'], ['b']], align: ['', 'center'], rows: [[['1'], ['2']], [['3'], []]] }, 'a table');
eq(kinds('a | b\nno separator'), ['p'], 'a bar in a sentence is not a table');
eq(MD.parse('> a\n> > b')[0].c.map(b => b.t), ['p', 'quote'], 'a quote in a quote');

// ---- inline -------------------------------------------------------------------------------
eq(MD.inline('**bold** and *it* and ~~gone~~ and `co*de`'),
   [{ t: 'b', c: ['bold'] }, ' and ', { t: 'i', c: ['it'] }, ' and ', { t: 's', c: ['gone'] }, ' and ', { t: 'code', text: 'co*de' }], 'the marks');
eq(MD.inline('snake_case_name and 2*3*4'), ['snake_case_name and 2*3*4'], 'an underscore or a star inside words is text');
eq(MD.inline('\\*not\\* \\$5'), ['*not* $5'], 'a backslash escapes punctuation');
eq(MD.inline('see https://example.org/a_b?x=1, then'), ['see ', { t: 'a', href: 'https://example.org/a_b?x=1', c: ['https://example.org/a_b?x=1'] }, ', then'], 'a bare address is a link, without the comma');
eq(MD.inline('[the **rule**](/rules/#R4)'), [{ t: 'a', href: '/rules/#R4', c: ['the ', { t: 'b', c: ['rule'] }] }], 'a link to a page of the site');

// ---- equations ----------------------------------------------------------------------------
eq(MD.inline('heat $\\bar n = 3.4$ per pass'), ['heat ', { t: 'math', tex: '\\bar n = 3.4' }, ' per pass'], 'an equation in a line');
eq(MD.inline('it costs $5 and $10'), ['it costs $5 and $10'], 'prices are not an equation');
eq(MD.inline('\\(a_b\\) and \\[c\\]'), [{ t: 'math', tex: 'a_b', display: false }, ' and ', { t: 'math', tex: 'c', display: true }], 'the TeX delimiters');
eq(MD.parse('$$\nE = mc^2\n$$'), [{ t: 'math', tex: 'E = mc^2' }], 'an equation on its own lines');
eq(MD.parse('$$ p_L = A (p/p_{th})^{(d+1)/2} $$'), [{ t: 'math', tex: 'p_L = A (p/p_{th})^{(d+1)/2}' }], 'an equation on one line');
eq(MD.parse('\\[\nx\n\\]'), [{ t: 'math', tex: 'x' }], 'a bracketed equation');
eq(MD.inline('$a_1$ and $b*c*d$'), [{ t: 'math', tex: 'a_1' }, ' and ', { t: 'math', tex: 'b*c*d' }], 'an equation keeps its stars and underscores');
eq(MD.inline('`$x$`'), [{ t: 'code', text: '$x$' }], 'code is not an equation');

// ---- figures and embeds -------------------------------------------------------------------
const FILE = '/api/discuss/file/' + '0123456789abcdef0123';
eq(MD.parse(`![the floorplan](${FILE})`), [{ t: 'figure', src: FILE, alt: 'the floorplan' }], 'an uploaded figure, standing alone');
eq(MD.parse(`see ![x](${FILE}) here`)[0].c[1], { t: 'img', src: FILE, alt: 'x' }, 'a figure in a sentence');
eq(MD.parse('![a](/board/five_qubit/ring.png)')[0].t, 'figure', 'an image of this site');
eq(MD.parse('![track](https://tracker.example/pixel.png)')[0].c, [{ t: 'a', href: 'https://tracker.example/pixel.png', c: ['track'] }],
   "a picture on another server is a link: no request goes there when the post is read");
eq(MD.parse('{{studio: /board/five_qubit/ring24_8_j.html#step=12&x=1 | A ring with docks}}'),
   [{ t: 'studio', src: '/board/five_qubit/ring24_8_j.html', frag: 'step=12', caption: 'A ring with docks' }], 'a page of the site, playing');
eq(MD.parse('{{design: 0123456789abcdef0123}}'), [{ t: 'design', id: '0123456789abcdef0123', caption: '' }], 'a design by its id');
eq(MD.parse(`{{design: ${FILE} | mine}}`)[0], { t: 'design', id: '0123456789abcdef0123', caption: 'mine' }, 'a design by its address');
for (const bad of ['{{studio: https://evil.example/x.html}}', '{{studio: //evil.example/x.html}}', '{{studio: /api/me}}',
                   '{{studio: /a/../../etc/passwd.html}}', '{{studio: javascript:alert(1)}}', '{{studio: /x.html?next=//evil}}',
                   '{{design: ../../x}}', '{{design: 0123}}', '{{studio: /board/x.json}}', '{{studio: /discuss/}}',
                   '{{studio: /discuss/index.html}}']) {
  eq(MD.parse(bad).map(b => b.t), ['p'], `not embedded: ${bad}`);
  eq(addresses(bad), [], `and it names no address: ${bad}`);
}

// ---- what a post cannot become ------------------------------------------------------------
// markup is text
const raw = '<script>alert(1)</script><img src=x onerror=alert(1)><iframe src="//evil"></iframe>';
eq(MD.parse(raw), [{ t: 'p', c: [raw] }], 'markup is the text it was typed as');
eq(MD.parse('<b>hi</b>\n\n<style>*{display:none}</style>').map(b => b.t), ['p', 'p'], 'so is a style sheet');

// an address is one the page may open, or it is text
const SAFE = /^(https?:\/\/[^\s<>"'`\\]+|mailto:[^\s<>"'`\\]+|#[A-Za-z0-9_.:\-]*|\/(?![\/\\])[^\s<>"'`\\]*)$/i;
const evil = [
  'javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'java\tscript:alert(1)', ' javascript:alert(1)', 'java\nscript:alert(1)',
  '\u0001javascript:alert(1)', 'javascript\u200b:alert(1)', 'vbscript:msgbox(1)', 'data:text/html,<script>alert(1)</script>',
  'data:image/svg+xml;base64,PHN2Zz4=', '//evil.example/x', '/\\evil.example/x', '\\\\evil.example\\x', 'file:///etc/passwd',
  'blob:https://x/y', 'ftp://x/y', 'about:blank', 'http://a"onmouseover="alert(1)', "https://a'onclick='x", 'https://a`b',
  '/x"onerror="alert(1)', 'javascript&colon;alert(1)', 'java&#x73;cript:alert(1)', '/api/logout', '/api/admin/people',
  'http://', 'https:alert(1)', 'mailto:x', 'x-app://open',
];
for (const u of evil) {
  for (const text of [`[click](${u})`, `![pic](${u})`, `![pic](${u})\n`, `<${u}>`, `[a]( ${u} "t")`, `[![x](${u})](${u})`, `> [q](${u})`, `- [l](${u})`, `| [t](${u}) |\n|---|`]) {
    for (const a of addresses(text)) {
      ok(SAFE.test(a) && !/^\/api\/(?!discuss\/file\/[0-9a-f]{20}$)/.test(a) && !/^\/\//.test(a), `an unsafe address got through: ${JSON.stringify(text)} -> ${JSON.stringify(a)}`);
    }
  }
  eq(MD.safeHref(u), null, `safeHref refuses ${JSON.stringify(u)}`);
  eq(MD.safeImg(u), null, `safeImg refuses ${JSON.stringify(u)}`);
}
for (const good of ['https://arxiv.org/abs/2101.11390', 'http://example.org/a?b=c#d', 'mailto:a@b.org', '/rules/#R4', '/discuss/?d=3', '#top', FILE])
  eq(MD.safeHref(good), good, `safeHref keeps ${good}`);
eq(MD.safeImg('/x/y.png'), '/x/y.png', 'a site image');
eq(MD.safeImg('/x/y.html'), null, 'a page is not an image');
eq(MD.safeImg('https://example.org/y.png'), null, 'an image elsewhere is not shown');

// a post built to exhaust the parser comes back, and quickly
const t0 = Date.now();
for (const bomb of ['>'.repeat(5000) + ' x', '- '.repeat(3000) + 'x', '['.repeat(5000), '*'.repeat(5000) + 'x', '$'.repeat(5001),
                    '[a]('.repeat(2000), '`'.repeat(4001), ('- a\n' + ' '.repeat(40)).repeat(400), '\\('.repeat(3000), '**a '.repeat(3000),
                    '|'.repeat(3000) + '\n' + '|-'.repeat(1500), '![a]('.repeat(2000), '_a_ '.repeat(4000), '{{studio: '.repeat(2000)]) {
  let threw = null;
  try { MD.parse(bomb); MD.plain(bomb, 200); } catch (e) { threw = e; }
  ok(!threw, `the parser threw on a ${bomb.length}-character post: ${threw && threw.message}`);
}
ok(Date.now() - t0 < 6000, `the hostile posts took ${Date.now() - t0} ms`);

// ---- the words of a post ------------------------------------------------------------------
eq(MD.plain('# Title\n\nSome **bold** text with $x^2$ and a [link](/rules/).\n\n{{design: 0123456789abcdef0123 | my ring}}'),
   'Title Some bold text with $x^2$ and a link. [my ring]', 'the words of a post');
eq(MD.plain('one two three four five', 12), 'one two\u2026', 'cut at a word');
eq(MD.parse(null), [], 'nothing is nothing');
eq(MD.parse('a\r\nb\rc')[0].c.filter(x => typeof x === 'string'), ['a', 'b', 'c'], 'any line ending');

console.log(JSON.stringify({ checks, failed }));
process.exit(failed ? 1 : 0);
