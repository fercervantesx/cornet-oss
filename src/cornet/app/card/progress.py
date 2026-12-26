"""While Cornet works and when it is done: thinking dots, the model's reasoning, activity and plan lines, approvals on the card, the
answer or the failure, and closing the card."""

import time

import objc
from AppKit import NSAnimationContext

from cornet import tracing
from cornet.app.card.core import AskOverlay


ACTIONS_KEPT = 12   # rows of "what Cornet did" kept for one request (the card shows the newest four while it works)


class AskOverlay(objc.Category(AskOverlay)):
    """Progress, approvals and answers on the card."""

    @objc.python_method
    def keep_visible(self, why: str) -> None:
        """The card must be on screen whenever Cornet is showing something on it: if its window got ordered out (a fade that ended late, a
        dismissal racing a new request), bring it back and say so in the trace, so a missing card can be explained."""
        visible = self.bubble is not None and bool(self.bubble.isVisible())
        tracing.event("card", why=why, visible=visible)
        if self.bubble is not None and not visible:
            self.fade_token = getattr(self, "fade_token", 0) + 1   # cancels a fade that would hide it again
            self.bubble.setAlphaValue_(1.0)
            self.bubble.orderFrontRegardless()

    @objc.python_method
    def show_thinking(self) -> None:
        self.give_back_focus()   # an approved question hands the keyboard back to the app it came from
        self.working = True
        self.spins = True
        self._ensure_bubble()
        self.keep_visible("thinking")
        self.field.setEnabled_(True)
        self.start_dots()
        self.relayout()

    @objc.python_method
    def start_dots(self) -> None:
        self.can_reply = False
        self.spin.startAnimation_(None)

    @objc.python_method
    def end_dots(self) -> None:
        if self.spin is not None:  # safe: on a fresh app the bubble may not be built yet
            self.spin.stopAnimation_(None)

    @objc.python_method
    def show_answer(self, text: str, timeout: float = 0.0, working: bool = False) -> None:
        """working=True: Cornet said something on the way and is still at it, so the card keeps its spinner and does not start
        counting down to hide. The end of the request is stop_thinking."""
        self.last_activity = time.time()
        self._drop_thoughts()
        self.turns.append(("assistant", text))
        self._ensure_bubble()
        self.keep_visible("answer")
        self.field.setEnabled_(True)
        if working:
            self.relayout()
            return
        self.can_reply = True   # the answer is in: now there is something to reply to
        self.working = False
        self.spins = False
        self.end_dots()
        self.relayout()
        self.start_watcher(timeout)
        self.release_queue()

    @objc.python_method
    def _after_request(self) -> int:
        """Where a reaction or the preview belongs: right after the person's latest message (and its reaction, if there is one)."""
        last = max((i for i, turn in enumerate(self.turns) if turn[0] == "user"), default=-1)
        return last + 1 + (1 if last + 1 < len(self.turns) and self.turns[last + 1][0] == "reaction" else 0)

    @objc.python_method
    def show_reaction(self, emoji: str) -> None:
        """An emoji on the person's latest message."""
        last = max((i for i, turn in enumerate(self.turns) if turn[0] == "user"), default=-1)
        if last < 0:
            return
        self.turns = [turn for i, turn in enumerate(self.turns) if not (i == last + 1 and turn[0] == "reaction")]
        self.turns.insert(last + 1, ("reaction", emoji))
        self._ensure_bubble()
        self.relayout(animate=False)

    @objc.python_method
    def show_preview(self, jpeg: bytes) -> None:
        """What Cornet's browser shows now: one picture under the person's message, replaced as the page changes."""
        self.preview_data = jpeg
        self.refresh_expanded(jpeg)
        view = getattr(self, "preview_view", None)
        if view is not None and view.superview() is not None and any(turn[0] == "preview" for turn in self.turns[-6:]):
            from AppKit import NSImage
            from Foundation import NSData
            image = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(jpeg, len(jpeg)))
            if image is not None:   # a frame: only the picture changes, so a live stream costs almost nothing
                view.setImage_(image)
                return
        last = max((i for i, turn in enumerate(self.turns) if turn[0] == "user"), default=-1)
        self.turns = [turn for i, turn in enumerate(self.turns) if not (turn[0] == "preview" and i < last)]   # an earlier request's picture is not this one's
        if not any(turn[0] == "preview" for turn in self.turns):
            self.turns.insert(self._after_request(), ("preview", ""))
        self._ensure_bubble()
        self.relayout(animate=False)

    @objc.python_method
    def _drop_thoughts(self) -> None:
        # The thought goes; the actions stay as a quiet record of what Cornet did (a click, a drag, text typed), so the person can always see it.
        self.turns = [("did", turn[1]) if turn[0] == "tool" else turn for turn in self.turns if turn[0] != "thought"]

    @objc.python_method
    def show_thought(self, text: str) -> None:
        """The model's reasoning so far, as one faint line of its latest words that fades toward the older ones. It lives only
        until an answer, a question or a plan replaces it."""
        words = " ".join(text.split())[-170:]
        words = words[words.find(" ") + 1:] if len(words) >= 170 and " " in words else words   # start on a whole word
        if not words:
            return
        if self.turns and self.turns[-1][0] == "thought":
            self.turns[-1] = ("thought", words)
        else:
            self.turns.append(("thought", words))
        self._ensure_bubble()
        self.relayout(animate=False)

    @objc.python_method
    def show_activity(self, line: str) -> None:
        """What Cornet is doing now: the last few tool uses as quiet rows under the request. Replaced by the answer, a question or
        a plan, like the thought line; the thought line gives way to it while work is happening."""
        self.turns = [turn for turn in self.turns if turn[0] != "thought"]
        if self.turns and self.turns[-1][0] == "tool":
            rows = (self.turns[-1][1].split("\n") + [line])[-ACTIONS_KEPT:]
            self.turns[-1] = ("tool", "\n".join(rows))
        else:
            self.turns.append(("tool", line))
        self._ensure_bubble()
        self.relayout(animate=False)

    @objc.python_method
    def show_plan(self, steps: list[str], done: int) -> None:
        """The plan as rows with a dot each: filled for a finished step, open for one still to do. Updates the rows already
        showing, so the dots fill in one by one as the plan runs."""
        self._drop_thoughts()
        rows = "\n".join(("●  " if i < done else "○  ") + step for i, step in enumerate(steps))
        index = next((i for i in range(len(self.turns) - 1, -1, -1) if self.turns[i][0] == "plan"), None)
        if index is not None and not any(role == "user" for role, _ in self.turns[index:]):
            self.turns[index] = ("plan", rows)
            if index > 0 and self.turns[index - 1][1].startswith("Cornet wants to follow"):   # approved: the question is over
                self.turns[index - 1] = ("assistant", "Following the plan:")
            if index + 1 < len(self.turns) and self.turns[index + 1][1].startswith("— Enter to approve"):
                del self.turns[index + 1]
        else:
            self.turns.append(("plan", rows))
        self._ensure_bubble()
        self.relayout()

    @objc.python_method
    def approval_key_ok(self) -> bool:
        """Return approves a pending action only while this card is the key window: Return typed in another app must never answer a
        question that is shown here (the event tap sees every key, in every app)."""
        return bool(self.bubble is not None and self.bubble.isVisible() and self.bubble.isKeyWindow())

    @objc.python_method
    def take_focus(self) -> None:
        """The approval question takes the keyboard so that Return answers it, and remembers who had it to hand it back."""
        from AppKit import NSApp, NSRunningApplication, NSWorkspace
        try:
            current = NSWorkspace.sharedWorkspace().frontmostApplication()
            if current is not None and current.processIdentifier() != NSRunningApplication.currentApplication().processIdentifier():
                self.focus_return = current
            NSApp.activateIgnoringOtherApps_(True)
            self.bubble.makeKeyAndOrderFront_(None)
        except Exception:
            pass   # no focus is better than a stuck question: Esc and the phone still answer

    @objc.python_method
    def give_back_focus(self) -> None:
        previous, self.focus_return = getattr(self, "focus_return", None), None
        if previous is not None:
            try:
                previous.activateWithOptions_(2)   # NSApplicationActivateIgnoringOtherApps
            except Exception:
                pass

    @objc.python_method
    def show_confirm(self, prompt: str, plan: list[str] | None = None) -> None:
        # The action prompt waits for Enter or Esc on the event tap, so no auto-hide here; the field
        # sleeps meanwhile so a typed reply cannot race the approval key.
        self._drop_thoughts()
        self.can_reply = False
        if plan:   # a long plan: its steps as rows, then the question
            self.turns.append(("assistant", "Cornet wants to follow this plan:"))
            self.turns.append(("plan", "\n".join("○  " + step for step in plan)))
            self.turns.append(("assistant", "— Enter to approve, Esc to decline"))
        else:
            self.turns.append(("assistant", prompt + "\n— Enter to approve, Esc to decline"))
        self.spins = False
        self.end_dots()
        self.field.setEnabled_(False)
        self.typing = False  # focus is gone; the tap treats Esc as the approval answer again
        self._ensure_bubble()
        self.relayout()
        self.take_focus()   # Return answers the question only while this card is the key window

    @objc.python_method
    def stop_thinking(self, timeout: float = 0.0, interrupted: bool = False) -> None:
        # The request is over: its answer was shown on the way, or the agent was interrupted or returned nothing.
        self._drop_thoughts()
        self.can_reply = True
        self.working = False
        self.spins = False
        self.end_dots()
        self._ensure_bubble()
        self.relayout()
        if timeout and timeout > 0:  # the interrupt path re-arms the usual auto-hide
            self.start_watcher(timeout)
        self.release_queue(interrupted)

    @objc.python_method
    def show_failure(self, text: str, link: tuple[str, str] | None = None) -> None:
        # Surface a failed turn inside the conversation instead of leaving the spinner running. `link` = (label, address): a row that opens it.
        self.turns.append(("assistant", f"({text})"))
        if link:
            self.turns.append(("link", f"{link[0]}\n{link[1]}"))
        self.stop_thinking()

    def openLink_(self, sender) -> None:
        position = int(sender.tag())
        if 0 <= position < len(self.link_urls):
            address = self.link_urls[position]
            if address.startswith("cornet-settings:"):   # one of Cornet's own Settings tabs
                from cornet.workflows import bus
                if bus.open_settings:
                    bus.open_settings(address.partition(":")[2])
                return
            from AppKit import NSURL, NSWorkspace
            NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(address))

    def dismiss(self) -> None:
        self.give_back_focus()
        self.typing = False  # the field is gone: Esc belongs to the agent again
        self.working = False
        self.queued = []
        while not self.followups.empty():   # a typed follow-up for a conversation that is over must not start the next one
            self.followups.get_nowait()
        self.stop_watcher()
        self.end_dots()
        if self.bubble is None or not self.bubble.isVisible():
            return
        self.fade_token = getattr(self, "fade_token", 0) + 1
        token = self.fade_token

        def hide() -> None:
            if token == self.fade_token:   # a new conversation may have started during the fade
                self.bubble.orderOut_(None)
                self.bubble.setAlphaValue_(1.0)

        def fade(context) -> None:   # a block must return nothing: a tuple here made dismiss() raise and strand the agent
            context.setDuration_(0.18)
            self.bubble.animator().setAlphaValue_(0.0)

        NSAnimationContext.runAnimationGroup_completionHandler_(fade, hide)

    def closeCard_(self, sender) -> None:
        self.dismiss()
