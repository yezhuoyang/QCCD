var DATA = __DATA__;
var METRICS = [
__METRICS__ {k:'T_jones', name:'Total running time — jones table', unit:'ms', better:'low', log:true},
 {k:'T_transport', name:'Total running time — transport table', unit:'ms', better:'low', log:true},
 {k:'p_eff_vs_threshold', name:'Error — p_eff / threshold', unit:'', better:'low', nd:3},
 {k:'dacs', name:'Resource — DACs', unit:'', better:'low', log:true, nd:0},
 {k:'select_bits_per_cycle', name:'Control — select bits per cycle', unit:'', better:'low', nd:0, opt:true},
 {k:'shim_charge_ms', name:'Control — shim charging, declared demux', unit:'ms', better:'low', log:true, opt:true},
 {k:'shim_charge_m16_ms', name:'Control — shim charging at 1:16', unit:'ms', better:'low', log:true, opt:true},
 {k:'area_mm2', name:'Resource — die area', unit:'mm²', better:'low'},
 {k:'pads_per_trap', name:'Resource — control electrodes per trap', unit:'', better:'high', nd:2},
 {k:'ions_per_instruction', name:'Parallelism — ions per transport instruction', unit:'', better:'high'},
 {k:'pairs_per_gate', name:'Parallelism — pairs per gate instruction', unit:'', better:'high'},
 {k:'batches', name:'Schedule — batches', unit:'', better:'low', nd:0},
 {k:'hops', name:'Schedule — rigid hops', unit:'', better:'low', nd:0},
 {k:'rotation_gap_pct', name:'Schedule — rotation above its lower bound', unit:'%', better:'low'},
 {k:'us_per_ion', name:'Transport — µs per ion moved', unit:'µs', better:'low', nd:2, log:true},
 {k:'diameter', name:'Graph — diameter (hops)', unit:'', better:'low', nd:0}
];
// the control measures (opt) are offered only on a board whose rows carry them
METRICS = METRICS.filter(function(m){ return !m.opt || DATA.some(function(d){ return d.numbers && typeof d.numbers[m.k] === 'number'; }); });
var FAMHEX = {'ring + docks':'#2a78d6','lattice':'#eb6834','torus':'#1baf7a','random graph':'#4a3aa7',__FAMILIES__'two loops':'#8a8985'};
var $ = function(id){ return document.getElementById(id); };
var ysel = $('ysel'), xsel = $('xsel'), logbox = $('log');
METRICS.forEach(function(m){ var o = document.createElement('option'); o.value = m.k; o.textContent = m.name; ysel.appendChild(o);
  var o2 = document.createElement('option'); o2.value = m.k; o2.textContent = m.name; xsel.appendChild(o2); });
