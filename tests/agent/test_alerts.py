from cornet.agent import alerts


def win(owner, layer=0, width=420, height=220, number=1, alpha=1):
    return {"kCGWindowOwnerName": owner, "kCGWindowLayer": layer, "kCGWindowBounds": {"Width": width, "Height": height},
            "kCGWindowNumber": number, "kCGWindowAlpha": alpha}


SCREEN = (2560, 1440)


def test_an_alert_is_a_modest_window_of_an_untouched_app_above_the_tasks_windows():
    stack = [win("Android File Transfer", number=7), win("Slack", width=2000, height=1200), win("Finder", width=2560, height=1440)]
    found = alerts.foreign_alert({"slack"}, SCREEN, stack)
    assert found and found.owner == "Android File Transfer" and found.number == 7
    assert alerts.foreign_alert({"slack", "android file transfer"}, SCREEN, stack) is None          # the task has touched that app: not foreign
    assert alerts.foreign_alert({"slack"}, SCREEN, [win("Slack"), win("Android File Transfer")]) is None   # behind the task's window: not in the way
    assert alerts.foreign_alert({"slack"}, SCREEN, [win("Dock", layer=20), win("SystemUIServer", layer=25), win("Slack")]) is None
    assert alerts.foreign_alert({"slack"}, SCREEN, [win("Notification Center", width=380, height=90), win("Slack")]) is None   # banners pass by themselves
    assert alerts.foreign_alert({"slack"}, SCREEN, [win("Preview", width=2400, height=1300), win("Slack")]) is None            # a whole window, not an alert
    assert alerts.foreign_alert({"slack"}, SCREEN, [win("Tiny", width=40, height=40), win("Slack")]) is None
    assert alerts.foreign_alert(set(), SCREEN, stack) is None                                       # nothing of the task's to be covered


class Desk:
    def front_window(self, app):
        return "w1"

    def call(self, *args):
        return {"tree": {"role": "window", "children": [
            {"role": "statictext", "name": "Could not connect"}, {"role": "statictext", "value": "Unlock your phone."},
            {"role": "button", "name": "OK", "ref_id": "@e1"}, {"role": "button", "name": "", "ref_id": "@e2"}]}}


def test_the_alert_is_read_as_words_and_real_buttons():
    info = alerts.read_alert(Desk(), "Android File Transfer")
    assert info.message == "Could not connect Unlock your phone." and info.buttons == [("@e1", "OK")]


def answers(info=0.9, permission=0.0, consequence=0.0, needs_user=0.0, button="b0", p=0.95):
    return {"information": {"noul": info}, "permission": {"noul": permission}, "consequence": {"noul": consequence}, "needs_user": {"noul": needs_user},
            "button": {"choice": button, "probabilities": {button: p}}}


def test_an_alert_is_closed_only_when_it_is_information_and_the_button_is_a_plain_dismissal():
    alert = alerts.Alert("Teams", "You were signed out.", [("@a", "OK"), ("@b", "Sign in")])
    close = alerts.judge(alert, "scroll", "k", ask=lambda payload, key: answers())
    assert close.ok and close.ref == "@a"
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: answers(info=0.2)).ok                    # not only information
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: answers(permission=0.6)).ok               # asks for access
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: answers(consequence=0.4)).ok              # could delete, send, restart
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: answers(needs_user=0.3)).ok               # needs an answer only the user has
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: answers(button="b1")).ok                  # "Sign in" is not a plain dismissal
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: answers(button="none")).ok
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: answers(p=0.3)).ok                        # unsure which button
    assert not alerts.judge(alert, "scroll", None).ok                                                         # no key: the user decides
    assert not alerts.judge(alert, "scroll", "k", ask=lambda p, k: 1 / 0).ok                                  # a failure: the user decides


def test_a_screen_goes_to_jev_as_a_small_image_and_only_when_there_is_one():
    import io
    from cornet.agent import jevnet
    from cornet.agent import risk
    from PIL import Image
    raw = io.BytesIO(); Image.new("RGB", (3000, 2000), "white").save(raw, "JPEG")
    body = jevnet.attach(risk.build("tidy", "click", {}, ""), raw.getvalue())
    assert body["state"]["screen"] == "screen-1" and body["assets"]["screen-1"]["type"] == "image"
    assert "assets" not in jevnet.attach(risk.build("tidy", "click", {}, ""), None)
    seen = []
    risk.score("tidy", "click", {}, "", "k", ask=lambda p, k: seen.append(p) or {q: {"noul": 0.1} for q in risk.QUESTIONS}, shot=raw.getvalue())
    assert "assets" in seen[0]


def test_the_agreement_is_asked_until_the_current_terms_are_accepted():
    from cornet.app import legal
    assert legal.needed({}) and legal.needed({"agreed_terms": "old"}) and not legal.needed({"agreed_terms": legal.TERMS_VERSION})
