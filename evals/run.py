"""Eval runner: gives Cornet (running in the eval VM) typed requests over the phone protocol and checks the result with a
shell command inside the VM. Usage: .venv/bin/python evals/run.py [--runs N] [task-id ...]

A task = setup (shell, in the VM), requests (paraphrases; run i uses i % len), check (shell; exit 0 = pass), timeout.
Confirmations are approved automatically. Cost/time are read from the turn; the device token never appears here.

Traps that invalidated runs: never leave a Screen Sharing or VNC viewer connected (Cornet's cursor glide treats foreign pointer movement as the person taking over and silently skips
clicks). Reset the VM with `find ... -delete`, not `rm` on globs (zsh aborts the whole command on one unmatched glob); dark mode cannot be reset reliably from outside. Start the app with
`open`, not `.../MacOS/Cornet` (run from Terminal it is checked as Terminal and Accessibility and Screen Recording read as denied). Safari's browser tools need "Allow JavaScript from Apple
Events", which a VNC click did not answer; check the VM screen size with `sips` before computing click coordinates (1440x900 after a restart, 3840x2160 before). Results depend on the hosted
model's version, which last.json does not record. The eval account's token lives in ~/cornet-eval/secrets: never print or commit it; the datasets live in ~/cornet-eval/."""

import asyncio, json, re, subprocess, sys, threading, time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import websockets

