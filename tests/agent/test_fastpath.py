from cornet.agent import fastpath

APPS = {name: fastpath.words(" ".join(spelled)) for name, spelled in {
    "Google Chrome": ["google", "chrome"], "Mail": ["mail"], "Notes": ["notes"], "Calculator": ["calculator", "calculadora"],
    "Visual Studio Code": ["visual", "code"], "zoom.us": ["zoom"], "Messages": ["messages", "mensajes"]}.items()}


def jev(single, op, p=0.95):
    return lambda text, key: {"single": {"noul": single}, "op": {"choice": op, "probabilities": {op: p}}}


def test_an_app_is_found_by_exact_name_alias_or_other_language_never_by_closeness():
    assert fastpath.matching_apps("open chrome", APPS) == ["Google Chrome"]
    assert fastpath.matching_apps("abre la calculadora", APPS) == ["Calculator"]
    assert fastpath.matching_apps("open vscode", APPS) == ["Visual Studio Code"]
    assert fastpath.matching_apps("open gmail", APPS) == []            # Mail is close, but gmail is a website: the agent decides
    assert fastpath.matching_apps("cierra la aplicación de mensajes", APPS) == ["Messages"]


def test_the_route_acts_only_when_sure_and_the_app_is_named():
    r = fastpath.route("open chrome", "k", APPS, jev(0.7, "open_app"))
    assert r.fast and r.app == "Google Chrome"
    assert not fastpath.route("open gmail", "k", APPS, jev(0.7, "open_app")).fast                # not an installed app
    assert not fastpath.route("open chrome", "k", APPS, jev(0.3, "open_app")).fast               # not sure it is one command
    assert not fastpath.route("open chrome", "k", APPS, jev(0.7, "open_app", 0.4)).fast          # not sure which command
    assert fastpath.route("open chrome", "k", APPS, jev(0.7, "open_app", 0.6)).fast              # an installed app is named exactly: a little less sure is enough
    assert not fastpath.route("scroll down", "k", APPS, jev(0.7, "scroll", 0.6)).fast            # other operations keep the higher bar
    assert not fastpath.route("open chrome", "k", APPS, jev(0.9, "llm")).fast
    assert not fastpath.route("open Safari and search for flights", "k", APPS, jev(0.7, "open_app")).fast   # a second step
    assert not fastpath.route("scroll down until you find the pricing section", "k", APPS, jev(0.7, "scroll")).fast
    assert fastpath.route("open chrome", None, APPS, jev(0.7, "open_app")) is None               # no key: nothing decided
    boom = lambda text, key: (_ for _ in ()).throw(TimeoutError("slow"))
    assert fastpath.route("open chrome", "k", APPS, boom) is None                                 # a failed call: the agent runs


def test_localised_names_are_read_from_the_apps_own_files(tmp_path):
    import plistlib
    app = tmp_path / "Calculator.app/Contents/Resources"
    app.mkdir(parents=True)
    (app / "InfoPlist.loctable").write_bytes(plistlib.dumps({"es": {"CFBundleDisplayName": "Calculadora"}, "fr": {"CFBundleDisplayName": "Calculatrice"}}))
    found = fastpath.installed([tmp_path])
    assert found["Calculator"] == {"calculator", "calculadora"}      # Spanish and English only; other languages are not used


def test_ordinary_words_inside_an_app_name_do_not_name_the_app():
    apps = {"System Settings": {"ajustes", "settings", "system", "sistema"}}   # "del" is filtered out when names are read
    assert fastpath.matching_apps("abre el correo del trabajo", apps) == []
    assert "del" in fastpath.STOP_WORDS and "the" in fastpath.STOP_WORDS


def test_an_exact_word_wins_and_only_then_does_a_plural_count_as_its_singular():
    apps = {"Clock": fastpath.words("Clock"), "Clocks": fastpath.words("Clocks"), "Notes": fastpath.words("Notes")}
    assert fastpath.matching_apps("open clocks", apps) == ["Clocks"]            # exactly what was said
    assert fastpath.matching_apps("open clock", apps) == ["Clock"]
    assert fastpath.matching_apps("open note", apps) == ["Notes"]               # nothing exact: the plural is allowed
    assert fastpath.route("open clocks", "k", apps, jev(0.7, "open_app")).app == "Clocks"


