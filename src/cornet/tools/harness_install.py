"""What Cornet puts on this Mac for Claude Code to use: the `cornet-away` shell script (hooks and arming), `cornet-mcp` (the MCP server), the skill that tells
Claude how to use them, and the hooks in Claude Code's settings. The bridge they talk to is harness.py."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path

BIN = Path.home() / ".cornet/bin/cornet-away"
CLAUDE_SETTINGS = Path.home() / ".claude/settings.json"
CLAUDE_SKILL = Path.home() / ".claude/skills/cornet-away/SKILL.md"

# --- connecting Claude Code --------------------------------------------------------------------

SCRIPT = r"""#!/bin/sh
# cornet-away: how a Claude Code session talks to the Cornet app on this Mac (installed by Cornet).
#   cornet-away on [--permissions] [--no-phone] [--phone-after SECONDS]   ping me through Cornet in this session
#   cornet-away tell "what is going on"   (the user is told, by Cornet, on the Mac and the phone)
#   cornet-away off | status
#   cornet-away hook     (called by Claude Code's hooks; does nothing for a session that is not armed)
DIR="$HOME/.cornet"
SOCK="$DIR/bridge.sock"
TOKEN=$(cat "$DIR/bridge.token" 2>/dev/null)
if [ ! -S "$SOCK" ] || [ -z "$TOKEN" ]; then
    [ "$1" = hook ] && exit 0
    echo "Cornet is not running" >&2; exit 1
fi
esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
post() { curl -sS --max-time "${2:-10}" --unix-socket "$SOCK" -H "X-Cornet-Token: $TOKEN" --data-binary @- "http://cornet$1"; echo; }
cmd="$1"; [ $# -gt 0 ] && shift
case "$cmd" in
hook) curl -s --max-time 590 --unix-socket "$SOCK" -H "X-Cornet-Token: $TOKEN" --data-binary @- "http://cornet/hook" 2>/dev/null; exit 0 ;;
on)
    [ -n "$CLAUDE_CODE_SESSION_ID" ] || { echo "not inside a Claude Code session" >&2; exit 1; }
    perms=false; phone=null; after=null
    while [ $# -gt 0 ]; do
        case "$1" in
        --permissions) perms=true ;;
        --no-phone) phone=false ;;
        --phone-after) shift; after="$1" ;;
        *) echo "unknown option $1" >&2; exit 2 ;;
        esac
        shift
    done
    printf '{"session_id":"%s","project":"%s","socket":"%s","permissions":%s,"phone":%s,"phone_after":%s}' \
        "$(esc "$CLAUDE_CODE_SESSION_ID")" "$(esc "$(basename "$PWD")")" "$(esc "$CLAUDE_CODE_MESSAGING_SOCKET")" \
        "$perms" "$phone" "$after" | post /arm ;;
tell)
    [ -n "$CLAUDE_CODE_SESSION_ID" ] || { echo "not inside a Claude Code session" >&2; exit 1; }
    text="$*"; [ -n "$text" ] || text=$(cat)
    printf '{"session_id":"%s","text":"%s"}' "$(esc "$CLAUDE_CODE_SESSION_ID")" "$(esc "$(printf '%s' "$text" | tr '\n\t' '  ')")" | post /tell ;;
off) printf '{"session_id":"%s"}' "$(esc "$CLAUDE_CODE_SESSION_ID")" | post /disarm ;;
status) echo '{}' | post /status ;;
*) echo "usage: cornet-away on|tell|off|status" >&2; exit 2 ;;
esac
"""

SKILL = """---
name: cornet-away
description: Ping the user through Cornet (a card on their Mac, then their phone) when this session finishes or needs them. Use when the user says they are away, afk, stepping out, or asks to be pinged or notified through Cornet; also when they say they are back.
---

Cornet is the user's voice assistant on their Mac. Only in this session, and only because the user asked, you can have it
tell them when you finish or need them.

