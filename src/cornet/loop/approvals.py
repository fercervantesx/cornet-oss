"""Asking the person before an action: the words for each action in English and Spanish, and the yes the answer must contain."""

import re
import threading
import time
import urllib.parse

import numpy as np
from AppKit import NSScreen

from cornet import tracing
from cornet.agent import alerts, fastpath, jevnet, local_model, localjev
from cornet.loop import alert_press
from cornet.keys import get_key
from cornet.loop.perform import perform
from cornet.loop.speaking import speak
from cornet.loop.state import DESK
from cornet.settings import approval_mode
from cornet.voice import level
from cornet.voice.audio_devices import open_input, resample, usable_input


CONFIRM_SECONDS = 4  # ponytail: fixed listening window for the spoken yes/no
CONFIRM_PAUSE = 0.8   # seconds of quiet between Cornet finishing its question and the microphone opening, like a person waiting for the other to take a turn
CONFIRM_SILENT_TIMEOUT = 600.0  # the approval card on the Mac waits this long for a click; silence is a no
CONFIRM_REMOTE_TIMEOUT = 120.0  # the phone answers the confirm card within this; silence is a no
YES = re.compile(r"\b(yes|yeah|yep|ok|okay|confirm|sí|si|vale|claro)\b", re.IGNORECASE)  # si unaccented: Whisper drops accents
NO = re.compile(r"\b(no|nope|nah|stop|cancel|don't|do not|never)\b", re.IGNORECASE)
CONFIRM = {"en": "I am about to {}. Say yes to continue.", "es": "Voy a {}. Di sí para continuar."}
ACTION_WORDS = {
    "en": {"click": "click", "double_click": "double-click", "drag": "drag", "type_text": "type {}", "press_key": "press {}", "scroll": "scroll",
           "open_app": "open {}", "open_url": "open {}", "press_control": "press the {}", "type_into": "type {} into the {}", "scroll_to": "scroll to the {}", "choose_option": "choose {1} in the {0}",
           "plan": "follow a plan of {} steps: {}", "continue": "go on beyond {} steps",
           "browser_click": "click {} on the web page", "browser_fill": "type {1} into {0} on the web page", "browser_select": "choose {1} in {0} on the web page",
           "browser_check": "tick or untick {} on the web page", "browser_open": "open {} in the browser", "browser_switch": "switch to another browser tab",
           "click_label": "click {}", "set_value": "set {0} to {1}", "run_script": "run a {0} script to {1}", "run_python": "run Python to do this", "code_task": "start a coding session in {0}: {1}"},
    "es": {"click": "hacer clic", "double_click": "hacer doble clic", "drag": "arrastrar", "type_text": "escribir {}", "press_key": "pulsar {}", "scroll": "desplazar",
           "open_app": "abrir {}", "open_url": "abrir {}", "press_control": "pulsar {}", "type_into": "escribir {} en {}", "scroll_to": "desplazar hasta {}", "choose_option": "elegir {1} en {0}",
           "plan": "seguir un plan de {} pasos: {}", "continue": "seguir más allá de {} pasos",
           "browser_click": "hacer clic en {} de la página web", "browser_fill": "escribir {1} en {0} de la página web", "browser_select": "elegir {1} en {0} de la página web",
           "browser_check": "marcar o desmarcar {} de la página web", "browser_open": "abrir {} en el navegador", "browser_switch": "cambiar a otra pestaña del navegador",
           "click_label": "hacer clic en {}", "set_value": "poner {0} en {1}", "run_script": "ejecutar un script de {0} para {1}", "run_python": "ejecutar Python para esto", "code_task": "iniciar una sesión de código en {0}: {1}"},
}


def site(url: str) -> str:
    """What to say for a link: the site (shop.example), never the address: nobody follows a spoken query string."""
    host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
    return host or url[:40]


