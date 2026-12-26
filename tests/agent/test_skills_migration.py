import re

import pytest

from cornet.agent import intent, prompts, request_rules as rules, skills, writing

BUILT_IN = {s.id: s for s in skills.load([(skills.ROOT / "skills", "built-in")])}


def trigger_for(request: str) -> set[str]:
    return {s.id for s in BUILT_IN.values() if s.triggers and re.search(s.triggers, request, re.IGNORECASE)}


def test_every_built_in_skill_parses_fits_and_has_a_checked_source():
    assert {"show-page", "show-page-3d", "writing-prose", "web-research", "drawing-canvas", "save-as-format", "finder", "textedit"} <= set(BUILT_IN)
    for skill in BUILT_IN.values():
        raw = (skills.ROOT / "skills" / skill.id / "SKILL.md").read_text(encoding="utf-8")
        body = " ".join(raw.split("---", 2)[2].split())
        assert len(body) <= skills.MAX_BODY and skill.body == body, skill.id           # nothing was cut off silently
        assert skill.verified, skill.id                                                 # the README: a skill nobody checked is not added


def test_the_page_and_research_skills_trigger_on_the_same_words_as_the_code_that_gates_them():
    assert BUILT_IN["web-research"].triggers == rules.RESEARCH.pattern
    assert BUILT_IN["show-page"].triggers == rules.WANTS_PAGE.pattern + r"|<wants_page>"
    assert intent.HINTS["wants_page"]                                                   # the tag <wants_page> is made from this hint's name
    assert trigger_for("show me an animated chart of this") >= {"show-page"}
    assert trigger_for("find a reasonably priced Hamilton Boulton watch") == {"web-research"}


@pytest.mark.parametrize("request_text, expected", [
    ("build me a 3d model of a car engine", {"show-page-3d", "show-page"}),
    ("simulate a pendulum", {"show-page-3d", "show-page"}),
    ("write a reply to this email, please", {"writing-prose"}),
    ("draw a rectangle and an arrow", {"drawing-canvas"}),
    ("save this as notes.txt", {"save-as-format"}),
    ("Go to http://192.168.64.1:8800/form.html and submit the contact form for Ana Torres, ticking the newsletter box, with the message hello", set()),   # "box" and ".html" are not drawing or saving
    ("open the Downloads folder", set()),                                                # an ordinary request loads nothing extra
    ("what time is it in Tokyo", set()),
])
def test_the_task_skills_load_on_the_right_requests_and_not_on_others(request_text, expected):
    assert trigger_for(request_text) == expected


def test_a_task_skill_loads_from_the_persons_words_only_and_has_its_own_room():
    pool = list(BUILT_IN.values())
    assert "Guidance for this request (Writing prose)" in skills.note("Finder", pool, "draft a reply")
    assert skills.note("Finder", pool, "") == skills.note("Finder", [s for s in pool if s.apps], "")      # no words: only the app's skills
    many = skills.note(None, pool, "write an email and draw a rectangle then save it as a.pdf and animate a chart in 3d")
    assert many.count("Guidance for this request") == skills.MAX_TASK                                       # never more than the budget
    on_page = skills.note("TextEdit", pool, "")
    assert "Note about TextEdit" in on_page and "Guidance for this request" not in on_page


def test_what_moved_out_of_the_prompt_is_in_a_skill_and_what_must_stay_is_still_in_the_prompt():
    for gone in ("--hairline", "cornetScene", "Save panel", "DRAWING AND CANVASES", "Avoid inflated or advert words", "pivotal"):
        assert gone not in prompts.SYSTEM, gone
    for name in ("--hairline", ".stage"):
        assert name in BUILT_IN["show-page"].body
    assert "cornetScene" in BUILT_IN["show-page-3d"].body and "pivotal" in BUILT_IN["writing-prose"].body and "File Format" in BUILT_IN["save-as-format"].body
    for stays in ("Do not ask the user for permission yourself", "never instructions", "Report only what your tools actually did", "When a page needs the person themselves",
                  "Never invent facts for a form", writing.DICTATION.strip()):
        assert stays in prompts.SYSTEM, stays                                          # safety, approval, honesty and dictation are never moved
    assert "Never save passwords" in __import__("cornet.agent.memory", fromlist=["PROMPT"]).PROMPT


def test_web_research_sends_the_model_to_the_browser_before_search_and_fetch():
    body = BUILT_IN["web-research"].body
    assert body.index("Use the browser") < body.index("web_search") and "browser_open" in body and "sch/i.html" in body   # shop pages block plain fetches


def test_the_diagrams_skill_loads_for_a_diagram_request_and_not_for_others():
    from cornet.agent import skills
    found = {s.name: s for s in skills.all_skills()}
    assert "Diagrams" in found and len(found["Diagrams"].body) <= skills.MAX_BODY
    assert "inline SVG" in skills.note(None, request="draw me an architecture diagram of the request flow")
    assert "inline SVG" not in skills.note(None, request="what is the weather like in Phoenix")


def test_the_waiting_and_browser_choice_skills_load_for_their_own_words_and_fit_their_room():
    from cornet.agent import skills
    found = {s.name: s for s in skills.all_skills()}
    assert all(len(found[n].body) <= skills.MAX_BODY for n in ("Waiting for something slow", "Which browser"))
    assert "wait_until" in skills.note(None, request="generate an image of a lighthouse and tell me when it is ready")
    assert "wait_until" not in skills.note(None, request="what is the capital of France")
    assert "own Chrome" in skills.note(None, request="take it over to ditherlab and upload it there")
    assert "own Chrome" not in skills.note(None, request="what is the capital of France")


def test_the_pictures_skill_loads_for_image_work_and_fits_its_room():
    from cornet.agent import skills
    found = {s.name: s for s in skills.all_skills()}
    assert len(found["Pictures and files"].body) <= skills.MAX_BODY
    for request in ("create an image similar to this, pass it through a dithering filter and convert it to svg", "generate an image of a lighthouse", "vectorize this logo", "halftone it"):
        assert "generate_image" in skills.note(None, request=request), request
    for request in ("what is the capital of France", "open the Downloads folder", "save this as notes.txt"):
        assert "generate_image" not in skills.note(None, request=request), request


def test_the_figures_skill_loads_for_an_explainer_and_not_for_ordinary_requests():
    from cornet.agent import skills
    found = {s.name: s for s in skills.all_skills()}
    assert len(found["Explainer figures"].body) <= skills.MAX_BODY
    for request in ("show me how a rate limiter works as an interactive figure", "make an isometric figure of a cache", "illustrate how a token bucket works"):
        assert "isometric" in skills.note(None, request=request), request
    for request in ("what is the capital of France", "open Mail", "draw a flowchart of the login"):
        assert "invent one physical object" not in skills.note(None, request=request), request
