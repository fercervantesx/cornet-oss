import time

from cornet.remote.display import Display


class Fakes:
    """A display that is asleep until `caffeinate` runs, and a log of every command run."""

    def __init__(self, awake=False, idle=300.0):
        self.awake, self.idle, self.commands = awake, idle, []

    def run(self, command, **kwargs):
        self.commands.append(command[0] if command[0] != "pmset" else "pmset")
        if command[0] == "caffeinate":
            self.awake = True
        if command[0] == "pmset":
            self.awake = False

    def display(self, **kwargs):
        return Display(active=lambda: 1 if self.awake else 0, run=self.run, idle=lambda: self.idle, **kwargs)


def test_a_sleeping_display_is_woken():
    fakes = Fakes(awake=False)
    display = fakes.display(wake_seconds=2.0)
    assert display.ensure_awake() is True
    assert fakes.commands == ["caffeinate"] and display.woke is True


def test_an_awake_display_is_left_alone():
    fakes = Fakes(awake=True)
    display = fakes.display()
    assert display.ensure_awake() is True
    display.used()
    assert fakes.commands == [] and display.woke is False   # nothing woken, so nothing to put back to sleep


def test_a_display_that_will_not_wake_reports_failure():
    fakes = Fakes(awake=False)
    fakes.run = lambda command, **kwargs: fakes.commands.append(command[0])   # caffeinate does nothing
    display = Display(active=lambda: 0, run=fakes.run, idle=lambda: 300, wake_seconds=0.6)
    assert display.ensure_awake() is False and display.woke is False


def test_a_display_cornet_woke_goes_back_to_sleep_when_nobody_touched_the_mac():
    fakes = Fakes(awake=False, idle=300)   # five minutes since anyone touched the keyboard
    display = fakes.display(wake_seconds=2.0, sleep_after=0.1)
    display.ensure_awake()
    display.used()
    time.sleep(0.5)
    assert fakes.commands == ["caffeinate", "pmset"] and fakes.awake is False and display.woke is False


def test_a_display_someone_is_using_is_never_switched_off():
    fakes = Fakes(awake=False, idle=3)   # the keyboard was touched three seconds ago: the owner is back
    display = fakes.display(wake_seconds=2.0, sleep_after=0.1)
    display.ensure_awake()
    display.used()
    time.sleep(0.5)
    assert "pmset" not in fakes.commands and fakes.awake is True
    assert display.woke is False   # and Cornet stops managing it: it is the user's now


def test_each_use_pushes_the_sleep_back():
    fakes = Fakes(awake=False, idle=300)
    display = fakes.display(wake_seconds=2.0, sleep_after=0.4)
    display.ensure_awake()
    for _ in range(4):   # a call: a capture every 0.2 s, so the display must stay on throughout
        display.used()
        time.sleep(0.2)
    assert "pmset" not in fakes.commands
    time.sleep(0.8)
    assert "pmset" in fakes.commands   # and sleeps once the calls stop
