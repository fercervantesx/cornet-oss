"""Windows Cornet creates must never be released by AppKit when closed: Python still holds them, and the next use crashed the app."""

import pytest

pytest.importorskip("AppKit")
from AppKit import NSApplication


def test_closing_and_reopening_settings_is_safe(tmp_path, monkeypatch):
    from cornet import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")   # never touch the real settings file
    NSApplication.sharedApplication()
    from cornet.app.settings_window import core, window
    w = window.SettingsWindow.alloc().init()
    w.show()
    assert not w.window.isReleasedWhenClosed()
    w.window.close()                     # the red button: with the default this freed the window
    w.show()                             # ...and this used the freed window (the process died here)
    w.window.close()
    core.as_menu_bar_app()


def test_card_and_panel_windows_are_not_released_on_close():
    NSApplication.sharedApplication()
    from cornet.app.card import widgets
    from AppKit import NSMakeRect
    for window in (widgets.card_window(NSMakeRect(0, 0, 200, 100)), widgets.floating_panel(NSMakeRect(0, 0, 200, 100))):
        assert not window.isReleasedWhenClosed()


def test_the_model_tab_chooses_a_model_on_this_mac_or_gemini_with_a_key_kept_in_the_keychain(tmp_path, monkeypatch):
    from cornet import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    NSApplication.sharedApplication()
    from cornet.agent import local_model
    from cornet.app.settings_window import core, tab_model, window
    kept = {}
    monkeypatch.setattr(tab_model, "get_key", lambda name: kept.get(name))
    monkeypatch.setattr(tab_model, "set_key", lambda name, key: kept.__setitem__(name, key))
    monkeypatch.setattr(core, "get_key", lambda name: kept.get(name))   # no Keychain read
    monkeypatch.setattr(local_model, "models_of", lambda engine: [])   # never ask a running Ollama, Strata, LM Studio...
    monkeypatch.setattr(local_model, "engine_state", lambda engine: "off")
    codes = [code for _, code in settings.PROVIDERS]
    w = window.SettingsWindow.alloc().init()
    w.show()
    assert w.provider_popup.indexOfSelectedItem() == -1 and w.model_settings() == {}      # nothing chosen yet: Save leaves it so
    assert w.model_title.isHidden() and w.key_field.isHidden()
    w.provider_popup.selectItemAtIndex_(codes.index("gemini"))
    w.providerPicked_(None)
    assert not w.key_field.isHidden() and w.model_title.isHidden() and w.key_status.stringValue() == "No key yet"
    w.key_field.setStringValue_("  AIza-secret  ")
    w.saveKey_(None)
    assert kept == {"gemini": "AIza-secret"} and str(w.key_field.stringValue()) == "" and "Keychain" in str(w.key_status.stringValue())
    w.gemini_model_popup.selectItemAtIndex_(1)
    assert w.model_settings() == {"provider": "gemini", "model_id": "gemini-flash-latest"}
    w.provider_popup.selectItemAtIndex_(codes.index("local:llama"))   # Cornet built-in
    w.providerPicked_(None)
    assert w.key_field.isHidden() and not w.model_title.isHidden()
    w.fill_models("llama", local_model.CATALOG, None)   # what the background thread hands over
    assert w.model_settings() == {"provider": "local", "model_id": "gemma-4-e2b"}
    w.provider_popup.selectItemAtIndex_(codes.index("local:ollama"))   # an engine that lists nothing saves nothing
    w.providerPicked_(None)
    w.fill_models("ollama", [], None)
    assert w.model_settings() == {} and not w.model_title.isHidden() and w.refresh_button.isHidden()
    ollama = local_model.Model("ollama:gemma4:12b", "gemma4:12b (Ollama)", "", "", 7.7, "ollama", ("vision", "tools"))
    w.fill_models("ollama", [ollama], None)
    assert w.model_settings() == {"provider": "local", "model_id": "ollama:gemma4:12b"}
    w.fill_models("llama", local_model.CATALOG, None)   # a late answer for another engine is dropped
    assert w.model_settings()["model_id"] == "ollama:gemma4:12b"
    w.provider_popup.selectItemAtIndex_(codes.index("local:lmstudio"))   # an engine that may ask for a key shows its key row
    w.providerPicked_(None)
    w.engine_checked("lmstudio", "off")
    assert not w.engine_key_field.isHidden() and not w.get_engine_button.isHidden() and "LM Studio is not running" in str(w.engine_note.stringValue())
    w.engine_key_field.setStringValue_("lm-secret")
    monkeypatch.setattr(local_model, "engine_with_key", lambda engine, key: (True, 2) if key == "lm-secret" else (True, None))
    w.engine_key_checked("lmstudio", "lm-secret", True, 2)
    assert kept["lmstudio"] == "lm-secret" and str(w.engine_key_field.stringValue()) == "" and "2 models" in str(w.engine_key_status.stringValue())
    w.engine_checked("lmstudio", "on")
    assert w.get_engine_button.isHidden()
    w.provider_popup.selectItemAtIndex_(codes.index("local:ollama"))   # Ollama takes no key
    w.providerPicked_(None)
    w.engine_checked("ollama", "off")
    assert w.engine_key_field.isHidden() and not w.get_engine_button.isHidden()
    w.load_model_values({"provider": "local", "model_id": "strata:qwen4"})   # a saved model on this Mac selects its engine's entry
    assert codes[w.provider_popup.indexOfSelectedItem()] == "local:strata"
    w.load_model_values({"provider": "local", "model_id": "gemma-4-12b"})
    assert codes[w.provider_popup.indexOfSelectedItem()] == "local:llama"
    w.window.close()
    core.as_menu_bar_app()