var SEL = null, VIEW = 'chart';
function metric(k){ for (var i=0;i<METRICS.length;i++) if (METRICS[i].k===k) return METRICS[i]; return null; }
function val(d, k){ var v = d.numbers ? d.numbers[k] : null; return (typeof v === 'number' && isFinite(v)) ? v : null; }
function fmt(v, m){ if (v==null) return '–'; var nd = (m && m.nd!=null) ? m.nd : (Math.abs(v)>=100?0:1); return v.toLocaleString(undefined,{maximumFractionDigits:nd, minimumFractionDigits:nd}) + (m && m.unit ? ' '+m.unit : ''); }
function ranked(k){
  var m = metric(k), xs = DATA.filter(function(d){ return d.compiled && val(d,k)!=null; });
  xs.sort(function(a,b){ return m.better==='low' ? val(a,k)-val(b,k) : val(b,k)-val(a,k); });
  return xs;
}
function svgEl(n, attrs){ var e = document.createElementNS('http://www.w3.org/2000/svg', n); for (var a in attrs) e.setAttribute(a, attrs[a]); return e; }
function ticks(lo, hi, log){
  if (log){ var t=[], p=Math.pow(10, Math.floor(Math.log10(lo))); while (p<=hi*1.0001){ [1,2,5].forEach(function(f){ var v=p*f; if (v>=lo*0.999 && v<=hi*1.001) t.push(v); }); p*=10; } return t; }
  var span = hi-lo, step = Math.pow(10, Math.floor(Math.log10(span/5))); var err = span/5/step; step *= err>=5?5:err>=2?2:1;
  var t=[], v=Math.ceil(lo/step)*step; while (v<=hi+1e-9){ t.push(+v.toFixed(10)); v+=step; } return t;
}
function draw(){
  var yk = ysel.value, xk = xsel.value, ym = metric(yk), xm = xk==='rank' ? null : metric(xk);
  var rows = ranked(yk); if (xm) rows = rows.filter(function(d){ return val(d,xk)!=null; });
  var refused = DATA.filter(function(d){ return !d.compiled; });
  var missing = DATA.filter(function(d){ return d.compiled && rows.indexOf(d)<0; });
  var svg = $('svg'); while (svg.firstChild) svg.removeChild(svg.firstChild);
  var W=1224, H=560, L=78, R=refused.length?150:28, T=26, B=52, pw=W-L-R, ph=H-T-B;
  var useLog = logbox.checked;
  var yv = rows.map(function(d){ return val(d,yk); }), ylo=Math.min.apply(null,yv), yhi=Math.max.apply(null,yv);
  if (ylo===yhi){ if (ylo===0){ yhi=1; } else { ylo*=0.9; yhi*=1.1; } }
  if (useLog && ylo<=0) useLog=false;
  var ypad = useLog ? 1 : (yhi-ylo)*0.1;
  var y0 = useLog ? ylo/1.4 : (ylo-ypad < 0 && ylo>=0 ? 0 : ylo-ypad), y1 = useLog ? yhi*1.4 : yhi+ypad;
  var Y = function(v){ return useLog ? T + ph - (Math.log(v)-Math.log(y0))/(Math.log(y1)-Math.log(y0))*ph : T + ph - (v-y0)/(y1-y0)*ph; };
  var X;
  if (!xm){ X = function(d,i){ return L + 24 + (rows.length>1 ? i/(rows.length-1) : 0.5)*(pw-48); }; }
  else { var xv = rows.map(function(d){ return val(d,xk); }), xlo=Math.min.apply(null,xv), xhi=Math.max.apply(null,xv); if (xlo===xhi){ if (xlo===0){ xhi=1; } else { xlo*=0.9; xhi*=1.1; } }
    var xlog = useLog && xlo>0; var x0 = xlog? xlo/1.4 : xlo-(xhi-xlo)*0.1, x1 = xlog? xhi*1.4 : xhi+(xhi-xlo)*0.1;
    X = function(d){ var v=val(d,xk); return xlog ? L + (Math.log(v)-Math.log(x0))/(Math.log(x1)-Math.log(x0))*pw : L + (v-x0)/(x1-x0)*pw; };
    var xt = ticks(xlo, xhi, xlog), gx = svgEl('g',{class:'axis'});
    xt.forEach(function(v){ var o={}; o[xk]=v; var x = X({numbers:o}); if (x<L||x>L+pw) return;
      gx.appendChild(svgEl('line',{x1:x,x2:x,y1:T+ph,y2:T+ph+5})); var t=svgEl('text',{x:x,y:T+ph+18,'text-anchor':'middle'}); t.textContent=fmt(v,xm); gx.appendChild(t); });
    svg.appendChild(gx);
  }
  var g = svgEl('g',{class:'grid'}), ga = svgEl('g',{class:'axis'});
  ticks(ylo, yhi, useLog).forEach(function(v){ var y=Y(v); if (y<T||y>T+ph) return; g.appendChild(svgEl('line',{x1:L,x2:L+pw,y1:y,y2:y}));
    var t=svgEl('text',{x:L-8,y:y+4,'text-anchor':'end'}); t.textContent=fmt(v,ym); ga.appendChild(t); });
  svg.appendChild(g); svg.appendChild(ga);
  svg.appendChild(svgEl('line',{x1:L,x2:L+pw,y1:T+ph,y2:T+ph,stroke:'#cfceca'}));
  var yt = svgEl('text',{x:L,y:14,class:'axtitle'}); yt.textContent = ym.name + (ym.unit?' ('+ym.unit+')':'') + ' — ' + (ym.better==='low'?'lower is better':'higher is better'); svg.appendChild(yt);
  var xt2 = svgEl('text',{x:L+pw/2,y:H-8,class:'axtitle','text-anchor':'middle'}); xt2.textContent = xm ? xm.name + (xm.unit?' ('+xm.unit+')':'') : 'rank (best on the left)'; svg.appendChild(xt2);
  var best = rows[0];
  rows.forEach(function(d,i){
    var x = X(d,i), y = Y(val(d,yk)), col = FAMHEX[d.family]||'#8a8985';
    var gd = svgEl('g',{class:'dot'+(d.numbers.buildable?'':' hollow')+(SEL===d.key?' sel':''),'data-key':d.key,style:'color:'+col});
    gd.appendChild(svgEl('circle',{class:'halo',cx:x,cy:y,r:11}));
    gd.appendChild(svgEl('circle',{class:'mark',cx:x,cy:y,r:d.answer?7.5:5.5}));
    gd.appendChild(svgEl('circle',{class:'hit',cx:x,cy:y,r:16}));
    if (d.answer || d===best){ var lab = svgEl('text',{x:x, y:y-15, 'text-anchor':'middle', class:d.answer?'':'mut'}); lab.textContent = (d.answer?'recommended · ':'') + shortName(d); gd.appendChild(lab); }
    gd.addEventListener('mousemove', function(ev){ tip(ev, d, yk, xk); });
    gd.addEventListener('mouseleave', hideTip);
    gd.addEventListener('click', function(){ select(d.key); });
    svg.appendChild(gd);
  });
  if (refused.length){
    var cx = L+pw+34, t=svgEl('text',{x:cx-6,y:T+8,class:'axtitle'}); t.textContent='compiler refused'; svg.appendChild(t);
    svg.appendChild(svgEl('line',{x1:L+pw+16,x2:L+pw+16,y1:T,y2:T+ph,stroke:'#e6e5e1','stroke-dasharray':'3 4'}));
    refused.forEach(function(d,i){ var y = T+44+i*((ph-70)/Math.max(1,refused.length-1));
      var gc = svgEl('g',{class:'cross'+(SEL===d.key?' sel':''),'data-key':d.key});
      gc.appendChild(svgEl('line',{x1:cx-5,y1:y-5,x2:cx+5,y2:y+5})); gc.appendChild(svgEl('line',{x1:cx-5,y1:y+5,x2:cx+5,y2:y-5}));
      gc.appendChild(svgEl('circle',{cx:cx,cy:y,r:14,fill:'transparent'}));
      var lab = svgEl('text',{x:cx+12,y:y+4,style:'font-size:11.5px;fill:#52514e'}); lab.textContent = shortName(d); gc.appendChild(lab);
      gc.addEventListener('mousemove', function(ev){ tip(ev, d, yk, xk); }); gc.addEventListener('mouseleave', hideTip);
      gc.addEventListener('click', function(){ select(d.key); }); svg.appendChild(gc); });
  }
  $('count').textContent = rows.length + ' designs plotted' + (missing.length ? ' · ' + missing.length + (missing.length===1?' has':' have') + ' no value for this measure (see the table)' : '') + (refused.length ? ' · ' + refused.length + ' refused' : '');
  legend(); if (VIEW==='table') table();
}
function shortName(d){ return d.short || d.title; }
function legend(){ var el=$('legend'); el.innerHTML='';
  Object.keys(FAMHEX).forEach(function(f){ var s=document.createElement('span'); var sw=document.createElement('i'); sw.className='sw'; sw.style.background=FAMHEX[f]; s.appendChild(sw); s.appendChild(document.createTextNode(f)); el.appendChild(s); });
  var h=document.createElement('span'); var hs=document.createElement('i'); hs.className='sw hollow'; h.appendChild(hs); h.appendChild(document.createTextNode('hollow = not buildable in this technology')); el.appendChild(h);
  var x=document.createElement('span'); var xs=document.createElement('i'); xs.className='x'; x.appendChild(xs); x.appendChild(document.createTextNode('the compiler could not serve the device')); el.appendChild(x);
  var g=document.createElement('span'); var gs=document.createElement('i'); gs.className='sw'; gs.style.background='#8a8985'; g.appendChild(gs); g.appendChild(document.createTextNode('grey = a loop without docks, a line, rails, or two loops')); el.appendChild(g);
  var a=document.createElement('span'); a.textContent='larger dot = the recommended design'; el.appendChild(a); }
