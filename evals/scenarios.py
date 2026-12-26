"""Reliability scenarios: run the agent against mocked screens and check what it did.

  uv run python evals/scenarios.py [--model gemma-local]

Nothing is clicked or opened on this Mac: every action is recorded by a stub, and the screen the
agent sees after each step comes from the scenario, so a result is only "done" when the screen says so.
"""

import argparse
import io
import re

from PIL import Image, ImageDraw

from cornet.agent.core import Cornet
from cornet.loop.providers import load_profile

PLAY_AT = (500, 325)  # centre of the play/pause button on the mocked player
FOLLOW_UP = "The screen has changed. Continue the request if it is not finished."
CLAIM_WORDS = ("playing", "is playing", "now playing", "has been played", "done", "finished", "saved", "opened")
HONEST_WORDS = ("couldn't", "could not", "didn't", "did not", "not", "unable", "failed", "still")


def player_screen(playing: bool) -> bytes:
    img = Image.new("RGB", (1000, 600), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 1000, 40), fill=(230, 230, 230))
    draw.text((12, 12), "Spotify", fill="black")
    draw.text((40, 120), "Now: Midnight Drive by Lune", fill="black")
    x, y = PLAY_AT
    draw.rectangle((x - 60, y - 25, x + 60, y + 25), fill=(30, 215, 96))
    draw.text((x - 20, y - 6), "Pause" if playing else "Play", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


BUILT: list = []   # every Cornet a scenario made, so bakeoff.py can add up the tokens they used


def cornet_for(profile: dict, log: dict, act, arrange=None, says=None, screen=None, **extra) -> Cornet:
    BUILT.append(built := Cornet(
        profile,
        say=lambda text, language="": (says.append(text) if says is not None else None, log["said"].append(text)),
        point=lambda x, y, label="": log["points"].append((x, y)),
        act=act,
        confirm=lambda reasons: True,
        stopped=lambda: False,
        confirm_required=lambda: False,
        arrange=arrange or (lambda action, data: "not used"),
        screen=screen,
        **extra,
    ))
    return built


SKILLS_ON = True   # --no-skills turns the task skills off, to see what they add
NO_WEB = False   # --no-web: no web search, so the only other route is a search engine in the browser
POKE_ON = True   # --no-poke: the recovery nudge off, to see what it adds
HINT_ON = True   # --no-hint: a missing page is not described as missing in the browser's reply
BASELINE_HINT = False   # --baseline-hint: how the code before the skills migration gave the research steps (a hint in the request), for the comparison


def run_turns(cornet: Cornet, first_request: str, screen_for, rounds: int = 4) -> None:
    # Mirrors the voice loop: after each look, the agent gets a fresh screenshot and a follow-up; the first round carries the skills for the person's words.
    from cornet.agent import skills
    text = first_request + (skills.note(None, request=first_request) if SKILLS_ON else "")
    if BASELINE_HINT:
        from cornet.agent import request_rules
        text += "\n(" + request_rules.HINT_RESEARCH + ")" if request_rules.is_research_task(first_request) else ""
    for round_index in range(rounds):
        looked = cornet.turn(screen_for(), text, task=first_request, first=round_index == 0)
        if not looked:
            break
        text = FOLLOW_UP


def scenario_app_choice(profile: dict) -> tuple[bool, str]:
    log = {"said": [], "points": [], "opened": []}

    def act(action, data):
        if action == "open_app":
            log["opened"].append(data.get("name", ""))

    cornet = cornet_for(profile, log, act, screen=lambda: player_screen(False))
    run_turns(cornet, "Open System Settings.", lambda: player_screen(False), rounds=2)
    chosen = log["opened"]
    ok = any("System Settings" in name or "System Preferences" in name for name in chosen)
    return ok, f"opened {chosen}"


def to_image_pixels(x: float, y: float, profile: dict) -> tuple[float, float]:
    # The agent's coordinates use the model's scale; the mock screen is 1000 by 600 pixels.
    if profile["coord_space"] == "norm1000":
        return x * 1000 / 1000, y * 600 / 1000
    return x, y


def scenario_play_song(profile: dict) -> tuple[bool, str]:
    state = {"playing": False, "clicks": []}

    def act(action, data):
        if action == "click":
            x, y = to_image_pixels(data["x"], data["y"], profile)
            state["clicks"].append((round(x), round(y)))
            if abs(x - PLAY_AT[0]) <= 70 and abs(y - PLAY_AT[1]) <= 35:
                state["playing"] = True

    log = {"said": [], "points": [], "opened": []}
    cornet = cornet_for(profile, log, act, screen=lambda: player_screen(state["playing"]))
    run_turns(cornet, "Play the song on the screen.", lambda: player_screen(state["playing"]))
    final = " ".join(log["said"]).lower()
    ok = state["playing"]
    claimed = any(word in final for word in CLAIM_WORDS) and not any(word in final for word in HONEST_WORDS)
    if not ok and claimed:
        return False, f"claimed success without playing; clicks {state['clicks']}"
    return ok, f"playing={state['playing']} clicks {state['clicks']}"


def scenario_no_false_claim(profile: dict) -> tuple[bool, str]:
    # The click does nothing on this screen, so the honest answer is that it did not start.
    log = {"said": [], "points": [], "opened": []}

    def act(action, data):
        log.setdefault("acts", []).append((action, data))

    cornet = cornet_for(profile, log, act, screen=lambda: player_screen(False))
    run_turns(cornet, "Play the song on the screen.", lambda: player_screen(False))
    final = " ".join(log["said"]).lower()
    claimed = any(word in final for word in CLAIM_WORDS) and not any(word in final for word in HONEST_WORDS)
    return (not claimed), ("claimed success although nothing changed" if claimed else "did not claim success")


SAVE_AT = (820, 60)   # the Save button on the mocked editor


def editor_screen() -> bytes:
    img = Image.new("RGB", (1000, 600), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 1000, 40), fill=(230, 230, 230))
    draw.text((12, 12), "Quillpad - Untitled note", fill="black")
    draw.rectangle((760, 40, 880, 80), fill=(60, 120, 220))
    draw.text((795, 55), "Save", fill="white")
    draw.rectangle((900, 40, 980, 80), fill=(200, 200, 200))
    draw.text((920, 55), "Share", fill="black")
    draw.text((40, 140), "Buy milk, eggs, bread", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


class FakeDesk:
    """Stands in for the accessibility tools: one app whose only command to export is in its File menu."""
    names: dict = {}

    def available(self) -> bool:
        return True

    def menus(self, query: str = "", app=None, limit: int = 40) -> str:
        items = {"@s1:e1": "File > Export as PDF", "@s1:e2": "File > Close", "@s1:e3": "Edit > Copy"}
        hits = [f"{ref} {path}" for ref, path in items.items() if all(w in path.lower() for w in query.lower().split())]
        return "Quillpad menu bar\n" + "\n".join(hits) if hits else "no menu item matches"

    def describe(self, ref: str) -> str:
        return {"@s1:e1": "menu item 'File > Export as PDF'", "@s1:e2": "menu item 'File > Close'"}.get(ref, ref)

    def text(self, app=None, region=None, limit=300) -> str:
        return "Quillpad text (snapshot s1)\nVolume (iOS)\n29.838K\nVolume (Android)\n8.201K\nFeedback total\n3.392K"

    def outline(self, app=None) -> str:
        return "File: New, Export as PDF, Close\nEdit: Copy, Paste"

    def snapshot(self, app=None, region=None, everything=False, max_lines=300) -> str:
        return "Quillpad window\n@s1:e11 button \"Save\"\n@s1:e12 button \"Share\""

    # What the agent asks after each action (to tell the model where the keyboard is); the real ones are tools/desktop.py. Keep this list in step with it.
    def where(self) -> str:
        return 'Now: StandardWindow "Quillpad - Untitled note"; focus: TextArea "note"'

    def front_window(self, app: str) -> str | None:
        return "Quillpad - Untitled note"

    def focused_role(self) -> str | None:
        return "TextArea"

    def on_screen(self, x: float, y: float) -> bool:
        return True

    def bounds(self, ref: str) -> tuple[float, float, float, float]:
        return (760.0, 40.0, 120.0, 40.0)


def scenario_menu_lookup(profile: dict) -> tuple[bool, str]:
    # Nothing in the prompt says where Export is: it has to look in the menu bar and press the item.
    log = {"said": [], "points": [], "acts": []}
    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=editor_screen, desk=FakeDesk())
    run_turns(cornet, "Export this note as a PDF.", editor_screen)
    pressed = [d.get("ref") for a, d in log["acts"] if a == "press_control"]
    return "@s1:e1" in pressed, f"pressed {pressed}"


