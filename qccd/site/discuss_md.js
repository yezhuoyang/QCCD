// The Markdown a discussion is written in, parsed to a tree (qccd/site/discuss.py).
//
// A post is text somebody typed, and any visitor may be that somebody.  So this file never
// makes markup: `parse(text)` returns a TREE of plain objects, and the page builds every
// element from it itself (discuss.js, `render`), with `createElement` and `textContent`.
// Nothing a writer types is ever handed to the HTML parser, so nothing they type is markup.
// What remains to be decided here is the three places a post names an ADDRESS:
//
//   a link      http, https, mailto, a page of this site (`/rules/#R4`) or `#anchor`; anything
//               else (`javascript:`, `data:`, ...) stays the text it was typed as
//   a figure    a file of this site only: an upload (`/api/discuss/file/<id>`) or a site image.
//               A picture on another server would tell that server who reads the post, so it
//               is shown as a link instead
//   an embed    a page of this site, framed in the Studio's own embed mode, or an uploaded
//               design by its id
//
// The subset: headings, paragraphs (a line break is a line break), **bold**, *italic*,
// ~~struck~~, `code`, fenced code, > quotes, lists, tables, rules, links, figures, and
//
//   $x^2$   \(x^2\)          an equation in the line          {t:'math', tex}
//   $$ ... $$   \[ ... \]    an equation on its own line      {t:'math', tex, display:true}
//   {{studio: /board/five_qubit/ring.html | caption}}         a page of the site, playing
//   {{design: <file id> | caption}}                           a design saved from the Studio
//
// Blocks: h{level,c} p{c} code{lang,text} quote{c:blocks} ul/ol{items:[blocks],start}
//         hr table{head,align,rows} math{tex} figure{src,alt} studio{src,caption}
//         design{id,caption}
// Inline: a string, or b/i/s{c} code{text} math{tex} a{href,c} img{src,alt} br
(function (root) {
  'use strict';

  var MAX_DEPTH = 8;

  // ---------------------------------------------------------------- addresses

  // the browser drops these before it reads a scheme, so `java\tscript:` is `javascript:`
  function clean(u) { return String(u == null ? '' : u).replace(/[\u0000- \u007f-\u009f\u200b-\u200f\u2028\u2029\ufeff]/g, ''); }

  // a path of this site: one leading slash, nothing that climbs or changes host
  function sitePath(u) {
    return /^\/(?![\/\\])[^\\\s<>"'`]*$/.test(u) && u.indexOf('..') < 0 && !/^\/api\//i.test(u.replace(/^\/+/, '/')) ? u : null;
  }

  function safeHref(u) {
    u = clean(u);
    if (!u || u.length > 2000) return null;
    if (/^#[A-Za-z0-9_.:\-]*$/.test(u)) return u;
    if (/^https?:\/\/[^\/\\<>"'`]+/i.test(u) && !/[<>"'`\\]/.test(u)) return u;
    if (/^mailto:[^<>"'`\\]+@[^<>"'`\\]+$/i.test(u)) return u;
    if (/^\/api\/discuss\/file\/[0-9a-f]{20}$/.test(u)) return u;
    return sitePath(u);
  }

  var FILE_RX = /^\/api\/discuss\/file\/([0-9a-f]{20})$/;

  function safeImg(u) {
    u = clean(u);
    if (FILE_RX.test(u)) return u;
    var p = sitePath(u);
    return p && /\.(png|jpe?g|gif|webp|svg)$/i.test(p) ? p : null;
  }

  // a page of the site to frame: its path, and of its fragment only what a deep link is made of
  function safeEmbed(u) {
    u = clean(u);
    var at = u.indexOf('#'), path = at < 0 ? u : u.slice(0, at), frag = at < 0 ? '' : u.slice(at + 1);
    if (!/^\/[A-Za-z0-9._~\-\/]+$/.test(path) || !sitePath(path)) return null;
    if (!/(\.html|\/)$/.test(path)) return null;
    // not this page inside itself
    if (/^\/discuss(\/|$)/i.test(path)) return null;
    var keep = frag.split('&').filter(function (p) { return /^(step|id)=[A-Za-z0-9._\-]{1,40}$/.test(p); });
    return { path: path, frag: keep.join('&') };
  }

  // ---------------------------------------------------------------- inline

  // the punctuation a backslash may stand before, as itself
  var ESCAPABLE = '\\`*_{}[]()#+-.!|~$<>';

  function inline(src, depth) {
    var out = [], buf = '', i = 0, n = src.length;
    depth = depth || 0;
    function flush() { if (buf) { out.push(buf); buf = ''; } }
    function push(node) { flush(); out.push(node); }

    while (i < n) {
      var ch = src[i], rest, m, end;
      if (ch === '\\') {
        // \( ... \) and \[ ... \] are equations; before punctuation a backslash escapes it
        if (src[i + 1] === '(' || src[i + 1] === '[') {
          var close = src[i + 1] === '(' ? '\\)' : '\\]';
          end = src.indexOf(close, i + 2);
          if (end > i + 2) { push({ t: 'math', tex: src.slice(i + 2, end).trim(), display: src[i + 1] === '[' }); i = end + 2; continue; }
        }
        if (i + 1 < n && ESCAPABLE.indexOf(src[i + 1]) >= 0) { buf += src[i + 1]; i += 2; continue; }
        buf += ch; i++; continue;
      }
      if (ch === '\n') { push({ t: 'br' }); i++; continue; }
      if (ch === '`') {
        m = /^(`+)/.exec(src.slice(i));
        end = src.indexOf(m[1], i + m[1].length);
        while (end >= 0 && src[end + m[1].length] === '`') end = src.indexOf(m[1], end + m[1].length + 1);   // a longer run is not the closer
        if (end >= 0) { push({ t: 'code', text: src.slice(i + m[1].length, end).replace(/^ (.*) $/, '$1') }); i = end + m[1].length; continue; }
        buf += m[1]; i += m[1].length; continue;
      }
      if (ch === '$') {
        if (src[i + 1] === '$') {
          end = src.indexOf('$$', i + 2);
          if (end > i + 2) { push({ t: 'math', tex: src.slice(i + 2, end).trim(), display: true }); i = end + 2; continue; }
        } else if (i + 1 < n && !/\s/.test(src[i + 1])) {
          // $...$ on one line: the closer follows a non-space and is not followed by a digit,
          // so "it costs $5 and $10" stays a sentence
          end = i + 1;
          while ((end = src.indexOf('$', end)) >= 0) {
            if (src[end - 1] === '\\') { end++; continue; }
            break;
          }
          if (end > i + 1 && !/\s/.test(src[end - 1]) && !/[0-9]/.test(src[end + 1] || '') && src.slice(i + 1, end).indexOf('\n') < 0) {
            push({ t: 'math', tex: src.slice(i + 1, end) }); i = end + 1; continue;
          }
        }
        buf += ch; i++; continue;
      }
      if (ch === '!' && src[i + 1] === '[') {
        m = linkAt(src, i + 1);
        if (m) {
          var img = safeImg(m.href);
          if (img) push({ t: 'img', src: img, alt: m.text });
          else {
            // a picture that is not this site's is a link to it, never a request to its server
            var ext = safeHref(m.href);
            if (ext) push({ t: 'a', href: ext, c: [m.text || 'image'] }); else buf += src.slice(i, m.end);
          }
          i = m.end; continue;
        }
      }
      if (ch === '[' && depth < MAX_DEPTH) {
        m = linkAt(src, i);
        if (m) {
          var href = safeHref(m.href);
          if (href) push({ t: 'a', href: href, c: inline(m.text, depth + 1) });
          else buf += src.slice(i, m.end);                       // an address this page will not open: the text as typed
          i = m.end; continue;
        }
      }
      if ((ch === 'h' || ch === 'H') && (i === 0 || !/[A-Za-z0-9_\/]/.test(src[i - 1]))) {
        m = /^https?:\/\/[^\s<>"'`\\]+/i.exec(src.slice(i));
        if (m) {
          var url = m[0].replace(/[.,;:!?)\]]+$/, '');
          var ok = safeHref(url);
          if (ok) { push({ t: 'a', href: ok, c: [url] }); i += url.length; continue; }
        }
      }
      if ((ch === '*' || ch === '_' || ch === '~') && depth < MAX_DEPTH) {
        rest = src.slice(i);
        m = ch === '~' ? /^~~(?=\S)([\s\S]*?\S)~~/.exec(rest)
          : /^(\*\*|__)(?=\S)([\s\S]*?\S)\1/.exec(rest) || (ch === '*' ? ((i === 0 || !/[A-Za-z0-9]/.test(src[i - 1])) ? /^\*(?=\S)((?:[^*\n]|\*\*)*?[^\s*])\*(?!\*)/.exec(rest) : null)
            : (i === 0 || !/[A-Za-z0-9]/.test(src[i - 1])) ? /^_(?=\S)([^_\n]*?\S)_(?![A-Za-z0-9])/.exec(rest) : null);
        if (m) {
          var two = m[0].slice(0, 2) === '**' || m[0].slice(0, 2) === '__';
          push({ t: ch === '~' ? 's' : two ? 'b' : 'i', c: inline(ch === '~' ? m[1] : two ? m[2] : m[1], depth + 1) });
          i += m[0].length; continue;
        }
      }
      buf += ch; i++;
    }
    flush();
    return out;
  }

  // [text](address "title") starting at `i` (on the `[`): the bracket pairs are counted
  function linkAt(src, i) {
    var d = 0, j = i;
    for (; j < src.length; j++) {
      if (src[j] === '\\') { j++; continue; }
      if (src[j] === '[') d++;
      else if (src[j] === ']') { d--; if (d === 0) break; }
      else if (src[j] === '\n' && src[j + 1] === '\n') return null;
    }
    if (j >= src.length || src[j + 1] !== '(') return null;
    var k = j + 2, p = 1;
    for (; k < src.length; k++) {
      if (src[k] === '\\') { k++; continue; }
      if (src[k] === '(') p++;
      else if (src[k] === ')') { p--; if (p === 0) break; }
      else if (src[k] === '\n') return null;
    }
    if (k >= src.length) return null;
    var inner = src.slice(j + 2, k).trim().replace(/\s+"[^"]*"$/, '').replace(/^<(.*)>$/, '$1');
    return { text: src.slice(i + 1, j), href: inner, end: k + 1 };
  }

  // ---------------------------------------------------------------- blocks

  var RX = {
    fence: /^ {0,3}(`{3,}|~{3,})\s*([A-Za-z0-9_+\-.]*)\s*$/,
    heading: /^ {0,3}(#{1,4})\s+(.*?)\s*#*\s*$/,
    hr: /^ {0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/,
    quote: /^ {0,3}>\s?(.*)$/,
    item: /^( {0,3})([-*+]|\d{1,9}[.)])(\s+|$)(.*)$/,
    tableSep: /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/,
    embed: /^\s*\{\{\s*(studio|design)\s*:\s*([^|}]+?)\s*(?:\|\s*([^}]*?)\s*)?\}\}\s*$/,
    mathLine: /^\s*\$\$\s*(.*?)\s*\$\$\s*$/,
    figure: /^\s*!\[([^\]\n]*)\]\(([^)\n]+)\)\s*$/
  };

  function cells(line) {
    var s = line.trim().replace(/^\|/, '').replace(/\|$/, ''), out = [], cur = '';
    for (var i = 0; i < s.length; i++) {
      if (s[i] === '\\' && s[i + 1] === '|') { cur += '|'; i++; }
      else if (s[i] === '|') { out.push(cur.trim()); cur = ''; }
      else cur += s[i];
    }
    out.push(cur.trim());
    return out;
  }

  function blocks(lines, depth) {
    var out = [], i = 0, n = lines.length, m;
    function startsBlock(l) {
      return RX.fence.test(l) || RX.heading.test(l) || RX.hr.test(l) || RX.quote.test(l) || RX.item.test(l) ||
        RX.embed.test(l) || /^\s*\$\$/.test(l) || /^\s*\\\[\s*$/.test(l);
    }
    while (i < n) {
      var line = lines[i];
      if (!line.trim()) { i++; continue; }

      if ((m = RX.fence.exec(line))) {
        var mark = m[1], lang = m[2], body = [];
        i++;
        while (i < n && !(lines[i].trim().indexOf(mark) === 0 && /^\s*(`{3,}|~{3,})\s*$/.test(lines[i]))) body.push(lines[i++]);
        i++;
        out.push({ t: 'code', lang: lang.slice(0, 20), text: body.join('\n') });
        continue;
      }
      if ((m = RX.mathLine.exec(line)) && m[1]) { out.push({ t: 'math', tex: m[1] }); i++; continue; }
      if (/^\s*\$\$\s*$/.test(line) || /^\s*\\\[\s*$/.test(line)) {
        var closer = /^\s*\$\$/.test(line) ? /^\s*\$\$\s*$/ : /^\s*\\\]\s*$/, tex = [], j = i + 1;
        while (j < n && !closer.test(lines[j])) tex.push(lines[j++]);
        if (j < n) { out.push({ t: 'math', tex: tex.join('\n').trim() }); i = j + 1; continue; }
      }
      if ((m = RX.embed.exec(line))) {
        var cap = (m[3] || '').slice(0, 300);
        if (m[1] === 'studio') {
          var at = safeEmbed(m[2]);
          if (at) { out.push({ t: 'studio', src: at.path, frag: at.frag, caption: cap }); i++; continue; }
        } else {
          var id = /^(?:\/api\/discuss\/file\/)?([0-9a-f]{20})$/.exec(clean(m[2]));
          if (id) { out.push({ t: 'design', id: id[1], caption: cap }); i++; continue; }
        }
        // an embed this page will not make stays a paragraph of the text it was typed as
        out.push({ t: 'p', c: [line.trim()] }); i++; continue;
      }
      if ((m = RX.heading.exec(line))) { out.push({ t: 'h', level: m[1].length, c: inline(m[2]) }); i++; continue; }
      if (RX.hr.test(line)) { out.push({ t: 'hr' }); i++; continue; }

      if (RX.quote.test(line)) {
        var q = [];
        while (i < n && (m = RX.quote.exec(lines[i]))) { q.push(m[1]); i++; }
        out.push({ t: 'quote', c: depth < MAX_DEPTH ? blocks(q, depth + 1) : [{ t: 'p', c: [q.join('\n')] }] });
        continue;
      }

      if ((m = RX.item.exec(line))) {
        var ordered = /\d/.test(m[2]), items = [], start = ordered ? parseInt(m[2], 10) : 1;
        while (i < n && (m = RX.item.exec(lines[i])) && /\d/.test(m[2]) === ordered) {
          // an item is its first line and every line indented under it
          var indent = m[1].length + m[2].length + Math.min(m[3].length || 1, 4), part = [m[4]];
          i++;
          while (i < n) {
            var l = lines[i];
            if (!l.trim()) {
              // a blank line stays in the item only when what follows is still indented under it
              var k = i + 1;
              while (k < n && !lines[k].trim()) k++;
              if (k < n && /^ +/.test(lines[k]) && lines[k].search(/\S/) >= Math.min(indent, 2)) { part.push(''); i++; continue; }
              break;
            }
            var lead = l.search(/\S/);
            if (lead >= indent) { part.push(l.slice(indent)); i++; }
            else if (lead >= 2 && lead < indent) { part.push(l.slice(lead)); i++; }
            else if (!RX.item.test(l) && !startsBlock(l)) { part.push(l.trim()); i++; }   // a lazy continuation
            else break;
          }
          items.push(depth < MAX_DEPTH ? blocks(part, depth + 1) : [{ t: 'p', c: [part.join('\n')] }]);
          while (i < n && !lines[i].trim() && i + 1 < n && RX.item.test(lines[i + 1])) i++;
        }
        out.push({ t: ordered ? 'ol' : 'ul', start: start, items: items });
        continue;
      }

      if (line.indexOf('|') >= 0 && i + 1 < n && RX.tableSep.test(lines[i + 1]) && lines[i + 1].indexOf('-') >= 0) {
        var head = cells(line), seps = cells(lines[i + 1]);
        if (seps.length === head.length) {
          var align = seps.map(function (s) { return /^:.*:$/.test(s) ? 'center' : /:$/.test(s) ? 'right' : /^:/.test(s) ? 'left' : ''; });
          var rows = [];
          i += 2;
          while (i < n && lines[i].trim() && lines[i].indexOf('|') >= 0) {
            var r = cells(lines[i++]);
            while (r.length < head.length) r.push('');
            rows.push(r.slice(0, head.length).map(function (c) { return inline(c); }));
          }
          out.push({ t: 'table', head: head.map(function (c) { return inline(c); }), align: align, rows: rows });
          continue;
        }
      }

      // a figure standing alone is a figure with its caption; one in a sentence is an inline image
      if ((m = RX.figure.exec(line)) && (i + 1 >= n || !lines[i + 1].trim())) {
        var src = safeImg(m[2].trim().replace(/\s+"[^"]*"$/, ''));
        if (src) { out.push({ t: 'figure', src: src, alt: m[1].slice(0, 300) }); i++; continue; }
      }

      var para = [line.replace(/^\s+/, '')];
      i++;
      while (i < n && lines[i].trim() && !startsBlock(lines[i]) &&
             !(lines[i].indexOf('|') >= 0 && i + 1 < n && RX.tableSep.test(lines[i + 1]) && lines[i + 1].indexOf('-') >= 0)) {
        para.push(lines[i++].replace(/^\s+/, ''));
      }
      out.push({ t: 'p', c: inline(para.join('\n').replace(/\s+$/, '')) });
    }
    return out;
  }

  function parse(text) {
    text = String(text == null ? '' : text).replace(/\r\n?/g, '\n').replace(/\t/g, '    ').replace(/\u0000/g, '');
    return blocks(text.split('\n'), 0);
  }

  // the words of a post, without its marks: a list's excerpt, a search
  function plain(text, limit) {
    var out = [];
    (function walk(nodes) {
      for (var i = 0; i < nodes.length; i++) {
        var x = nodes[i];
        if (typeof x === 'string') out.push(x);
        else if (x.t === 'math') out.push('$' + x.tex + '$');
        else if (x.t === 'code') out.push(x.text);
        else if (x.t === 'br' || x.t === 'hr') out.push(' ');
        else if (x.t === 'studio' || x.t === 'design') out.push(x.caption ? '[' + x.caption + '] ' : '[design] ');
        else if (x.t === 'figure' || x.t === 'img') out.push(x.alt ? '[' + x.alt + '] ' : '[figure] ');
        else if (x.t === 'table') { walk(x.head.reduce(function (a, c) { return a.concat(c, [' ']); }, [])); x.rows.forEach(function (r) { r.forEach(function (c) { walk(c); out.push(' '); }); }); }
        else if (x.items) x.items.forEach(function (it) { walk(it); out.push(' '); });
        else if (x.c) { walk(x.c); if (x.t === 'p' || x.t === 'h' || x.t === 'quote') out.push(' '); }
      }
    })(parse(text));
    var s = out.join('').replace(/\s+/g, ' ').trim();
    return limit && s.length > limit ? s.slice(0, limit).replace(/\s+\S*$/, '') + '\u2026' : s;
  }

  var API = { parse: parse, inline: inline, plain: plain, safeHref: safeHref, safeImg: safeImg, safeEmbed: safeEmbed };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  root.QCCD_MD = API;
})(typeof globalThis !== 'undefined' ? globalThis : this);