def test_finder_and_the_utilities_apps_are_found(tmp_path):
    for base, name in (("Applications/Utilities", "Terminal"), ("System/Library/CoreServices", "Finder"), ("System/Library/CoreServices", "Dock"),
                       ("Applications", "Mail")):
        (tmp_path / base / f"{name}.app").mkdir(parents=True)
    found = fastpath.installed([tmp_path / "Applications", tmp_path / "Applications/Utilities", fastpath.CORE.__class__(tmp_path / "System/Library/CoreServices")])
    assert "Terminal" in found and "Mail" in found
    real = fastpath.installed()
    assert "Finder" in real and "Dock" not in real and "Terminal" in real        # the real folders on this Mac
    assert fastpath.matching_apps("open finder", real) == ["Finder"]


def test_a_running_transcript_is_split_into_commands_at_the_opening_verbs():
    def said(text):
        return [(w, i * 0.3, i * 0.3 + 0.25) for i, w in enumerate(text.split())]
    words = said("Hey Cornet open Slack. Open Notes, switch to Chrome and then abre calculadora")
    cuts = fastpath.split_commands(words)
    spans = [" ".join(w for w, _, _ in words[a:b]) for a, b in cuts]
    assert spans == ["open Slack.", "Open Notes,", "switch to Chrome", "abre calculadora"]
    assert fastpath.split_commands(said("what time is it")) == []


def test_a_command_is_complete_when_followed_by_another_or_when_its_last_word_was_not_cut_off():
    apps = {"Slack": {"slack"}, "Notes": {"note"}, "Microsoft Word": {"microsoft", "word"}, "Microsoft Excel": {"microsoft", "excel"}}

    def said(text, gap=0.3):
        return [(w, i * gap, i * gap + 0.25) for i, w in enumerate(text.split())]
    words = said("open Slack open Notes")                       # ends at 1.15 s
    ready, _ = fastpath.commands_ready(words, 2.0, False, apps)
    assert [t for t, _ in ready] == ["open Slack", "open Notes"]    # the last one ended well before the end of the audio
    ready, _ = fastpath.commands_ready(words, 1.2, False, apps)
    assert [t for t, _ in ready] == ["open Slack"]                  # the last word touches the end of the audio: maybe cut off, wait
    ready, _ = fastpath.commands_ready(said("open Microsoft"), 5.0, False, apps)
    assert ready == []                                              # two apps match: wait for the rest of the name
    ready, before = fastpath.commands_ready(said("summarize this open Slack"), 5.0, False, apps)
    assert [t for t, _ in ready] == ["open Slack"] and before == ["summarize", "this"]
    ready, _ = fastpath.commands_ready(said("open Microsoft"), 5.0, True, apps)
    assert [t for t, _ in ready] == ["open Microsoft"]              # the key is let go: whatever is there is handled


def test_the_app_with_the_most_name_words_in_the_request_wins():
    apps = {"Microsoft Word": fastpath.words("Microsoft Word"), "Microsoft Excel": fastpath.words("Microsoft Excel"),
            "Google Chrome": fastpath.words("Google Chrome")}
    assert fastpath.matching_apps("open microsoft word", apps) == ["Microsoft Word"]
    assert sorted(fastpath.matching_apps("open microsoft", apps)) == ["Microsoft Excel", "Microsoft Word"]   # a tie: wait for more
    assert fastpath.matching_apps("open chrome", apps) == ["Google Chrome"]


def test_the_app_whose_whole_name_was_said_wins_over_one_that_only_shares_a_word():
    apps = {"Spotify": fastpath.words("Spotify"), "Studio by Spotify Labs": {"spotify", "labs"}, "Notes": fastpath.words("Notes")}
    assert fastpath.matching_apps("open spotify", apps) == ["Spotify"]
    assert fastpath.matching_apps("open spotify labs", apps) == ["Studio by Spotify Labs"]       # more of its name was said
    two = {"Clock": {"clock"}, "World Clock": {"world", "clock"}}
    assert fastpath.matching_apps("open clock", two) == ["Clock"]