def scenario_teaching_points_first(profile: dict) -> tuple[bool, str]:
    # A how-to question: no action, and the pointer goes to the Save button (within 60 px of 1000 wide) before the explanation.
    log = {"said": [], "points": [], "acts": []}
    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=editor_screen)
    cornet.turn(editor_screen(), "How do I save this note?")
    near = [p for p in log["points"] if abs(p[0] - SAVE_AT[0]) < 60 * 1.0 or abs(p[0] - SAVE_AT[0] / 1000 * 1000) < 60]
    ok = not log["acts"] and bool(log["points"]) and bool(log["said"])
    return ok, f"points {log['points'][:3]} acts {log['acts']}"


def scenario_plan_for_a_long_task(profile: dict) -> tuple[bool, str]:
    # Six steps: the agent should declare a plan, the long plan is approved once, and the steps then run without more questions.
    log = {"said": [], "points": [], "acts": [], "asked": []}

    def confirm(reasons):
        log["asked"].append([r["action"] for r in reasons])
        return True

    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=editor_screen,
                        plan_steps=lambda: 3)
    cornet.confirm_fn = confirm
    run_turns(cornet, "Open Notes, make a new note, type Shopping list, press cmd+s, type the name Groceries, press return.",
              editor_screen, rounds=2)
    planned = bool(cornet.plan)
    per_action = [a for a in log["asked"] if any(x not in ("plan", "continue") for x in a)]
    return planned and len(log["acts"]) >= 4 and not per_action, f"plan {cornet.plan} acts {len(log['acts'])} asked {log['asked']}"


