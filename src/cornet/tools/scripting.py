"""Scripts as a way for Cornet to act: AppleScript and JavaScript for Automation (app control), `defaults` (preferences) and
`shortcuts` (automations the user has made). An exact, checkable alternative to clicking, where an app or the system offers one.

A script can do far more harm than a click, so nothing runs before classify() has looked at it:
  - "read"    changes nothing: it runs at once (unless untrusted content was read in this request, see below);
  - "layout"  only arranges windows or clicks an ordinary menu item (like a click would): not asked about by itself, the risk check still sees it;
  - "write"   changes something: the user is asked first, in words;
  - "blocked" never runs: shell commands, administrator rights, secrets, anything that could send data away.
Text from a web page or a document may carry instructions meant for Cornet, so once such content has been read in a request
(`untrusted`), even a read script asks. The classifier is a cautious guess, not a sandbox: when it cannot tell, it asks.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass

LANGUAGES = ("applescript", "jxa", "defaults", "shortcuts")
RESTARTABLE = {"Dock", "Finder", "SystemUIServer"}   # processes that re-read their preferences when restarted
MAX_CODE, MAX_OUTPUT, TIMEOUT = 4000, 4000, 20


@dataclass(frozen=True)
class Verdict:
    level: str    # "read" | "write" | "blocked"
    why: str      # in plain words: what it does, or why it is not allowed


# Never run, in any language: a shell, administrator rights, secrets, network, program execution.
BLOCKED = re.compile(
    r"do\s+shell\s+script|doShellScript|with\s+administrator\s+privileges|\bsudo\b|\bsu\s+-|\brm\s+-|osascript|launchctl|"
    r"keychain|security\s+(?:find|add|delete|dump)|\.ssh\b|id_rsa|\bcurl\b|\bwget\b|\bnc\b|\bssh\b|\bscp\b|\bftp\b|http[s]?://|"
    r"NSTask|NSAppleScript|ObjC\.import|\beval\s*\(|\bFunction\s*\(|"
    r"password\s+of|passwords?\b.*\bkeychain|cookies?\b|login\.keychain|\.aws\b|\.gnupg\b|/etc/|/private/|/System/|/Library/(?:Keychains|LaunchDaemons)",
    re.IGNORECASE)
# AppleScript that only looks: every statement starts with one of these. Anything else, including a verb nobody thought of, asks.
READ_STATEMENT = re.compile(r"^(get|return|count|exists?|log|display\s+notification)\b", re.IGNORECASE)
# Inside a statement that starts like a read, these still make it a write: an action verb as an argument (get (delete every item of ...)),
# or a string joined with & (how "do shell script" is hidden from the blocklist). A write asks for approval, so a wrong guess costs a question.
NOT_A_READ = re.compile(
    r"&|\b(?:run|delete|make|move|duplicate|close|quit|open|set|do|activate|click|keystroke|key\s+code|perform|eject|empty|restart|"
    r"shut\s*down|log\s*out|sleep|save|print|launch|reveal|select|paste|copy|write|load|store|choose|display\s+dialog|display\s+alert|"
    r"say|beep|delay|insert|remove|add|create|rename|send|reply|forward|import|export|tell\s+me)\b", re.IGNORECASE)
TELL_PREFIX = re.compile(r'^tell\s+(?:application\s+)?(?:"[^"]*"|\w+)(\s+to\s+)?', re.IGNORECASE)


# AppleScript that only does what a click or a window drag does: bring an app forward, move or resize a window, click a menu item or button whose
# title is not a risky word. Anything else in the script, or a risky word anywhere in it, keeps it a "write".
LAYOUT_STATEMENT = re.compile(
    r"^(activate|set\s+(?:the\s+)?(?:position|size|bounds|frontmost|visible|miniaturized|zoomed|index)\b.*|click\s+(?:menu\s+item|button|checkbox|radio\s+button|tab)\b.*|"
    r"end\s+tell|end)$", re.IGNORECASE)
RISKY_WORD = re.compile(r"\b(?:delete|remove|empty|erase|trash|quit|close|send|discard|sign\s*out|log\s*out|shut\s*down|restart|sleep|reset|clear|"
                       r"purchase|buy|pay|submit|publish|post|share|move|rename|save|overwrite|format|install|uninstall)\b|&|do\s+shell", re.IGNORECASE)


def _applescript_only_layout(code: str) -> bool:
    if RISKY_WORD.search(code):
        return False
    lines = [l.strip() for l in code.splitlines() if l.strip() and not l.strip().startswith("--")]
    for line in lines:
        while re.match(r"tell\b", line, re.IGNORECASE):   # "tell X" opens a block; "tell X to <statement>" is judged by the statement
            head, to, rest = line.partition(" to ")
            if not to:
                line = "end"
                break
            line = rest.strip()
        if not LAYOUT_STATEMENT.match(line):
            return False
    return bool(lines)


def _applescript_only_reads(code: str) -> bool:
    for line in re.split(r"[\n]+", code):
        line = line.strip()
        if not line or line.startswith("--") or line.lower() in ("end tell", "end"):
            continue
        while True:   # "tell application X to get ..." and nested tells: strip the tell, keep what is told
            m = TELL_PREFIX.match(line)
            if not m:
                break
            line = line[m.end():].strip()
        if line and (not READ_STATEMENT.match(line) or NOT_A_READ.search(line)):
            return False
    return True


DEFAULTS_READ = {"read", "read-type", "domains", "find"}
DEFAULTS_WRITE = {"write", "delete"}
SECRET_DOMAIN = re.compile(r"keychain|security|password|loginwindow|accounts|icloud|mobilesync|siri|tcc|sharing|screensharing", re.IGNORECASE)


APP_NAMED = re.compile(r"""(?:application|app|process|Application\s*\()\s*["']([^"']+)["']""", re.IGNORECASE)


def names_excluded(code: str, excluded) -> str | None:
    """The first app a script names (tell application "X", process "X", Application("X")) that the person excluded, or None.
    `excluded` holds normalised names (fastpath.EXCLUDED). An app named by its bundle id is not caught."""
    if not excluded:
        return None
    import unicodedata
    for name in APP_NAMED.findall(code):
        flat = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode().replace(".app", "").strip()
        if flat in excluded:
            return name
    return None


def classify(language: str, code: str, untrusted: bool = False, excluded=()) -> Verdict:
    language = language.lower().strip()
    code = code.strip()
    if language not in LANGUAGES:
        return Verdict("blocked", f"only {', '.join(LANGUAGES)} scripts can be run")
    if not code or len(code) > MAX_CODE:
        return Verdict("blocked", "the script is empty or too long")
    if language in ("applescript", "jxa") and (named := names_excluded(code, excluded)):
        return Verdict("blocked", f"it names {named}, which is excluded in Settings > Privacy")
    if language in ("applescript", "jxa") and BLOCKED.search(code):
        return Verdict("blocked", "it uses a shell, administrator rights, secrets or the network, which Cornet scripts may not")
    if language == "defaults":
        return _defaults(code, untrusted)
    if language == "shortcuts":
        return _shortcuts(code, untrusted)
    if language == "applescript" and _applescript_only_layout(code):
        return Verdict("layout", "it only arranges windows or clicks a menu item")   # a click would do the same: no question, untrusted text or not
    verdict = Verdict("read", "it only reads") if language == "applescript" and _applescript_only_reads(code) else Verdict("write", "it changes something in an app")
    return _ask_if_untrusted(verdict, untrusted)


def _ask_if_untrusted(verdict: Verdict, untrusted: bool) -> Verdict:
    """A script that only reads asks nothing, whatever was read earlier: what it reads goes only to the model, and the ways out (a link, a typed text, memory, a file
    copied in) are each guarded after untrusted text by the gate. A script that changes something already asks."""
    return verdict


def _defaults(code: str, untrusted: bool) -> Verdict:
    try:
        parts = shlex.split(code)
    except ValueError:
        return Verdict("blocked", "the command is not well formed")
    if parts and parts[0] == "defaults":
        parts = parts[1:]
    if re.search(r"[;&|`$<>\n]", code) or not parts:
        return Verdict("blocked", "only a single defaults command is allowed (to restart the Dock, Finder or SystemUIServer afterwards, "
                                  "pass restart=Dock instead of adding a command)")
    verb = parts[0]
    domain = next((p for p in parts[1:] if not p.startswith("-")), "")
    if SECRET_DOMAIN.search(domain) or BLOCKED.search(code):
        return Verdict("blocked", "that preference domain is not one Cornet may touch")
    if verb in DEFAULTS_READ:
        return _ask_if_untrusted(Verdict("read", "it reads a setting"), untrusted)
    if verb in DEFAULTS_WRITE:
        return Verdict("write", f"it would {'change' if verb == 'write' else 'reset'} the setting {' '.join(parts[1:3])}")
    return Verdict("blocked", f"defaults {verb} is not allowed")


def _shortcuts(code: str, untrusted: bool) -> Verdict:
    try:
        parts = shlex.split(code)
    except ValueError:
        return Verdict("blocked", "the command is not well formed")
    if parts and parts[0] == "shortcuts":
        parts = parts[1:]
    if re.search(r"[;&|`$<>\n]", code) or not parts:
        return Verdict("blocked", "only a single shortcuts command is allowed")
    if parts[0] == "list":
        return _ask_if_untrusted(Verdict("read", "it lists the user's shortcuts"), untrusted)
    if parts[0] == "run" and len(parts) >= 2 and not any(p.startswith("-") and p not in ("-i", "--input-path") for p in parts[2:]):
        return Verdict("write", f"it would run the user's shortcut {parts[1]!r}")
    return Verdict("blocked", "only 'shortcuts list' and 'shortcuts run <name>' are allowed")


def _command(language: str, code: str) -> tuple[list[str], str | None]:
    if language == "applescript":
        return ["osascript", "-"], code
    if language == "jxa":
        return ["osascript", "-l", "JavaScript", "-"], code
    parts = shlex.split(code)
    return ([parts[0], *parts[1:]] if parts[0] in ("defaults", "shortcuts") else [language, *parts]), None


def run(language: str, code: str, restart: str = "", run_process=subprocess.run) -> str:
    """Runs a script that classify() let through and returns what it printed (or why it failed). Never raises."""
    language = language.lower().strip()
    command, stdin = _command(language, code)
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(__import__("os").path.expanduser("~")), "LANG": "en_US.UTF-8"}   # none of Cornet's secrets
    try:
        done = run_process(command, input=stdin, capture_output=True, text=True, timeout=TIMEOUT, env=env)
    except subprocess.TimeoutExpired:
        return f"the script did not finish in {TIMEOUT} seconds and was stopped"
    except OSError as problem:
        return f"could not run the script: {problem}"
    out = (done.stdout or "").strip()[:MAX_OUTPUT]
    if done.returncode != 0:
        return f"the script failed: {(done.stderr or '').strip()[:400] or 'exit ' + str(done.returncode)}"
    if restart in RESTARTABLE:
        run_process(["killall", restart], capture_output=True, text=True, timeout=5, env=env)
        out = (out + f"\n({restart} restarted to apply it)").strip()
    return out or "done"