def test_the_assistants_own_name_never_names_an_app():
    apps = {"Cornet": {w for w in fastpath.words("Cornet") if w not in fastpath.STOP_WORDS}, "Notes": fastpath.words("Notes")}
    assert fastpath.matching_apps("hey cornet open twitter", apps) == []
    assert fastpath.matching_apps("hey cornet open notes", apps) == ["Notes"]


def test_the_question_to_jev_carries_the_installed_apps_so_news_can_be_told_from_a_website():
    body = fastpath.build("open news", ["Notes", "News", "Slack"])
    assert body["state"] == {"request": "open news", "installed_apps": ["Notes", "News", "Slack"]}
    assert "installed_apps" in body["questions"]["op"]["instructions"] and set(body["questions"]["op"]["criteria"]) == set(fastpath.OPS)
    assert "`request`" in body["questions"]["single"]["instructions"]


def test_an_app_named_by_two_letters_can_be_found(tmp_path):
    (tmp_path / "TV.app").mkdir()
    (tmp_path / "Mail.app").mkdir()
    found = fastpath.installed([tmp_path])
    assert fastpath.matching_apps("open tv", found) == ["TV"] and fastpath.matching_apps("open the tv app", found) == ["TV"]


def test_a_second_language_name_does_not_count_against_the_whole_name_that_was_said():
    apps = {"Music": {"music", "musica"}, "Background Music": {"background", "music"}}
    fastpath.PRIMARY.update({"Music": {"music"}, "Background Music": {"background", "music"}})
    try:
        assert fastpath.matching_apps("open music", apps) == ["Music"]
    finally:
        fastpath.PRIMARY.clear()


def test_closing_an_app_is_matched_against_the_apps_that_are_running_and_asks_jev_about_them():
    r = fastpath.route("close messages", "k", APPS, jev(0.6, "quit_app", 0.99))
    assert r.fast and r.op == "quit_app" and r.app == "Messages" and "quit_app" in fastpath.HANDLED
    assert not fastpath.route("close gmail", "k", APPS, jev(0.7, "quit_app", 0.9)).fast          # not an app that is open
    body = fastpath.build("close messages", ["Mail", "Messages"], ["Messages"])
    assert body["state"]["running_apps"] == ["Messages"] and "running_apps" in body["questions"]["op"]["instructions"]
    assert "window" in fastpath.OPS["close_window"] and "app" in fastpath.OPS["quit_app"]


def test_window_placement_names_one_app_and_a_side_or_two_apps_in_the_order_they_were_said():
    running = {"Slack": {"slack"}, "Google Chrome": {"google", "chrome"}, "Notes": {"notes"}}

    def ask(side="left", first="left", op="place_window"):
        return lambda text, key: {"single": {"noul": 0.8}, "op": {"choice": op, "probabilities": {op: 0.99}},
                                  "side": {"choice": side, "probabilities": {side: 0.99}}, "first": {"choice": first, "probabilities": {first: 0.99}}}

    r = fastpath.route("put slack on the right", "k", running, ask("right"))
    assert r.fast and r.op == "place_window" and r.app == "Slack" and r.side == "right"
    assert not fastpath.route("put it on the right", "k", running, ask("right")).fast                      # no app named
    tile = fastpath.route("slack and chrome side by side", "k", running, ask(op="tile_windows"))
    assert tile.fast and tile.apps == ("Slack", "Google Chrome")                                               # the first said goes left
    flipped = fastpath.route("slack on the right and chrome on the left", "k", running, ask(op="tile_windows", first="right"))
    assert flipped.apps == ("Google Chrome", "Slack")                                                           # left app first
    assert not fastpath.route("slack chrome and notes side by side", "k", running, ask(op="tile_windows")).fast   # exactly two
    assert not fastpath.route("put slack on the left and then scroll", "k", running, ask("left")).fast        # a second step
    assert fastpath.named_in_order("Chrome and Slack", running) == ["Google Chrome", "Slack"]