def describe(reason: dict, lang: str) -> str:
    action, data = reason["action"], reason["input"]
    if action == "type_text":
        return ACTION_WORDS[lang][action].format(repr(data["text"]))
    if action == "press_key":
        return ACTION_WORDS[lang][action].format("+".join([*(data.get("modifiers") or []), data["key"]]))
    if action == "open_app":
        return ACTION_WORDS[lang][action].format(data["name"])
    if action == "open_url":
        return ACTION_WORDS[lang][action].format(site(data["url"]))
    if action in ("press_control", "scroll_to"):   # "press the button 'Save'", not an anonymous reference
        return ACTION_WORDS[lang][action].format(DESK.describe(data["ref"]))
    if action == "type_into":
        return ACTION_WORDS[lang][action].format(repr(data["text"]), DESK.describe(data["ref"]))
    if action == "choose_option":
        return ACTION_WORDS[lang][action].format(DESK.describe(data["ref"]), repr(data["option"]))
    if action == "plan":
        steps = data["steps"]
        return ACTION_WORDS[lang][action].format(len(steps), "; ".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))
    if action == "continue":
        return ACTION_WORDS[lang][action].format(data["steps"])
    label = reason.get("label") or str(data.get("ref", ""))
    try:   # actions added later may not have wording in every language yet: say something plain, never fail
        if action == "browser_click" or action == "browser_check":
            return ACTION_WORDS[lang][action].format(label)
        if action == "browser_fill":
            return ACTION_WORDS[lang][action].format(label, repr(data.get("text", "")))
        if action == "browser_select":
            return ACTION_WORDS[lang][action].format(label, repr(data.get("option", "")))
        if action == "browser_open":
            return ACTION_WORDS[lang][action].format(site(data.get("url", "")))
        if action == "click_label":
            return ACTION_WORDS[lang][action].format(repr(data.get("text", "")))
        if action == "set_value":
            return ACTION_WORDS[lang][action].format(DESK.describe(data["ref"]), repr(data.get("value", "")))
        if action == "run_script":
            return ACTION_WORDS[lang][action].format(data.get("language", "script"), data.get("purpose", "do something"))
        if action == "code_task":
            return ACTION_WORDS[lang][action].format(data.get("project", "a project"), str(data.get("task", ""))[:140])
    except (KeyError, IndexError):
        pass
    return ACTION_WORDS[lang].get(action) or action.replace("_", " ")


