"""Does the model use the exact controls (press_control) when the app lists them, or fall back to guessing coordinates?

  uv run python scripts/live_checks/check_controls_preference.py [trials]

A pretend Calculator: a picture, a list of its controls with references, and a stand-in for the accessibility tool. Nothing on
this Mac is touched. Uses the configured model for real, so it costs a few cents. Reports, per trial, which action tools the
model used and whether it reached the right answer.
"""
import io, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from PIL import Image, ImageDraw
from cornet.agent.core import Cornet
from cornet.loop.providers import profile_for
from cornet.settings import load_settings

KEYS = ["C", "7", "8", "9", "×", "4", "5", "6", "-", "1", "2", "3", "+", "0", ".", "="]
REF = {k: f"@fake:e{i + 1}" for i, k in enumerate(KEYS)}
BY_REF = {v: k for k, v in REF.items()}


class Calc:
    def __init__(self):
        self.typed = ""
        self.shown = "0"

    def press(self, key):
        if key == "C":
            self.typed, self.shown = "", "0"
        elif key == "=":
            try:
                self.shown = str(eval(self.typed.replace("×", "*")))
            except Exception:
                self.shown = "Error"
            self.typed = self.shown
        else:
            self.typed += key
            self.shown = self.typed

    def picture(self) -> bytes:
        img = Image.new("RGB", (320, 460), (40, 40, 40))
        d = ImageDraw.Draw(img)
        d.text((250, 30), self.shown, fill="white")
        for i, k in enumerate(KEYS):
            x, y = 12 + (i % 4) * 76, 90 + (i // 4) * 90
            d.rectangle((x, y, x + 68, y + 80), fill=(90, 90, 90))
            d.text((x + 30, y + 35), k, fill="white")
        buf = io.BytesIO(); img.save(buf, format="JPEG"); return buf.getvalue()

    def controls(self) -> str:
        lines = [f"Calculator, window \"Calculator\" (snapshot fake, {len(KEYS)} controls)",
                 f'  statictext "Display" = "{self.shown}"']
        lines += [f'  {REF[k]} button "{k}"' for k in KEYS]
        return "\n".join(lines)


class FakeDesk:
    def __init__(self, calc): self.calc, self.names = calc, {}
    def available(self): return True
    def snapshot(self, app=None, region=None, everything=False, max_lines=300): return self.calc.controls()
    def describe(self, ref): return f"button '{BY_REF.get(ref, ref)}'"
    def find(self, **kw): return self.calc.controls()
    def bounds(self, ref): return (0, 0, 10, 10)


def trial() -> dict:
    calc, used = Calc(), []
    def act(action, data):
        used.append(action)
        if action == "press_control":
            key = BY_REF.get(data.get("ref"))
            if key is None:
                return "not done (STALE_REF)"
            calc.press(key); return "done"
        return "this pretend Calculator only responds to press_control"
    cornet = Cornet(profile_for(load_settings()), say=lambda t, language="": None, point=lambda *a: None, act=act,
                    confirm=lambda r: True, stopped=lambda: False, confirm_required=lambda: False,
                    desk=FakeDesk(calc), screen=calc.picture)
    request = "In the Calculator app, work out 12 times 7 by pressing its buttons."
    for n in range(6):
        note = "\n\nControls of the front app, for press_control and type_into (read_app refreshes them):\n" + calc.controls()
        try:
            if not cornet.turn(calc.picture(), (request if n == 0 else "Continue if it is not finished.") + note, task=request):
                break
        except Exception as error:
            return {"error": f"{type(error).__name__}", "used": used, "shown": calc.shown}
    return {"used": used, "shown": calc.shown, "ok": calc.shown == "84"}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    results = [trial() for _ in range(n)]
    for r in results:
        print({k: (sorted(set(v)) if k == "used" else v) for k, v in r.items()}, f"({len(r['used'])} actions)")
    wrong = sum(1 for r in results if any(a in ("click", "type_text") for a in r["used"]))
    print(f"\nright answer: {sum(1 for r in results if r.get('ok'))}/{n}; used coordinate or key tools: {wrong}/{n}")
