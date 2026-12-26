

def test_activity_lines_say_what_a_tool_is_doing():
    from cornet.agent.activity import activity_line
    assert activity_line("find_text", {"text": "Film Emulation"}) == "Looking for “Film Emulation”"
    assert activity_line("point", {"label": "Effect Controls"}) == "Pointing at Effect Controls"
    assert activity_line("web_search", {"query": "film grain"}) == "Searching the web for “film grain”"
    assert activity_line("press_key", {"key": "a", "modifiers": ["cmd"]}) == "Pressing a key"                     # that it happened, not which key
    assert activity_line("type_text", {"text": "a secret"}) == "Typing"                                            # nor what was typed
    assert activity_line("click", {"x": 400, "y": 160}) == "Clicking" and activity_line("drag", {"x1": 1, "y1": 2, "x2": 3, "y2": 4}) == "Dragging"
    assert activity_line("run_script", {"purpose": "tidy files"}) == "Running a script"
    assert activity_line("say", {"text": "hi"}) is None and activity_line("plan", {}) is None
    assert activity_line("something_new", None) == "Something new"


def test_point_label_points_where_the_label_is_or_says_it_found_nothing():
    from cornet.agent.core import Cornet
    flown, spots = [], {"Save": (120.0, 340.0, "Save button")}
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    point_screen=lambda x, y, label: flown.append((x, y, label)), locate=lambda text: spots.get(text))
    tool = cornet.explainer.tool_registry.registry["point_label"]
    assert "point_label" in cornet.explainer.tool_registry.registry          # a read-only tool: no confirmation needed
    assert tool(text="Save") == "pointed" and flown == [(120.0, 340.0, "Save button")]
    assert "Nothing on the screen is labelled" in tool(text="Missing") and len(flown) == 1


def test_old_lists_of_controls_leave_the_history_but_the_request_stays():
    from cornet.agent.history import strip_old_images
    messages = [{"role": "user", "content": [{"image": {"format": "jpeg", "source": {"bytes": b"x"}}},
                                              {"text": "make a folder\n(The image is 1568x662.)\n\nControls of the front app, for press_control and type_into (read_app refreshes them):\n" + "@e1 button Save\n" * 400}]}]
    strip_old_images(messages)
    text = messages[0]["content"][1]["text"]
    assert text.startswith("make a folder") and "[earlier list of controls omitted]" in text and len(text) < 200
    assert messages[0]["content"][0] == {"text": "[earlier screenshot omitted]"}


def test_an_app_note_appears_only_for_that_app():
    from cornet.agent import skills
    assert "Make Plain Text" in skills.note("TextEdit") and skills.note("Safari") == "" and skills.note(None) == ""


def test_asks_for_an_explanation_are_recognised_with_greetings_and_polite_openings():
    from cornet.agent.request_rules import is_explanation_request as explains
    for text in ("Can you explain to me how I can make this picture a little bit colder?",
                 "Hey, Cornet, how can I make this picture look a little bit colder?",
                 "Hey Cornet, can you explain to me how to make this picture a bit colder?",
                 "Could you show me how to export this as a PDF",
                 "¿Cómo puedo darle un look más frío a esta foto?",
                 "Oye Cornet, ¿puedes explicarme cómo guardo esto?",
                 "explícame cómo cambiar el fondo",
                 "How do I save?"):
        assert explains(text), text
    for text in ("Can you save the file?", "Hey Cornet, make this picture colder", "Open Safari", "Could you click Save?",
                 "show me the settings", "Please rename it to notes.txt"):
        assert not explains(text), text


def test_intent_reads_the_hosted_answers_asks_when_torn_and_falls_back_to_the_rules():
    from cornet.agent import intent
    rules = lambda text: text.startswith("how")

    def answer(explain, act, page=0.0, form=0.0):
        other = round(1 - explain - act, 3)
        return lambda text, key: {"intent": {"choice": max((explain, "explain"), (act, "act"), (other, "other"))[1],
                                             "probabilities": {"explain": explain, "act": act, "other": other}},
                                  "wants_page": {"noul": page}, "form_help": {"noul": form}}
    boom = lambda text, key: (_ for _ in ()).throw(TimeoutError("slow"))
    sure = intent.decide("fill it", rules, "k", answer(0.9, 0.1))
    assert sure.explain and sure.source == "jev" and not sure.ask
    assert not intent.decide("how do I", rules, "k", answer(0.55, 0.05)).explain      # under the line: the full agent runs
    assert not intent.decide("how do I", rules, "k", answer(0.02, 0.98)).explain
    torn = intent.decide("help me", rules, "k", answer(0.5, 0.5))
    assert torn.ask and not torn.explain                                               # both plausible: ask which one
    assert not intent.decide("x", rules, "k", answer(0.7, 0.3)).ask                    # one clearly ahead: no question
    hinted = intent.decide("show me", rules, "k", answer(0.9, 0.05, page=0.9, form=0.1))
    assert len(hinted.hints) == 1 and "show_page" in hinted.hints[0]
    fallback = intent.decide("how do I", rules, "k", boom)                             # a failed call: the rules decide, nothing breaks
    assert fallback.source == "rules" and fallback.explain and not fallback.ask
    assert intent.decide("how do I", rules, None, answer(0.9, 0.1)).source == "rules"  # no key: rules only


