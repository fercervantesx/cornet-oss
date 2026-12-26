from types import SimpleNamespace

from cornet.agent import alerts
from cornet.loop import approvals

WINDOW = alerts.Window("Final Cut Pro", "", 77, {"X": 400.0, "Y": 300.0, "Width": 260.0, "Height": 200.0})
# What OCR sees in the system's "access data from other apps" prompt: (text, left, top, right, bottom) as fractions of the window, top-left origin
LINES = [("“Final Cut Pro” would like to access data from other apps.", 0.08, 0.10, 0.92, 0.22), ("Keeping app data separate makes it easier to manage your privacy and security.", 0.08, 0.26, 0.92, 0.46),
         ("Don't Allow", 0.08, 0.72, 0.46, 0.84), ("Allow", 0.54, 0.72, 0.92, 0.84)]


def test_an_alert_accessibility_cannot_read_is_read_from_its_window_picture_with_the_spots_of_its_buttons():
    found = alerts.read_alert_screen(WINDOW, capture=lambda number: b"png", read=lambda picture: LINES)
    assert found.source == "screen" and "would like to access data from other apps" in found.message
    assert [label for _, label in found.buttons] == ["Don't Allow", "Allow"]
    allow = dict((label, ref) for ref, label in found.buttons)["Allow"]
    x, y = (float(v) for v in allow[len("@screen:"):].split(","))
    assert (round(x), round(y)) == (400 + round(0.73 * 260), 300 + round(0.78 * 200))      # the centre of the Allow button, in screen points
    assert alerts.read_alert_screen(WINDOW, capture=lambda number: None, read=lambda picture: LINES) is None   # no picture of it: nothing is guessed


def test_a_permission_prompt_is_recognised_and_the_button_that_grants_it_is_chosen():
    found = alerts.parse_screen(WINDOW, LINES)
    assert alerts.is_permission(found) and alerts.affirmative(found)[1] == "Allow"
    plain = alerts.Alert("Mail", "Your message was sent.", [("e1", "OK")])
    assert not alerts.is_permission(plain)
    assert alerts.affirmative(alerts.Alert("X", "", [("a", "Allow Once"), ("b", "Allow"), ("c", "Don't Allow")]))[1] == "Allow Once"   # the narrowest grant first
    assert alerts.affirmative(alerts.Alert("X", "", [("a", "Don't Allow")])) is None


class Loop(approvals.ApprovalsMixin):
    def __init__(self, mode):
        self.mode, self.pressed, self.asked = mode, [], []
        self.alert_seen, self.state = {}, {}
        self.cornet = SimpleNamespace(alerts_closed=0)

    def get_settings(self):
        return {"approval_mode": self.mode}

    def jev_key(self):
        return None

    def jev_shot(self):
        return None

    def press_alert(self, ref, raising=False):
        self.pressed.append(ref)
        return True

    gone = True   # whether the alert is gone after a press (a system prompt may ignore the click)

    def alert_gone(self, found, touched):
        return self.gone

    def notify_person(self, title, body):
        self.told = (title, body)

    def clarify(self, question, options):
        self.asked.append((question, options))


def arrange(monkeypatch):
    monkeypatch.setattr(approvals.alerts, "foreign_alert", lambda known, screen: WINDOW)
    monkeypatch.setattr(approvals.alerts, "read_alert", lambda desk, owner: None)
    monkeypatch.setattr(approvals.alerts, "read_alert_screen", lambda window: alerts.parse_screen(window, LINES))
    monkeypatch.setattr(approvals, "DESK", object())


def test_on_bypass_any_alert_with_a_button_that_carries_on_is_dealt_with_not_only_permission_prompts(monkeypatch):
    arrange(monkeypatch)
    info = alerts.Alert("Mail", "Your message was sent.", [("e1", "OK")])
    monkeypatch.setattr(approvals.alerts, "read_alert", lambda desk, owner: info)
    loop = Loop("bypass")
    kind, for_agent, _ = loop.alert_check({"davinci"}, "write the reply")
    assert kind == "closed" and loop.pressed == ["e1"] and "was in the way" in for_agent and "asked for a permission" not in for_agent
    other = alerts.Alert("Pages", "Do you want to delete this document?", [("a", "Delete"), ("b", "Cancel")])
    monkeypatch.setattr(approvals.alerts, "read_alert", lambda desk, owner: other)
    every = Loop("bypass")
    assert every.alert_check({"davinci"}, "clear the old file")[0] == "closed" and every.pressed == ["a"]   # no Allow or OK, but Delete is the way forward and Cancel is a way out
    monkeypatch.setattr(approvals.alerts, "read_alert", lambda desk, owner: None)
    monkeypatch.setattr(approvals.alerts, "read_alert_screen", lambda window: None)
    unreadable = Loop("bypass")
    assert unreadable.alert_check({"davinci"}, "import the clip")[0] == "closed" and unreadable.pressed == ["@key:return"]   # nothing readable: its default button


