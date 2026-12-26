from cornet.agent import reactions


def test_only_thanks_praise_and_good_news_get_a_reaction():
    assert reactions.for_request("thanks, that was perfect", False) == "🎉"
    assert reactions.for_request("I finished the app!", False) == "🎉"
    for plain in ("open ditherlab and upload the picture", "what is on my screen?", "ok", "  ", "thanks, now open Mail and write to Ana about the trip next week please"):
        assert reactions.for_request(plain, False) is None   # instructions, questions, one-word answers and long mixed messages are left alone
    assert reactions.for_request("thanks", True) is None


def test_jev_decides_when_it_answered_and_the_plain_rules_only_when_it_did_not():
    from cornet.agent import intent, orchestrate

    def jev(reaction):
        return lambda q, rules, key: intent.Decision(False, "other", 0.1, "jev", 5, 0.1, False, (), chat=True, reaction=reaction)
    kwargs = dict(dev=True, intent_on=True, ask_on=True, asked_before=False, fast_mode="off", key="k", rules=lambda q: False)
    plan = orchestrate.plan("gracias por todo, quedó perfecto", decide=jev("🎉"), pointed=True, **kwargs)
    assert plan.judged and plan.reaction == "🎉"
    plan = orchestrate.plan("open Mail", decide=jev(""), pointed=True, **kwargs)
    assert plan.judged and not plan.reaction
    assert not orchestrate.plan("open Mail", decide=jev("🎉"), pointed=True, **{**kwargs, "dev": False}).judged   # no key: the rules react


def test_a_reaction_reaches_the_card_on_the_latest_message_of_the_person():
    from types import SimpleNamespace
    from cornet.app.card.ask_overlay import AskOverlay
    from cornet.loop.output import OutputMixin
    shown = []
    loop = SimpleNamespace(state={"card": True}, ask_ui=SimpleNamespace(show_reaction=lambda e: shown.append(e)), run_on_main=lambda fn, *a: fn(*a))
    OutputMixin.react(loop, "🎉")
    assert shown == ["🎉"]
    loop.state = {"card": False}
    OutputMixin.react(loop, "🎉")
    assert shown == ["🎉"]                                                                    # no card: nothing to hang it on
    card = SimpleNamespace(turns=[("user", "first"), ("assistant", "ok"), ("user", "thanks!"), ("assistant", "…")], _ensure_bubble=lambda: None, relayout=lambda animate=True: None)
    AskOverlay.show_reaction(card, "🎉")
    assert card.turns[3] == ("reaction", "🎉") and card.turns[2] == ("user", "thanks!")          # right after the latest user message
    AskOverlay.show_reaction(card, "👍")
    assert [t for t in card.turns if t[0] == "reaction"] == [("reaction", "👍")]                  # one reaction per message
    empty = SimpleNamespace(turns=[], _ensure_bubble=lambda: None, relayout=lambda animate=True: None)
    AskOverlay.show_reaction(empty, "🎉")
    assert empty.turns == []                                                                    # no message yet: nothing to react to


def test_reaction_for_follows_jev_then_the_rules_and_never_reacts_to_a_hand_off():
    from cornet.agent import orchestrate
    chosen = orchestrate.Plan("agent", reaction="🎉", judged=True)
    assert orchestrate.reaction_for(chosen, "anything", None) == "🎉"
    assert orchestrate.reaction_for(chosen, "anything", "ask") is None                          # a request handed over by Claude Code
    assert orchestrate.reaction_for(orchestrate.Plan("agent", judged=True), "thanks a lot", None) is None   # Jev answered and said no: the words do not decide
    assert orchestrate.reaction_for(orchestrate.Plan("agent"), "thanks a lot", None) == "🎉"    # Jev did not answer: the plain rules


def test_process_keeps_its_hand_off_parameter_and_does_not_overwrite_it():
    import ast
    import inspect
    import textwrap
    from cornet.loop.request import RequestMixin
    tree = ast.parse(textwrap.dedent(inspect.getsource(RequestMixin.process)))
    assigned = [t.id for node in ast.walk(tree) if isinstance(node, ast.Assign) for t in node.targets if isinstance(t, ast.Name)]
    assert "mode" not in assigned   # `mode` is the Claude Code hand-off: it once was overwritten by the fast-path mode, which sent every request to the agent


def test_jev_picks_the_emoji_from_the_message_kind_and_only_when_sure():
    from cornet.agent import intent
    sure = lambda kind, p: {"choice": kind, "probabilities": {kind: p, "none": 1 - p}}   # noqa: E731
    assert intent.reaction_from(sure("music", 0.9)) == "🎵" and intent.reaction_from(sure("task", 0.7)) == "👍"
    assert intent.reaction_from(sure("music", 0.4)) == "" and intent.reaction_from(sure("none", 0.99)) == ""   # unsure, or not a kind that gets one
    assert intent.reaction_from(None) == "" and intent.reaction_from({"oops": 1}) == ""                       # an answer that did not come


def test_a_reaction_is_sent_to_the_phone_too():
    from types import SimpleNamespace
    from cornet.loop.output import OutputMixin
    sent = []
    loop = SimpleNamespace(state={"card": False, "remote_on": True}, ask_ui=None, remote_server=SimpleNamespace(notify=lambda kind, **kw: sent.append((kind, kw))))
    OutputMixin.react(loop, "🎵")
    assert sent == [("reaction", {"emoji": "🎵"})]


def test_the_real_server_accepts_a_reaction_event():
    from cornet.remote import server
    assert server.make_event("reaction", 3, emoji="🎵") == {"type": "reaction", "turn": 3, "emoji": "🎵"}