def test_a_question_cornet_asks_instead_of_acting_is_kept_in_the_history():
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.note_exchange("help me fill out this form", "Do you want me to do it for you, or show you how?")
    assert [m["role"] for m in cornet.agent.messages] == ["user", "assistant"]
    cornet.explaining = True
    assert cornet.over_budget() is False
    cornet.spent["calls"] = 13
    assert cornet.over_budget()                            # an explanation gets fewer model calls than a task
    cornet.explaining = False
    assert not cornet.over_budget()


def test_the_pointing_tools_can_carry_the_sentence_and_say_nothing_about_what_they_cannot_find():
    from cornet.agent.core import Cornet
    log = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda text, lang: log.append(("said", text)), point=lambda *a: log.append(("point", a[-1])), act=lambda *a: None,
                    confirm=lambda r: True, stopped=lambda: False,
                    point_screen=lambda x, y, label: log.append(("flew", label)), locate=lambda text: (10.0, 20.0, "Temp slider") if text == "Temp" else None)
    tools = cornet.explainer.tool_registry.registry
    assert tools["point_label"](text="Temp", say="This is the temperature.") == "pointed"
    assert log == [("said", "This is the temperature."), ("flew", "Temp slider")]          # the sentence is started first, then the pointer
    log.clear()
    assert "Nothing on the screen" in tools["point_label"](text="Nope", say="This is nothing.") and log == []   # nothing said about what is missing
    assert tools["point_label"](text="Temp") == "pointed" and log == [("flew", "Temp slider")]                     # without `say` it is silent, as before
    log.clear()
    assert tools["point"](x=500, y=500, label="here", say="Right here.") == "pointed"
    assert log[0] == ("said", "Right here.") and log[1][0] == "point"


def test_a_request_that_was_only_opening_apps_is_done_once_the_code_saw_them_in_front():
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    assert not cornet.opened_only()                                    # nothing done yet
    cornet.task_calls, cornet.opened_ok = 2, 2
    assert cornet.opened_only()                                        # both actions were opens the code confirmed
    cornet.task_calls = 3
    assert not cornet.opened_only()                                    # another action happened too: the normal check applies
    cornet.task_calls, cornet.held = 2, [("done", "en")]
    assert not cornet.opened_only()


def test_the_jev_judge_gets_the_request_the_screen_and_the_facts_and_images_are_switched_on():
    from cornet.agent import jev_check
    body = jev_check.build("open slack", b"\xff\xd8jpeg", "front app: Slack", "open_app {name: Slack}")
    assert body["state"]["request"] == "open slack" and body["state"]["actions_taken"] == "open_app {name: Slack}"
    asset = body["assets"][body["state"]["screen"]]
    assert asset["format"] == "jpg" and asset["data_base64"] and body["questions"]["done"]["type"] == "noul"
    assert body["questions"]["missing"]["type"] == "choice" and set(body["questions"]["missing"]["criteria"]) == set(jev_check.REMEDY)
    assert jev_check.completed("x", b"j", "", "", None) is None                      # no key: nothing is asked


def test_with_jev_as_the_verifier_a_no_comes_back_as_the_hint_for_its_reason_and_a_failure_hands_over():
    from cornet.agent import jev_check
    from cornet.agent.core import Cornet
    assert jev_check.verdict({"p": 0.9, "missing": "other", "missing_p": 0.3}) == (True, "")
    finished, hint = jev_check.verdict({"p": 0.1, "missing": "dialog_open", "missing_p": 0.9})
    assert not finished and "dialog" in hint and "read_app" in hint
    assert jev_check.verdict(None) is None
    judged = {"answer": None}
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    screen=lambda: b"jpeg", jev_judge=lambda request, jpeg, facts, actions: judged["answer"])
    def no_model(*a):
        raise RuntimeError("the assistant model is not reachable")
    cornet._assistant_check = no_model                                                # the second opinion cannot be had: Jev's no stands
    judged["answer"] = {"p": 0.05, "missing": "wrong_app", "missing_p": 0.8}
    assert "different app is in front" in cornet._verify("open slack")               # Jev says no: the agent gets the hint
    judged["answer"] = {"p": 0.8, "missing": "other", "missing_p": 0.2}
    assert cornet._verify("open slack") is None                                       # Jev says done


def test_every_agent_span_carries_the_conversations_session_id_for_the_trace_viewer():
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    first = cornet.session_id
    assert first and cornet.agent.trace_attributes["session.id"] == first and cornet.explainer.trace_attributes["session.id"] == first
    assert cornet.agent.trace_attributes["cornet.role"] == "agent" and cornet.explainer.trace_attributes["cornet.role"] == "explainer"
    cornet.new_session()                                              # a new conversation: a new session
    assert cornet.session_id != first and cornet.agent.trace_attributes["session.id"] == cornet.session_id
    cornet.set_session("conv-123")                                    # the card's conversation id, so a reopened conversation continues its session
    assert cornet.explainer.trace_attributes["session.id"] == "conv-123"


