"""Manual end-to-end check of the accessibility tools with a real model and a real app (Calculator).

  uv run python scripts/live_checks/check_desktop_live.py

It opens Calculator, asks the configured model to work out 5 plus 3 using only read_app and press_control, then reads the
display and checks that the mouse pointer never moved. Needs Accessibility permission for the terminal and a model key.
"""
import os, subprocess, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
import Quartz as Q
from cornet.agent.core import Cornet
from cornet.loop.capture import controls_note
from cornet.loop.providers import profile_for
from cornet.tools.desktop import Desktop, DesktopError
import io
from PIL import Image
from cornet.settings import load_settings

desk = Desktop()
profile = profile_for(load_settings())
log = []

def act(action, data):
    log.append(action)
    try:
        if action == "press_control":
            return desk.click(data["ref"])
        if action == "type_into":
            return desk.type_text(data["ref"], data["text"])
        if action == "open_app":
            subprocess.run(["open", "-a", data["name"]], check=False); return "opened"
        return "not available in this check: use read_app and press_control"
    except DesktopError as error:
        return f"{'not done' if error.retry_safe else 'may have happened'} ({error})"

def calculator_picture() -> bytes:
    # The real window of Calculator, from the tool itself: the model sees what a person would, and nothing else.
    path = "/tmp/cornet_calculator.png"
    subprocess.run([desk.binary, "screenshot", "--app", "Calculator", path], capture_output=True, timeout=30)
    try:
        image = Image.open(path).convert("RGB")
    except OSError:
        image = Image.new("RGB", (300, 400), "gray")   # no window yet
    buffer = io.BytesIO(); image.save(buffer, format="JPEG"); return buffer.getvalue()

said = []
cornet = Cornet(profile, say=lambda text, language="": said.append(text), point=lambda *a: None, act=act,
                confirm=lambda reasons: True, stopped=lambda: False, confirm_required=lambda: False, desk=desk,
                screen=calculator_picture)

def mouse():
    p = Q.CGEventGetLocation(Q.CGEventCreate(None)); return (round(p.x), round(p.y))

subprocess.run(["open", "-a", "Calculator"]); time.sleep(2.5)
before = mouse()
request = "In the Calculator app, work out 5 plus 3 by pressing its buttons."
for round_ in range(4):
    for attempt in range(2):   # one retry: the model API can drop a connection
        try:
            message = (request if round_ == 0 else "Continue if it is not finished.") + controls_note(desk, "Calculator")   # as the app does
            looked = cornet.turn(calculator_picture(), message, task=request)
            break
        except Exception as error:
            print("model call failed:", type(error).__name__, "- retrying" if attempt == 0 else "- giving up"); looked = False; time.sleep(3)
    if not looked:
        break
calls = [block["toolUse"]["name"] for m in cornet.agent.messages for block in (m.get("content") or []) if isinstance(block, dict) and "toolUse" in block]
print("tools the model called, in order:", calls)
print("actions taken:", log)
print("model said:", said[-1:] )
print("mouse moved:", mouse() != before)
try:
    screen = desk.snapshot("Calculator", everything=True)
    print("display after:", [line.strip() for line in screen.splitlines() if "Edit field" in line or "Last Expression" in line or '= "' in line][:4])
except DesktopError as error:
    print("could not read Calculator afterwards:", error)
subprocess.run([desk.binary, "close-app", "Calculator"], capture_output=True)