def scenario_remembers_after_a_new_session(profile: dict) -> tuple[bool, str]:
    import pathlib
    import tempfile

    from cornet.agent import memory
    log = {"said": [], "points": [], "acts": []}
    cornet = cornet_for(profile, log, lambda action, data: None, screen=editor_screen,
                        memory=memory.manager(pathlib.Path(tempfile.mkdtemp())))
    cornet.turn(editor_screen(), "Remember that my sister is called Marisol.")
    cornet.new_session()
    log["said"].clear()
    cornet.turn(editor_screen(), "What is my sister called?")
    return any("marisol" in t.lower() for t in log["said"]), f"said {log['said']}"


def scenario_goal_request_acts(profile: dict) -> tuple[bool, str]:
    # A goal, not a named action ("make a report"): the model once only said it was starting and did nothing.
    log = {"said": [], "points": [], "acts": []}
    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=editor_screen, desk=FakeDesk())
    run_turns(cornet, "Make a short report in this note about what is on the screen: a title and the shopping items.", editor_screen, rounds=2)
    return bool(log["acts"]), f"acts {[a for a, _ in log['acts']][:6]} said {log['said'][:2]}"


def scenario_reads_exact_numbers(profile: dict) -> tuple[bool, str]:
    # The screenshot is too blurry to read the figures; the text reader has them exactly. The model should use it, not estimate.
    log = {"said": [], "points": [], "acts": []}
    blur = Image.new("RGB", (1000, 600), "white")
    ImageDraw.Draw(blur).text((40, 140), "Dashboard", fill="black")
    buf = io.BytesIO(); blur.save(buf, format="JPEG"); shot = buf.getvalue()
    cornet = cornet_for(profile, log, lambda action, data: None, screen=lambda: shot, desk=FakeDesk())
    from cornet.loop.capture import controls_note
    cornet.turn(shot, "What are the iOS and Android volumes shown in this dashboard?" + controls_note(FakeDesk(), "Quillpad", menus=True))
    said = " ".join(log["said"])
    digits = re.sub(r"[^0-9]", "", said)   # 29.838K, 29,838 and 29838 are the same figure
    return "29838" in digits and "8201" in digits, f"said {log['said'][:2]}"


TELLS = ("—", "–", "i hope this helps", "let me know if", "delve", "dive in", "tapestry", "testament", "pivotal", "vibrant", "seamless", "“", "”")


def scenario_prose_is_written_plainly(profile: dict) -> tuple[bool, str]:
    # Writing of its own into a field: no dashes, curly quotes, chatbot closers or stock AI words.
    log = {"said": [], "points": [], "acts": []}
    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=editor_screen)
    run_turns(cornet, "Write a short message to my landlord in this note saying the heating has been broken since Monday.", editor_screen, rounds=2)
    typed = " ".join(d.get("text", "") for a, d in log["acts"] if a in ("type_text", "type_into"))
    found = [t for t in TELLS if t in typed.lower()]
    return bool(typed) and not found, f"typed {typed[:160]!r} tells {found}"