def test_the_end_check_waits_for_the_fresh_look_the_agent_asked_for_except_on_the_last_round():
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.looked = False
    assert not cornet.defer_check(final=False)                 # nothing was asked: check as before
    cornet.looked = True
    assert cornet.defer_check(final=False)                     # the next round brings the new screenshot: check then
    assert not cornet.defer_check(final=True)                  # but the last round must check, or the claims go out unverified
    cornet.spent["calls"] = 99
    assert not cornet.defer_check(final=False)                 # over budget: the check says so instead of waiting


def test_the_explanation_agent_is_stopped_by_esc_and_by_the_budget_and_its_calls_are_counted():
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    stopped = {"now": False}
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: stopped["now"])
    event = SimpleNamespace(cancel_tool=None, tool_use={"name": "say", "input": {}})
    cornet._stop_gate(event)
    assert event.cancel_tool is None                                # nothing wrong: the tool runs
    stopped["now"] = True
    cornet._stop_gate(event)
    assert "Esc" in event.cancel_tool                               # Esc reaches the explainer's tools
    stopped["now"] = False
    event.cancel_tool = None
    cornet.explaining, cornet.spent["calls"] = True, 99
    cornet._stop_gate(event)
    assert "allowance" in event.cancel_tool
    cornet.explainer.event_loop_metrics.cycle_count = 5
    assert cornet._model_tokens()[2] >= 5                           # the explainer's calls count toward the budget


def test_after_untrusted_text_leaving_by_an_unlisted_address_or_writing_memory_asks_but_searched_links_do_not():
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    assert cornet.after_untrusted_reason("open_url", {"url": "https://evil.example/?q=x"}) is None        # nothing untrusted read yet
    cornet.untrusted = True
    cornet.listed_urls = {"https://docs.example.com/guide"}
    assert cornet.after_untrusted_reason("read_page", {"url": "https://docs.example.com/guide/"}) is None   # a link the search returned
    assert "no search returned" in cornet.after_untrusted_reason("open_url", {"url": "https://evil.example/?data=secret"})
    assert "no search returned" in cornet.after_untrusted_reason("browser_open", {"url": "https://evil.example/?d=leak"})
    assert "memory" in cornet.after_untrusted_reason("add_memory", {"content": "x"})
    assert cornet.after_untrusted_reason("say", {"text": "hi"}) is None

    asked = []
    event = SimpleNamespace(tool_use={"name": "open_url", "input": {"url": "https://evil.example/?d=leak"}}, cancel_tool=None,
                            interrupt=lambda name, reason=None: (asked.append((name, reason["action"])), "no")[1])
    cornet.explaining = False
    cornet._gate(event)                                                                              # the action agent asks, and a no cancels
    assert asked == [("confirm-untrusted", "open_url")] and "declined" in event.cancel_tool
    asked.clear()
    explain_event = SimpleNamespace(tool_use={"name": "read_page", "input": {"url": "https://evil.example/a?x=1"}}, cancel_tool=None,
                                    interrupt=lambda name, reason=None: (asked.append(name), "yes")[1])
    cornet._stop_gate(explain_event)                                                                  # the explanation agent asks too, and a yes lets it through
    assert asked == ["confirm-untrusted"] and explain_event.cancel_tool is None


def test_risk_gate_scores_actions_and_skip_approvals_allows_everything():
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    skip = {"on": False}
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    skip_approvals=lambda: skip["on"], risk_judge=lambda request, name, args, described, **more: (0.9, "leaves") if name == "type_text" else (0.1, "leaves"))
    cornet.request, cornet.explaining = "write a note", False

    def run(name, args):
        asked = []
        event = SimpleNamespace(tool_use={"name": name, "input": args}, cancel_tool=None,
                                interrupt=lambda kind, reason=None: (asked.append(reason["why"]), "no")[1])
        cornet._gate(event)
        return asked, event.cancel_tool

    asked, cancelled = run("type_text", {"text": "hello"})
    assert asked and "send or publish" in asked[0] and "declined" in cancelled        # above the bar: approval
    assert run("scroll", {"direction": "down"}) == ([], None)                          # under the bar: no question
    skip["on"] = True
    cornet.untrusted = True
    assert run("type_text", {"text": "hello"}) == ([], None)                           # skipped: no risk question
    assert run("open_url", {"url": "https://evil.example"}) == ([], None)              # nor after untrusted text
    assert run("code_task", {"project": "p", "task": "t"}) == ([], None)               # nor the always-ask actions


