// The Agent button, on every page.  It opens THIS page from the person's own computer (the
// workspace's website, qccd/workspace/mirror.py, on its well-known port 47100), where a chat
// reaches their local agent.  It is a plain link: this site never connects to their computer.  A
// page with its own agent panel (studio.html, cowork.py) keeps that one.
(function(){
  if(window.self !== window.top) return;                  // an example embedded in another page
  if(/(^|[#&])embed(&|$)/.test(location.hash)) return;
  var PORT = 47100;                                        // qccd/workspace/mirror.py WEB_PORT
  var PANEL = '<button class="qa-x" type="button" aria-label="close">&times;</button>'
    + '<h2>Ask your own agent about this page</h2>'
    + '<p>An AI agent on your computer (Codex, Claude Code or Cursor) works on this site the way you do, while '
    + 'you watch its cursor. Ask about the page, and it points at the answer, steps the examples and '
    + 'takes you to other pages. It can walk you through the lessons, review a page for mistakes and, '
    + 'if you ask, comment under your name, marked as your agent\'s. It can also change your own '
    + 'design and run programs on it.</p>'
    + '<p><a class="qa-go" data-go="page" target="_blank" rel="noopener">Open this page with my agent</a>'
    + '<a class="qa-go alt" data-go="studio" target="_blank" rel="noopener">Open my Studio</a></p>'
    + '<p class="qa-small">This opens the same page from your own computer (127.0.0.1), with a chat to '
    + 'your agent. It works while your workspace is running. This website does not connect to your '
    + 'computer: the button is only a link.</p>'
    + '<h3>Not running, or not set up yet?</h3>'
    + '<p>If the page does not open, start your workspace: in its folder, run <code>qccd web</code>. That '
    + 'also connects this browser to it. The first time, set up once:</p>'
    + '<pre>__CLONE__\npython -m venv .venv\n'
    + '.venv\\Scripts\\activate\npip install -e ".[agent]"\nqccd toolchain install\ncd ..\n'
    + 'qccd init "My QCCD designs"\ncd "My QCCD designs"\nqccd agent install --client codex\nqccd web</pre>'
    + '<p class="qa-small"><b>Yours to name, anything you like:</b> the workspace folder ("My QCCD designs" is '
    + 'only an example; <code>qccd init</code> with no name makes the folder you are in the workspace; rename '
    + 'or move it later while <code>qccd stop</code>ped) and every design you make (in the Studio&rsquo;s '
    + 'design menu, or ask the agent). One workspace holds any number of designs for every leaderboard. '
    + '<b>Type as shown:</b> everything else. Use <code>--client claude</code> if you have Claude Code, or '
    + '<code>--client cursor</code> if you use Cursor.</p>'
    + '<p class="qa-small">On macOS or Linux, make the environment with <code>python3.13 -m venv .venv</code> '
    + '(QCCD needs Python 3.10 or newer, and a Mac&rsquo;s own <code>python3</code> is 3.9: '
    + '<code>brew install python@3.13</code>) and activate it with <code>source .venv/bin/activate</code>. '
    + 'With Cursor, the chat runs Cursor&rsquo;s command-line agent, which the editor does not include: install '
    + 'it and sign in once with <code>curl https://cursor.com/install -fsS | bash</code> and '
    + '<code>~/.local/bin/cursor-agent login</code> (on Windows: <code>irm "https://cursor.com/install?win32=true" '
    + '| iex</code>, then <code>cursor-agent login</code>). Codex, Claude Code or Cursor, whichever you set up, '
    + 'starts by itself when you send your first message (switch '
    + 'under &hellip; in the chat). After an update (<code>git pull</code>), run <code>qccd stop</code>, '
    + 'then <code>qccd web</code> again. '
    + '<a href="__WORKSPACE_DOC__">How it works</a></p>';
  function start(){
    var nav = document.getElementById('sitenav');
    if(!nav || document.getElementById('qa-btn')) return;   // this page has its own agent panel
    var brand = nav.querySelector('.sn-brand'), root;
    try { root = new URL(brand ? brand.getAttribute('href') : '/', location.href); } catch(e){ return; }
    // this page, relative to the site's root; the query string stays here (an ?invite= token must not travel)
    var rel = location.pathname.indexOf(root.pathname) === 0 ? location.pathname.slice(root.pathname.length)
                                                              : location.pathname.replace(/^\//, '');
    var local = 'http://127.0.0.1:' + PORT;
    var btn = document.createElement('button');
    btn.id = 'qa-btn'; btn.type = 'button'; btn.setAttribute('aria-expanded', 'false');
    btn.title = 'Ask your own AI agent (Codex, Claude Code or Cursor) about this page';
    btn.innerHTML = '<i></i>Agent';
    nav.insertBefore(btn, nav.querySelector('.sn-sp'));
    var panel = document.createElement('div');
    panel.id = 'qa-panel'; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Ask your own agent');
    panel.setAttribute('data-open', '0');
    panel.innerHTML = PANEL;
    panel.querySelector('[data-go="page"]').href = local + '/web/' + rel + location.hash;
    panel.querySelector('[data-go="studio"]').href = local + '/studio';
    document.body.appendChild(panel);
    function open(v){ panel.setAttribute('data-open', v ? '1' : '0'); btn.setAttribute('aria-expanded', v ? 'true' : 'false'); }
    btn.addEventListener('click', function(){ open(panel.getAttribute('data-open') !== '1'); });
    panel.querySelector('.qa-x').addEventListener('click', function(){ open(false); });
    document.addEventListener('keydown', function(e){ if(e.key === 'Escape') open(false); });
    window.addEventListener('hashchange', function(){ panel.querySelector('[data-go="page"]').href = local + '/web/' + rel + location.hash; });
    if(/(^|[?&])agent(=|&|$)/.test(location.search.slice(1))) open(true);
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