- To start: run `~/.cornet/bin/cornet-away on`. Add `--permissions` if they want to approve your permission prompts from
  Cornet too (say so before using it), `--no-phone` if they do not want the phone involved, and `--phone-after SECONDS`
  if they named a wait before it reaches their phone (the default comes from Cornet's settings).
- To reach them yourself, run `~/.cornet/bin/cornet-away tell "<what is going on>"`: Cornet tells them in its own words,
  on the Mac and on their phone. Use it for what they would want to know right away: you are blocked and need a decision,
  something failed in a way they should see, or a long task is done. Write two or three plain sentences with what happened
  and what you need from them. Not for progress chatter, and only in a session they armed. It refuses in one that is not.
- To stop ("I'm back", "stop pinging me"): run `~/.cornet/bin/cornet-away off`.
- `~/.cornet/bin/cornet-away status` lists the armed sessions.

If the Cornet MCP server is installed (you have tools named cornet_away, cornet_tell, cornet_guide, cornet_ask and cornet_look), use those
instead of the commands above for the same things: cornet_away arms and disarms, and the user is asked to allow it on their Mac. Use cornet_guide when
the user needs to be walked through something on their own screen (a console, a settings page): describe the goal and the exact labels, and Cornet says
and points at each step without clicking. cornet_ask hands Cornet a request to carry out (anything that changes something still asks the user), and
cornet_look shows you their screen. Never use them without the user having asked for Cornet's help.

An armed session disarms itself after 12 hours. Do not arm a session on your own. Confirm in one short line what you did.
If the command says Cornet is not running, tell the user.
"""

MCP_SCRIPT = r"""#!/usr/bin/env python3
# cornet-mcp: Cornet for Claude Code, as an MCP server over stdio (installed by Cornet; Python's standard library only).
#   claude mcp add cornet -s user -- ~/.cornet/bin/cornet-mcp
# Nothing works until the user taps Allow on the card Cornet shows (Mac and phone). It covers this session for four hours.
import base64, http.client, json, os, socket, sys

DIR = os.path.expanduser("~/.cornet")
SESSION = os.environ.get("CLAUDE_CODE_SESSION_ID") or "mcp-%d" % os.getpid()
PROJECT = os.path.basename(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()) or "a session"


class Conn(http.client.HTTPConnection):
    def __init__(self, timeout):
        super().__init__("cornet", timeout=timeout)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(os.path.join(DIR, "bridge.sock"))


def post(path, body, timeout=30):
    try:
        token = open(os.path.join(DIR, "bridge.token")).read().strip()
    except OSError:
        raise RuntimeError("Cornet is not running")
    conn = Conn(timeout)
    try:
        conn.request("POST", path, json.dumps(dict(body, session_id=SESSION, project=PROJECT)), {"X-Cornet-Token": token})
        reply = conn.getresponse()
        text = reply.read().decode("utf-8", "replace")
    except OSError as problem:
        raise RuntimeError("Cornet did not answer: %s" % problem)
    finally:
        conn.close()
    if reply.status != 200:
        raise RuntimeError(text or "Cornet answered %d" % reply.status)
    return text


def connect(permissions=False, phone=None, phone_after=None):
    body = {"permissions": permissions}
    if phone is not None:
        body["phone"] = phone
    if phone_after is not None:
        body["phone_after"] = phone_after
    return post("/connect", body, timeout=150)


def text_result(text):
    return [{"type": "text", "text": text}]


def call(name, args):
    if name == "cornet_away":
        action = args.get("action")
        if action == "on":
            return text_result(connect(bool(args.get("permissions")), args.get("phone"), args.get("phone_after")))
        if action == "off":
            return text_result(post("/disarm", {}))
        return text_result(post("/status", {}))
    connect()
    if name == "cornet_tell":
        return text_result(post("/tell", {"text": str(args.get("text", ""))}))
    if name in ("cornet_guide", "cornet_ask"):
        mode = "guide" if name == "cornet_guide" else "ask"
        return text_result(post("/ask", {"text": str(args.get("task") or args.get("request") or ""), "mode": mode}, timeout=660))
    if name == "cornet_look":
        return [{"type": "image", "data": post("/look", {}, timeout=60), "mimeType": "image/jpeg"}]
    raise RuntimeError("unknown tool " + name)


STRING = {"type": "string"}
TOOLS = [
    {"name": "cornet_away", "description": "Connect this session to Cornet, the user's voice assistant on their Mac, or disconnect it. The user is asked to allow "
     "it on their Mac and phone; do this only when they ask (\"arm cornet\", \"ping me\", \"I'm back\"). While connected, Cornet tells them on the Mac and the "
     "phone when you finish or need them. With permissions=true it also answers your permission prompts (say so first).",
     "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["on", "off", "status"]}, "permissions": {"type": "boolean"},
                                                       "phone": {"type": "boolean"}, "phone_after": {"type": "number"}}, "required": ["action"]}},
    {"name": "cornet_tell", "description": "Tell the user something through Cornet, on their Mac and phone: you are blocked and need a decision, something failed, or a "
     "long task is done. Two or three plain sentences. Not for progress chatter.", "inputSchema": {"type": "object", "properties": {"text": STRING}, "required": ["text"]}},
    {"name": "cornet_guide", "description": "Hand the user to Cornet for a walkthrough on their own screen, such as a console or settings page. Cornet only explains and "
     "points at what to click and says it aloud; it does not click or type. Describe the goal, the page, and the exact labels of the steps. Returns what Cornet said.",
     "inputSchema": {"type": "object", "properties": {"task": STRING}, "required": ["task"]}},
    {"name": "cornet_ask", "description": "Give Cornet a request to carry out on the user's Mac, such as \"open the browser tab with the invoice\". It runs like something "
     "the user said; anything that changes something still asks them first. Returns Cornet's answer.", "inputSchema": {"type": "object", "properties": {"request": STRING}, "required": ["request"]}},
    {"name": "cornet_look", "description": "A screenshot of the user's screen now (a page they have open, say), to see what they see. Refused while an app they excluded is showing.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def reply(message_id, result=None, error=None):
    message = {"jsonrpc": "2.0", "id": message_id}
    message.update({"error": error} if error else {"result": result})
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method, message_id = message.get("method"), message.get("id")
        if message_id is None:   # a notification: nothing to answer
            continue
        if method == "initialize":
            reply(message_id, {"protocolVersion": (message.get("params") or {}).get("protocolVersion", "2024-11-05"), "capabilities": {"tools": {}},
                               "serverInfo": {"name": "cornet", "version": "1"}})
        elif method == "tools/list":
            reply(message_id, {"tools": TOOLS})
        elif method == "tools/call":
            params = message.get("params") or {}
            try:
                reply(message_id, {"content": call(params.get("name"), params.get("arguments") or {}), "isError": False})
            except Exception as problem:   # the model reads the reason and tells the user
                reply(message_id, {"content": text_result(str(problem)), "isError": True})
        elif method == "ping":
            reply(message_id, {})
        else:
            reply(message_id, error={"code": -32601, "message": "unknown method"})


if __name__ == "__main__":
    main()
"""

HOOK_EVENTS = (("Stop", 10), ("Notification", 10), ("PermissionRequest", 600))


def merge_hooks(config: dict, command: str) -> bool:
    """Adds Cornet's hook to each event, leaving the user's own hooks alone. False if it was all there already."""
    hooks = config.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("the hooks setting in settings.json is not an object")
    changed = False
    for event, timeout in HOOK_EVENTS:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"the {event} hooks in settings.json are not a list")
        if not any(isinstance(h, dict) and h.get("command") == command
                   for g in groups if isinstance(g, dict) for h in g.get("hooks", []) if isinstance(h, dict)):
            groups.append({"matcher": "*", "hooks": [{"type": "command", "command": command, "timeout": timeout}]})
            changed = True
    return changed


def write_atomically(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".cornet-tmp")
    temporary.write_text(text)
    os.replace(temporary, path)   # a crash leaves the old file, never half of the new one


def install(bin_path: Path = BIN, settings_path: Path = CLAUDE_SETTINGS, skill_path: Path = CLAUDE_SKILL) -> list[str]:
    """Puts the script, the hooks and the skill in place. Returns what changed, for the confirmation shown to the user."""
    done = []
    config = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    if not isinstance(config, dict):
        raise ValueError("settings.json is not a JSON object")
    changed = merge_hooks(config, f"{shlex.quote(str(bin_path))} hook")   # validated before anything is written
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(bin_path, SCRIPT)
    bin_path.chmod(0o755)
    done.append(f"installed {bin_path}")
    mcp_path = bin_path.with_name("cornet-mcp")   # the MCP server beside it
    write_atomically(mcp_path, MCP_SCRIPT)
    mcp_path.chmod(0o755)
    done.append(f"installed {mcp_path}: add it to Claude Code with  claude mcp add cornet -s user -- {mcp_path}")
    if changed:
        if settings_path.exists():
            backup = settings_path.with_suffix(".json.cornet-backup")
            if not backup.exists():
                backup.write_text(settings_path.read_text())
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        write_atomically(settings_path, json.dumps(config, indent=2) + "\n")
        done.append(f"added the Stop, Notification and PermissionRequest hooks to {settings_path}")
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(skill_path, SKILL)
    done.append(f"added the skill {skill_path}")
    return done
