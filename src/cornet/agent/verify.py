"""The end check: before Cornet says a task is done, a tool-less judge (the assistant model or Jev) compares the screen with the
request; what the person hears when it never passes; the question when Cornet is stuck."""

import io
import json
import re
import threading

import numpy as np
from PIL import Image
from strands import Agent

from cornet import tracing
from cornet.agent import exclusions
from cornet.agent.observe import CHANGED, NOTICEABLE, thumbnail
from cornet.agent.prompts import STRUGGLE_SYSTEM, VERIFY_SYSTEM


MAX_CHECKS = 4  # ponytail: fixed; end-of-task checks per request, after which it ends saying it cannot confirm
CLARIFY_AT = 3   # ponytail: fixed; after this many end checks that said no, Cornet stops and asks the user what to do (with suggested answers)
VERIFY_ROUNDS = 4  # ponytail: fixed; after an action, check the screen against the request at most this many times


def parse_verdict(answer: str) -> str | None:
    """None when the checker says the task is finished, else the sentence telling what is not. Its last RESULT: line counts; the
    checklist above it is only its own thinking."""
    verdicts = [line.strip() for line in answer.splitlines() if line.strip().upper().startswith("RESULT:")]
    if verdicts:
        verdict = verdicts[-1][len("RESULT:"):].strip()
        if verdict.upper().startswith("YES"):
            return None
        missing = verdict.split("-", 1)[1].strip() if "-" in verdict else ""
        return missing or "I could not finish this."
    if answer.upper().startswith("YES"):   # an answer in the old shape
        return None
    lines = [line.strip() for line in answer.splitlines() if line.strip()]
    return lines[1] if len(lines) > 1 else "I could not finish this."


