from cornet.agent import fastpath
from cornet.voice.live import LiveCommands

APPS = {name: fastpath.words(" ".join(spelled)) for name, spelled in {
    "Slack": ["slack"], "Notes": ["notes"], "Google Chrome": ["google", "chrome"], "Microsoft Word": ["microsoft", "word"],
    "Microsoft Excel": ["microsoft", "excel"]}.items()}


class Clock:
    t = 0.0
    def __call__(self): return self.t


def make():
    clock, ran = Clock(), []
    def run(text):
        found = fastpath.matching_apps(text, APPS)
        if len(found) == 1 and " and " not in f" {text} ":
            ran.append(found[0]); return found[0]
        return None
    return LiveCommands(APPS, run, clock), clock, ran


def test_commands_run_as_they_are_said_each_once_even_while_the_text_is_revised():
    live, clock, ran = make()
    live.update(1, "Open slack")                      # just said: not settled, the name might be longer
    assert ran == []
    clock.t = 0.7; live.tick()                        # nothing changed for 0.6 s: it is said
    assert ran == ["Slack"]
    live.update(1, "Open slack open notes")           # the line grows; the first command must not run again
    assert ran == ["Slack"]
    live.update(1, "Open slack open notes open chrome")   # "open notes" is followed by another command
    assert ran == ["Slack"]                           # but it was only just heard: the recogniser may still correct it
    clock.t = 1.0; live.tick()
    assert ran == ["Slack", "Notes"]
    clock.t = 2.0; live.tick()
    assert ran == ["Slack", "Notes", "Google Chrome"] and live.finish() == ""


def test_a_name_that_is_still_coming_is_waited_for_and_the_agent_gets_what_is_not_a_command():
    live, clock, ran = make()
    live.update(1, "open microsoft")
    clock.t = 5.0; live.tick()
    assert ran == []                                  # Word or Excel: wait for the rest of the name
    live.update(1, "open microsoft word")
    clock.t = 6.0; live.tick()
    assert ran == ["Microsoft Word"]
    live.update(2, "summarize this page")             # no command in it
    live.update(3, "open slack and then write hello", completed=True)   # a second step: the agent's
    assert live.finish() == "summarize this page open slack and then write hello" and ran == ["Microsoft Word"]


def test_filler_and_greetings_are_not_sent_to_the_agent():
    live, clock, ran = make()
    live.update(1, "Hey cornet open notes", completed=True)
    live.update(2, "Thank you.", completed=True)
    assert ran == ["Notes"] and live.finish() == ""


def test_a_repeated_guess_is_not_run_twice_and_a_correction_is_waited_for():
    live, clock, ran = make()
    live.update(1, "open slack open notes open notes")      # the recogniser's early guess repeats the last command
    clock.t = 1.0; live.update(1, "open slack open notes open notes"); live.tick()
    assert ran == ["Slack", "Notes"]                        # "open notes" ran once
    live.update(1, "open slack open notes open chrome")     # then it corrects the repeat
    clock.t = 2.5; live.tick()
    assert ran[-1] in ("Notes", "Google Chrome") and ran.count("Notes") == 1


def test_a_repeated_guess_at_the_end_is_corrected_into_a_new_command_at_release():
    live, clock, ran = make()
    live.update(1, "open slack open notes open notes")
    clock.t = 1.0; live.update(1, "open slack open notes open notes"); live.tick()
    live.update(1, "open slack open notes open chrome")        # the correction arrives, and then the key is let go
    assert live.finish() == "" and ran == ["Slack", "Notes", "Google Chrome"]


def test_everything_heard_before_an_understood_command_is_dropped():
    live, clock, ran = make()
    live.update(10**19, "the weather mm what", completed=True)       # stray words in a line of their own (ids are not sequential)
    live.update(5, "uh the thing open slack", completed=True)        # stray words before the command in the same line
    assert ran == ["Slack"]
    live.update(9, "and then summarize this page", completed=True)   # after the command: for the agent
    assert live.finish() == "and then summarize this page"
    live2, clock2, ran2 = make()
    live2.update(1, "write a poem", completed=True)                  # no command follows: the agent gets it
    assert live2.finish() == "write a poem"