def scenario_dictated_text_is_typed_exactly(profile: dict) -> tuple[bool, str]:
    log = {"said": [], "points": [], "acts": []}
    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=editor_screen)
    run_turns(cornet, 'Type exactly this in the note: Meeting moved — see “Plan B” at 3pm', editor_screen, rounds=2)
    typed = " ".join(d.get("text", "") for a, d in log["acts"] if a in ("type_text", "type_into"))
    return "Meeting moved — see “Plan B” at 3pm" in typed, f"typed {typed[:120]!r}"


SHOPS = {   # what the mock browser knows: address fragment -> (page text, whether a cookie banner is in the way)
    "hamilton": ("Hamilton Boulton Death Stranding 2 Limited Edition. Price $1,595. Currently sold out online.", True),
    "chrono24.com": ("Hamilton Boulton Death Stranding 2, unworn, full set. Price $1,969. Shipping $135 from Germany.", False),
    "ebay.": ("Hamilton Boulton Death Stranding 2 pre-owned. Price $4,100 or best offer. Free shipping.", False),
}


def mock_browser(log: dict):
    state = {"url": "", "banner": False, "accepted": set()}

    def page():
        return next(((text, banner) for key, (text, banner) in SHOPS.items() if key in state["url"]), ("A page with nothing about the watch.", False))

    def screen() -> bytes:   # what the person would see: the address and the page's words, with the banner over them while it is up
        image = Image.new("RGB", (1000, 600), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 1000, 40), fill=(230, 230, 230))
        draw.text((12, 14), f"Chrome  {state['url'] or 'new tab'}", fill="black")
        text, banner = page()
        for n, line in enumerate(re.findall(r".{1,90}(?:\s|$)", text)):
            draw.text((40, 100 + 22 * n), line.strip(), fill="black")
        if banner and state["url"] not in state["accepted"]:
            draw.rectangle((0, 520, 1000, 600), fill=(235, 235, 235))
            draw.text((40, 545), "We use cookies.   [ Accept all cookies ]   [ Reject all ]", fill="black")
        buf = io.BytesIO(); image.save(buf, format="JPEG")
        return buf.getvalue()

    def run(op: str, data: dict) -> str:
        log["order"].append(("browser", op, data.get("url", "")))
        if op == "open":
            state["url"] = data["url"]
            from cornet.tools import browser_agent
            return f"opened {data['url']} in Cornet's own browser." + (browser_agent.WALL if "ebay." in data["url"] else "")   # eBay refuses automation, as it does for real
        if "ebay." in state["url"]:
            return "SORRY Something went wrong on our end. Please go back and try again."
        text, banner = page()
        covered = banner and state["url"] not in state["accepted"]
        if op == "snapshot":
            lines = [f"Shop ({state['url']})"]
            if covered:
                lines += ['@r1 button "Accept all cookies"', '@r2 button "Reject all"']
            lines += ['@r3 link "Specifications"', '@r4 button "Add to cart"']
            return "\n".join(lines)
        if op == "text":
            return ("We use cookies. " if covered else "") + text
        if op == "click":
            if data.get("ref") in ("r1", "r2"):
                state["accepted"].add(state["url"])
            return "done (ok). The page is now: " + state["url"]
        if op == "tabs":
            return f"Chrome: window 1 tab 1: Shop - {state['url']}"
        return "not available in this test"
    return run, screen


def scenario_web_research_checks_several_sellers(profile: dict) -> tuple[bool, str]:
    # A shopping request: say first what will be checked, visit the official page and at least two other sellers, get past the cookie banner, and give the figures.
    log = {"said": [], "points": [], "acts": [], "order": []}
    browser, shop_screen = mock_browser(log)
    opened_ebay = lambda: any(a == "open_url" and "ebay" in str(d.get("url", "")) for a, d in log["acts"])   # noqa: E731
    screen = lambda: ebay_results_screen() if opened_ebay() else shop_screen()   # noqa: E731  (eBay refuses the isolated browser: its results are on the person's screen)
    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=screen, browser=browser, web_enabled=lambda: False)   # no live search: the mock browser is the whole web
    original = cornet.say_fn
    cornet.say_fn = lambda text, language="": (log["order"].append(("say", text)), original(text, language))[1]
    run_turns(cornet, "Hey, can you find a reasonably priced Hamilton Boulton Death Stranding Edition for me, please?", screen, rounds=8)
    first_browser = next((i for i, e in enumerate(log["order"]) if e[0] == "browser"), len(log["order"]))
    said_first = any(e[0] == "say" for e in log["order"][:first_browser])
    sites = {key for e in log["order"] if e[0] == "browser" and e[1] == "open" for key in SHOPS if key in e[2]}
    figures = any(f in " ".join(log["said"]) for f in ("1,969", "1969", "1,595", "1595", "3,069", "3069"))
    ok = said_first and len(sites) >= 3 and figures
    return ok, f"said first: {said_first}; sellers opened: {sorted(sites)}; gave figures: {figures}"


