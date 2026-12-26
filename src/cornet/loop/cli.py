"""Cornet in a terminal (`cornet` / `python -m cornet.loop.cli`): one typed question about the screen, the answer printed."""

import argparse

from cornet.agent.core import Cornet
from cornet.loop.capture import capture, encode
from cornet.loop.providers import load_profile
from cornet.loop.voice_loop import voice_loop


def ask(question: str, profile_name: str, monitor: int | None = None) -> None:
    # Text mode: answers print, and nothing is clicked or typed.
    profile = load_profile(profile_name)
    img, _mon = capture(monitor)
    jpeg, _shown = encode(img, profile["max_edge"])
    cornet = Cornet(profile, say=lambda text, language="": print(text),
                    point=lambda x, y, label="": print(f"point at {x},{y} ({label})"),
                    act=lambda action, data: print(f"(not run in text mode) {action} {data}"),
                    confirm=lambda reasons: False, stopped=lambda: False)
    cornet.turn(jpeg, question)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask Cornet about the current screen.")
    parser.add_argument("--model", default="gemma-local", help="profile name in models.toml")
    parser.add_argument("--voice", action="store_true", help="push-to-talk voice mode")
    parser.add_argument("question", nargs="*")
    args = parser.parse_args()
    if args.voice:
        voice_loop(lambda: {"model": args.model}, print, print, profile=load_profile(args.model))
        return
    question = " ".join(args.question).strip() or "Explain what is on this screen."
    ask(question, args.model)


if __name__ == "__main__":
    main()