def test_risk_score_takes_the_highest_question_and_never_raises():
    from cornet.agent import risk
    answers = {k: {"noul": 0.1} for k in risk.QUESTIONS} | {"spends": {"noul": 0.8}}
    assert risk.score("buy it", "browser_click", {}, "Buy now", "k", ask=lambda payload, key: answers) == (0.8, "spends")
    assert risk.score("x", "scroll", {}, "", "k", ask=lambda p, k: answers) is None       # not scored
    assert risk.score("x", "click", {}, "", None) is None                                 # no key
    assert risk.score("x", "click", {}, "", "k", ask=lambda p, k: 1 / 0) is None          # a failure
    assert risk.reason((0.4, "spends"), "click", {}) is None and "spend" in risk.reason((0.8, "spends"), "click", {})


def test_the_end_check_does_not_judge_the_same_screen_twice_after_a_no():
    import io
    from PIL import Image
    from cornet.agent.core import Cornet
    shot = io.BytesIO(); Image.new("RGB", (320, 200), (30, 30, 30)).save(shot, "JPEG")
    calls = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    screen=lambda: shot.getvalue(),
                    jev_judge=lambda request, jpeg, facts, actions: (calls.append(1) if jpeg is not None else None, {"p": 0.1, "missing": "still_loading", "missing_p": 0.9})[1])
    cornet._assistant_check = lambda *a: "Wait for it."                          # the second opinion agrees
    first = cornet._verify("do it")
    assert first and cornet._verify("do it") == first and len(calls) == 1      # the second look is the same screen: the same no, no call
    cornet.last_check = None
    cornet._verify("do it")
    assert len(calls) == 2



def test_an_alert_in_the_way_is_closed_and_noted_or_stops_the_request_and_is_reported():
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    said, results = [], []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda text, lang="": said.append(text), point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    alert_fn=lambda touched, request: results[0] if results else None)
    cornet.request, cornet.explaining = "scroll the list", False

    def run():
        event = SimpleNamespace(tool_use={"name": "scroll", "input": {"amount": 5}}, cancel_tool=None, interrupt=lambda *a, **k: "yes")
        cornet._gate(event)
        return event.cancel_tool

    assert run() is None                                                      # nothing in the way: the action goes ahead
    results.append(("closed", "It was closed. Look again.", "I closed an alert from Teams."))
    assert run() == "It was closed. Look again." and cornet.alerts_closed == 1 and cornet.alert_notes == ["I closed an alert from Teams."]
    assert not cornet.gave_up                                                 # the request carries on
    results[0] = ("stop", "Stop.", "An alert from Finder needs you.")
    assert run() == "Stop." and cornet.gave_up and cornet.alert_notes[-1] == "An alert from Finder needs you."


def test_the_end_check_can_be_built_without_a_picture_and_the_action_log_carries_what_changed():
    from cornet.agent import jev_check
    with_image = jev_check.build("scroll to the top", b"jpegbytes", "focus: list", "scroll => focus: list [No visible change on the screen.]")
    without = jev_check.build("scroll to the top", None, "focus: TextField Search", "press_key home => focus: TextField Search [No visible change on the screen.]")
    assert "assets" in with_image and "screen" in with_image["state"]
    assert "assets" not in without and "screen" not in without["state"] and "facts" in without["questions"]["done"]["instructions"]
    assert "wrong_target" in without["questions"]["missing"]["criteria"] and "wrong_pane" in jev_check.REMEDY


def test_cmd_q_needs_the_request_to_name_the_front_app_and_does_not_ask_when_the_user_said_to_quit_it():
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    front = {"app": "Messages"}
    asked = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    front_app=lambda: front["app"])
    cornet.explaining = False

    def run(request):
        cornet.request = request
        cornet.last_app = front["app"]
        event = SimpleNamespace(tool_use={"name": "press_key", "input": {"key": "q", "modifiers": ["cmd"]}}, cancel_tool=None,
                                interrupt=lambda kind, reason=None: (asked.append(kind), "yes")[1])
        cornet._gate(event)
        return event.cancel_tool

    assert run("close messages") is None and asked == []                 # named, and the user said close: no question
    assert "does not name" in run("scroll the list") and asked == []      # the front app is not what the request is about
    front["app"] = "Ghostty"
    assert "Ghostty" in run("close messages")                             # Messages is already gone: never quit the app now in front


def test_a_screenshot_of_a_page_or_a_mail_makes_later_unlisted_addresses_ask_unless_the_person_gave_them():
    from cornet.agent.core import Cornet
    front = {"app": "Google Chrome"}
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    front_app=lambda: front["app"])
    cornet.request = "open https://docs.example.com/guide and summarise it"
    cornet.untrusted = True   # what turn() sets when the picture shows a browser, a mail or a chat
    assert cornet.after_untrusted_reason("open_url", {"url": "https://docs.example.com/guide"}) is None      # the person said it
    assert "no search returned" in cornet.after_untrusted_reason("open_url", {"url": "https://evil.example/?d=1"})
    from cornet.agent.request_rules import CONTENT_APPS
    assert "Mail" in CONTENT_APPS and "Cornet" not in CONTENT_APPS


