"""The page inside the welcome window (app/onboarding.py): one step at a time, drawn from the state the window pushes with render(state).

It looks like the rest of Cornet (page_style: paper and ink, Geist, the person's own dot colour) and reaches nothing outside: no addresses,
no storage. Buttons post {do: ...} to the window through the `cornet` message handler.
"""

from __future__ import annotations

import json

from cornet.app.pages import page_style
from cornet.app.pages.artifact import scene_source, three_source

CSS = """
html,body{height:100%;overflow:hidden;user-select:none;-webkit-user-select:none;cursor:default}
:root{--dot:__DOT__;--ok:#1e9e50;--serif:'Geist Serif',Georgia,serif}
@media (prefers-color-scheme:dark){:root{--ok:#4de680}}
body{display:flex;flex-direction:column;padding:12px 40px 28px}
#stage{position:relative;height:236px;flex:none;border-radius:var(--r-lg);background:linear-gradient(#2b2d58,#3d3365);border:1px solid var(--hairline);overflow:hidden}
@media (prefers-color-scheme:dark){#stage{background:linear-gradient(#161830,#231e3e)}}
#stage canvas{position:absolute;inset:0;width:100%;height:100%;display:block}
#toggle{position:absolute;z-index:1;right:14px;bottom:14px;display:flex;align-items:center;gap:10px;padding:6px 8px 6px 14px;border-radius:999px;background:var(--bg);
border:1px solid var(--hairline);font-size:13px;color:var(--ink);opacity:0;transition:opacity .3s}
[data-perm=yes] #toggle{opacity:1}
#toggle i{width:34px;height:20px;border-radius:999px;background:var(--hairline);position:relative;transition:background .3s}
#toggle i::after{content:"";position:absolute;left:2px;top:2px;width:16px;height:16px;border-radius:50%;background:#fff;box-shadow:0 1px 2px rgb(0 0 0/.3);transition:transform .3s var(--ease)}
.ok #toggle i{background:var(--ok)}.ok #toggle i::after{transform:translateX(14px)}
#stage.none{display:none}
#choice{display:none;flex:1;min-height:0;overflow:auto;margin-top:12px;grid-template-columns:1fr 1fr;gap:12px;align-items:start}
#choice.on{display:grid}
#choice .card{padding:12px 14px;box-shadow:none;display:flex;flex-direction:column;gap:6px;user-select:text;-webkit-user-select:text}
#choice h2{font:600 15px Geist,sans-serif;margin:0}
#choice p{font-size:12px;line-height:1.45;margin:0;max-width:none}
#choice .fit{color:var(--muted)}
#t-fine{display:none;flex:none;margin:10px 0 0;font-size:11px;line-height:1.4;color:var(--muted);max-width:none;user-select:text;-webkit-user-select:text}
#choice .wide{grid-column:1/-1}
#choice .card.using{border-color:var(--ok);box-shadow:0 0 0 1px var(--ok)}
#choice select{width:100%;font:inherit;font-size:12.5px;color:var(--ink);background:var(--bg);border:1px solid var(--hairline);border-radius:9px;padding:6px 8px}
#choice .mnote{font-size:11px;line-height:1.35;color:var(--muted)}
#choice .link{font-size:12px}
[hidden]{display:none!important}
#choice .row{display:flex;align-items:center;gap:14px}#choice .row button{flex:none;min-width:200px;padding:0 18px}#choice .row .cstatus{flex:1}
.thinking #body{display:none}
.thinking main{padding-top:8px}
.thinking h1{font-size:28px;margin-bottom:8px}
.thinking #choice .cstatus:empty{display:none}
.thinking .eyebrow{margin-bottom:4px}
.thinking #choice{margin-top:0;gap:10px}
.thinking #choice .card{padding:10px 12px;gap:5px}
.thinking #choice p{font-size:11.5px;line-height:1.4}
.thinking #choice h2{font-size:14px}
.thinking #t-fine{margin-top:8px}
#choice a,#t-other a{cursor:pointer}
#t-other{display:none;flex:none;margin:6px 0 0;font-size:12px;max-width:none}
#choice input{user-select:text;-webkit-user-select:text;cursor:text;width:100%}
#choice button{justify-content:center;min-height:34px}
.cstatus{font-size:12.5px;color:var(--muted);display:flex;align-items:center;gap:8px;min-height:18px}
.cstatus.wait::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--dot);animation:pulse 1.2s ease-in-out infinite;flex:none}
.cstatus.ok{color:var(--ok);font-weight:500}
main{flex:1;min-height:0;display:flex;flex-direction:column;padding-top:22px;transition:opacity .2s,transform .26s var(--ease)}
main.out{opacity:0;transform:translateX(-12px)}main.in{opacity:0;transform:translateX(12px)}
.eyebrow{font:500 12px Geist,sans-serif;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-bottom:8px}
h1{font:400 34px/1.12 var(--serif);letter-spacing:-.02em;color:var(--ink);margin:0 0 10px}
#body{font-size:15px;line-height:1.55;max-width:46ch;margin:0}
#fine{margin-top:14px;flex:1;min-height:0;overflow:auto;font-size:12.5px;line-height:1.5;color:var(--muted);padding:12px 14px;border:1px solid var(--hairline);border-radius:var(--r-md);
user-select:text;-webkit-user-select:text;cursor:text}#fine p{margin:0 0 8px;max-width:none}#fine p:last-child{margin:0}
#fine a{cursor:pointer}
#status:empty{display:none}
#status{margin-top:14px;font-size:13px;color:var(--muted);display:flex;align-items:center;gap:8px;min-height:20px}
#status.wait::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--dot);animation:pulse 1.2s ease-in-out infinite}
#status.ok{color:var(--ok);font-weight:500}
@keyframes pulse{50%{opacity:.25;transform:scale(.7)}}
footer{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;flex:none;padding-top:14px}
#dots{display:flex;gap:7px;align-items:center}
#dots b{width:7px;height:7px;border-radius:999px;background:var(--hairline);transition:all .35s var(--ease)}
#dots b.done{background:color-mix(in srgb,var(--ink) 35%,transparent)}
#dots b.now{width:18px;background:var(--dot)}
#secondary{justify-self:start;border:0;background:none;color:var(--muted);padding:0 4px;min-height:40px}
#secondary:hover{color:var(--ink)}
#primary{justify-self:end;min-height:40px;padding:0 20px;border-radius:var(--r-md);font-size:14px}
button[hidden]{display:none}
"""

