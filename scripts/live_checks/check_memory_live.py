"""Manual check against the model chosen in Settings > Model (a Gemini key or a local model): it saves a fact, then still knows it after new_session(). Uses a temp folder."""
import io, pathlib, tempfile

from PIL import Image

from cornet.agent import memory
from cornet.agent.core import Cornet
from cornet.loop.providers import profile_for
from cornet.settings import load_settings

said = []
folder = pathlib.Path(tempfile.mkdtemp())
profile = profile_for(load_settings())
buf = io.BytesIO(); Image.new("RGB", (640, 400), "white").save(buf, "JPEG")
cornet = Cornet(profile, say=lambda t, language="": said.append(t), point=lambda *a: None, act=lambda *a: None,
                confirm=lambda r: True, stopped=lambda: False, memory=memory.manager(folder))
cornet.set_style("text")
cornet.turn(buf.getvalue(), "Remember that my name is Sam and I prefer answers in Spanish.")
cornet.new_session()
said.clear()
cornet.turn(buf.getvalue(), "What is my name?")
print("notes:", [p.name for p in folder.rglob("*.md")])
print("answer:", said)
assert any("Sam" in t for t in said), "it did not remember"

cornet.new_session()
said.clear()
cornet.turn(buf.getvalue(), "Save this procedure for later: in the app Quillpad, to export a note, hold Option, click the owl icon, then pick "
            "Moonlight. Title it 'Quillpad: export a note'.")
cornet.new_session()
said.clear()
cornet.turn(buf.getvalue(), "How do I export a note in Quillpad?")
print("procedure answer:", said)
assert any("owl" in t.lower() and "moonlight" in t.lower() for t in said), "it did not reuse the saved procedure"
print("OK")