function tip(ev, d, yk, xk){ var t=$('tip'), ym=metric(yk), xm=xk==='rank'?null:metric(xk); t.innerHTML='';
  var b=document.createElement('b'); b.textContent=shortName(d); t.appendChild(b); t.appendChild(document.createElement('br'));
  if (d.compiled){ var v=document.createElement('b'); v.textContent=fmt(val(d,yk),ym); t.appendChild(v); t.appendChild(document.createTextNode(' '+(ym.name.split(' — ')[1]||ym.name)));
    if (xm){ t.appendChild(document.createElement('br')); t.appendChild(document.createTextNode(fmt(val(d,xk),xm)+' '+(xm.name.split(' — ')[1]||xm.name))); } }
  else t.appendChild(document.createTextNode(d.refusal||'refused'));
  t.appendChild(document.createElement('br')); var s=document.createElement('span'); s.style.color='#8a8985'; s.textContent=d.family+' · click for details'; t.appendChild(s);
  var w=$('chartwrap').getBoundingClientRect(); t.style.display='block'; t.style.left=(ev.clientX-w.left+14)+'px'; t.style.top=(ev.clientY-w.top+14)+'px'; }
function hideTip(){ $('tip').style.display='none'; }
function select(key){ SEL=key; draw(); detail(DATA.filter(function(d){return d.key===key;})[0]); pushState(); }
// "Download and reproduce": one zip with the row's circuit, machine, hardware program, noisy stim circuit and scripts
function zipLink(d, cls){ var z=document.createElement('a'); z.className=cls; z.href=d.zip; z.setAttribute('download', d.zipname||''); z.textContent='Download and reproduce';
  z.title='one zip: the input circuit, the machine, the hardware program, ' + (d.decoder ? 'the noisy stim circuit, ' : '') + 'and the scripts that reproduce this number'; return z; }
