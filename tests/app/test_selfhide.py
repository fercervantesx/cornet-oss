from cornet.app import selfhide


class Win:
    mode = None
    def setSharingType_(self, mode): self.mode = mode


def test_windows_are_hidden_from_capture_until_the_recording_setting_is_on():
    selfhide.windows.clear()
    a = Win(); selfhide.sync({}); selfhide.register(a); assert a.mode == 0
    selfhide.sync({"show_in_recordings": True}); assert a.mode == 1
    b = Win(); selfhide.register(b); assert b.mode == 1
    selfhide.sync({}); assert a.mode == 0 and b.mode == 0