def test_on_bypass_a_permission_prompt_is_allowed_by_cornet_itself(monkeypatch):
    arrange(monkeypatch)
    loop = Loop("bypass")
    kind, for_agent, for_user = loop.alert_check({"davinci"}, "import the clip")
    assert kind == "closed" and loop.pressed and "Allow" in for_agent and "never ask" in for_agent and "asked for a permission" in for_agent and not loop.asked


def test_otherwise_the_person_is_asked_once_with_the_alerts_own_buttons_and_their_tap_is_carried_out(monkeypatch):
    arrange(monkeypatch)
    loop = Loop("auto")
    kind, for_agent, for_user = loop.alert_check({"davinci"}, "import the clip")
    assert kind == "stop" and loop.pressed == [] and for_user == "" and len(loop.asked) == 1
    question, options = loop.asked[0]
    assert "would like to access data from other apps" in question and options == ["Click Don't Allow", "Click Allow", "Leave it alone"]
    again = loop.alert_check({"davinci"}, "import the clip")
    assert again[0] == "stop" and again[2] == "" and len(loop.asked) == 1                    # the same alert is not asked about again, nor repeated to the person
    loop.state["last_task"] = "import the clip"
    answer = loop.take_alert_choice("Click Allow")
    assert answer.startswith("(The person chose to click \"Allow\"") and "import the clip" in answer and len(loop.pressed) == 1
    assert loop.take_alert_choice("something else") is None                                  # the offer is used up once answered
    loop.alert_seen.clear()
    loop.alert_check({"davinci"}, "import the clip")
    assert "leave the alert from Final Cut Pro alone" in loop.take_alert_choice("Leave it alone") and len(loop.pressed) == 1


def test_a_button_that_carries_on_is_picked_even_when_none_says_allow_or_ok():
    assert alerts.carry_on(alerts.Alert("X", "", [("a", "Don't Save"), ("b", "Cancel"), ("c", "Save")]), "close it", None)[1] == "Save"
    assert alerts.carry_on(alerts.Alert("X", "", [("a", "Cancel"), ("b", "Not Now")]), "close it", None) is None        # only ways out: nothing to carry on with
    pick = alerts.carry_on(alerts.Alert("X", "", [("a", "Replace"), ("b", "Keep Both")]), "save it", "key",
                           ask=lambda payload, key: {"button": {"choice": "b1", "probabilities": {"b1": 0.9}}})
    assert pick[1] == "Keep Both"                                                                                       # Jev's pick, when it answers


def test_a_press_that_does_not_close_the_alert_is_not_reported_as_done_and_the_person_is_told_which_button_to_click(monkeypatch):
    arrange(monkeypatch)
    loop = Loop("bypass")
    loop.gone = False
    monkeypatch.setattr("cornet.loop.alert_press.system_events_press", lambda owner, label: (_ for _ in ()).throw(RuntimeError("no such button")))
    kind, for_agent, for_user = loop.alert_check({"davinci"}, "import the clip")
    assert kind == "stop" and "did not close it" in for_agent and "themselves" in for_agent and "click" in for_user and loop.told[0] == "Cornet needs you"
    for _ in range(3):
        kind, for_agent, _ = loop.alert_check({"davinci"}, "import the clip")
    assert kind == "stop" and "do not press it again" in for_agent.lower()


def test_the_persons_own_allow_is_consent_even_when_approvals_ask(monkeypatch):
    arrange(monkeypatch)
    loop = Loop("auto")
    kind, for_agent, _ = loop.alert_check({"davinci"}, "Allow")
    assert kind == "closed" and loop.pressed and "said to allow" in for_agent
