"""Manual check of the ChatGPT plan with the real service. Run it once after signing in with ChatGPT in Settings > Model (the account must have
ChatGPT Go, Plus, Pro or Business, and the plan must be allowed for apps). It costs a little of your plan's usage:

  .venv/bin/python scripts/live_checks/check_chatgpt_live.py [model-slug]

It lists the models, then makes one text turn, one tiny picture turn (a red square made here) and one function-tool round trip, through the same
model class Cornet uses. Each step prints PASS or FAIL with what came back; no token is printed. Without a model slug the first listed one is used.
"""

import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))

from PIL import Image
from strands import Agent, tool

from cornet.agent import chatgpt_auth
from cornet.agent.model import build_model


def square() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


@tool
def colour_of(name: str) -> str:
    """Say the colour of a fruit. Call it for any question about a fruit's colour.

    Args:
        name: the name of the fruit, in English
    """
    return {"banana": "yellow", "strawberry": "red"}.get(name.lower(), "unknown")


def report(step: str, ok: bool, detail: str) -> bool:
    print(f"{'PASS' if ok else 'FAIL'}  {step}: {detail}")
    return ok


def main(argv: list[str]) -> int:
    if chatgpt_auth.status() != "ready":
        print("Not signed in with a plan that apps can use: press Sign in with ChatGPT in Settings > Model first.")
        return 1
    found = chatgpt_auth.models()
    results = [report("models", bool(found), f"{len(found)} listed: " + ", ".join(slug for slug, _ in found[:8]))]
    if not found:
        return 1
    slug = argv[0] if argv else found[0][0]
    model = build_model({"provider": "chatgpt", "model_id": slug, "api_key": None})

    answer = str(Agent(model=model, callback_handler=None, system_prompt="Answer in one short sentence.")("What is the capital of France?"))
    results.append(report("text turn", "paris" in answer.lower(), f"{answer[:120]!r} with {slug}"))

    picture = Agent(model=model, callback_handler=None, system_prompt="Answer with one word.")
    seen = str(picture([{"text": "What colour is this square? One word."}, {"image": {"format": "png", "source": {"bytes": square()}}}])).lower()
    results.append(report("picture turn", "red" in seen, f"{seen[:80]!r}"))

    tools = Agent(model=model, tools=[colour_of], callback_handler=None, system_prompt="Use the tool to answer.")
    reply = str(tools("What colour is a banana? Use the tool."))
    called = [block["toolUse"]["name"] for message in tools.messages for block in message["content"] if "toolUse" in block]
    results.append(report("function tool", "colour_of" in called and "yellow" in reply.lower(), f"called {called}, answered {reply[:80]!r}"))
    print(f"\n{sum(results)} of {len(results)} passed.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