function row(k,v,cls){ var tr=document.createElement('tr'), a=document.createElement('td'), b=document.createElement('td'); a.textContent=k; if (cls) b.className=cls; b.textContent=v; tr.appendChild(a); tr.appendChild(b); return tr; }
function detail(d){ var el=$('detail'); el.className='detail'; el.innerHTML='';
  var left=document.createElement('div'), right=document.createElement('div');
  var h=document.createElement('h2'); h.textContent=d.title; left.appendChild(h);
  var f=document.createElement('div'); f.className='fam'; f.textContent=d.family + (d.compiled ? ' · '+d.instructions+' instructions' : ' · '+d.sites+' sites, '+d.junctions+' junctions, '+d.loops+' closed loops'); left.appendChild(f);
  var c=document.createElement('p'); c.textContent=d.claim; left.appendChild(c);
  if (d.refusal){ var rf=document.createElement('p'); rf.className='bad'; rf.textContent='Compiler: '+d.refusal; left.appendChild(rf); }
  var btns=document.createElement('div'); btns.className='btns';
  var a=document.createElement('a'); a.className='btn primary'; a.href=d.page; a.textContent=d.compiled?'Open in studio — step every instruction':'Open in studio — inspect the device'; btns.appendChild(a);
  if (d.gif){ var g=document.createElement('a'); g.className='btn'; g.href='../'+d.gif; g.textContent='animated clip'; btns.appendChild(g); }
  if (d.zip) btns.appendChild(zipLink(d, 'btn dl'));
  left.appendChild(btns);
  if (d.marks && d.marks.length){ var sh=document.createElement('div'); sh.style.cssText='font-size:12.5px;color:#52514e;margin-bottom:4px'; sh.textContent='Check each claim on its step:'; left.appendChild(sh);
    var ul=document.createElement('ul'); ul.className='steps'; d.marks.forEach(function(m){ var li=document.createElement('li'); li.setAttribute('data-kind',m.kind); var la=document.createElement('a'); la.href=d.page+'#step='+m.step; la.textContent='step '+m.step; li.appendChild(la); li.appendChild(document.createTextNode(m.label)); ul.appendChild(li); }); left.appendChild(ul); }
  if (d.compiled){ var tb=document.createElement('table'); var n=d.numbers;
    METRICS.forEach(function(m){ if (val(d,m.k)!=null) tb.appendChild(row(m.name.replace(' — ',': '), fmt(val(d,m.k),m))); });
    if (d.decoder) tb.appendChild(row('Logical error rate: decoder', d.decoder));
    // what the programme asks of the control hardware: the waveform census (qccd/cost/waveforms.py)
    if (n.waveforms_max!=null) tb.appendChild(row('Control: waveforms played at once', n.waveforms_max + ' (' + n.motions_max + ' motion' + (n.motions_max===1?'':'s') + (n.waveforms_max>n.motions_max?' + the hold':'') + ')'));
    if (n.dacs_census!=null) tb.appendChild(row('Control: DACs with the census', fmt(n.dacs_census,{nd:0})));
    if (n.select_rate_mbit_s) tb.appendChild(row('Control: select rate at the shortest cycle', fmt(n.select_rate_mbit_s,{nd:1,unit:'Mbit/s'})));
    if (n.demux_order!=null) tb.appendChild(row('Control: declared shim demultiplexer', '1:' + n.demux_order + ', ' + fmt(n.shim_charge_us_per_layer,{nd:0,unit:'µs'}) + ' a charge'));
    if (n.shim_charge_every_layer_ms!=null) tb.appendChild(row('Control: shim charging every gate layer (WISER), declared / 1:16', fmt(n.shim_charge_every_layer_ms,{nd:1,unit:'ms'}) + ' / ' + fmt(n.shim_charge_every_layer_m16_ms,{nd:1,unit:'ms'})));
    if (n.shim_dacs_m16!=null) tb.appendChild(row('Control: shim DACs at 1:16 (deck / WISE)', n.shim_dacs_m16 + ' / ' + n.shim_dacs_m16_wise));
    tb.appendChild(row('buildable', n.buildable ? 'yes' : (n.drc_clean ? 'DRC clean, but no control electrodes survive' : 'no'+(d.drc?' ('+d.drc+' design-rule violations)':'')), n.buildable?'ok':'bad'));
    tb.appendChild(row('rules', d.rules_failed.length ? d.rules_failed.join(' ')+' FAILED' : d.rules_passed+' passed', d.rules_failed.length?'bad':'ok'));
    tb.appendChild(row('R10: Lean checker + tableau', n.r10 === true ? 'passed' : n.r10 === false ? (n.r10_verdict ? n.r10_verdict.replace(/^-> R10 /, '') : 'FAILED') : 'not run', n.r10 === true ? 'ok' : n.r10 === false ? 'bad' : ''));
    // which engine wrote the programme, and whether each qubit keeps the circuit's order (check_cert)
    if (n.engine) tb.appendChild(row('compiler engine', n.engine));
    if (n.order_violations != null) tb.appendChild(row('gate order (each qubit, as the circuit writes it)', n.order_violations === 0 ? 'kept' : n.order_violations + ' operations out of order', n.order_violations === 0 ? 'ok' : 'bad'));
    right.appendChild(tb); }
  el.appendChild(left); el.appendChild(right); }
