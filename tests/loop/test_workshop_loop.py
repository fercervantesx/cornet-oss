from types import SimpleNamespace

from cornet.loop import workshop as loop_workshop
from cornet.tools import workshop


class Fake(loop_workshop.WorkshopMixin):
    def __init__(self, shown=None):
        self.state, self.ask_ui, self.shown = {"card": True}, SimpleNamespace(show_files=lambda *a: None), shown
        self.run_on_main = lambda fn, *args: self.shown.append(args) if self.shown is not None else fn(*args)

    def get_settings(self):
        return {}


class Refused(Exception):
    def __init__(self, code):
        super().__init__(f"{code} refused")
        self.code = code


def gemini(monkeypatch, key="my-key", image=b"\x89PNG-bytes", mime="image/png", error=None):
    """A stand-in for google.genai: records what the picture request carried, answers with `image` (None: Google declined), or raises `error`."""
    import google.genai as genai
    sent = []

    class Models:
        def generate_content(self, model, contents, config):
            sent.append((model, contents, config))
            if error is not None:
                raise error
            part = SimpleNamespace(inline_data=SimpleNamespace(data=image, mime_type=mime) if image else None)
            return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])

    monkeypatch.setattr(genai, "Client", lambda api_key, http_options: sent.append(("client", api_key)) or SimpleNamespace(models=Models()))
    monkeypatch.setattr(loop_workshop, "get_key", lambda account: key if account == "gemini" else None)
    return sent


def test_a_picture_is_saved_in_the_request_folder_and_every_failure_is_told_plainly(tmp_path, monkeypatch):
    folder = workshop.new_folder(tmp_path)
    sent = gemini(monkeypatch)
    said = Fake().make_image(folder, "a robot", "1:1", "")
    assert said.startswith("Made out/image-1.png") and (folder / "out" / "image-1.png").read_bytes() == b"\x89PNG-bytes"
    assert sent[0] == ("client", "my-key")                                                    # the person's own key
    model, contents, config = sent[1]
    assert model == loop_workshop.IMAGE_MODEL and contents == ["a robot"] and config.image_config.aspect_ratio == "1:1"
    (folder / "in" / "ref.png").write_bytes(b"ref")
    Fake().make_image(folder, "like this", "16:9", "in/ref.png")
    contents = sent[-1][1]
    assert contents[1] == "like this" and contents[0].inline_data.data == b"ref" and contents[0].inline_data.mime_type == "image/png"
    assert "not a picture in this request's folder" in Fake().make_image(folder, "x", "1:1", "../../etc/passwd")
    gemini(monkeypatch, image=None)
    declined = Fake().make_image(folder, "x", "1:1", "")
    assert "do not try the same thing again" in declined and "own browser" not in declined   # a refusal is never taken to another generator
    gemini(monkeypatch, error=Refused(403))
    assert "check it in Settings > Model" in Fake().make_image(folder, "x", "1:1", "") and "ask which with ask_user" in Fake().make_image(folder, "x", "1:1", "")
    gemini(monkeypatch, error=Refused(429))
    limited = Fake().make_image(folder, "x", "1:1", "")
    assert "limiting pictures" in limited and "ask which with ask_user" in limited and "their own account" in limited   # offered, asked first, never assumed
    gemini(monkeypatch, error=Refused(503))
    assert "try again later" in Fake().make_image(folder, "x", "1:1", "")


def test_without_a_gemini_key_the_picture_tool_says_so_plainly_and_asks_nothing_of_google(tmp_path, monkeypatch):
    folder = workshop.new_folder(tmp_path)
    sent = gemini(monkeypatch, key=None)
    said = Fake().make_image(folder, "a robot", "1:1", "")
    assert "add one in Settings > Model" in said and "none is saved" in said and sent == []


def test_only_files_inside_the_request_folder_are_shown(tmp_path):
    folder = workshop.new_folder(tmp_path)
    (folder / "out" / "a.svg").write_text("<svg/>")
    shown = []
    loop = Fake(shown)
    assert loop.show_files(folder, ["out/a.svg"], "the logo") == "shown on the card"
    assert shown == [([str((folder / "out" / "a.svg").resolve())], "the logo")]
    assert "Not shown" in loop.show_files(folder, ["out/a.svg", "../secret"], "") and len(shown) == 1
    loop.state = {"card": False}
    assert "No card is open" in loop.show_files(folder, ["out/a.svg"], "")