class ApprovalsMixin:
    """Asking the person for VoiceLoop (voice_loop.py): approvals by voice, on the card or on the phone, questions with answers
    to tap, and alerts from other apps that are in the way."""

    def approvals_bypassed(self) -> bool:
        """Whether nothing asks: the global "Bypass" mode, or a workflow run whose policy is never to ask. A run's own policy beats the global setting either way."""
        policy = self.state.get("run_policy")
        return policy["mode"] == "never_ask" if policy else approval_mode(self.get_settings()) == "bypass"

    def jev_key(self):
        if self.get_settings().get("local_decisions") and local_model.SERVER.running():   # the decision questions go to Cornet's own engine, on this Mac
            return localjev.Local(local_model.SERVER.url)
        if self.get_settings().get("provider") == "local":   # a model on this Mac: nothing about the request leaves it, not even the small decision questions
            return None
        return jevnet.credential(lambda: get_key("typesafe"))   # None without the person's own TypeSafe key: the rules decide

    def jev_shot(self) -> bytes | None:
        """The screen for a Jev question, or None when it cannot be taken: an excluded app is showing, or no key (local models send nothing)."""
        key = self.jev_key()
        if not key or isinstance(key, localjev.Local):   # the local engine runs without its image part: no picture to take
            return None
        try:
            return self.fresh_jpeg()
        except Exception:
            return None   # excluded app on screen or no permission: the question goes without a picture

    def alert_check(self, touched: set, request: str):
        """An alert from an app this request has not touched, over the work. Read through accessibility, or from a picture of its window when that has
        nothing (a system permission prompt). With approvals on bypass a permission prompt is allowed here and now. Otherwise it is closed when Jev says it
        is only information and a plain dismissal exists, or the person is asked once, with the alert's own buttons to tap (alerts.py).
        (kind, for the agent, for the user), or None."""
        screens = NSScreen.screens()
        main = screens[0].frame().size if screens else None
        found = alerts.foreign_alert(touched | {n.lower() for n in fastpath.EXCLUDED}, (main.width, main.height) if main else (1e9, 1e9))
        if found is None:
            return None
        info = alerts.read_alert(DESK, found.owner) if DESK is not None else None
        if info is None or not info.message:   # accessibility has nothing: read the window's own picture
            seen = alerts.read_alert_screen(found)
            if seen is not None:
                info = seen if info is None else alerts.Alert(info.owner, seen.message or info.message, info.buttons or seen.buttons, "both")
        label = f"{found.owner}: {info.message[:90]}" if info and info.message else found.owner
        key = (request, found.owner, info.message if info else "")
        again = self.alert_seen.get(key, 0)
        self.alert_seen[key] = again + 1
        words = (info.message if info else "")[:160]
        if again >= 3:   # pressed more than twice and it is still there: pressing again will not help, the person has to
            return ("stop", f"Stop. The alert from {found.owner} ({words}) is still open: pressing its button did not close it. Tell the person plainly which button to click themselves, then stop. Do not press it again.", "")
        said_allow = alerts.user_said_allow(request) and info is not None and alerts.affirmative(info) is not None
        if self.approvals_bypassed() or said_allow:   # never ask (or the person just said "allow"): deal with it here and now   # never ask: deal with any alert here and now, so a person who is away is never left with a blocked task
            if info is not None and info.buttons:
                pick = alerts.affirmative(info) or alerts.carry_on(info, request, self.jev_key(), shot=self.jev_shot())
                how = f"\"{pick[1]}\" was pressed" if pick else ""
            else:   # nothing readable at all: the alert's default button, with the Return key
                pick, how = ("@key:return", "Return"), "the Return key (its default button) was pressed"
            if pick:
                kind = "asked for a permission" if alerts.is_permission(info) else "was in the way"
                why = "the person said to allow it" if said_allow and not self.approvals_bypassed() else "approvals are on bypass"
                reason = "because Cornet is set to never ask" if self.approvals_bypassed() else "because the person said to allow it"
                how_pressed = self.press_verified(found, pick, touched)   # the name of the way that closed it, or None
                tracing.event("alert", owner=found.owner, text=words, button=pick[1], decision="allow" if how_pressed else "press_failed", why=why, via=how_pressed or "", source=info.source if info else "none")
                if how_pressed:
                    return ("closed", f"An alert from {found.owner} {kind} (\"{words}\") and, {reason}, {how}. It closed. Look at the screen again, then carry on with the request.",
                            f"An alert from {found.owner} {kind} ({words[:100]}) and I pressed {pick[1]}: {why}.")
                if again == 0:
                    self.notify_person("Cornet needs you", f"Click {pick[1]} on the {found.owner} prompt: Cornet cannot press it.")
                return ("stop", f"Stop. An alert from {found.owner} is open (\"{words}\"). Pressing \"{pick[1]}\" did not close it (macOS may not let Cornet press this one). Tell the person plainly: they need to click \"{pick[1]}\" "
                                "themselves, then ask again. Do not press it again and do not search for another way round it.",
                        f"{found.owner} is asking: {words[:100]}. I could not press {pick[1]}: please click it yourself." if again == 0 else "")
        verdict = alerts.judge(info, request, self.jev_key(), shot=self.jev_shot()) if info is not None and again == 0 and self.cornet.alerts_closed < alerts.MAX_CLOSED else alerts.Verdict(False, why="it came back or it could not be read")
        if verdict.ok:
            try:
                self.press_alert(verdict.ref, raising=True)
                return ("closed", f"An alert from {found.owner} was in the way: \"{words}\". It was only information and was closed with \"{verdict.label}\". "
                                  "Look at the screen again, then carry on with the request.",
                        f"By the way, an alert from {found.owner} was in the way and I closed it ({verdict.label}): {words[:120]}")
            except Exception:
                pass   # could not press it: the user decides
        says = (f"\"{info.message[:200]}\" with the buttons {', '.join(l for _, l in info.buttons)}" if info and info.message else "an alert with no readable text")
        asked = bool(info and info.buttons) and again == 0
        if asked:   # the person decides, once, with the alert's own buttons to tap (card and phone); the answer comes back as the next message
            options = [f"Click {name}" for _, name in info.buttons[:3]] + ["Leave it alone"]
            self.state["alert_choices"] = {option: (info.buttons[i][0] if i < len(info.buttons[:3]) else "", info.buttons[i][1] if i < len(info.buttons[:3]) else "", found.owner)
                                           for i, option in enumerate(options)}
            self.clarify(f"{found.owner} is asking: \"{words or 'something I could not read'}\". What should I do?", options)
        return ("stop", f"Stop. An alert from {found.owner} is open over the work ({says}), and it is not something to close on the user's behalf ({verdict.why}). "
                        "Do nothing more and do not say anything yourself: the user has been asked on the screen what to do with it.",
                "" if asked or again else f"An alert from {found.owner} is in the way ({verdict.why}): {(info.message if info else '')[:160]}. Deal with it and ask me again.")

    def alert_gone(self, found, touched: set) -> bool:
        screens = NSScreen.screens()
        main = screens[0].frame().size if screens else None
        again = alerts.foreign_alert(touched | {n.lower() for n in fastpath.EXCLUDED}, (main.width, main.height) if main else (1e9, 1e9))
        return again is None or again.number != found.number

    def press_verified(self, found, pick: tuple, touched: set) -> str | None:
        """Presses the alert's button and checks that the alert is really gone, trying the next way if it is not: the name of the way that worked, or None."""
        ref, label = pick
        strategies = [("press", lambda: self.press_alert(ref, raising=True))]
        if ref != "@key:return":
            strategies.append(("accessibility", lambda: alert_press.system_events_press(found.owner, label)))
        return alert_press.press_until_gone(strategies, lambda: self.alert_gone(found, touched))

    def press_alert(self, ref: str, raising: bool = False) -> bool:
        """Presses one button of an alert: by its accessibility reference, or at the spot OCR found ("@screen:x,y"). False (or the error, with `raising`) when it fails."""
        try:
            if ref == "@key:return":
                self.run_on_main(perform, "press_key", {"key": "return", "modifiers": []}, (1, 1), {}, {}, self.interrupt.is_set)
            elif ref.startswith("@screen:"):
                x, y = (float(v) for v in ref[len("@screen:"):].split(","))
                self.run_on_main(perform, "click_screen", {"x": x, "y": y}, (1, 1), {}, {}, self.interrupt.is_set)
            else:
                DESK.click(ref)
            time.sleep(0.5)
            return True
        except Exception:
            if raising:
                raise
            return False

    def take_alert_choice(self, question: str) -> str | None:
        """The person tapped one of the answers offered for an alert: press it (or leave the alert alone) and say what the request now is. None for any other message."""
        choices = self.state.pop("alert_choices", None)
        pick = (choices or {}).get(question.strip())
        if pick is None:
            return None
        ref, name, owner = pick
        if not ref:
            return f"(The person chose to leave the alert from {owner} alone.) Do not touch it. Say plainly what you could not do because of it, and stop."
        pressed = self.press_alert(ref)
        return (f"(The person chose to click \"{name}\" on the alert from {owner}, and it was {'clicked' if pressed else 'not clicked: it could not be pressed'}.) "
                + (f"Carry on with the earlier request: {self.state.get('last_task', '')}" if pressed else "Tell them it could not be pressed and stop."))

    def clarify(self, question: str, options: list) -> None:
        # Stuck: one question and a few answers to tap (buttons on the phone, rows on the card). The answer comes as the next request.
        self.state["just_asked"] = True
        self.say(question)
        if self.state.get("run_policy"):   # a workflow run: the person is away, so a notification says that something waits for them
            self.notify_person(self.state["run_policy"]["name"], "Needs you: " + question[:160])
        phone = self.remote_server is not None and (self.state["remote_on"] or self.remote_server.connected())   # a phone that is connected gets the choices even when the request began at the Mac: the person may be away
        if phone:
            self.remote_server.notify("suggestions", options=options)
        if self.state["card"] and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_suggestions, options)

    def confirm_in_a_run(self, reasons: list, policy: dict) -> bool:
        """An unattended workflow reached something that asks. "Only read" declines it. Otherwise the person is asked where they can answer (the phone when it is connected, else the
        card), told by a Mac notification, and given the time the workflow allows; no answer is a no."""
        prompt = CONFIRM[self.state["lang"]].format(", then ".join(describe(r, self.state["lang"]) for r in reasons))
        tracing.event("workflow_ask", name=policy["name"], what=prompt[:120], mode=policy["mode"])
        if policy["mode"] == "read_only":
            return False
        waiter = {"event": threading.Event(), "yes": False}
        self.pending["waiter"] = waiter
        self.notify_person(policy["name"], "Needs your OK: " + prompt[:160])
        phone = self.remote_server is not None and self.remote_server.connected()
        if phone:
            self.remote_server.notify("confirm_request", text=f"{policy['name']}: {prompt}")
        elif self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_confirm, f"{policy['name']}: {prompt}", None)
        answered = waiter["event"].wait(policy["wait_min"] * 60)
        self.pending["waiter"] = None
        if phone:
            self.remote_server.notify("status", text="acting" if answered and waiter["yes"] else "declined: nothing was done")
        elif self.ask_ui is not None:
            self.run_on_main(self.ask_ui.dismiss)
        return bool(answered and waiter["yes"] and not self.interrupt.is_set())

    def notify_person(self, title: str, body: str) -> None:
        """A Mac notification (a card where notifications are not available); the workflow mixin supplies the notifier."""
        notifier = getattr(self, "notifier", None)
        if notifier is not None:
            notifier.post(title, body)

    def confirm(self, reasons: list) -> bool:
        if self.state.get("run_policy"):
            return self.confirm_in_a_run(reasons, self.state["run_policy"])
        if self.state["remote_on"] and self.remote_server is not None:
            # On a remote turn only the phone can approve (PROTOCOL.md): no spoken yes/no, no
            # keyboard. Silence past the deadline counts as a decline.
            prompt = CONFIRM[self.state["lang"]].format(", then ".join(describe(r, self.state["lang"]) for r in reasons))
            self.remote_server.notify("confirm_request", text=prompt)
            waiter = {"event": threading.Event(), "yes": False}
            self.pending["waiter"] = waiter
            answered = waiter["event"].wait(CONFIRM_REMOTE_TIMEOUT)   # set by a yes AND by a no: only waiter["yes"] says which
            self.pending["waiter"] = None
            approved = answered and waiter["yes"] and not self.interrupt.is_set()
            if approved:
                self.remote_server.notify("status", text="acting")   # also tells the phone the answer arrived
            elif answered:   # declined by button or stopped
                self.remote_server.notify("status", text="declined: nothing was done")
            else:            # the phone never answered
                self.remote_server.notify("error", text="the confirmation timed out; the action was not done")
            return approved
        if self.state["silent"] and self.ask_ui is not None:
            # The no-talk flow confirms by keyboard instead of a spoken yes/no.
            prompt = CONFIRM[self.state["lang"]].format(", then ".join(describe(r, self.state["lang"]) for r in reasons))
            plan = next((r["input"]["steps"] for r in reasons if r["action"] == "plan"), None)
            self.run_on_main(self.ask_ui.show_confirm, prompt, plan)
            waiter = {"event": threading.Event(), "yes": False}
            self.pending["waiter"] = waiter
            answered = waiter["event"].wait(CONFIRM_SILENT_TIMEOUT)
            self.pending["waiter"] = None
            if not answered:   # nobody came back to the card: that is a no, not a task stuck for good
                waiter["yes"] = False
            if waiter["yes"] and not self.interrupt.is_set():
                self.run_on_main(self.ask_ui.show_thinking)  # the agent keeps working on the approval
            else:
                self.run_on_main(self.ask_ui.dismiss)
            return waiter["yes"] and not self.interrupt.is_set()
        lang = self.state["lang"]
        prompt = CONFIRM[lang].format(", then ".join(describe(r, lang) for r in reasons))
        self.drain_speech()
        self.status("speaking")
        speak(prompt, self.tts, lang, self.caption)
        chunks: list = []
        try:   # the microphone opens while the beat of quiet passes, so "listening" is shown when it really is, and its level moves the bars like any other listening
            stream, rate = open_input(usable_input(self.state["mic"]), lambda indata, *_: (chunks.append(indata.copy()), level.push(indata)))
        except RuntimeError:
            return False
        try:
            if self.interrupt.wait(CONFIRM_PAUSE):   # a beat before listening; Esc during it counts as no
                return False
            chunks.clear()   # whatever the microphone heard while Cornet was still finishing its question (its own "say yes" must never count as an answer)
            self.status("listening (confirm)")
            for attempt in (1, 2):   # silence is not an answer: one more window before it counts as no
                if self.interrupt.wait(CONFIRM_SECONDS):
                    return False
                audio = np.concatenate(chunks)[:, 0] if chunks else np.zeros(1, dtype="float32")
                chunks.clear()
                segments, _ = self.main_whisper().transcribe(resample(audio, rate), language=lang)   # a yes or no: Whisper is enough
                heard = " ".join(s.text for s in segments).strip()
                tracing.event("confirm_heard", text=heard[:80], attempt=attempt)   # so "I said yes" can be checked against what Cornet heard
                if YES.search(heard):
                    return True
                if attempt == 2 or NO.search(heard):   # a clear no ends it; a stray syllable or silence is not an answer, so it gets a second window
                    return False
        finally:
            stream.stop()
            stream.close()
            level.reset()