function table(){ var w=$('tablewrap'); w.innerHTML=''; var yk=ysel.value;
  var cols=[__COLUMNS__,'T_transport','p_eff_vs_threshold','dacs','select_bits_per_cycle','shim_charge_ms','shim_charge_m16_ms','area_mm2','pads_per_trap','ions_per_instruction','batches','hops'].map(metric).filter(Boolean);
  var t=document.createElement('table'); t.className='tbl'; var tr=document.createElement('tr');
  ['design','family','buildable'].concat(cols.map(function(m){ return m.name.split(' — ')[1]||m.name; })).forEach(function(h,i){ var th=document.createElement('th'); th.textContent=h; if (i>=3){ th.onclick=function(){ ysel.value=cols[i-3].k; draw(); }; th.title='rank by this'; if (cols[i-3].k===yk) th.style.color='#0b0b0b'; } tr.appendChild(th); });
  var zh=document.createElement('th'); zh.textContent='files'; zh.style.cursor='default'; tr.appendChild(zh); t.appendChild(tr);
  var rows = ranked(yk).concat(DATA.filter(function(d){ return d.compiled && val(d,yk)==null; }), DATA.filter(function(d){ return !d.compiled; }));
  rows.forEach(function(d){ var r=document.createElement('tr'); if (SEL===d.key) r.className='sel';
    [shortName(d), d.family, d.compiled ? (d.numbers.buildable?'yes':(d.numbers.drc_clean?'no wells':'no')) : 'refused'].concat(cols.map(function(m){ return fmt(val(d,m.k),m); })).forEach(function(v){ var td=document.createElement('td'); td.textContent=v; r.appendChild(td); });
    var zc=document.createElement('td'); if (d.zip){ var zl=zipLink(d, 'dl'); zl.onclick=function(ev){ ev.stopPropagation(); }; zc.appendChild(zl); } else zc.textContent='–'; r.appendChild(zc);
    r.onclick=function(){ select(d.key); }; t.appendChild(r); });
  w.appendChild(t); }
