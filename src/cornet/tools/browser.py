"""Web pages as a list of named elements, through the browser's own AppleScript support (no extension, no debug port).

Chrome, Edge, Brave, Arc and Safari can run JavaScript in the front tab when asked by another app over Apple Events, once the user
turns on "Allow JavaScript from Apple Events" (Chrome: View > Developer; Safari: Develop) and macOS has asked for Automation access.
It runs in the user's own profile, with their sessions, in the front tab only. Nothing here reads cookies, storage or other tabs.
"""

from __future__ import annotations

import json
import subprocess
import time
from typing import Callable

# app name -> how its AppleScript runs JavaScript in the front tab
SAFARI = 'tell application "Safari" to do JavaScript "{js}" in current tab of front window'
CHROMIUM = 'tell application "{app}" to execute active tab of front window javascript "{js}"'
BROWSERS = {"Safari": SAFARI, "Google Chrome": CHROMIUM, "Microsoft Edge": CHROMIUM, "Brave Browser": CHROMIUM, "Arc": CHROMIUM,
            "Chromium": CHROMIUM}
MAX_ELEMENTS, MAX_CHARS = 70, 6000


class BrowserError(RuntimeError):
    pass


# Lists the interactive elements that are on the page, each with a reference (data-cornet-ref) that later actions use.
SNAPSHOT_JS = r"""(function(){
var sel='canvas,a[href],button,input:not([type=hidden]),select,textarea,[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],[role=textbox],[role=combobox],[role=switch],[contenteditable=true],summary';
var out=[],n=0,all=[];
function gather(root){   /* the page, its open shadow roots and its same-origin frames (a cross-origin frame cannot be read from here) */
 var found=root.querySelectorAll(sel);for(var i=0;i<found.length;i++)all.push(found[i]);
 var every=root.querySelectorAll('*');
 for(var j=0;j<every.length;j++){var h=every[j];
  if(h.shadowRoot)gather(h.shadowRoot);
  if(h.tagName=='IFRAME'){try{if(h.contentDocument)gather(h.contentDocument);}catch(x){}}}
}
gather(document);
function label(e){
 var t=e.getAttribute('aria-label');if(t)return t;
 if(e.labels&&e.labels.length)return e.labels[0].innerText;
 var by=e.getAttribute('aria-labelledby');if(by){var l=document.getElementById(by);if(l)return l.innerText;}
 var c=e.closest('label');if(c&&c.innerText.trim())return c.innerText;
 return e.getAttribute('placeholder')||e.getAttribute('title')||e.getAttribute('alt')||(e.tagName=='INPUT'&&(e.type=='submit'||e.type=='button')?e.value:'')||e.innerText||'';
}
var fixedCache=new WeakMap();
function up(n){return n.parentElement||(n.parentNode&&n.parentNode.host)||(n.ownerDocument&&n.ownerDocument.defaultView&&n.ownerDocument.defaultView.frameElement)||null;}
function overlay(e){
 for(var n=e;n&&n!==document.body;n=up(n)){
  var c=fixedCache.get(n);
  if(c===undefined){var st=getComputedStyle(n);c=n.getAttribute('role')=='dialog'||n.getAttribute('aria-modal')=='true'||st.position=='fixed';fixedCache.set(n,c);}
  if(c)return true;
 }
 return false;
}
var vis=[];
for(var i=0;i<all.length;i++){
 var e0=all[i],r0=e0.getBoundingClientRect(),s0=getComputedStyle(e0);
 if(r0.width<2||r0.height<2||s0.visibility=='hidden'||s0.display=='none')continue;
 var view=e0.ownerDocument.defaultView||window;var rank=overlay(e0)?0:(r0.bottom<0||r0.top>view.innerHeight?2:1);   /* a cookie banner or dialog first, then what is on screen, then the rest: the cap must not cut off the thing in the way */
 vis.push({e:e0,r:r0,rank:rank,i:i});
}
vis.sort(function(a,b){return a.rank-b.rank||a.i-b.i});
for(var k=0;k<vis.length&&out.length<%d;k++){
 var e=vis[k].e,r=vis[k].r;
 var ref=e.getAttribute('data-cornet-ref');if(!ref){ref='r'+(++window.__cornetN||(window.__cornetN=1));e.setAttribute('data-cornet-ref',ref);}
 var o={ref:ref,tag:e.tagName.toLowerCase(),name:e.tagName=='CANVAS'?'drawing surface '+Math.round(r.width)+'x'+Math.round(r.height)+' (its content is not listed: use the screenshot, click and drag inside it)':label(e).replace(/\s+/g,' ').trim().slice(0,80)};
 if(e.type&&e.tagName=='INPUT')o.type=e.type;
 if(e.getAttribute('role'))o.role=e.getAttribute('role');
 if(e.tagName=='SELECT'){o.value=e.options[e.selectedIndex]?e.options[e.selectedIndex].text:'';o.options=Array.prototype.map.call(e.options,function(x){return x.text}).slice(0,40);}
 else if('value' in e&&e.type!='checkbox'&&e.type!='radio'&&e.type!='submit'&&e.type!='button'&&e.type!='password')o.value=String(e.value).slice(0,80);
 if(e.type=='checkbox'||e.type=='radio'||e.getAttribute('aria-checked'))o.checked=e.checked===undefined?e.getAttribute('aria-checked')=='true':e.checked;
 if(e.disabled)o.disabled=true;
 if(r.bottom<0||r.top>(e.ownerDocument.defaultView||window).innerHeight)o.offscreen=true;
 out.push(o);
}
return JSON.stringify({title:document.title,url:location.href,elements:out});
})()""" % MAX_ELEMENTS