def test_a_modal_overlay_always_has_a_way_out(monkeypatch):
    import time
    NSApplication.sharedApplication()
    from cornet.app.card import widgets
    from AppKit import NSMakeRect
    monkeypatch.setattr(widgets, "MODAL_TIMEOUT", 0.3)
    panel = widgets.floating_panel(NSMakeRect(0, 0, 200, 100))
    start = time.time()
    assert widgets.run_modal(panel) == 0              # nobody pressed anything: it closes itself instead of trapping the app
    assert time.time() - start < 3


def test_the_models_reasoning_shows_faintly_and_goes_away_with_the_answer():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    from AppKit import NSForegroundColorAttributeName
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.turns = [("user", "why?")]
    ui._ensure_bubble = lambda: None; ui.relayout = lambda animate=True: None
    ui.show_thought("first I will look at the function and then check the loop " * 4)
    ui.show_thought("now checking the bracket on line 41")
    assert [role for role, _ in ui.turns] == ["user", "thought"]          # one thought line, replaced as it streams
    text = ui.transcript_text()
    last = text.length() - 1
    start_alpha = text.attribute_atIndex_effectiveRange_(NSForegroundColorAttributeName, text.length() - 34, None)[0].alphaComponent()
    end_alpha = text.attribute_atIndex_effectiveRange_(NSForegroundColorAttributeName, last, None)[0].alphaComponent()
    assert end_alpha > start_alpha                                          # the newest words are the clearest
    ui._drop_thoughts()
    assert [role for role, _ in ui.turns] == ["user"]


def test_closing_the_card_does_not_raise_and_the_picker_forgets_its_last_box():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    from AppKit import NSMakeRect, NSScreen
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.begin_conversation("hello")
    ui.show_answer("an answer", 0)
    ui.dismiss()                                   # the fade block once returned a tuple, and PyObjC refused it
    screen = NSScreen.screens()[0]
    ui._selection_dialog(screen)
    ui.pick["view"].current = NSMakeRect(10, 10, 50, 50)            # a selection from an earlier use
    ui._selection_dialog(screen)
    assert ui.pick["view"].current is None                          # not drawn again before the next drag


def test_a_typed_request_continues_a_recent_conversation_and_the_plus_button_ends_it(monkeypatch):
    NSApplication.sharedApplication()
    import time
    from cornet.app.card import ask_overlay, widgets
    ui = ask_overlay.AskOverlay.alloc().init()
    shown = []
    monkeypatch.setattr(ui, "begin_conversation", lambda text, keep=False: shown.append((text, keep)) or ui.turns.append(("user", text)))
    ui.open_request("first")                                    # nothing before: a new conversation, the model starts clean
    first_id = ui.conversation_id
    assert ui.take_reset() and shown[-1] == ("first", True)
    ui.turns.append(("assistant", "reply")); ui.last_activity = time.time()
    ui.open_request("second")                                   # soon after: the same conversation, the model keeps its history
    assert ui.conversation_id == first_id and not ui.take_reset()
    ui.last_activity = time.time() - widgets.CONTINUE_WINDOW - 1
    ui.open_request("much later")                               # too long ago: a new one
    assert ui.conversation_id != first_id and ui.take_reset()
    ui.dismiss = lambda: None
    ui.newChat_(None)
    assert ui.turns == [] and ui.conversation_id is None and ui.take_reset()