function setView(v){ VIEW=v; if (typeof pushState==='function') setTimeout(pushState,0); $('vchart').setAttribute('aria-pressed', v==='chart'); $('vtable').setAttribute('aria-pressed', v==='table'); $('chartwrap').hidden = v!=='chart'; $('legend').hidden = v!=='chart'; $('tablewrap').hidden = v!=='table'; if (v==='table') table(); }
ysel.onchange = function(){ var m=metric(ysel.value); logbox.checked=!!m.log; draw(); }; xsel.onchange=draw; logbox.onchange=draw;
$('vchart').onclick=function(){ setView('chart'); }; $('vtable').onclick=function(){ setView('table'); };
// a view is shareable: ?y=<measure>&x=<measure|rank>&log=0|1&sel=<key>
var Q = {}; try { location.search.replace(/^\?/,'').split('&').forEach(function(kv){ if(!kv) return; var i=kv.indexOf('='); Q[decodeURIComponent(kv.slice(0,i))]=decodeURIComponent(kv.slice(i+1)); }); } catch(e){}
ysel.value = metric(Q.y||'') ? Q.y : '__RANK_BY__'; xsel.value = (Q.x==='rank' || metric(Q.x||'')) ? Q.x : 'rank';
logbox.checked = Q.log!=null ? Q.log==='1' : !!metric(ysel.value).log; draw(); if (Q.view==='table') setView('table');
function pushState(){ try { var q='?y='+ysel.value+'&x='+xsel.value+'&log='+(logbox.checked?1:0)+(SEL?'&sel='+SEL:'')+(VIEW==='table'?'&view=table':''); history.replaceState(null,'',q); } catch(e){} }
[ysel,xsel,logbox].forEach(function(el){ el.addEventListener('change', pushState); });
var ans = DATA.filter(function(d){ return d.key===Q.sel; })[0] || DATA.filter(function(d){ return d.answer; })[0]; if (ans) select(ans.key);
