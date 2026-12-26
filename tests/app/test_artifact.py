import pytest

from cornet.app.pages import artifact


PAGE_SKILL = next(k.body for k in __import__('cornet.agent.skills', fromlist=['load']).load() if k.id == 'show-page')   # the model gets the page conventions from this skill


def test_a_page_gets_a_policy_that_blocks_every_request_and_the_model_cannot_remove_it():
    page = artifact.wrap('<html><head><meta http-equiv="Content-Security-Policy" content="default-src *"><title>t</title></head><body>hi</body></html>')
    assert page.count("Content-Security-Policy") == 1 and "default-src 'none'" in page and "connect-src 'none'" in page
    assert page.index("default-src 'none'") < page.index("<title>")                                   # the policy comes first
    bare = artifact.wrap("<h1>Hello</h1>", "My title")
    assert bare.startswith("<!doctype html>") and "default-src 'none'" in bare and "<title>My title</title>" in bare


def test_things_that_reach_outside_are_removed():
    nasty = ('<html><head><base href="https://evil.test/"><meta http-equiv="refresh" content="0;url=https://evil.test">'
             '<link rel="stylesheet" href="https://evil.test/a.css"><script src="https://evil.test/a.js"></script></head>'
             '<body><iframe src="https://evil.test"></iframe><object data="x"></object><p>ok</p></body></html>')
    page = artifact.wrap(nasty)
    for gone in ("evil.test", "<base", "<iframe", "<object", "http-equiv=\"refresh\""):
        assert gone not in page, gone
    assert "<p>ok</p>" in page


def test_three_js_is_added_only_when_the_page_uses_it_and_cannot_close_its_own_tag(monkeypatch):
    monkeypatch.setattr(artifact, "three_source", lambda: "var THREE={};/* </script> */")
    with_three = artifact.wrap("<body><script>new THREE.Scene()</script></body>")
    assert "var THREE={}" in with_three and with_three.count("</script>") == 3 and "<\\/script" in with_three
    assert "var THREE" not in artifact.wrap("<body><p>no 3d</p></body>")


def test_empty_or_huge_pages_are_refused_and_saved_pages_are_kept_to_a_limit(tmp_path, monkeypatch):
    with pytest.raises(artifact.ArtifactError):
        artifact.wrap("   ")
    with pytest.raises(artifact.ArtifactError):
        artifact.wrap("x" * (artifact.MAX_BYTES + 1))
    monkeypatch.setattr(artifact, "KEEP", 3)
    paths = []
    for i in range(5):
        monkeypatch.setattr(artifact.time, "strftime", lambda fmt, i=i: f"2026110{i}-000000")
        paths.append(artifact.save("<p>x</p>", f"Page {i}", tmp_path))
    assert sorted(p.name for p in tmp_path.glob("*.html")) == [p.name for p in paths[2:]] and paths[4].name.endswith("page-4.html")


def test_every_page_carries_cornets_stylesheet_before_its_own_and_the_prompt_names_only_what_exists():
    from cornet.app.pages import page_style
    page = artifact.wrap("<html><head><style>body{color:red}</style></head><body><h1>x</h1></body></html>")
    assert page.index('id="cornet-base"') < page.index("body{color:red}")                 # the model's CSS comes later, so it wins
    assert page.count("@font-face") == 3 and "font/ttf;base64," in page                       # Geist travels inside the page: there is no network
    css = page_style.stylesheet()
    assert "prefers-color-scheme:dark" in css and "prefers-reduced-motion:reduce" in css and ":focus-visible" in css
    for name in page_style.VARIABLES:
        assert f"{name}:" in css, name
    for name in page_style.CLASSES:
        assert f".{name}" in css, name
    for name in ("--bg", "--surface", "--ink", "--body", "--muted", "--hairline", "--accent", "--accent-ink", "--r-sm", "--r-md", "--r-lg", "--s1", "--s8"):
        assert name in PAGE_SKILL, name                                                         # what the model is told it can use is real
    for name in page_style.CLASSES:
        assert f".{name}" in PAGE_SKILL or f"(also .{name}" in PAGE_SKILL or f" .{name}" in PAGE_SKILL, name
    assert "—" not in css and "–" not in css


def test_the_accent_text_colour_is_readable_on_the_paper_in_both_modes():
    def luminance(hex_colour):
        channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def contrast(a, b):
        hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    assert contrast("#0b6fa0", "#faf9f5") >= 4.5 and contrast("#0b6fa0", "#ffffff") >= 4.5     # light: links and accent text
    assert contrast("#7fd0f6", "#11110f") >= 4.5 and contrast("#7fd0f6", "#1a1a17") >= 4.5     # dark
    assert contrast("#6b6b64", "#faf9f5") >= 4.5 and contrast("#6b6b64", "#ffffff") >= 4.5 and contrast("#8d8c84", "#11110f") >= 4.5   # muted text
    assert contrast("#171715", "#faf9f5") >= 7 and contrast("#4a4a45", "#faf9f5") >= 7          # ink and body on paper
    assert contrast("#06222f", "#4fbef3") >= 7                                                   # text on an accent-filled button


@pytest.mark.skipif(artifact.three_source() is None, reason="vendor/three is not here: scripts/fetch_three.sh fetches it")
def test_scene_helper_goes_in_only_with_three():
    with_three = artifact.wrap("<div id=c></div><script>const s = cornetScene(c); THREE.Mesh</script>", "t")
    assert "function cornetScene" in with_three and with_three.index("THREE") < with_three.index("function cornetScene")
    assert "function cornetScene" not in artifact.wrap("<p>hi</p>", "t")


def test_the_3d_helper_can_leave_a_floor_out_of_the_framing_and_the_prompt_says_how():
    from cornet.agent.toolset import pages
    from pathlib import Path
    source = (Path(artifact.__file__).parent / "scene.js").read_text()
    assert "userData.ground" in source and "isGridHelper" in source
    assert "userData.ground" in Path(pages.__file__).read_text()   # show_page's docstring tells the model


def test_kept_pages_can_be_listed_and_opened_again_by_file_name_only(tmp_path):
    first = artifact.save("<html><head><title>A cube</title></head><body>x</body></html>", "A cube", tmp_path)
    artifact.save("<p>no title here</p>", "Plan a trip", tmp_path)
    names = [name for name, _, _ in artifact.recent(10, tmp_path)]
    assert len(names) == 2 and names[0].endswith("plan-a-trip.html")                 # newest first; no <title> falls back to the file name
    assert artifact.load(first.name, tmp_path)[0] == "A cube"
    assert artifact.load("../secret.html", tmp_path) is None and artifact.load("/etc/hosts", tmp_path) is None   # only files in the folder