def test_the_reply_box_grows_with_a_long_reply_and_shrinks_after_it_is_sent():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay, style
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.turns = [("user", "q"), ("assistant", "a")]
    ui._ensure_bubble()
    ui.field.setStringValue_("short")
    ui.field_changed()
    assert ui.field_h == style.FIELD_H
    ui.field.setStringValue_("a long reply that goes on and on, " * 12)
    ui.field_changed()
    assert style.FIELD_H < ui.field_h <= style.FIELD_MAX                       # taller, but not without limit
    ui.field.setStringValue_("x " * 2000)
    ui.field_changed()
    assert ui.field_h == style.FIELD_MAX
    ui.followup_submitted()
    assert ui.field_h == style.FIELD_H                                               # back to one line for the next reply


def test_starting_a_pairing_never_waits_on_the_main_thread(tmp_path, monkeypatch):
    import threading
    from cornet import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    NSApplication.sharedApplication()
    from cornet.app.settings_window import window
    w = window.SettingsWindow.alloc().init()
    w.show()
    seen = {}
    release = threading.Event()

    def slow_prepare(port):               # what a hung network call looks like
        seen["thread"] = threading.current_thread().name
        release.wait(3)
    monkeypatch.setattr(w, "prepare_pairing", slow_prepare)
    import time
    start = time.time()
    w.showPairing_(None)                   # the button
    assert time.time() - start < 1.0       # it returned at once, whatever the network does
    release.set()
    time.sleep(0.2)
    assert seen["thread"] == "cornet-pair-prepare"


def test_a_message_typed_while_cornet_works_waits_in_line_and_can_be_taken_back():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.begin_conversation("first")
    ui.show_thinking()
    assert ui.working
    ui.field.setStringValue_("then do this")
    ui.followup_submitted()
    assert ui.queued == ["then do this"] and ("queued", "then do this") in ui.turns and ui.followups.empty()   # nothing is sent yet
    ui.show_answer("said on the way", 0, True)                      # an answer mid-turn does not end the turn
    assert ui.working and ui.spins and ui.followups.empty()
    sent = []
    ui.notify = lambda: sent.append(True)
    ui.stop_thinking(0)                                             # the turn ends: the waiting message goes out
    assert sent and ui.take_followup() == "then do this" and ("user", "then do this") in ui.turns and not ui.queued
    ui.field.setStringValue_("and then this")
    ui.followup_submitted()                                         # still working on the second one
    assert ui.queued == ["and then this"]
    button = type("B", (), {"tag": lambda self: 0})()
    ui.editQueued_(button)                                          # a click takes it back into the box
    assert not ui.queued and str(ui.field.stringValue()) == "and then this" and all(role != "queued" for role, _ in ui.turns)


def test_stopping_the_work_returns_the_waiting_messages_to_the_box_instead_of_sending_them():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.begin_conversation("first")
    ui.show_thinking()
    ui.field.setStringValue_("next thing")
    ui.followup_submitted()
    ui.stop_thinking(0, True)
    assert ui.followups.empty() and str(ui.field.stringValue()) == "next thing" and not ui.queued


def test_a_voiced_request_is_recorded_like_a_typed_one_and_continues_the_same_conversation(tmp_path, monkeypatch):
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    from cornet import conversations
    monkeypatch.setattr(conversations, "DIR", tmp_path)
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.note_voiced("what time is it in Tokyo")
    ui.note_spoken("It is nine at night there.")
    first = ui.conversation_id
    conversations.save(ui.conversation_id, ui.turns)
    assert [title for _, title, _ in conversations.recent()] == ["what time is it in Tokyo"]
    ui.note_voiced("and in Lisbon")                       # soon after: the same conversation
    assert ui.conversation_id == first and ui.turns[-1] == ("user", "and in Lisbon")
    assert not ui.reset_agent                             # a voiced request never resets the model's history


def test_a_page_row_stays_in_the_conversation_and_survives_saving(tmp_path, monkeypatch):
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    from cornet import conversations
    monkeypatch.setattr(conversations, "DIR", tmp_path)
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.note_voiced("show me a cube")
    ui.note_page("A cube", "20261110-1-a-cube.html")
    ui.note_spoken("Here it is.")
    conversations.save(ui.conversation_id, ui.turns)
    turns = conversations.load(ui.conversation_id)
    assert ("page", "A cube\n20261110-1-a-cube.html") in turns
    ui2 = ask_overlay.AskOverlay.alloc().init()
    ui2.turns = list(turns)
    ui2.build_turns() if ui2.bubble else None
    from cornet.agent.core import Cornet
    assert [r for r, _ in turns].count("page") == 1                      # restoring the model's history skips the row: only words count


