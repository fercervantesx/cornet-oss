"""What the agent is doing, in a few words for the card, and the trace hooks that record every tool call and its result."""

import json

from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent

from cornet import tracing
from cornet.agent import ledger, recovery


def activity_line(name: str, args: dict) -> str | None:
    """What a tool call is doing, in a few plain words for the card, or None when the card already shows it."""
    args = args if isinstance(args, dict) else {}

    def quoted(*keys: str) -> str:
        value = next((str(args[k]) for k in keys if args.get(k)), "")
        return f" \u201c{value[:48]}\u201d" if value else ""

    def named(*keys: str) -> str:
        value = next((str(args[k]) for k in keys if args.get(k)), "")
        return f" {value[:48]}" if value else ""
    if name in ("say", "plan", "done"):
        return None
    if name == "click_label":
        return "Clicking"
    if name == "find_text":
        return "Looking for" + quoted("text", "label")
    if name in ("look", "read_app", "read_text", "wait"):
        return "Looking at the screen"
    if name in ("point", "point_at", "point_label"):
        return "Pointing at" + (named("label") or " something")
    # What happened, never the details (what was typed, where, which keys): the card says that Cornet acted, not what it acted on.
    if name in ("click", "double_click", "press_control", "choose_option"):
        return "Clicking"
    if name in ("type_text", "type_into", "set_value"):
        return "Typing"
    if name == "press_key":
        return "Pressing a key"
    if name in ("scroll", "scroll_to"):
        return "Scrolling"
    if name == "drag":
        return "Dragging"
    if name == "open_app":
        return "Opening" + named("app", "name")
    if name in ("open_url", "browser_open"):
        return "Opening a page"
    if name == "web_search":
        return "Searching the web for" + (quoted("query") or " an answer")
    if name in ("read_page", "browser_text", "browser_snapshot", "browser_tabs"):
        return "Reading a page"
    if name == "show_page":
        return "Building a page"
    if name == "run_python":
        return "Running Python" + (f" to {str(args.get('purpose', '')).strip()[:60]}" if str(args.get("purpose", "")).strip() else "")
    if name == "generate_image":
        return "Making a picture"
    if name == "bring_file":
        return "Bringing in a file"
    if name == "zip_files":
        return "Zipping files"
    if name == "open_path":
        return "Opening a file"
    if name == "choose_file":
        return "Choosing a file in the picker"
    if name == "run_script":
        return "Running a script"
    if name == "code_task":
        return "Handing a task to the coding session"
    if name.startswith("browser_"):
        return "Using the browser"
    return name.replace("_", " ").capitalize()


EVIDENCE = ("web_search", "read_page", "show_page", "show_result", "generate_image", "run_python", "bring_file", "show_files")   # tools that are not screen actions but are work the end check must see


class ActivityMixin:
    """Hooks on both agents for Cornet (core.py): the streamed reasoning, each tool call and each result."""

    def _events(self, **event) -> None:
        # What the model streams while it works: its reasoning, passed on so the card can show that it is thinking.
        text = event.get("reasoningText")
        if text:
            self.reasoning_fn(text)

    def _who(self) -> tuple[str, str]:
        """(the job's id or "person", a digest of the policy that applied): who the ledger row is for."""
        policy = getattr(self, "run_policy", None) or {}
        shown = {k: v for k, v in policy.items() if not callable(v)}
        return str(policy.get("job") or "person"), ledger.digest(json.dumps(shown, sort_keys=True, default=str)) if shown else ""

    def _trace_call(self, event: BeforeToolCallEvent) -> None:
        tracing.event("tool_call", name=event.tool_use["name"], args=event.tool_use["input"])
        if event.tool_use["name"] not in ledger.QUIET:   # the row is written before the call runs: a row with no outcome is a call whose result is unknown
            who, policy = self._who()
            ledger.record("proposed", event.tool_use["name"], event.tool_use["input"], who, event.tool_use.get("toolUseId", ""), policy=policy)
        if event.tool_use["name"] in ("type_text", "type_into") and isinstance(event.tool_use["input"].get("text"), str):
            self.typed_log = (self.typed_log + [event.tool_use["input"]["text"]])[-3:]   # the whole of what was typed: a window shows it cut at its edge
        if event.tool_use["name"] in EVIDENCE:   # lookups and files are not screen actions, but a request that asked for them is only finished if they were done
            args = event.tool_use["input"]
            what = args.get("query") or args.get("url") or args.get("purpose") or args.get("prompt") or args.get("source") or ", ".join(map(str, args.get("files", []))) or ""
            self.work_log = (self.work_log + [f"{event.tool_use['name']} {' '.join(str(what).split())[:80]}".strip()])[-20:]
        line = activity_line(event.tool_use["name"], event.tool_use["input"])
        if line:
            try:
                self.activity_fn(line)
            except Exception:   # a display problem must never stop the work
                pass

    def _trace_result(self, event: AfterToolCallEvent) -> None:
        result = event.result or {}
        text = " ".join(part.get("text", "") for part in result.get("content", []) if isinstance(part, dict))
        tracing.event("tool_result", name=event.tool_use["name"], status=result.get("status", ""), text=text,
                    cancelled=bool(event.cancel_message))
        outcome = "refused" if event.cancel_message else "failed" if result.get("status") == "error" else "done"
        if outcome != "done" or event.tool_use["name"] not in ledger.QUIET:
            who, policy = self._who()
            ledger.record(outcome, event.tool_use["name"], event.tool_use["input"], who, event.tool_use.get("toolUseId", ""), why=str(event.cancel_message or (text if outcome == "failed" else "")), policy=policy)
        if event.tool_use["name"] in self.connector_tools and not event.cancel_message:
            self.untrusted = True   # what a connector returns is text somebody else wrote
            if result.get("status") == "error" and ("MCP server was closed" in text or "client session is not running" in text):
                _, owner, connector_id = self.connector_tools[event.tool_use["name"]]
                self.hub.drop(connector_id)   # a dead connection is not kept: the next use asks for a fresh one
                event.result = {**result, "content": [{"text": f"{owner} is not connected right now: it needs the user to sign in again. Tell them to open Settings > Connectors "
                                                                f"and add {owner} again, or to ask you to connect it. Do not retry."}]}   # what the model reads, instead of the library's wording
        if text and event.tool_use["name"] not in ("say", "plan", "look", "set_goal"):
            if result.get("status") == "error" or recovery.dead_end(text):
                self.dead_ends = (self.dead_ends + [f"{event.tool_use['name']}: {' '.join(text.split())[:100]}"])[-6:]   # a route that failed: core.py _poke names it
                self.since_dead_end = 0
            else:
                self.since_dead_end += 1   # something worked after the last failure: the model has already taken another route
        self.last_app = self.front_app() or self.last_app
        if self.last_app:
            self.touched.add(self.last_app.lower())
        if event.tool_use["name"] == "run_script" and result.get("status") == "success" and text and self.action_log:
            self.action_log[-1] = f"{self.action_log[-1]} => result: {' '.join(text.split())[:110]}"[:320]   # a script's own answer is evidence for the end check (the screen may show another app)