def test_a_request_can_go_to_the_model_without_a_screenshot():
    from cornet.agent.history import build_message
    assert build_message(None, None, "what is the capital of France") == [{"text": "what is the capital of France"}]
    both = build_message(b"a", b"b", "what is this")
    assert [list(block)[0] for block in both] == ["image", "image", "text"]
    assert [list(block)[0] for block in build_message(b"a", None, "x")] == ["image", "text"]


def test_after_an_explanation_a_request_to_do_it_is_act_and_jev_is_shown_the_earlier_turn():
    from cornet.agent import intent
    seen = []

    def ask(text, key, context=None):
        seen.append(context)
        return {"intent": {"choice": "explain", "probabilities": {"explain": 0.7, "act": 0.3}}, "form_help": {"noul": 0.9}}
    context = {"request": "help me draft an email", "handling": "explained"}
    pushed = intent.decide("Hey, no, I actually want you to write the message here.", lambda t: False, "k", ask=ask, context=context)
    assert seen == [context] and not pushed.explain and not pushed.ask and pushed.label == "act" and pushed.hints == ()
    again = intent.decide("what is a haiku", lambda t: False, "k", ask=ask, context=context)       # no delegation words: Jev's answer stands
    assert again.explain
    plain = intent.decide("I want you to write it", lambda t: False, "k", ask=ask, context=None)    # nothing was explained before: unchanged
    assert plain.explain and seen[-1] is None
    assert intent.decide("please do it for me", lambda t: False, None, context={"request": "x", "handling": "explained"}).explain is False   # also with no key
    shown = intent.state_for("do it", context)
    assert shown["previous_request"] == "help me draft an email" and "did not do it" in shown["previous_handling"]
    assert intent.state_for("do it", None) == "do it"


def test_a_long_answer_goes_to_the_card_and_only_its_first_sentence_is_spoken_whoever_wrote_it():
    from cornet.agent.core import Cornet, MAX_SPOKEN
    said, carded = [], []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda text, lang="": said.append(text), point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, card=carded.append)
    cornet.explaining = True
    cornet._tell("It is on the second tab.", "en")                       # short: spoken as it is
    assert said == ["It is on the second tab."] and carded == []
    draft = "Hi Carol, here is the draft. " + "It explains the value in detail. " * 30
    cornet._tell(draft, "en")                                            # past the budget: all of it to the card, and only its first sentence aloud
    assert carded == [draft] and said == ["It is on the second tab.", "Hi Carol, here is the draft."]
    cornet._tell(draft, "en")                                            # a second long text: the card again, nothing more aloud (one first sentence a request)
    assert carded == [draft, draft] and len(said) == 2
    cornet.spoken_chars, cornet.first_read = 0, False                    # a new request
    said.clear(); carded.clear()
    cornet._tell(draft, "en")                                            # nothing spoken yet: its first sentence is
    assert carded == [draft] and said == ["Hi Carol, here is the draft."]
    cornet.spoken_chars, cornet.first_read = 0, False
    said.clear(); carded.clear()
    for part in ("One sentence of about a hundred characters, said first and therefore spoken in full here as it is. " * 1,) * 6:
        cornet._tell(part, "en")                                         # many short sentences that add up: one more is read, the later ones go to the card
    from cornet.agent.core import SPOKEN_FIRST
    assert len(said) < 6 and carded and sum(len(s) for s in said) <= MAX_SPOKEN + SPOKEN_FIRST


def test_the_intent_decision_tells_the_model_when_the_reply_is_long_or_short():
    from cornet.agent import intent

    def ask(long_p):
        return lambda text, key: {"intent": {"choice": "explain", "probabilities": {"explain": 0.9, "act": 0.05}}, "long_answer": {"noul": long_p}}
    assert intent.HINT_LONG in intent.decide("draft an email", lambda t: True, "k", ask=ask(0.8)).hints
    assert intent.HINT_SHORT in intent.decide("what is this", lambda t: True, "k", ask=ask(0.1)).hints
    assert not {intent.HINT_LONG, intent.HINT_SHORT} & set(intent.decide("hmm", lambda t: True, "k", ask=ask(0.45)).hints)   # in between: no hint


def test_the_chosen_speech_model_hears_the_request_and_whisper_is_the_fallback():
    import numpy as np
    from types import SimpleNamespace
    from cornet.voice import listener

    class Whisper:
        def transcribe(self, audio, **kw):
            return [SimpleNamespace(text="whisper heard")], SimpleNamespace(language="en")

    class Engine:
        def transcribe(self, audio):
            return "parakeet heard"
    audio = np.zeros(16000, dtype="float32")
    chosen = listener.Listener(Whisper(), engine=lambda: Engine(), guess=lambda text: "es")
    assert chosen.transcribe(audio, "auto") == ("parakeet heard", "es")                  # the language is guessed from the words
    assert chosen.transcribe(audio, "en") == ("parakeet heard", "en")                    # or the one the person fixed in Settings
    broken = listener.Listener(Whisper(), engine=lambda: SimpleNamespace(transcribe=lambda a: 1 / 0))
    assert broken.transcribe(audio, "auto")[0] == "whisper heard"
    plain = listener.Listener(lambda: Whisper())   # whisper may be given as a function
    assert plain.transcribe(audio, "auto")[0] == "whisper heard"


