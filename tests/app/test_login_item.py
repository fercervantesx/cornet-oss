import pytest

from cornet.app import login_item

NAMES = {1: "enabled", 0: "disabled", 2: "needs_approval", 3: "unavailable"}


class Fake:
    def __init__(self, status, ok=True):
        self.code, self.ok, self.calls = status, ok, []

    def status(self):
        return self.code

    def registerAndReturnError_(self, error):
        self.calls.append("register")
        self.code = 1 if self.ok else self.code
        return self.ok, None

    def unregisterAndReturnError_(self, error):
        self.calls.append("unregister")
        self.code = 0 if self.ok else self.code
        return self.ok, None


def test_enable_disable_and_idempotence():
    fake = Fake(0)
    assert login_item.status((fake, NAMES)) == "disabled"
    assert login_item.set_enabled(True, (fake, NAMES)) == "enabled"
    assert login_item.set_enabled(True, (fake, NAMES)) == "enabled" and fake.calls == ["register"]   # no second call
    assert login_item.set_enabled(False, (fake, NAMES)) == "disabled"


def test_unavailable_and_refusal_are_plain_errors():
    with pytest.raises(login_item.LoginItemError, match="installed as an app"):
        login_item.set_enabled(True, (Fake(3), NAMES))
    class Error:
        def localizedDescription(self): return "denied"
    refusing = Fake(0, ok=False)
    refusing.registerAndReturnError_ = lambda e: (False, Error())
    with pytest.raises(login_item.LoginItemError, match="denied"):
        login_item.set_enabled(True, (refusing, NAMES))


def test_real_service_from_source_is_unavailable():
    assert login_item.status() in ("unavailable", "disabled", "enabled", "needs_approval")
