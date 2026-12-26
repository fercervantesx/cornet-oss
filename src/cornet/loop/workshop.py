"""The workshop for VoiceLoop (voice_loop.py): pictures made by Google's Gemini image model with the person's own key, and files shown to the person.
Everything lands in the request's own folder (tools/workshop.py)."""

import urllib.request
from urllib.parse import urlsplit

from cornet.keys import get_key
from cornet.tools import pysandbox, web, workshop

IMAGE_MODEL = "gemini-2.5-flash-image"   # Google AI Studio's image model (the Gemini API with the person's key)
IMAGE_TIMEOUT_MS = 150_000
MAX_REFERENCE_BYTES = 4_000_000
DECLINED = ("The image model made no picture for that request. Tell the person plainly, say what you would change, and do not try the same thing again "
            "or a reworded way round it.")


ELSEWHERE = (" If the person agrees, the picture can be made in an image site they already use in their own browser (Gemini, ChatGPT, Copilot Designer, Ideogram, Adobe Firefly, "
             "Midjourney...): ask which with ask_user (the one or two most likely from what is open or what you know of them, and \"no, skip it\"), never assume one, then work in "
             "their own browser with open_url and the screen tools, download the result, and bring_file(\"downloads:latest\") brings it in. It uses their own account, so say so first.")


class WorkshopMixin:
    """generate_image and show_files."""

    def make_image(self, folder, prompt: str, aspect: str, reference: str) -> str:
        """One picture from Google's Gemini image model with the person's own key, saved in the request's `out/`. The reply is for the model: the
        file's name, or why there is none."""
        key = get_key("gemini")
        if not key:
            return ("Pictures are made with the person's own Gemini key, and none is saved on this Mac: tell the person to add one in Settings > Model."
                    + ELSEWHERE)
        from google import genai
        from google.genai import types
        contents: list = [prompt]
        if reference:
            found = workshop.inside(folder, reference)
            if found is None or found.suffix.lower() not in workshop.IMAGE_TYPES:
                return f"Not made: {reference!r} is not a picture in this request's folder (in/ or out/)."
            raw = found.read_bytes()
            if len(raw) > MAX_REFERENCE_BYTES:
                return "Not made: the reference picture is over 4 MB; make a smaller copy with run_python first."
            contents.insert(0, types.Part.from_bytes(data=raw, mime_type=workshop.IMAGE_TYPES[found.suffix.lower()]))
        try:
            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=IMAGE_TIMEOUT_MS))
            reply = client.models.generate_content(model=IMAGE_MODEL, contents=contents, config=types.GenerateContentConfig(
                response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio=aspect)))
        except Exception as problem:
            code = getattr(problem, "code", None)
            if code in (401, 403) or "API key not valid" in str(problem):
                return "Not made: Google did not accept the person's Gemini key. Tell them to check it in Settings > Model." + ELSEWHERE
            if code == 429:
                return ("Not made: Google is limiting pictures on the person's key right now (free keys allow few or none). Tell the person plainly."
                        + ELSEWHERE)
            return (f"Not made: Google could not make the picture right now ({code or type(problem).__name__}). Tell the person, and offer to try again later."
                    + ELSEWHERE)
        parts = [part for candidate in (reply.candidates or []) for part in ((candidate.content.parts if candidate.content else None) or [])]
        image = next((part.inline_data for part in parts if part.inline_data is not None and part.inline_data.data), None)
        if image is None:   # no picture: Google declined it
            return DECLINED
        suffix = ".jpg" if image.mime_type == "image/jpeg" else ".webp" if image.mime_type == "image/webp" else ".png"
        path = workshop.unique(folder, "image", suffix)
        path.write_bytes(image.data)
        return f"Made {path.relative_to(folder)} ({path.stat().st_size // 1024} KB). Look at it with show_files, or change it with run_python."

    def show_files(self, folder, names: list, note: str) -> str:
        """Files from the request's folder on the card: a thumbnail each, with ways to open, save and find them."""
        paths = [workshop.inside(folder, n) for n in names]
        missing = [n for n, p in zip(names, paths) if p is None]
        if missing:
            return f"Not shown: {', '.join(missing)} is not a file in this request's folder (out/ or in/)."
        if not (self.state["card"] and self.ask_ui is not None):
            return "No card is open here, so the files could not be shown: say where they are saved."
        self.run_on_main(self.ask_ui.show_files, [str(p) for p in paths], note)
        return "shown on the card"

    def run_python(self, folder, code: str, purpose: str) -> str:
        """The run_python tool: the code runs in the sandbox (tools/pysandbox.py) and the reply says what it printed and what it wrote."""
        done = pysandbox.run(code, folder)
        made = "; ".join(f"{name} ({size // 1024 or 1} KB)" for name, size in done.files) or "nothing yet in out/"
        return f"{'Ran.' if done.ok else 'Failed.'} Printed:\n{done.text}\nFiles in out/: {made}"

    def bring_file(self, folder, source: str) -> str:
        """The bring_file tool: a picture or file of the person's own (Desktop, Downloads, Documents, Pictures), a picture from the web, or the screen, copied into `in/`."""
        source = source.strip()
        try:
            if source == "screen":
                if self.cornet is None or self.cornet.screen is None:
                    return "The screen cannot be copied here."
                path = workshop.save_download(folder, self.cornet.screen(), "image/jpeg", "screen")
            elif source.lower().startswith(("http://", "https://")):
                web.require_public(source)
                request = urllib.request.Request(source, headers={"User-Agent": web.USER_AGENT})
                with web._opener.open(request, timeout=web.TIMEOUT) as response:   # every redirect hop is checked to be public
                    data = response.read(workshop.MAX_DOWNLOAD_BYTES + 1)
                    path = workshop.save_download(folder, data, response.headers.get("Content-Type", ""), urlsplit(source).hostname or "web")
            elif source.lower() in ("downloads:latest", "latest download", "newest download"):
                path = workshop.bring_from_disk(folder, str(workshop.newest_download()))
            else:
                path = workshop.bring_from_disk(folder, source)
        except (workshop.NotBrought, web.NotAllowed) as problem:
            return f"Not brought in: {problem}"
        except Exception as problem:
            return f"Not brought in: {type(problem).__name__}: {str(problem)[:120]}"
        return f"Brought in as {path.relative_to(folder)} ({path.stat().st_size // 1024 or 1} KB)."