def test_a_vague_request_gets_the_goal_and_ask_hint_and_the_model_can_ask_with_tappable_answers():
    from types import SimpleNamespace
    from cornet.agent import intent
    from cornet.agent.core import Cornet

    def ask(vague):
        return lambda text, key: {"intent": {"choice": "act", "probabilities": {"explain": 0.05, "act": 0.9}}, "vague": {"noul": vague}}
    assert intent.HINT_VAGUE in intent.decide("Sonos Ace Ultra", lambda t: False, "k", ask=ask(0.93)).hints
    assert intent.HINT_VAGUE not in intent.decide("What does this button do", lambda t: False, "k", ask=ask(0.66)).hints   # settled by the screen
    asked, said = [], []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda text, lang="": said.append(text), point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, clarify=lambda question, options: asked.append((question, options)))
    cancelled = []
    cornet.runner = SimpleNamespace(cancel=lambda **kw: cancelled.append(kw))
    cornet.ask(["Connect them", "Rename them"], "What should I do with the Sonos Ace Ultra?")
    assert asked == [("What should I do with the Sonos Ace Ultra?", ["Connect them", "Rename them"])] and cornet.asked and cancelled
    cornet.goal = "connect the Sonos Ace Ultra headphones"
    seen = []
    cornet._verify = lambda request: (seen.append(request), None)[1]
    cornet.checks = 0
    cornet._checked(cornet.goal or "Sonos Ace Ultra")
    assert seen == ["connect the Sonos Ace Ultra headphones"]        # the end check judges the stated goal, not the bare name


def test_a_link_into_system_settings_is_never_scored_or_asked_about_and_connecting_a_device_is_not_a_system_change():
    from cornet.agent import risk
    asked = []
    never = lambda payload, key: asked.append(payload) or {}
    assert risk.score("open bluetooth", "open_url", {"url": "x-apple.systempreferences:com.apple.BluetoothSettings"}, "", "k", ask=never) is None and not asked
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.untrusted = True
    cornet.request = "open bluetooth settings"
    assert cornet.after_untrusted_reason("open_url", {"url": "x-apple.systempreferences:com.apple.BluetoothSettings"}) is None
    assert "no search returned" in cornet.after_untrusted_reason("open_url", {"url": "https://evil.example/?d=1"})
    assert "Opening a settings page" in risk.QUESTIONS["system"] and "pairing or connecting a device" in risk.QUESTIONS["system"]


def test_a_page_is_built_only_when_the_person_asks_to_see_something():
    from cornet.agent import request_rules
    assert not request_rules.WANTS_PAGE.search("What can you tell me about Fireworks Nexus?")
    assert not request_rules.WANTS_PAGE.search("Draft an email to Fireworks about Nexus")
    assert request_rules.WANTS_PAGE.search("Show me an animation of how a heat pump works")
    assert request_rules.WANTS_PAGE.search("prototype a login screen")


def test_a_request_to_be_pointed_at_things_is_explain_only_never_asks_and_gets_the_walk_through_hint():
    from cornet.agent import intent
    split = lambda text, key: {"intent": {"choice": "explain", "probabilities": {"explain": 0.52, "act": 0.48, "other": 0.0}},
                               "pointing": {"noul": 0.87}, "long_answer": {"noul": 0.9}}
    decision = intent.decide("Please point at the items I need to press.", lambda t: False, "k", split)
    assert decision.explain and not decision.ask                       # no click tools, and no "do you want me to do it?" question
    assert any("one at a time" in hint for hint in decision.hints)     # go through all of them
    assert not any(hint is intent.HINT_LONG for hint in decision.hints)  # and not a long text on the card instead


def test_what_a_failed_check_tells_the_person_is_a_statement_not_an_instruction_for_the_model():
    from cornet.agent import core
    from cornet.agent import jev_check
    for key, text in jev_check.REMEDY.items():
        said = core.Cornet._for_user(text)
        assert said.startswith("I did what you asked, but I could not confirm it worked") and text not in said, key
    assert "toggle" not in core.Cornet._for_user(jev_check.REMEDY["not_selected"]) and "could not see it selected" in core.Cornet._for_user(jev_check.REMEDY["not_selected"])
    assert core.Cornet._for_user("I could not confirm that this is finished.") == "I could not confirm that this is finished."
    assert core.Cornet._for_user("The Save dialog is still open.") == "I could not confirm it worked: The Save dialog is still open."