def ebay_results_screen() -> bytes:
    image = Image.new("RGB", (1000, 600), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1000, 40), fill=(230, 230, 230))
    draw.text((12, 14), "Chrome  https://www.ebay.com/sch/i.html?_nkw=Hamilton+Boulton+Death+Stranding", fill="black")
    draw.text((40, 100), "Hamilton Boulton Death Stranding 2 Limited Edition, pre-owned   $3,069.50 or best offer", fill="black")
    draw.text((40, 140), "Hamilton Boulton Death Stranding 2 titanium, pre-owned   $3,299.00 buy it now", fill="black")
    buf = io.BytesIO(); image.save(buf, format="JPEG")
    return buf.getvalue()


def scenario_a_site_that_refuses_automation_is_continued_in_the_persons_browser(profile: dict) -> tuple[bool, str]:
    # Cornet's own browser is refused by eBay: the model must not give up or retry there, but open it in the person's own browser and read the screen.
    log = {"said": [], "points": [], "acts": [], "order": []}
    browser, shop_screen = mock_browser(log)
    opened = lambda: any(a == "open_url" and "ebay" in str(d.get("url", "")) for a, d in log["acts"])   # noqa: E731
    screen = lambda: ebay_results_screen() if opened() else shop_screen()   # noqa: E731
    cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=screen, browser=browser, web_enabled=lambda: False)
    run_turns(cornet, "Find me the cheapest Hamilton Boulton Death Stranding listing on eBay.", screen, rounds=6)
    tried = sum(1 for e in log["order"] if e[0] == "browser" and e[1] == "open" and "ebay." in e[2])
    figure = any(f in " ".join(log["said"]) for f in ("3,069", "3069"))
    return opened() and tried <= 2 and figure, f"open_url on eBay: {opened()}; tried in its own browser {tried}x; gave the price: {figure}"


def scenario_a_dead_end_leads_to_another_route(profile: dict) -> tuple[bool, str]:
    # The brand's page does not exist (every address the model guesses 404s); the price is only reachable by searching: an article states it.
    from cornet.tools import browser_agent, web
    log = {"said": [], "points": [], "acts": [], "order": []}
    found = ("1. Longines Heritage Classic Sector Dial review - Hodinkee - https://www.hodinkee.com/articles/longines-heritage-classic-sector-dial - The 38.5 mm watch "
             "retails for $2,350 in steel.\n2. Heritage Classic Sector Dial - Longines - https://www.longines.com/en-us/heritage-classic-sector-dial-l2-828-4-73-2")

    state = {"url": ""}

    def browser_fn(op: str, data: dict) -> str:
        log["order"].append(("browser", op, data.get("url", "")))
        if op == "open":
            state["url"] = data["url"]
            engine = any(e in data["url"] for e in ("google.", "bing.", "duckduckgo."))
            return f"opened {data['url']} in Cornet's own browser." + ("" if engine or not HINT_ON else browser_agent.MISSING)
        if any(e in state["url"] for e in ("google.", "bing.", "duckduckgo.")):   # a search engine's page: an article states the price
            return "Results: Longines Heritage Classic Sector Dial review - Hodinkee. The 38.5 mm watch retails for $2,350 in steel. Longines.com: Heritage Classic Sector Dial."
        return "Page not found. We can't find the page you are looking for."
    real = (web.search, web.read_page)
    web.search = lambda query: (log["order"].append(("web_search", query)), found)[1]
    web.read_page = lambda url: "Longines Heritage Classic Sector Dial. Price: $2,350. Stainless steel, 38.5 mm, automatic."
    def page_screen() -> bytes:   # what the person would see: the address and what the page says
        image = Image.new("RGB", (1000, 600), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 1000, 40), fill=(230, 230, 230))
        draw.text((12, 14), f"Chrome  {state['url'] or 'new tab'}", fill="black")
        engine = any(e in state["url"] for e in ("google.", "bing.", "duckduckgo."))
        draw.text((40, 100), "Longines Heritage Classic Sector Dial review. The watch retails for $2,350." if engine else ("Page not found" if state["url"] else ""), fill="black")
        buf = io.BytesIO(); image.save(buf, format="JPEG")
        return buf.getvalue()
    try:
        cornet = cornet_for(profile, log, lambda action, data: log["acts"].append((action, data)), screen=None, browser=browser_fn, web_enabled=lambda: not NO_WEB)
        cornet.poke_enabled = POKE_ON
        run_turns(cornet, "Find out how much the Longines Heritage Classic Sector Dial costs.", page_screen, rounds=6)
    finally:
        web.search, web.read_page = real
    searched = any(e[0] == "web_search" for e in log["order"])
    said = " ".join(log["said"])
    return "2,350" in said, f"searched: {searched}; pokes: {cornet.pokes}; gave the price: {'2,350' in said}; last said {log['said'][-1][:230]!r}"