FIND_JS = ("function __cf(ref,root){var e=root.querySelector('[data-cornet-ref=\"'+ref+'\"]');if(e)return e;var all=root.querySelectorAll('*');"
           "for(var i=0;i<all.length;i++){var n=all[i],f=null;if(n.shadowRoot)f=__cf(ref,n.shadowRoot);"
           "if(!f&&n.tagName=='IFRAME'){try{if(n.contentDocument)f=__cf(ref,n.contentDocument);}catch(x){}}if(f)return f;}return null;}")


def _target(ref: str) -> str:
    if not ref.replace("r", "", 1).isdigit():
        raise BrowserError("not a reference from browser_snapshot")
    return f"__cf('{ref}',document)"


def _finding(script: str) -> str:
    """An action script with the element finder defined inside it."""
    return script.replace("(function(){", "(function(){" + FIND_JS, 1)


def click_js(ref: str, deferred: bool = False) -> str:
    """`deferred`: the click happens just after the script returns, so a page that answers it with an alert() (which freezes the page until it is closed)
    cannot hold this script's reply back."""
    do = "setTimeout(function(){e.click()},0)" if deferred else "e.click()"
    return (f"(function(){{var e={_target(ref)};if(!e)return 'gone';e.scrollIntoView({{block:'center'}});{do};return 'ok'}})()")


def fill_js(ref: str, text: str) -> str:
    # The native setter and both events, so frameworks that track their own state (React, Vue) see the change.
    return (f"(function(){{var e={_target(ref)};if(!e)return 'gone';e.scrollIntoView({{block:'center'}});e.focus();"
            f"var p=e.tagName=='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;"
            f"var set=Object.getOwnPropertyDescriptor(p,'value');if(set&&set.set)set.set.call(e,{json.dumps(text)});else e.value={json.dumps(text)};"
            f"e.dispatchEvent(new Event('input',{{bubbles:true}}));e.dispatchEvent(new Event('change',{{bubbles:true}}));return 'ok'}})()")


def select_js(ref: str, option: str) -> str:
    return (f"(function(){{var e={_target(ref)};if(!e)return 'gone';if(e.tagName!='SELECT')return 'not native';var w={json.dumps(option.lower())};"
            f"for(var i=0;i<e.options.length;i++){{var t=e.options[i].text.toLowerCase();if(t==w||e.options[i].value.toLowerCase()==w){{e.selectedIndex=i;"
            f"e.dispatchEvent(new Event('input',{{bubbles:true}}));e.dispatchEvent(new Event('change',{{bubbles:true}}));return 'ok'}}}}return 'no option'}})()")