class VerifyMixin:
    """End-of-task checks for Cornet (core.py turn() runs them)."""

    def defer_check(self, final: bool) -> bool:
        """The agent just asked for a fresh look at the screen: the screen it would be judged on is already out of date and the next round
        brings the new one, so the end check waits for that round (traces: 115 of 189 checks ran right after a look request and sent a
        text-only 'not finished' nudge that made the agent look again). Not on the last round, when stopped, or over budget."""
        return bool(self.looked and not final and not self.stopped() and not self.over_budget())

    def opened_only(self) -> bool:
        """The request so far was nothing but opening apps, and the code saw each one come to the front: there is nothing left to check."""
        return bool(self.task_calls and self.task_calls == self.opened_ok and not self.held)

    @staticmethod
    def _for_user(missing: str) -> str:
        """What the person hears when the check never passes. A check's reason is an instruction for the model ("Select or toggle it, then look again"):
        it is turned into a plain statement of what could not be confirmed, never read out as it is."""
        from cornet.agent import jev_check
        key = next((k for k, text in jev_check.REMEDY.items() if text == missing), None)
        if key is not None:
            reason = jev_check.USER_REASON.get(key, "")
            return "I did what you asked, but I could not confirm it worked" + (f": {reason}." if reason else " from what I could see.")
        if missing.startswith("I could not confirm"):
            return missing
        return f"I could not confirm it worked: {missing}"

    def _ask_for_help(self, request: str, missing: str) -> None:
        """Stuck after several checks that said no: one question to the user and a few answers to tap, not another round of the same."""
        question, options = "", []
        try:
            writer = Agent(model=self.model, system_prompt=STRUGGLE_SYSTEM, callback_handler=None,
                           trace_attributes={"session.id": self.session_id, "cornet.role": "struggle"})
            reply = writer([{"text": f"Request: {request}\nWhat the checks keep saying: {missing}\nActions taken (oldest first): " + "; ".join(self.action_log[-12:])}])
            self._add_spent(reply)
            data = json.loads(re.search(r"\{.*\}", str(reply), re.S).group(0))
            question = str(data.get("question", "")).strip()
            options = [str(o).strip() for o in data.get("options", []) if str(o).strip()][:3]
        except Exception:
            pass   # the plain version below
        if not question or len(options) < 2:
            question = f"I could not finish this: {self._for_user(missing)} How should I go on?"
            options = ["Try a different way", "Stop here"]
        tracing.event("clarify", question=question, options=options, no_count=self.no_count)
        self.clarify_fn(question, options)

    def _resolve(self, result):
        # Answers the confirmation prompts an action raised, until the agent is done.
        while result.stop_reason == "interrupt":
            approved = self.confirm_fn([i.reason for i in result.interrupts])
            result = self.agent([{"interruptResponse": {"interruptId": i.id,
                                                        "response": "yes" if approved else "no"}}
                                 for i in result.interrupts])
        return result

    def _checked(self, request: str) -> str | None:
        """One end-of-task check, counted: past the limit for a request it stops asking and says it cannot confirm the task."""
        self.checks += 1
        if self.checks > MAX_CHECKS or self.over_budget():
            return self.last_missing or "I could not confirm that this is finished."
        self.last_missing = self._verify(request) or ""
        if self.last_missing:
            self.no_count += 1
        return self.last_missing or None

    def _verify(self, request: str) -> str | None:
        """The end check (see _judge); it remembers the screen and the no it gave, so an unchanged screen is not judged twice."""
        missing = self._judge(request)
        self.last_check = (self._check_now, missing) if missing and self._check_now is not None else None
        return missing

    def _text_only_check(self, request: str, facts: str, actions: str) -> None:
        """Shadow run of the end check on the facts and actions alone, with no screenshot: only logged, to learn how often it would have
        agreed with the picture before it is trusted to skip it."""
        try:
            from cornet.agent import jev_check
            result = self.jev_judge(request, None, facts, actions)
            if result is not None:
                tracing.event("verify_text", p_done=round(result["p"], 3), missing=result["missing"], missing_p=round(result["missing_p"], 2))
        except Exception:
            pass

    def _judge(self, request: str) -> str | None:
        # One judge per request, chosen in Settings: the assistant model (a separate, tool-less call with no history that only judges the
        # screen) or Jev (a fast yes/no with a reason picked from a list). None means finished.
        try:
            shot = self.screen()
        except exclusions.AppShowing as hidden:   # an excluded app is on screen: no screenshot, so nothing can be checked
            return exclusions.REFUSE_LOOK.format(hidden.app)
        try:
            now = thumbnail(Image.open(io.BytesIO(shot)))
        except Exception:
            now = None
        self._check_now = now
        before = self.last_check
        if now is not None and before is not None and before[1] and (np.abs(before[0] - now) > CHANGED).mean() < NOTICEABLE:
            tracing.event("verify", request=request, engine="same", finished=False, answer=before[1])   # the same screen as the last no: the same no, no call
            return before[1]
        tracing.image(shot, "check")
        facts = ""
        if self.desk is not None:
            try:
                facts = f"\nFacts: {self.desk.where()}\nWords on screen: " + " | ".join(self.desk.text(limit=40).splitlines()[1:])[:700]
            except Exception:
                facts = ""   # the check still works from the picture alone
        actions = self.plain_actions()
        if self.jev_judge is not None:
            from cornet.agent import jev_check
            threading.Thread(target=self._text_only_check, args=(request, facts, actions), daemon=True).start()   # shadow: the same question without the picture
            judged = jev_check.verdict(self.jev_judge(request, shot, facts, actions))
            if judged is not None:
                tracing.event("verify", request=request, engine="jev", finished=judged[0], answer=judged[1], facts=facts[:500], actions=actions[-500:])
                if judged[0]:
                    return None
                # Jev's quick "no" is often wrong on one picture (a window that is gone leaves nothing to see): the assistant model, which also sees the
                # screen from before the first action, has the last word. If it cannot answer, Jev's no stands.
                try:
                    missing = self._assistant_check(request, shot, facts, actions)
                except Exception as problem:
                    tracing.event("verify_second_opinion", error=f"{type(problem).__name__}: {problem}"[:100])
                    return judged[1]
                tracing.event("verify_second_opinion", agrees=missing is not None, answer=missing or "")
                return missing
            tracing.event("verify_fallback", why="Jev gave no answer: the assistant model checks instead")
        return self._assistant_check(request, shot, facts, actions)

    def plain_actions(self) -> str:
        """What was done, for the judges. The state a step left behind (`=> Dialog ...`, written right after it) is a past state by the time the end check
        runs, and a judge reads it as the present: only a script's own answer is kept."""
        kept = []
        for entry in self.action_log:
            head, arrow, note = entry.partition(" => ")
            kept.append(entry if arrow and note.startswith("result:") else head)
        typed = "".join(f'\nText typed, in full: "{text[:800]}"' for text in self.typed_log)   # the screen shows a long line cut at the window's edge; this is what was sent
        worked = "; ".join(self.work_log)   # searched, read, made: the end check once said "no web search was run" of a request whose search had run
        return "; ".join(kept) + typed + (f"\nLooked up or made (not on the screen): {worked}" if worked else "")

    def _assistant_check(self, request: str, shot: bytes, facts: str, actions: str) -> str | None:
        """The assistant model as the judge: None when it says the request is finished, else the sentence telling what is not. It sees the screen now and,
        when there is one, the screen from before the first action."""
        checker = Agent(model=self.model, system_prompt=VERIFY_SYSTEM, callback_handler=None,
                        trace_attributes={"session.id": self.session_id, "cornet.role": "verifier"})
        pictures = [{"image": {"format": "jpeg", "source": {"bytes": shot}}}]
        note = ""
        if self.before_shot and self.before_shot != shot:
            pictures.insert(0, {"image": {"format": "jpeg", "source": {"bytes": self.before_shot}}})
            note = ("\nThe first picture is the screen before the first action; the second is the screen now. Judge the request by the second, "
                    "using the first to see what changed.")
        reply = checker(pictures + [{"text": f"Request: {request}{facts}\nActions taken so far (oldest first): {actions}{note}"}])
        self._add_spent(reply)
        answer = str(reply).strip()
        tracing.event("verify", request=request, answer=answer)
        return parse_verdict(answer)