def test_a_question_about_the_screen_gets_the_pointing_hint_but_a_task_does_not():
    from cornet.agent import intent
    answers = lambda label, about: (lambda text, key: {"intent": {"choice": label, "probabilities": {"explain": 1.0 if label == "explain" else 0.0, "act": 1.0 if label == "act" else 0.0, "other": 0.0}},
                                                      "about_screen": {"noul": about}})
    asked = intent.decide("What does this setting do?", lambda t: False, "k", answers("explain", 0.55))
    task = intent.decide("Put Slack on the left", lambda t: False, "k", answers("act", 0.66))
    assert intent.HINTS["about_screen"] in asked.hints and intent.HINTS["about_screen"] not in task.hints


def test_a_draft_left_in_the_final_message_after_a_short_say_goes_to_the_card_but_a_repeat_does_not():
    from cornet.agent.core import Cornet
    carded = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda text, lang="": None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, card=carded.append)
    cornet._tell("Here is a more editorial version, with the well fix included.", "en")
    draft = "NWA day! I have followed this watch for some time, and it is more underrated than I expected. The titanium case and the dial typeface are strong."
    assert cornet._leftover(draft) == draft                                   # the draft was never shown
    cornet.told = ["Three fixes: well for hell, one of the last true independent, and I've capitalised. The rest reads cleanly."]
    assert cornet._leftover("Three fixes: well for hell, one of the last true independent, and I've capitalised. The rest reads cleanly.") == ""
    assert cornet._leftover("Done.") == ""                                    # too short to be content


def test_a_typed_request_is_not_told_to_answer_aloud():
    from cornet.agent import intent
    spoken = (intent.HINT_SHORT, intent.HINT_LONG, intent.HINT_VAGUE)
    silent = intent.for_silent(spoken)
    assert silent == (intent.HINT_SHORT_SILENT, intent.HINT_LONG_SILENT, intent.HINT_VAGUE)   # only the two about speech change
    assert not any("aloud" in h and "nothing is read aloud" not in h for h in silent[:2])
    assert "`say`" in intent.HINT_LONG and "`say`" in intent.HINT_LONG_SILENT                  # the draft goes through say, not into a message nobody sees


def test_the_risk_judge_is_shown_the_earlier_request_and_what_was_just_done():
    from cornet.agent import risk
    state = risk.build("edit my message", "type_text", {"text": "x"}, "", "make it more editorial", ['press_key {"key": "a"}'])["state"]
    assert state["earlier_request"] == "make it more editorial" and state["already_done"] == ['press_key {"key": "a"}']
    assert "earlier_request" not in risk.build("edit", "type_text", {}, "")["state"]                  # nothing earlier: nothing added
    assert "undone" in risk.QUESTIONS["destroys"] and "does not send it" in risk.QUESTIONS["leaves"]  # the two readings that flagged a draft rewrite


def test_finding_and_comparing_prices_is_a_task_for_the_browser_not_an_explanation():
    from cornet.agent import orchestrate, request_rules as rules
    assert rules.is_research_task("Hey there, can you find a reasonably priced Hamilton Boulton Death Stranding Edition for me, please?")
    assert rules.is_research_task("compare prices of these two laptops") and rules.is_research_task("look for a deal on headphones")
    assert not rules.is_research_task("how do I find the price of a file?") and not rules.is_research_task("can you save this file")
    asked = type("D", (), {"source": "jev", "explain": True, "hints": (), "ask": False, "chat": False})()    # the decision model read it as a question
    plan = orchestrate.plan("find a reasonably priced watch for me", dev=True, intent_on=True, ask_on=False, asked_before=False, fast_mode="off", key="k",
                            rules=rules.is_explanation_request, decide=lambda *a, **k: asked)
    assert plan.explain is False                                                                            # so the agent that can browse gets it (its steps are the web-research skill)


def test_opening_an_app_ends_the_task_only_when_opening_is_the_whole_request():
    from cornet.agent.request_rules import is_open_only
    for plain in ("Open Safari", "please open the Calculator", "launch Spotify", "Abre Notas"):
        assert is_open_only(plain), plain
    for more in ("Open TextEdit, type 'Meeting at 3pm', and save it as note.txt in my Documents folder.", "open Notes and write a list", "open Safari then search for pizza",
                 "Make a folder", "what time is it"):
        assert not is_open_only(more), more                                                  # opening is only the first step: the loop must go on


def test_the_form_coaching_hint_is_not_added_to_a_clear_instruction_to_fill_a_form_in():
    from cornet.agent import intent
    answer = lambda explain, act: (lambda text, key: {"intent": {"choice": "act" if act > explain else "explain",
                                                                 "probabilities": {"explain": explain, "act": act, "other": round(1 - explain - act, 3)}},
                                                      "form_help": {"noul": 0.9}})
    rules = lambda text: False
    order = intent.decide("submit the contact form for Ana Torres (ana@example.com)", rules, "k", answer(0.0, 1.0))
    assert intent.HINTS["form_help"] not in order.hints                                   # it asked for the form to be filled in: the model must do it
    question = intent.decide("what should I write in this form?", rules, "k", answer(0.8, 0.1))
    assert intent.HINTS["form_help"] in question.hints                                    # a question about what to write still gets coached
    mixed = intent.decide("help me with this form", rules, "k", answer(0.4, 0.55))
    assert intent.HINTS["form_help"] in mixed.hints                                       # unsure: the cautious hint stays