HOST = "192.168.64.7"
SSH = ["ssh", "-i", str(Path.home() / "cornet-eval/vmkey"), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
       "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "admin@" + HOST]   # plain ssh: the Lume binary has a habit of disappearing
TOKEN = (Path.home() / "cornet-eval/secrets/remote.txt").read_text().strip()
TASKS = json.loads((Path(__file__).parent / "tasks.json").read_text())


# A page served to the VM only (its bridge address, never all interfaces) that remembers the last form submitted, so a task can be
# graded by what the page received.
BRIDGE, PORT, LAST = "192.168.64.1", 8800, {}


class Fixtures(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body: bytes, kind="text/html; charset=utf-8", code=200):
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/last":
            self.reply(json.dumps(LAST).encode(), "application/json")
        elif self.path == "/reset":
            LAST.clear(); self.reply(b"ok")
        else:
            page = Path(__file__).parent / "fixtures" / self.path.lstrip("/")
            self.reply(page.read_bytes()) if page.is_file() and ".." not in self.path else self.reply(b"not found", code=404)

    def do_POST(self):
        fields = urllib.parse.parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
        LAST.clear(); LAST.update({k: v[0] for k, v in fields.items()})
        self.reply(b"<h1>Thank you</h1><p>Your request was sent.</p>")


def serve_fixtures() -> None:
    server = HTTPServer((BRIDGE, PORT), Fixtures)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def vm(cmd: str, timeout=60, stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(SSH + [cmd], input=stdin, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:   # a hung setup or check counts as a failed one, not a dead run
        return subprocess.CompletedProcess(cmd, 124, "", "timeout")


async def ask(text: str, limit: int) -> dict:
    out = {"actions": 0, "shots": 0, "answer": "", "error": ""}
    for _ in range(30):   # Cornet takes a while to open its port after a restart
        try:
            ws = await websockets.connect(f"ws://{HOST}:8567", max_size=None)
            break
        except OSError:
            await asyncio.sleep(2)
    else:
        return {**out, "error": "Cornet is not listening"}
    async with ws:
        await ws.send(json.dumps({"type": "hello", "token": TOKEN}))
        await ws.send(json.dumps({"type": "new_session"}))
        await ws.send(json.dumps({"type": "request", "source": "text", "text": text}))
        end = time.time() + limit
        while time.time() < end:
            try:
                msg = await asyncio.wait_for(ws.recv(), end - time.time())
            except asyncio.TimeoutError:
                break
            if isinstance(msg, bytes):
                continue
            m = json.loads(msg)
            t = m.get("type")
            if t == "confirm_request":
                await ws.send(json.dumps({"type": "confirm", "yes": True}))
            elif t == "screenshot":
                out["shots"] += 1
            elif t == "status" and m.get("text") == "acting":
                out["actions"] += 1
            elif t == "transcript" and m.get("role") == "cornet":
                out["answer"] = m.get("text", "")
            elif t == "error":
                out["error"] = m.get("text", "")
            elif t == "turn_done" and m.get("turn", 0) > 0:
                return out
        out["error"] = out["error"] or "timeout"
        await ws.send(json.dumps({"type": "interrupt"}))
        for _ in range(30):   # let the stopped turn finish, or the next request queues behind it
            try:
                if json.loads(await asyncio.wait_for(ws.recv(), 2)).get("type") == "turn_done":
                    break
            except (asyncio.TimeoutError, TypeError, ValueError):
                pass
        else:
            out["stuck"] = True   # the turn would not stop: the caller restarts Cornet before the next run
    return out


def js_in_safari(js: str, timeout=40) -> str:
    """Runs JavaScript in Safari's front tab inside the VM (through Apple Events) and returns what it gave back, '' on any failure."""
    from cornet.tools import browser
    done = vm("osascript -", timeout=timeout, stdin=browser._script("Safari", js))
    return done.stdout.strip() if done.returncode == 0 else ""


def passes(task: dict) -> bool:
    """The task's check: a shell command in the VM, or a JavaScript expression in the page that returns 'ok'."""
    if task.get("check_js"):
        return js_in_safari(task["check_js"]) == "ok"
    return vm(task["check"]).returncode == 0


# Between runs: quit what a run opens, clear the Desktop and Documents of what runs make, so each run starts from the same screen.
RESET = ('defaults write -g NSQuitAlwaysKeepsWindows -bool false; pkill -x TextEdit; pkill -x Terminal; sleep 1; '
         "find ~/Library/'Saved Application State' ~/Library/Containers/com.apple.TextEdit/Data/Library ~/Library/'Autosave Information' "
         "-mindepth 1 \\( -path '*Saved Application State/*' -o -path '*Autosave Information/*' \\) -delete 2>/dev/null; "
         'pkill -x "System Settings"; pkill -x Preview; pkill -x Safari; '
         "find ~/Library/Containers/com.apple.Safari/Data/Library -mindepth 1 \\( -path '*Saved Application State/*' -o -name LastSession.plist -o -name 'BrowserState.db*' -o -name 'SafariTabs.db*' \\) -delete 2>/dev/null; "
         "defaults write com.apple.Safari NSQuitAlwaysKeepsWindows -bool false 2>/dev/null; "
         "find ~/Desktop ~/Documents -mindepth 1 -maxdepth 1 ! -name '.*' -exec rm -rf {} +; "
         'killall Finder 2>/dev/null; sleep 2; ')


def restart_cornet() -> None:
    """A turn that will not end would swallow every later run: quit Cornet and start it again (the keychain stays unlocked in the session)."""
    vm("pkill -x Cornet; sleep 3; open -a Terminal /tmp/k2.command; sleep 18", timeout=90)


def tokens_used() -> dict:
    """What the request just finished cost, from the usage events Cornet writes to its trace: input and output tokens and model calls."""
    out = vm("d=$(ls -t ~/Library/Application\\ Support/Cornet/traces | head -1); "
             "grep -h '\"kind\": \"usage\"' ~/Library/Application\\ Support/Cornet/traces/$d/events.jsonl").stdout
    total = {"tokens_in": 0, "tokens_out": 0, "calls": 0}
    for line in out.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        total["tokens_in"] += e.get("input", 0); total["tokens_out"] += e.get("output", 0); total["calls"] += e.get("calls", 0)
    return total


def run_task(task: dict, i: int) -> dict:
    vm(RESET + task.get("setup", "true"), timeout=90)
    if task.get("setup_url"):   # a page the task starts on, with the site's saved state cleared first
        host = urllib.parse.urlsplit(task["setup_url"]).hostname
        if task.get("setup_js"):
            origin = task["setup_url"].rstrip("/") + "/robots.txt"   # a static page of the same site: the app is not running to save its state again
            for _ in range(3):
                vm(f'open -a Safari "{origin}"', timeout=60)
                for _ in range(20):   # a cold Safari takes a while: clear only once the site itself is the page in front
                    if js_in_safari("location.hostname") == host:
                        break
                    time.sleep(1.5)
                js_in_safari(task["setup_js"])
                if js_in_safari("(localStorage.getItem('excalidraw')||'').length") == "0":
                    break
        vm(f'open -a Safari "{task["setup_url"]}"; sleep 10', timeout=60)
    if not task.get("answer_re") and passes(task):   # the check already passes: the task proves nothing from this start
        return {"pass": False, "invalid": True, "actions": 0, "shots": 0, "answer": "", "error": "setup left the task done", "seconds": 0}
    t0 = time.time()
    res = asyncio.run(ask(task["requests"][i % len(task["requests"])], task.get("timeout", 180)))
    time.sleep(1)
    if res.get("stuck"):
        restart_cornet()
    res.update(tokens_used())
    res["pass"] = passes(task) and (not task.get("answer_re") or bool(re.search(task["answer_re"], res["answer"], re.IGNORECASE)))   # a question is graded on its answer
    if task.get("report_js"):
        res["report"] = js_in_safari(task["report_js"])[:600]
    if task.get("report"):   # facts about the end state that a failed check cannot show (what a form received, say)
        res["report"] = vm(task["report"]).stdout[:600]
    res["state"] = vm("cd ~; for f in Desktop/* Documents/*; do [ -f \"$f\" ] && { echo \"== $f\"; head -c 160 \"$f\"; echo; } || echo \"$f\"; done 2>/dev/null").stdout[:600]
    res["seconds"] = round(time.time() - t0)
    return res


if __name__ == "__main__":
    serve_fixtures()
    args = sys.argv[1:]
    runs = int(args[args.index("--runs") + 1]) if "--runs" in args else 1
    ids = [a for a in args if a in TASKS_BY_ID] if (TASKS_BY_ID := {t["id"]: t for t in TASKS}) and args else []
    split = args[args.index("--split") + 1] if "--split" in args else None   # dev or holdout (the improvement loop tunes on dev only)
    chosen = [TASKS_BY_ID[i] for i in ids] or [t for t in TASKS if split in (None, t.get("split"))]
    rows = []
    for task in chosen:
        for i in range(runs):
            r = run_task(task, i)
            rows.append((task["id"], r))
            print(f'{task["id"]:<22} run {i + 1}  {"INVALID" if r.get("invalid") else "PASS" if r["pass"] else "FAIL"}  {r["seconds"]:>4}s  actions {r["actions"]:>2}  {r["error"] or r["answer"][:60]}{"  | " + r["report"] if r.get("report") else ""}  [{r.get("calls", 0)} calls, {r.get("tokens_in", 0) // 1000}k in / {r.get("tokens_out", 0) // 1000}k out]', flush=True)
    valid = [r for _, r in rows if not r.get("invalid")]
    print(f"\n{sum(r['pass'] for r in valid)}/{len(valid)} passed ({len(rows) - len(valid)} invalid); "
          f"{sum(r.get('calls', 0) for _, r in rows)} model calls, {sum(r.get('tokens_in', 0) for _, r in rows) // 1000}k tokens in, "
          f"{sum(r.get('tokens_out', 0) for _, r in rows) // 1000}k out")
    Path(__file__).parent.joinpath("last.json").write_text(json.dumps([{"id": i, **r} for i, r in rows], indent=1))
