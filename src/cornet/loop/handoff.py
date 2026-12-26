"""A Claude Code session handing Cornet a request (tools/harness.py, cornet-mcp): the bridge's HTTP thread posts it here and waits; the main loop
runs it like a typed request, collects what Cornet said, and puts the text back. The user has already allowed the session (Bridge.connect); what the
agent then does still goes through the usual approvals."""

import queue

from cornet.agent import exclusions
from cornet.error_log import log_exception
from cornet.loop.capture import capture, encode
from cornet.loop.speaking import guess_language
from cornet.loop.state import INTERRUPT

ASK_TIMEOUT = 600.0   # how long the bridge waits for the loop to finish a handed-off request

GUIDE_NOTE = ("\n(Claude Code asked you to walk the user through this on their own screen. Only explain and point: use point_label, point_at or point for each "
              "step, say in one short sentence what to click, and let the user do it. Do not click, type or change anything yourself.)")
ASK_NOTE = "\n(This request comes from Claude Code, on the user's behalf. Anything that changes something still asks the user first.)"


class HandoffMixin:
    """For VoiceLoop (voice_loop.py): handoff_ask and handoff_look are what the bridge calls; run_handoff is the main loop's side."""

    handoff_sink: list | None = None   # what Cornet says while a handed-off request runs (output.py adds to it)

    def handoff_ask(self, text: str, mode: str) -> str:
        done: queue.Queue = queue.Queue(maxsize=1)
        self.events.put({"type": "handoff", "text": text, "mode": mode, "done": done})
        try:
            return done.get(timeout=ASK_TIMEOUT)
        except queue.Empty:
            return "Cornet did not get to this in time: it may be busy with something else."

    def handoff_look(self) -> bytes | None:
        hidden = exclusions.showing(self.get_settings().get("excluded_apps"))
        if hidden:
            raise ValueError(f"{hidden} is showing and the user excluded it: Cornet will not look")
        image, _ = capture()
        jpeg, _ = encode(image, 1568)
        return jpeg

    def run_handoff(self, event: dict) -> None:
        """On the main loop's thread."""
        mode, text = event["mode"], event["text"]
        sink: list = []
        self.handoff_sink = sink
        try:
            INTERRUPT.clear()
            self.state["silent"] = mode == "ask"   # a walkthrough is spoken as well as shown; the answer to a request is read
            self.state["card"] = self.ask_ui is not None
            self.state["said"] = False
            self.state["forced"] = self.settings.get("language", "auto")
            self.state["lang"] = guess_language(text)
            self.status("asking")
            if self.ask_ui is not None:
                self.run_on_main(self.ask_ui.dismiss)
                self.run_on_main(self.ask_ui.open_request, text)
                self.run_on_main(self.ask_ui.show_thinking)
            self.caption(f"Claude Code: {text}")
            self.process(text + (GUIDE_NOTE if mode == "guide" else ASK_NOTE), capture, self.settings, mode=mode)
            if self.ask_ui is not None:
                self.answered(f"hand-off: {text[:40]}")
        except Exception as problem:   # the caller learns what went wrong; the loop carries on
            log_exception("hand-off")
            sink.append(f"Cornet could not do that: {problem}")
        finally:
            self.handoff_sink = None
            self.status("ready")
            event["done"].put(" ".join(sink).strip() or "Cornet finished but said nothing.")