def test_esc_in_the_reply_box_closes_the_card_only_when_cornet_is_idle():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay, widgets
    ui = ask_overlay.AskOverlay.alloc().init()
    closed = []
    ui.dismiss = lambda: closed.append(True)
    delegate = widgets.FollowDelegate.alloc().init()
    delegate.owner = ui
    ui.working = True
    assert delegate.control_textView_doCommandBySelector_(None, None, "cancelOperation:") is True and closed == []   # busy: the stop is the key handler's job
    ui.working = False
    assert delegate.control_textView_doCommandBySelector_(None, None, "cancelOperation:") is True and closed == [True]


def test_return_approves_only_while_the_approval_card_is_the_key_window():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    ui = ask_overlay.AskOverlay.alloc().init()
    assert not ui.approval_key_ok()                               # no card at all
    bubble = type("B", (), {"shown": True, "key": False, "isVisible": lambda self: self.shown, "isKeyWindow": lambda self: self.key})()
    ui.bubble = bubble
    assert not ui.approval_key_ok()                               # the card is up but another app has the keyboard: Return is not an answer
    bubble.key = True
    assert ui.approval_key_ok()
    bubble.shown = False
    assert not ui.approval_key_ok()                               # a hidden card cannot be answered
    handed = []
    ui.focus_return = type("A", (), {"activateWithOptions_": lambda self, o: handed.append(o)})()
    ui.give_back_focus()
    assert handed == [2] and ui.focus_return is None              # the keyboard goes back to the app it came from, once
    ui.give_back_focus()
    assert handed == [2]


def test_what_cornet_did_stays_on_the_card_after_the_answer():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.turns = [("user", "edit my message")]
    ui._ensure_bubble = lambda: None; ui.relayout = lambda animate=True: None
    for line in ("Clicking", "Pressing a key", "Typing"):
        ui.show_activity(line)
    ui._drop_thoughts()                                                  # the answer arrives
    assert ui.turns[-1] == ("did", "Clicking\nPressing a key\nTyping")
    assert "Pressing a key" in str(ui.transcript_text().string())      # still drawn


def test_a_reaction_and_the_browser_preview_sit_under_the_latest_message_and_are_replaced_not_stacked():
    NSApplication.sharedApplication()
    from cornet.app.card import ask_overlay
    ui = ask_overlay.AskOverlay.alloc().init()
    ui.turns = [("user", "old"), ("assistant", "done"), ("user", "find a watch")]
    ui._ensure_bubble = lambda: None; ui.relayout = lambda animate=True: None
    ui.show_reaction("\U0001F44D"); ui.show_reaction("\U0001F440")                                  # one reaction at a time
    ui.show_preview(b"one"); ui.show_preview(b"two")
    assert [role for role, _ in ui.turns] == ["user", "assistant", "user", "reaction", "preview"] and ui.turns[3][1] == "\U0001F440"
    assert ui.preview_data == b"two"
    ui.turns.append(("assistant", "found it")); ui.turns.append(("user", "thanks"))                 # the next request: the old picture is not shown under it
    ui.show_preview(b"three")
    assert [role for role, _ in ui.turns].count("preview") == 1 and [t[0] for t in ui.turns[-2:]] == ["user", "preview"]   # under the newest message
    assert "\U0001F440" not in str(ui.transcript_text().string())                                  # badges and pictures are not words in the copied transcript


def test_the_card_is_one_pane_of_glass_that_follows_the_system_appearance():
    NSApplication.sharedApplication()
    from AppKit import NSColor, NSMakeRect
    from cornet.app.card import style, widgets
    window = widgets.card_window(NSMakeRect(0, 0, 200, 100))
    pane = window.contentView()
    assert window.appearance() is None                                     # light or dark, as the system is
    if widgets.GLASS is not None:   # its parts go on the glass's content view, not beside it
        assert isinstance(pane, widgets.GLASS) and pane.contentView() is window.surface and pane.cornerRadius() == style.CARD_RADIUS
    else:
        assert window.surface.superview() is pane
    assert style.TEXT_COLOR == NSColor.labelColor() and style.MUTED == NSColor.secondaryLabelColor()   # semantic colours, not white on dark