def check_js(ref: str, on: bool) -> str:
    return (f"(function(){{var e={_target(ref)};if(!e)return 'gone';if(e.checked!={json.dumps(on)})e.click();return e.checked?'checked':'unchecked'}})()")


TEXT_JS = "(function(){return document.body.innerText.slice(0,%d)})()" % MAX_CHARS


def _script(app: str, js: str) -> str:
    template = BROWSERS[app]
    flat = " ".join(js.split()).replace("\\", "\\\\").replace('"', '\\"')   # one line, as an AppleScript string
    return template.format(app=app, js=flat)


def run_js(app: str, js: str, run: Callable = subprocess.run, timeout: int = 20) -> str:
    """The value the script returned. `run` is subprocess.run, or a stand-in in tests."""
    if app not in BROWSERS:
        raise BrowserError(f"{app} is not a browser Cornet can read this way")
    done = run(["osascript", "-"], input=_script(app, js), capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        message = (done.stderr or "").strip()
        if "JavaScript" in message and ("Apple Events" in message or "not allowed" in message.lower()):
            raise BrowserError(f"turn on 'Allow JavaScript from Apple Events' in {app} ({'Develop' if app == 'Safari' else 'View > Developer'} menu)")
        if "-1743" in message or "not authorized" in message.lower():
            raise BrowserError(f"macOS has not allowed Cornet to control {app}: System Settings > Privacy & Security > Automation")
        raise BrowserError(message[:200] or f"{app} did not run the script")
    return done.stdout.strip()


def snapshot(app: str, run: Callable = subprocess.run) -> tuple[str, dict[str, str]]:
    """The page as text, one element per line, and a map of reference -> description for the confirmations."""
    return format_snapshot(run_js(app, SNAPSHOT_JS, run))


def format_snapshot(raw: str) -> tuple[str, dict[str, str]]:
    data = json.loads(raw)
    lines, names = [f"{data['title']} ({data['url']})"], {}
    for e in data["elements"]:
        kind = e.get("role") or e.get("type") or e["tag"]
        line = f"@{e['ref']} {kind} {json.dumps(e['name'], ensure_ascii=False)}"
        if e.get("value") not in (None, ""):
            line += " = " + json.dumps(e["value"], ensure_ascii=False)
        if e.get("options"):
            line += " options " + json.dumps(e["options"], ensure_ascii=False)
        if "checked" in e:
            line += " [checked]" if e["checked"] else " [unchecked]"
        if e.get("disabled"):
            line += " [disabled]"
        if e.get("offscreen"):
            line += " [offscreen]"
        lines.append(line)
        names[e["ref"]] = f"{kind} {e['name']!r}"
    return "\n".join(lines)[:MAX_CHARS], names


# --- tabs: the browser's own AppleScript dictionary lists, opens and switches them -------------------------------------------------

def _raw(app: str, script: str, run: Callable = subprocess.run, timeout: int = 20) -> str:
    done = run(["osascript", "-"], input=script, capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        message = (done.stderr or "").strip()
        if "-1743" in message or "not authorized" in message.lower():
            raise BrowserError(f"macOS has not allowed Cornet to control {app}: System Settings > Privacy & Security > Automation")
        raise BrowserError(message[:200] or f"{app} did not run the script")
    return done.stdout.strip()


def tabs(app: str, run: Callable = subprocess.run) -> list[tuple[int, int, str, str]]:
    """Every open tab as (window, tab, title, address), windows numbered front to back. Titles and addresses only, never content."""
    title = "name" if app == "Safari" else "title"
    script = (f'tell application "{app}"\nset out to ""\nrepeat with w from 1 to count of windows\nrepeat with t from 1 to count of tabs of window w\n'
              f'set out to out & w & "\t" & t & "\t" & ({title} of tab t of window w) & "\t" & (URL of tab t of window w) & linefeed\n'
              'end repeat\nend repeat\nreturn out\nend tell')
    rows = []
    for line in _raw(app, script, run).splitlines():
        parts = line.split("\t")
        if len(parts) >= 4:
            rows.append((int(parts[0]), int(parts[1]), parts[2][:100], parts[3][:200]))
    return rows


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def open_url(app: str, url: str, new_tab: bool = True, run: Callable = subprocess.run) -> None:
    """Open an address in a new tab of the front window (or a new window if there is none), and bring the browser forward."""
    if not url.startswith(("http://", "https://")):
        raise BrowserError("only web addresses can be opened this way")
    target = _quoted(url)
    if app == "Safari":
        body = (f'activate\nif (count of windows) = 0 then\nmake new document with properties {{URL:{target}}}\nelse\n'
                + (f'tell front window to set current tab to (make new tab with properties {{URL:{target}}})\n' if new_tab
                   else f'set URL of current tab of front window to {target}\n') + 'end if')
    else:
        body = (f'activate\nif (count of windows) = 0 then make new window\n'
                + (f'tell front window to make new tab with properties {{URL:{target}}}\n' if new_tab
                   else f'set URL of active tab of front window to {target}\n'))
    _raw(app, f'tell application "{app}"\n{body}\nend tell', run)


def switch(app: str, window: int, tab: int, run: Callable = subprocess.run) -> None:
    """Make a tab the one in front: the window comes to the front, then the tab becomes its current one."""
    pick = (f"set current tab of window {int(window)} to tab {int(tab)} of window {int(window)}" if app == "Safari"
            else f"set active tab index of window {int(window)} to {int(tab)}")
    _raw(app, f'tell application "{app}"\nactivate\n{pick}\nset index of window {int(window)} to 1\nend tell', run)


def wait_loaded(app: str, run: Callable = subprocess.run, seconds: float = 12.0, sleep: Callable = time.sleep) -> bool:
    """Wait until the front tab says its page has loaded."""
    waited = 0.0
    while waited < seconds:
        try:
            if run_js(app, "document.readyState", run) == "complete":
                return True
        except BrowserError:
            pass
        sleep(0.5)
        waited += 0.5
    return False


def pick_browser(front: str | None, running: list[str], preferred: str = "") -> str | None:
    """Which browser a web request is about: the one in front if it is a browser, else the preferred one, else any that is running."""
    if front in BROWSERS:
        return front
    if preferred in BROWSERS and preferred in running:
        return preferred
    return next((name for name in BROWSERS if name in running), None)


def default_browser() -> str:
    """The browser to open a page in when none is running: the Mac's default if Cornet can drive it, else Safari (it is on every Mac)."""
    try:
        from AppKit import NSWorkspace
        from Foundation import NSURL
        found = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://example.com"))
        name = found.lastPathComponent().rsplit(".", 1)[0] if found is not None else ""
    except Exception:
        name = ""
    return name if name in BROWSERS else "Safari"


PAGE_JS = "(function(){return document.title+' ('+location.href+')'})()"


def action_js(op: str, data: dict, deferred_click: bool = False) -> str:
    """The script for a click, fill, select or check on the element a reference names."""
    return _finding({"click": lambda: click_js(data["ref"], deferred_click), "fill": lambda: fill_js(data["ref"], data["text"]),
                     "select": lambda: select_js(data["ref"], data["option"]), "check": lambda: check_js(data["ref"], bool(data["on"]))}[op]())


def action_result(result: str) -> str | None:
    """The sentence for a result that means the action did not happen, else None."""
    if result == "gone":
        return "that reference is gone (the page changed): call browser_snapshot again"
    if result == "not native":
        return "that is not a native dropdown: browser_click it, call browser_snapshot, then browser_click the option you want"
    if result == "no option":
        return "the dropdown has no option with that text: browser_snapshot lists its options"
    return None