HTML = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:; img-src data:">
<style>__CSS__</style></head><body>
<div id="stage">
<div id="toggle"><span id="appname">Cornet</span><i></i></div>
</div>
<main id="main">
<div class="eyebrow" id="eyebrow"></div>
<h1 id="title"></h1>
<p id="body"></p>
<div id="choice">
<div class="card wide" id="c-card"><h2 id="c-title"></h2><p id="c-body"></p><div class="row"><button id="c-btn" class="primary"></button><div id="c-status" class="cstatus"></div></div></div>
<div class="card" id="l-card"><h2 id="l-title"></h2><p id="l-body"></p><select id="l-pick"></select><p id="l-note" class="mnote"></p><p id="l-none"></p>
<div class="row"><button id="l-ollama" class="primary"></button></div><p class="link"><a id="l-more"></a></p><p class="link"><a id="l-own"></a></p><div id="l-status" class="cstatus"></div></div>
<div class="card" id="g-card"><h2 id="g-title"></h2><p id="g-body"></p><p><span>1. </span><a id="g-link"></a><span id="g-step1"></span></p><p id="g-step2"></p>
<input id="g-key" type="password" autocomplete="off" spellcheck="false"><button id="g-btn" class="primary"></button><div id="g-status" class="cstatus"></div></div>
</div>
<p id="t-fine"></p>
<p id="t-other"><a id="other"></a></p>
<div id="fine" hidden></div>
<div id="status"></div>
</main>
<footer><button id="secondary" hidden></button><div id="dots"></div><button id="primary" class="primary" autofocus></button></footer>
<script>__THREE__</script>
<script>
var cur=null, shown="", scene=null;
try{scene=window.welcomeScene?welcomeScene(document.getElementById("stage"),__SCENE__):null}catch(e){scene=null}   // no WebGL: the stage stays a plain panel
var $=function(i){return document.getElementById(i)};
function post(d,extra){window.webkit.messageHandlers.cornet.postMessage(Object.assign({do:d},extra||{}))}
function note(id,text,kind){var e=$(id);e.textContent=text||"";e.className="cstatus "+(kind||"")}
function send(){var k=$("g-key"),v=k.value;if(!v.trim())return;k.value="";post("save_key",{key:v})}   // the key goes to the app once and is not kept on the page
$("g-key").onkeydown=function(e){if(e.key==="Enter")send()};
function paint(s){
  var c=s.copy, stage=$("stage");
  stage.dataset.perm=s.permission?"yes":"no";
  stage.classList.toggle("none",!!s.think);
  stage.classList.toggle("ok",!!s.step_done);
  if(scene)try{scene.set(s)}catch(e){}   // the illustration never stops the steps
  $("appname").textContent=s.permission||"Cornet";
  $("eyebrow").textContent=c.eyebrow;$("title").textContent=c.title;$("body").textContent=c.body;
  var fine=$("fine");fine.hidden=!s.fine;fine.textContent="";
  if(s.fine){s.fine.split("\\n\\n").forEach(function(t){var p=document.createElement("p");p.textContent=t;fine.appendChild(p)});
    if(s.step==="welcome"){var a=document.createElement("p"),l=document.createElement("a");l.textContent="Read the license and privacy notes";l.onclick=function(){post("terms")};a.appendChild(l);fine.appendChild(a)}}
  var t=s.think;$("choice").className=t?"on":"";document.body.classList.toggle("thinking",!!t);$("t-fine").style.display=t?"block":"none";$("t-other").style.display=t?"block":"none";
  if(t){
    var l=t.local, pick=$("l-pick"), chosen=null;
    $("l-title").textContent=l.title;$("l-body").textContent=l.body;pick.textContent="";
    var first=document.createElement("option");first.value="";first.textContent=l.pick;first.disabled=true;pick.appendChild(first);
    l.models.forEach(function(m){   // a dropdown: Ollama can list many models
      var o=document.createElement("option");o.value=m.id;o.textContent=m.name+(m.size?" · "+m.size:"")+(m.usable?"":" · can't see the screen");o.disabled=!m.usable;
      if(m.using){o.selected=true;chosen=m}pick.appendChild(o);
    });
    if(!chosen)first.selected=true;
    pick.hidden=!l.models.length;
    pick.onchange=function(){if(pick.value)post("pick",{id:pick.value})};
    $("l-note").textContent=chosen&&chosen.note?chosen.note:"";
    [["l-card",l.using],["g-card",t.gemini.using],["c-card",t.chatgpt.using]].forEach(function(c){$(c[0]).classList.toggle("using",!!c[1])});
    var none=!l.looking&&!l.models.length;
    $("l-none").hidden=!none;$("l-none").textContent=none?l.none:"";
    $("l-ollama").hidden=!none;$("l-ollama").textContent=l.ollama;$("l-ollama").onclick=function(){post("ollama")};
    $("l-more").parentNode.hidden=none||l.looking;$("l-more").textContent=l.more;$("l-more").onclick=function(){post("ollama")};
    var own=$("l-own");own.textContent=l.own;own.onclick=function(){post("local")};
    note("l-status",l.status,l.kind);
    $("g-title").textContent=t.gemini.title;$("g-body").textContent=t.gemini.body;
    var gl=$("g-link");gl.textContent=t.gemini.link;gl.onclick=function(){post("get_key")};
    $("g-step1").textContent=t.gemini.step1;$("g-step2").textContent=t.gemini.step2;$("g-key").placeholder=t.gemini.field;
    var gb=$("g-btn");gb.textContent=t.gemini.button;gb.onclick=send;
    note("g-status",t.gemini.status,t.gemini.kind);$("t-fine").textContent=t.fine;
    $("c-title").textContent=t.chatgpt.title;$("c-body").textContent=t.chatgpt.body;
    var cb=$("c-btn");cb.textContent=t.chatgpt.button;cb.onclick=function(){post(t.chatgpt.act)};
    note("c-status",t.chatgpt.status,t.chatgpt.kind);
    var ot=$("other");ot.textContent=t.other;ot.onclick=function(){post("other")};
  }
  var st=$("status");st.textContent=s.status||"";st.className=s.status_kind||"";
  var pr=$("primary");pr.textContent=c.primary;pr.hidden=!c.primary;pr.onclick=function(){post(c.act)};
  var sec=$("secondary");sec.textContent=c.secondary||"";sec.hidden=!c.secondary;sec.onclick=function(){post(c.secondary_act)};
  var dots=$("dots");dots.textContent="";
  s.steps.forEach(function(n){var b=document.createElement("b");if(n===s.step)b.className="now";else if(s.done[n])b.className="done";dots.appendChild(b)});
  dots.style.visibility=s.steps.length>1?"visible":"hidden";
  cur=s.step;
}
function render(s){
  var key=s.step;
  if(shown===key||shown===""){paint(s);shown=key;return}
  var m=$("main");
  m.classList.add("out");
  setTimeout(function(){paint(s);shown=key;m.classList.remove("out");m.classList.add("in");requestAnimationFrame(function(){requestAnimationFrame(function(){m.classList.remove("in")})})},200);
}
</script></body></html>"""


def page(dot_hex: str, dot_points: list, pointer_points: list) -> str:
    """The whole page. Its illustration is a small 3D room (welcome_scene.js, on the three.js the 3D pages use), drawn in the page: nothing
    is fetched. The dot and pointer outlines are Cornet's own (draw_overlay.DOT_POINTS, POINTER_POINTS), drawn on the computer's screen."""
    css = (page_style.stylesheet() + page_style.font_face("GeistSerif-Regular.ttf", "'Geist Serif'", 400) + CSS).replace("__DOT__", dot_hex)
    library = three_source()
    script = (library + "\n" + scene_source("welcome_scene.js")).replace("</script", "<\\/script") if library else ""
    shapes = json.dumps({"dot": dot_hex, "dotShape": [list(p) for p in dot_points], "pointerShape": [list(p) for p in pointer_points]})
    return HTML.replace("__CSS__", css).replace("__SCENE__", shapes).replace("__THREE__", script)


def state_json(state: dict) -> str:
    return json.dumps(state, ensure_ascii=False).replace("</", "<\\/")