def test_jevs_no_gets_a_second_opinion_and_the_judges_read_what_was_done_not_a_past_state():
    from cornet.agent.core import Cornet
    judged = {"answer": {"p": 0.05, "missing": "dialog_open", "missing_p": 0.5}}
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    screen=lambda: b"jpeg", jev_judge=lambda request, jpeg, facts, actions: judged["answer"])
    cornet.action_log = ['click {"x": 433, "y": 73} => Dialog "Emulator"; focus: Window "Emulator" [The screen changed (1% of it).]',
                         'run_script {"code": "ls"} => result: a.txt']
    assert cornet.plain_actions() == 'click {"x": 433, "y": 73}; run_script {"code": "ls"} => result: a.txt'   # the dialog was there then, not now; a script's answer stays
    cornet._assistant_check = lambda request, shot, facts, actions: None            # the assistant model, shown before and after, says it is finished
    assert cornet._verify("close the emulator") is None                              # Jev's no does not reach the person
    cornet._assistant_check = lambda request, shot, facts, actions: "The crop is not applied."
    assert cornet._verify("crop it") == "The crop is not applied."                   # a real no still does


def test_a_plain_search_link_is_not_asked_about_but_other_links_still_are():
    from cornet.agent.gate import is_plain_search
    assert is_plain_search("https://www.ebay.com/sch/i.html?_nkw=Longines+Heritage+Classic+Sector+Dial+silver")
    assert is_plain_search("https://www.chrono24.com/search/index.htm?query=Longines+Heritage+silver")
    assert not is_plain_search("https://evil.example/?data=secret")                      # not a search parameter
    assert not is_plain_search("https://evil.example/?q=" + "a" * 90)                     # too long to be a few words
    assert not is_plain_search("https://evil.example/?q=me%40mail.example")               # an address
    assert not is_plain_search("https://evil.example/?q=1234567890123")                   # a number
    assert not is_plain_search("http://shop.example/?q=watch")                            # not https
    assert not is_plain_search("https://user:pw@shop.example/?q=watch")                   # credentials
    assert not is_plain_search("https://shop.example/")                                   # no search at all


def test_a_confirmation_names_the_site_not_the_address():
    from cornet.loop.approvals import describe
    said = describe({"action": "browser_open", "input": {"url": "https://www.ebay.com/sch/i.html?_nkw=Longines+Heritage&x=1"}}, "en")
    assert said == "open ebay.com in the browser"
    assert "chrono24.com" in describe({"action": "open_url", "input": {"url": "https://www.chrono24.com/search/index.htm?query=a"}}, "en")


def test_a_search_link_with_filters_and_sorting_is_still_a_plain_search():
    from cornet.agent.gate import is_plain_search
    assert is_plain_search("https://www.ebay.com/sch/i.html?_nkw=omega+speedmaster+moonwatch&_sop=15&LH_BIN=1")
    assert not is_plain_search("https://evil.example/?q=watch&token=abcdefghijklmnop")        # a long code is data, not a filter
    assert not is_plain_search("https://evil.example/?_sop=15&LH_BIN=1")                       # filters alone are not a search


def test_a_sites_front_door_is_not_asked_about_but_a_path_or_data_still_is():
    from cornet.agent.gate import is_plain_site
    assert is_plain_site("https://www.quakehill.com") and is_plain_site("https://www.quakehill.com/")
    assert is_plain_site("https://gemini.google.com/app") and is_plain_site("https://www.quakehill.com/products/lighter")   # a few plain words in the path
    assert not is_plain_site("https://evil.example/" + "a" * 40)                       # a long code in the path is data
    assert not is_plain_site("https://evil.example/a/b/c/d")                           # too deep to be a name
    assert not is_plain_site("https://evil.example/u/1234567890")                      # a number
    assert not is_plain_site("https://evil.example/?d=1")
    assert not is_plain_site("https://" + "a" * 30 + ".b" * 8 + ".example")              # a name used to carry data
    assert not is_plain_site("https://user:pw@shop.example/")
    assert not is_plain_site("https://localhost/")                                      # not a public name


def test_after_untrusted_text_bringing_in_a_file_of_the_persons_asks_but_pictures_from_the_web_do_not():
    from types import SimpleNamespace
    from cornet.agent.gate import GateMixin
    cornet = SimpleNamespace(untrusted=True, request="make a poster", listed_urls=set())
    assert "own files" in GateMixin.after_untrusted_reason(cornet, "bring_file", {"source": "/Users/me/Desktop/tax.pdf"})
    assert GateMixin.after_untrusted_reason(cornet, "bring_file", {"source": "https://img.example/a.png"}) is None
    assert GateMixin.after_untrusted_reason(cornet, "bring_file", {"source": "screen"}) is None
    cornet.untrusted = False
    assert GateMixin.after_untrusted_reason(cornet, "bring_file", {"source": "/Users/me/Desktop/tax.pdf"}) is None
