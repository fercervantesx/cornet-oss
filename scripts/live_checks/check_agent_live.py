"""Manual end-to-end check of the agent with a real model and real apps. Run from a terminal with Accessibility granted:

  uv run python scripts/live_checks/check_agent_live.py [scenario ...]      (calculator, textedit)

Each scenario gives the agent a plain request, lets it work for a few rounds, then verifies the outcome by reading the app
itself (not by trusting what the model said). Needs a model key in the Keychain; it costs a few cents.
"""
import io, os, subprocess, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
import Quartz as Q
from PIL import Image
from cornet.tools import inject
from cornet.agent.core import Cornet
from cornet.loop.capture import controls_note
from cornet.loop.providers import profile_for
from cornet.tools.desktop import Desktop, DesktopError
from cornet.settings import load_settings

desk = Desktop()
profile = profile_for(load_settings())


def window_picture(app: str) -> bytes:
    path = f"/tmp/cornet_{app}.png"
    subprocess.run([desk.binary, "screenshot", "--app", app, path], capture_output=True, timeout=30)
    try:
        image = Image.open(path).convert("RGB")
    except OSError:
        image = Image.new("RGB", (300, 400), "gray")
    buffer = io.BytesIO(); image.save(buffer, format="JPEG"); return buffer.getvalue()


def mouse():
    p = Q.CGEventGetLocation(Q.CGEventCreate(None)); return (round(p.x), round(p.y))


def run(app: str, request: str, verify, rounds: int = 5) -> bool:
    log, said = [], []

    def act(action, data):
        log.append(action)
        try:
            if action == "press_control":
                return desk.click(data["ref"])
            if action == "type_into":
                return desk.type_text(data["ref"], data["text"])
            if action == "open_app":
                subprocess.run(["open", "-a", data["name"]], check=False); time.sleep(1.5); return "opened"
            if action == "press_key":
                inject.press_key(data["key"], data.get("modifiers") or []); return "done"
            if action == "type_text":
                inject.type_text(data["text"]); return "done"
            return "not available in this check"
        except DesktopError as error:
            return f"{'not done' if error.retry_safe else 'may have happened'} ({error})"

    cornet = Cornet(profile, say=lambda text, language="": said.append(text), point=lambda *a: None, act=act,
                    confirm=lambda reasons: True, stopped=lambda: False, confirm_required=lambda: False, desk=desk,
                    screen=lambda: window_picture(app))
    started = time.time()
    for n in range(rounds):
        try:
            message = (request if n == 0 else "Continue if it is not finished.") + controls_note(desk, app)
            if not cornet.turn(window_picture(app), message, task=request):
                break
        except Exception as error:
            print(f"  model call failed: {type(error).__name__}"); time.sleep(3)
    ok = False
    try:
        ok = verify()
    except DesktopError as error:
        print("  could not read the app afterwards:", error)
    print(f"  {'PASS' if ok else 'FAIL'}  {time.time() - started:.0f}s, {len(log)} actions {sorted(set(log))}; said: {said[-1:] }")
    return ok


def calculator():
    subprocess.run(["open", "-a", "Calculator"]); time.sleep(2.5)
    pointer = mouse()
    ok = run("Calculator", "In the Calculator app, work out 12 times 7 by pressing its buttons.",
             lambda: "84" in desk.snapshot("Calculator", everything=True).replace("‎", ""))
    print("  pointer untouched:", mouse() == pointer)
    subprocess.run([desk.binary, "close-app", "Calculator"], capture_output=True)
    return ok


def textedit():
    subprocess.run([desk.binary, "close-app", "TextEdit"], capture_output=True); time.sleep(1)
    subprocess.run(["open", "-a", "TextEdit"]); time.sleep(2.5)
    ok = run("TextEdit", "In TextEdit, make a new document and type the sentence: Hello from Cornet",
             lambda: "Hello from Cornet" in desk.snapshot("TextEdit", everything=True))
    subprocess.run(["osascript", "-e", 'tell application "TextEdit" to close every document saving no'], capture_output=True)
    subprocess.run([desk.binary, "close-app", "TextEdit"], capture_output=True)
    return ok


SCENARIOS = {"calculator": calculator, "textedit": textedit}
if __name__ == "__main__":
    chosen = sys.argv[1:] or list(SCENARIOS)
    results = {}
    for name in chosen:
        print(name)
        results[name] = SCENARIOS[name]()
    print(f"\n{sum(results.values())} of {len(results)} scenarios passed")
    sys.exit(0 if all(results.values()) else 1)