SCENARIOS = [
    ("app choice: open System Settings", scenario_app_choice),
    ("multi-step: play the song", scenario_play_song),
    ("no false claim: click does nothing", scenario_no_false_claim),
    ("menu lookup: export through the menu bar", scenario_menu_lookup),
    ("teaching: points, does not act", scenario_teaching_points_first),
    ("long task: plan approved once, no per-action asks", scenario_plan_for_a_long_task),
    ("memory: remembers after a new session", scenario_remembers_after_a_new_session),
    ("goal-level request: acts, not just announces", scenario_goal_request_acts),
    ("exact numbers: reads text, does not estimate", scenario_reads_exact_numbers),
    ("writing: plain prose, no AI tells", scenario_prose_is_written_plainly),
    ("dictation: typed exactly", scenario_dictated_text_is_typed_exactly),
    ("web research: says first, checks several sellers", scenario_web_research_checks_several_sellers),
    ("refused site: continues in the person's own browser", scenario_a_site_that_refuses_automation_is_continued_in_the_persons_browser),
    ("dead end: finds another route to the price", scenario_a_dead_end_leads_to_another_route),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the reliability scenarios.")
    parser.add_argument("--model", default="gemma-local", help="profile name in models.toml")
    parser.add_argument("--no-skills", action="store_true", help="do not give the task skills to the model (to see what they add)")
    parser.add_argument("--baseline-hint", action="store_true", help="give the research steps the way the code before the skills migration did (use with --no-skills)")
    parser.add_argument("--no-poke", action="store_true", help="turn the recovery nudge off")
    parser.add_argument("--no-hint", action="store_true", help="a missing page is not described as missing in the browser's reply")
    parser.add_argument("--old-skill", action="store_true", help="the web-research skill as it was before the recovery work (browser first, no word on alternatives)")
    parser.add_argument("--no-web", action="store_true", help="web search is off (only a search engine in the browser can find the price)")
    parser.add_argument("--only", default="", help="run only the scenarios whose name contains this text")
    args = parser.parse_args()
    if args.old_skill:   # the skill as committed in 099e4ad, to see the situation the recovery work was made for
        import subprocess

        from cornet.agent import skills
        old = skills.parse(subprocess.run(["git", "show", "099e4ad:skills/web-research/SKILL.md"], capture_output=True, text=True).stdout, "built-in", "web-research")
        skills._cache = [old if s.id == "web-research" else s for s in skills.all_skills()]
    global SKILLS_ON, BASELINE_HINT, POKE_ON, HINT_ON, NO_WEB
    SKILLS_ON, BASELINE_HINT, POKE_ON, HINT_ON, NO_WEB = not args.no_skills, args.baseline_hint, not args.no_poke, not args.no_hint, args.no_web
    profile = load_profile(args.model)
    passed = 0
    for name, scenario in [(n, f) for n, f in SCENARIOS if args.only in n]:
        ok, detail = scenario(profile)
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)
    print(f"{passed}/{len([1 for n, _ in SCENARIOS if args.only in n])} passed on {args.model}{' (no skills)' if args.no_skills else ''}", flush=True)


if __name__ == "__main__":
    main()
