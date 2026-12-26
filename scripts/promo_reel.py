"""Records Cornet's real windows playing out made-up requests over a smooth gradient, as promo clips.

    cd <repo> && PYTHONPATH=$PWD/src .venv/bin/python scripts/promo_reel.py [scene ...]

Scenes, in order (all by default): notch, card-light, card-dark, request-bar, notices, welcome. Each is the real notch, card, notice cards,
typed request bar or welcome window (its three.js room in a real WKWebView), driven by a script, in front of a full-screen gradient window.
It is recorded with ScreenCaptureKit (Retina, 60 fps, no pointer, and only this script's windows: no other app, menu bar or notification
is in the picture) and written to ~/Movies/Cornet promo/ as "<n> <scene> 16x9.mp4" (1920x1080 H.264), "<n> <scene> full.mp4" (the whole
display, 10-bit HEVC) and "Cornet reel 16x9.mp4" (the scenes one after another). Needs Screen Recording for the terminal and ffmpeg.

The windows take about two and a half minutes on screen; the pointer is never moved. The request bar and the welcome window take the
keyboard for a few seconds each (they are key windows in the product) and give it back. Turn on Do Not Disturb first: notifications are
not recorded, but one would sit over the windows. Everything is closed at the end, also after an error or Ctrl+C.

AppKit draws standard controls in their macOS 26 look only when the main executable was built against SDK 26 or later, and this Python
was not: the script makes a copy of the interpreter marked with the installed SDK (build/promo-python: vtool, then an ad-hoc signature)
and runs itself again under it. The venv and the interpreter it came from are not touched.
"""

from __future__ import annotations

import os
import random
import shutil
import signal
import site
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PYTHON = REPO / "build" / "promo-python"   # the interpreter copy marked with the installed SDK
RAW = REPO / "build" / "promo-raw"          # the recordings before they are cut and encoded
OUT = Path.home() / "Movies" / "Cornet promo"
SITE = "CORNET_PROMO_SITE"


def newer_sdk_python() -> None:
    """Runs this script again under a copy of the interpreter whose build version names the installed SDK (once; the copy is kept)."""
    if os.environ.get(SITE) is not None:   # this is the copy: the venv's packages come from the environment
        for folder in filter(None, os.environ[SITE].split(os.pathsep)):
            site.addsitedir(folder)
        return
    real = Path(sys._base_executable).resolve()   # in a venv, the interpreter it was made from
    sdk = subprocess.run(["xcrun", "--sdk", "macosx", "--show-sdk-version"], capture_output=True, text=True, check=True).stdout.strip()
    copy, stamp = PYTHON / "bin" / real.name, f"{real} {real.stat().st_mtime} {sdk}"
    if not copy.exists() or (PYTHON / "stamp").read_text() != stamp:
        shutil.rmtree(PYTHON, ignore_errors=True)
        copy.parent.mkdir(parents=True)
        shutil.copy2(real, copy)
        (PYTHON / "lib").symlink_to(real.parent.parent / "lib")   # the binary loads @executable_path/../lib/libpython; the standard library is there too
        subprocess.run(["vtool", "-set-build-version", "macos", "11.0", sdk, "-replace", "-output", str(copy), str(copy)], check=True, capture_output=True)
        subprocess.run(["codesign", "--force", "--sign", "-", str(copy)], check=True, capture_output=True)
        (PYTHON / "stamp").write_text(stamp)
    env = {**os.environ, SITE: os.pathsep.join(site.getsitepackages())}
    os.execve(str(copy), [str(copy), str(Path(__file__).resolve()), *sys.argv[1:]], env)


newer_sdk_python()
sys.path.insert(0, str(REPO / "src"))

import numpy as np   # noqa: E402  (after the interpreter switch above, which also brings in the venv's packages)
import objc
import WebKit
from AppKit import (NSAppearance, NSAppearanceNameAqua, NSAppearanceNameDarkAqua, NSApplication, NSBackingStoreBuffered, NSButton,
    NSColor, NSEvent, NSMakeRect, NSScreen, NSWindow, NSWindowStyleMaskBorderless, NSWorkspace)
from Foundation import NSURL, NSData, NSDate, NSObject, NSRunLoop, NSRunLoopCommonModes, NSTimer, NSValue
from PyObjCTools import AppHelper
from Quartz import (CABasicAnimation, CAMediaTimingFunction, CALayer, CGColorSpaceCreateWithName, CGDataProviderCreateWithCFData,
    CGImageCreate, CGPreflightScreenCaptureAccess, kCGColorSpaceSRGB, kCGImageAlphaNoneSkipLast, kCGRenderingIntentDefault)

from cornet.app import accent, fonts, legal, notice_card, permissions, selfhide
from cornet.app import notch as notch_module
from cornet.app.card import conversation
from cornet.app.card import core as card_core
from cornet.app.card.ask_overlay import AskOverlay
from cornet.app.draw_overlay import DOT_POINTS, POINTER_POINTS
from cornet.app.notch import Notch
from cornet.app.notice_card import NoticeCards
from cornet.app.onboarding import ORDER, STEPS, page_state
from cornet.app.pages import welcome_page
from cornet.voice import level

BACKDROP_LEVEL = 1   # above every normal window, under the card (floating, 3) and the notch (26)
WELCOME_LEVEL = 2    # the welcome window is a normal window: lifted over the backdrop

# A palette: the colour far from everything, then blobs of (x, y, radius, colour); x and y in screen heights from the top left.
PALETTES = {
    "light": ("#e4e2f6", [(0.02, 0.05, 0.42, "#7fb2ff"), (0.62, -0.05, 0.30, "#b9a2ff"), (1.48, 0.02, 0.30, "#ff9cc2"),
                          (1.22, 0.46, 0.30, "#ffc98a"), (0.22, 0.90, 0.42, "#86dcc8"), (0.92, 0.72, 0.36, "#9db0ff"),
                          (1.52, 0.98, 0.32, "#f2a6dc")]),
    "dark": ("#090c1f", [(0.08, 0.10, 0.42, "#1b2a6e"), (0.62, -0.04, 0.28, "#3c1f72"), (1.48, 0.05, 0.30, "#7c2a6c"),
                         (1.22, 0.50, 0.30, "#1c5878"), (0.28, 0.92, 0.42, "#0e3c4a"), (0.90, 0.70, 0.34, "#2a2272"),
                         (1.52, 0.98, 0.32, "#7a3a26")]),
}


# --- the gradient behind everything -------------------------------------------------------------------------------------------

def rgb(hex_colour: str):
    return np.array([int(hex_colour[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def gradient(width: int, height: int, palette) -> bytes:
    """A soft mesh of colour (each pixel a blend of the blobs, weighted by closeness), dithered so that no bands show. RGBX bytes."""
    base, blobs = palette
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32) / height
    total = np.full((height, width), 0.02, np.float32)
    colour = total[..., None] * rgb(base)
    for x, y, radius, hex_colour in blobs:
        weight = np.exp(-((xs - x) ** 2 + (ys - y) ** 2) / (radius * radius))   # a gaussian, squared: each colour holds its own patch
        total += weight
        colour += weight[..., None] * rgb(hex_colour)
    colour = colour / total[..., None] * 255 + np.random.default_rng(7).triangular(-1.0, 0.0, 1.0, colour.shape)   # dither: +-1 level
    out = np.empty((height, width, 4), np.uint8)
    out[..., :3] = np.clip(colour + 0.5, 0, 255)
    out[..., 3] = 255
    return out.tobytes()


class Backdrop:
    """A borderless window over the whole display showing the gradient, a little larger than the screen and drifting very slowly."""

    def __init__(self, screen, palette) -> None:
        frame, scale = screen.frame(), screen.backingScaleFactor()
        over = 1.08
        width, height = int(frame.size.width * over * scale), int(frame.size.height * over * scale)
        data = NSData.dataWithBytes_length_(gradient(width, height, palette), width * height * 4)
        image = CGImageCreate(width, height, 8, 32, width * 4, CGColorSpaceCreateWithName(kCGColorSpaceSRGB), kCGImageAlphaNoneSkipLast,
                              CGDataProviderCreateWithCFData(data), None, False, kCGRenderingIntentDefault)
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(frame, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
        self.window.setReleasedWhenClosed_(False)
        self.window.setLevel_(BACKDROP_LEVEL)
        self.window.setBackgroundColor_(NSColor.blackColor())
        self.window.setIgnoresMouseEvents_(True)
        self.window.setCollectionBehavior_(1 | 256)
        view = self.window.contentView()
        view.setWantsLayer_(True)
        layer = CALayer.layer()
        layer.setContents_(image)
        layer.setContentsScale_(scale)
        layer.setBounds_(((0, 0), (frame.size.width * over, frame.size.height * over)))
        middle = (frame.size.width / 2, frame.size.height / 2)
        layer.setPosition_(middle)
        view.layer().addSublayer_(layer)
        drift = CABasicAnimation.animationWithKeyPath_("position")
        drift.setFromValue_(NSValue.valueWithPoint_((middle[0] - frame.size.width * 0.03, middle[1] + frame.size.height * 0.02)))
        drift.setToValue_(NSValue.valueWithPoint_((middle[0] + frame.size.width * 0.03, middle[1] - frame.size.height * 0.02)))
        drift.setDuration_(40.0)
        drift.setAutoreverses_(True)
        drift.setRepeatCount_(float("inf"))
        drift.setTimingFunction_(CAMediaTimingFunction.functionWithName_("easeInEaseOut"))
        layer.addAnimation_forKey_(drift, "drift")
        self.window.orderFrontRegardless()


# --- recording ------------------------------------------------------------------------------------------------------------------

objc.loadBundle("ScreenCaptureKit", {}, bundle_path="/System/Library/Frameworks/ScreenCaptureKit.framework", scan_classes=False)   # no PyObjC wrapper is installed
SCShareableContent, SCStreamConfiguration, SCContentFilter, SCStream, SCRecordingOutputConfiguration, SCRecordingOutput = map(objc.lookUpClass, (
    "SCShareableContent", "SCStreamConfiguration", "SCContentFilter", "SCStream", "SCRecordingOutputConfiguration", "SCRecordingOutput"))


def _block(*types: bytes) -> dict:
    return {"callable": {"retval": {"type": b"v"}, "arguments": {0: {"type": b"^v"}, **{i + 1: {"type": t} for i, t in enumerate(types)}}}}


objc.registerMetaDataForSelector(b"SCShareableContent", b"getShareableContentWithCompletionHandler:", {"arguments": {2: _block(b"@", b"@")}})
objc.registerMetaDataForSelector(b"SCStream", b"startCaptureWithCompletionHandler:", {"arguments": {2: _block(b"@")}})
objc.registerMetaDataForSelector(b"SCStream", b"stopCaptureWithCompletionHandler:", {"arguments": {2: _block(b"@")}})
objc.registerMetaDataForSelector(b"SCStream", b"addRecordingOutput:error:", {"arguments": {3: {"type_modifier": b"o"}}})


class RecordingDelegate(NSObject):
    finished = None   # threading.Event
    failure = None

    def recordingOutputDidFinishRecording_(self, output) -> None:
        self.finished.set()

    def recordingOutput_didFailWithError_(self, output, error) -> None:
        self.failure = str(error)
        self.finished.set()

    def stream_didStopWithError_(self, stream, error) -> None:   # SCStreamDelegate: the capture ended on its own
        self.failure = f"the capture stopped: {error}"
        self.finished.set()


class Recorder:
    """The display, as this process's windows alone (no pointer), at 60 fps and full Retina resolution, into a .mov (ScreenCaptureKit)."""

    def __init__(self, screen) -> None:
        self.display_id = int(screen.deviceDescription()["NSScreenNumber"])
        self.size = (int(screen.frame().size.width * screen.backingScaleFactor()), int(screen.frame().size.height * screen.backingScaleFactor()))
        self.stream = self.problem = None

    def start(self, path: Path) -> threading.Event:
        started = threading.Event()
        self.delegate = RecordingDelegate.alloc().init()
        self.delegate.finished = threading.Event()
        path.unlink(missing_ok=True)

        def failed(text: str) -> None:
            self.problem = text
            started.set()

        def begun(error) -> None:
            if error is not None:
                failed(f"the recording did not start: {error}")
            started.set()

        def content(shareable, error) -> None:
            if error is not None or shareable is None:
                return failed(f"no screen to record ({error}). Allow Screen Recording for this terminal in System Settings > Privacy & Security.")
            display = next((d for d in shareable.displays() if d.displayID() == self.display_id), None)
            mine = [a for a in shareable.applications() if a.processID() == os.getpid()]
            if display is None or not mine:
                return failed("the display or this process is not in the shareable content")
            config = SCStreamConfiguration.alloc().init()
            config.setWidth_(self.size[0])
            config.setHeight_(self.size[1])
            config.setMinimumFrameInterval_((1, 60, 1, 0))   # CMTime 1/60 s
            config.setShowsCursor_(False)
            config.setQueueDepth_(8)
            only_mine = SCContentFilter.alloc().initWithDisplay_includingApplications_exceptingWindows_(display, mine, [])
            self.stream = SCStream.alloc().initWithFilter_configuration_delegate_(only_mine, config, self.delegate)
            settings = SCRecordingOutputConfiguration.alloc().init()
            settings.setOutputURL_(NSURL.fileURLWithPath_(str(path)))
            settings.setVideoCodecType_("hvc1")
            settings.setOutputFileType_("com.apple.quicktime-movie")
            self.output = SCRecordingOutput.alloc().initWithConfiguration_delegate_(settings, self.delegate)
            added, problem = self.stream.addRecordingOutput_error_(self.output, None)
            if not added:
                return failed(f"the recording could not be set up: {problem}")
            self.stream.startCaptureWithCompletionHandler_(begun)

        SCShareableContent.getShareableContentWithCompletionHandler_(content)
        return started

    def stop(self) -> threading.Event:
        stream, self.stream = self.stream, None
        if stream is None:
            done = threading.Event()
            done.set()
            return done
        stream.stopCaptureWithCompletionHandler_(lambda error: None)
        return self.delegate.finished

    def check(self) -> None:
        if self.problem or getattr(self.delegate, "failure", None):
            raise RuntimeError(self.problem or self.delegate.failure)


# --- the windows, driven ------------------------------------------------------------------------------------------------------------

class PromoOverlay(AskOverlay):
    """The real card. It never takes or hands back the keyboard here: approvals are answered by the script, not by Return."""

    @objc.python_method
    def take_focus(self) -> None:
        pass

    @objc.python_method
    def give_back_focus(self) -> None:
        pass


def words(text: str):
    """The text as it streams in: longer and longer prefixes, a word at a time."""
    at = 0
    while at < len(text):
        nxt = text.find(" ", at + 1)
        at = len(text) if nxt < 0 else nxt
        yield text[:at]


def settle(seconds: float) -> None:
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(seconds))


def button_in(view, title: str | None = None, action: str | None = None, tag: int | None = None):
    for sub in view.subviews():
        if isinstance(sub, NSButton) and (title is None or str(sub.title()) == title) and (action is None or str(sub.action()) == action) \
                and (tag is None or sub.tag() == tag):
            return sub
        found = button_in(sub, title, action, tag)
        if found is not None:
            return found
    return None


class Stage:
    """What the scenes share: the screen, the talking level for the notch's bars, the crop of the 16:9 clip, and the keyboard owner."""

    def __init__(self, screen, previous_app) -> None:
        self.screen, self.previous_app, self.talking, self.crop = screen, previous_app, False, None
        self.notches: list = []
        start = time.monotonic()

        def voice(_timer) -> None:   # a speech-like loudness while someone talks, silence otherwise
            t = time.monotonic() - start
            loud = 0.55 + 0.3 * np.sin(t * 7.1) * np.sin(t * 2.3) + random.uniform(-0.15, 0.15) if self.talking else 0.0
            level._value = max(0.0, min(1.0, loud * (0.25 if np.sin(t * 3.7) > 0.85 else 1.0)))
        self.timer = NSTimer.timerWithTimeInterval_repeats_block_(1 / 30, True, voice)
        NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer, NSRunLoopCommonModes)

    def notch(self) -> Notch:
        made = Notch(self.screen)
        self.notches.append(made)
        return made

    def card(self) -> PromoOverlay:
        return PromoOverlay.alloc().init()

    def give_back_keyboard(self) -> None:
        if self.previous_app is not None:
            self.previous_app.activateWithOptions_(0)

    def clear(self) -> None:
        for made in self.notches:
            made.timer.invalidate()
        self.notches, self.talking = [], False
        for window in list(NSApplication.sharedApplication().windows()):
            window.orderOut_(None)
            window.close()


def think(card) -> None:
    """The spinner, on the whole card: show_thinking() alone would make it the strip, which is for when Cornet acts."""
    card.show_thinking()
    card.working = False
    card.relayout()


def press(button):
    """A click on a real button, without the pointer: it is drawn pressed, then let go."""
    button.highlight_(True)
    yield 0.2
    button.highlight_(False)
    yield 0.1


def notch_scene(stage: Stage):
    stage.crop = (384, 0, 960)
    notch = stage.notch()
    yield 1.2
    notch.greet()   # the name, once at startup
    yield 3.2
    stage.talking = True
    notch.update("listening")
    yield 0.7
    for heard in words("Put the PDFs in Downloads into a folder called Receipts"):
        notch.caption(heard)
        yield 0.24
    yield 0.9
    stage.talking = False
    notch.caption("")
    notch.update("thinking")
    yield 2.2
    notch.update("working:Sorting your Downloads")
    notch.job_started, notch.shown_seconds = time.time() - 6, -1   # a job a few seconds in: the stopwatch ticks on
    yield 4.6
    notch.job_started, notch.job_goal = None, ""
    stage.talking = True
    notch.update("speaking")
    for said in words("Done. 14 PDFs are in Receipts now."):
        notch.caption(said)
        yield 0.22
    yield 1.4
    stage.talking = False
    notch.update("ready")   # done: the shape goes back into the notch
    yield 1.8


CALENDAR = {
    "ask": "What's on my calendar tomorrow?",
    "thought": "Opening Calendar and reading Thursday's events, then checking how far away the afternoon one is",
    "answer": "Thursday has three things:\n• 9:30 Design review, 45 min\n• 12:00 Lunch with the product team\n• 3:00 Dentist, across town. "
              "Leave by 2:30.\nThe early afternoon is free.",
    "suggestions": ["Block 1 to 2:30 pm for focus", "Move the dentist to Friday", "Remind me at 2:15 to leave"],
    "pick": 0, "goal": "Blocking focus time",
    "plan": ["Open Calendar on Thursday", "Create “Focus time” from 1 to 2:30 pm", "Mark it Busy, with no alerts", "Check nothing else overlaps"],
    "steps": [["Opened Calendar", "Switched to Day view: Thursday"], ["Clicked “New Event” at 1:00 pm", "Typed “Focus time”"]],
    "acting": (["Set the end time to 2:30 pm", "Chose “Busy” in Show As"], "Setting it to Busy and turning off the alert"),
    "done": "Done. “Focus time” is on Thursday from 1 to 2:30 pm, marked Busy, and nothing else overlaps it.",
}
DOWNLOADS = {
    "ask": "Tidy up my Downloads folder",
    "thought": "Looking through Downloads: 86 files, 4.2 GB, sorting them by kind and by age",
    "answer": "Downloads has 86 files (4.2 GB). Most of it is old installers and receipts:\n• 23 installers (.dmg, .pkg), 3.1 GB\n"
              "• 31 PDFs, mostly receipts and invoices\n• 18 screenshots from last month",
    "suggestions": ["Clean it up for me", "Only the installers", "Show me the biggest files"],
    "pick": 0, "goal": "Tidying Downloads",
    "plan": ["Move the 23 installers to the Trash", "Put the PDFs in Documents › Receipts", "Put the screenshots in Pictures › Screenshots",
             "Leave everything else where it is"],
    "steps": [["Selected 23 installers in Finder", "Moved them to the Trash"], ["Made the folder Documents › Receipts", "Moved 31 PDFs into it"]],
    "acting": (["Made the folder Pictures › Screenshots", "Moving Screenshot 2026-11-14 at 09.12.png"], "Moving the screenshots into Pictures"),
    "done": "Done. Downloads is down to 14 files. The installers (3.1 GB) are in the Trash, ready when you empty it.",
}


def card_scene(stage: Stage, story: dict):
    stage.crop = (608, 0, 1120)
    notch, card = stage.notch(), stage.card()
    yield 1.0
    card.begin_conversation(story["ask"])   # slides in from the right, like a notification
    notch.update("thinking")
    yield 0.6
    think(card)
    yield 0.8
    for thought in words(story["thought"]):
        card.show_thought(thought)
        yield 0.07
    yield 0.6
    for index, part in enumerate(words(story["answer"])):
        if index == 0:
            card.show_answer(part, working=True)
        else:
            card.turns[-1] = ("assistant", part)
            card.relayout()
        yield 0.075
    card.stop_thinking()
    notch.update("ready")
    yield 0.7
    card.show_suggestions(story["suggestions"])
    yield 2.4
    choice = button_in(card.transcript, action="pickSuggestion:", tag=story["pick"])
    yield from press(choice)
    card.pickSuggestion_(choice)
    notch.update("thinking")
    think(card)
    yield 1.5
    card.show_confirm("", plan=story["plan"])   # asks before acting
    notch.update("ready")
    yield 3.0
    card.show_plan(story["plan"], 0)   # approved
    notch.update("working:" + story["goal"])
    card.working, card.spins = False, True
    card.start_dots()
    card.relayout()
    yield 0.9
    for done, lines in enumerate(story["steps"], 1):
        for line in lines:
            card.show_activity(line)
            yield 0.75
        card.show_plan(story["plan"], done)
        yield 0.7
    card.working = True   # acting: the card is the faded strip that lets clicks through
    lines, said = story["acting"]
    card.show_activity(lines[0])
    card.show_thought(said)
    yield 1.8
    card.show_activity(lines[1])
    card.show_thought(said + "…")
    yield 1.8
    card.working = False
    card.show_plan(story["plan"], len(story["plan"]))
    card.show_answer(story["done"])
    notch.job_started, notch.job_goal = None, ""
    notch.update("ready")
    yield 3.4


def request_bar_scene(stage: Stage):
    stage.crop = (608, 0, 1120)
    notch, card = stage.notch(), stage.card()
    typed = "Fill in this expense form from the receipt in Downloads"

    def scripted_typing(window, idle=None, outcome=None) -> int:   # in place of the bar's modal session: the words are typed in, then Enter
        editor = window.firstResponder()
        settle(0.9)
        for ch in typed:
            editor.insertText_(ch)
            settle(random.uniform(0.035, 0.075) + (0.06 if ch == " " else 0.0))
        settle(0.8)
        return 1
    yield 1.0
    card_core.run_modal = scripted_typing
    text = card.typed_request((888, 0, 560, 350), 1)   # the bar sits under a selected area; it takes the keyboard while it is up
    stage.give_back_keyboard()
    card.open_request(text)
    notch.update("thinking")
    yield 0.5
    card.show_thinking()   # working: straight to the strip
    for line, thought in (("Opened receipt-0412.pdf", "Reading the receipt"), ("Typed “2026-04-12” in Date", "Filling in the form"),
                          ("Typed “Harbor Café” in Merchant", "Filling in the form"), ("Typed “86.40” in Amount", "Filling in the form"),
                          ("Chose “Meals” in Category", "Choosing the category")):
        card.show_activity(line)
        card.show_thought(thought)
        yield 1.0
    card.show_answer("I filled in 4 fields from the receipt: date, merchant, amount and category. Have a look before you submit it.")
    notch.update("ready")
    yield 3.2


def notices_scene(stage: Stage):
    area = stage.screen.frame().size
    stage.crop = (768, area.height - 540, 960)
    cards = NoticeCards()
    yield 1.0
    cards.show("tests", "Coding agent", "All 128 tests pass in expense-tracker.", False)
    yield 2.0
    cards.show("deploy", "Coding agent wants to run a command", "npm run deploy -- --env staging\nin ~/Projects/expense-tracker", True)
    yield 2.8
    approve = button_in(cards.cards["deploy"].surface, title="Approve")
    yield from press(approve)
    cards.pressed("deploy", True)
    yield 1.4
    cards.show("live", "Coding agent", "Deployed to staging in 42 s. The preview link is in the terminal.", False)
    yield 2.4
    cards.close("tests")
    yield 2.0


def welcome_scene(stage: Stage, dark: bool):
    width, height = 600, 640
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, width, height), 1 | 2, NSBackingStoreBuffered, False)
    window.setTitlebarAppearsTransparent_(True)
    window.setTitleVisibility_(1)
    window.setReleasedWhenClosed_(False)
    paper = (0x11, 0x11, 0x0F) if dark else (0xFA, 0xF9, 0xF5)   # as onboarding.Onboarding.show
    window.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(*(c / 255 for c in paper), 1.0))
    window.setLevel_(WELCOME_LEVEL)
    window.center()
    selfhide.register(window)
    frame = window.frame()
    crop_w = 1244
    stage.crop = (frame.origin.x + frame.size.width / 2 - crop_w / 2, stage.screen.frame().size.height - frame.origin.y - frame.size.height / 2 - crop_w * 9 / 32, crop_w)
    config = WebKit.WKWebViewConfiguration.alloc().init()
    config.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.nonPersistentDataStore())
    view = WebKit.WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, width, height), config)
    view.setValue_forKey_(False, "drawsBackground")
    window.setContentView_(view)
    view.loadHTMLString_baseURL_(welcome_page.page(accent.to_hex(accent.current), DOT_POINTS, POINTER_POINTS), None)
    settings, granted = {"talk_key": "left option"}, dict.fromkeys(ORDER, False)

    def show(step: str, **extra) -> None:
        state = page_state(list(STEPS), step, settings, granted, True, **extra)
        view.evaluateJavaScript_completionHandler_(f"render({welcome_page.state_json(state)})", None)
    yield 1.6   # the page and its room load
    show("welcome")
    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)   # key, as in the product: its title bar buttons in colour
    window.makeKeyAndOrderFront_(None)
    yield 3.0
    settings["agreed_terms"] = legal.TERMS_VERSION
    show("welcome", just_done=True)
    yield 1.0
    for step in ORDER:
        show(step)
        yield 2.6
        granted[step] = True
        show(step, just_done=True)   # the step-done beat
        yield 1.1
    show("try")
    yield 1.6
    show("try", talk="listening")   # the talk key held on the little keyboard
    yield 1.8
    show("try", talk="thinking")    # Notes opens on the little screen
    yield 1.8
    settings["tried"] = True
    show("try", just_done=True)
    yield 1.3
    show("done")   # the camera pulls back over the town, then goes out and looks back at the lit window (about 11 s), and rests there
    yield 15.5
    stage.give_back_keyboard()


SCENES = {   # name: (title, palette, the scene)
    "notch": ("Notch", "light", notch_scene),
    "card-light": ("Card light", "light", lambda stage: card_scene(stage, CALENDAR)),
    "card-dark": ("Card dark", "dark", lambda stage: card_scene(stage, DOWNLOADS)),
    "request-bar": ("Request bar", "light", request_bar_scene),
    "notices": ("Notice cards", "dark", notices_scene),
    "welcome": ("Welcome", "dark", lambda stage: welcome_scene(stage, True)),
}


def reel(names: list[str], stage: Stage, recorder: Recorder, takes: list):
    app = NSApplication.sharedApplication()
    for name in names:
        title, palette, scene = SCENES[name]
        app.setAppearance_(NSAppearance.appearanceNamed_(NSAppearanceNameDarkAqua if palette == "dark" else NSAppearanceNameAqua))   # this app only
        Backdrop(stage.screen, PALETTES[palette])
        yield 0.5
        raw = RAW / f"{name}.mov"
        yield recorder.start(raw)
        recorder.check()
        yield 0.6
        yield from scene(stage)
        finished = recorder.stop()
        yield finished
        recorder.check()
        takes.append((name, title, raw, stage.crop))
        stage.clear()
        yield 0.4


def drive(steps, finish) -> None:
    """Runs a scene script on the main thread: it yields seconds to wait, or a threading.Event to wait for."""
    def advance() -> None:
        try:
            wait = next(steps)
        except StopIteration:
            return finish(None)
        except BaseException as problem:   # reported once everything is closed
            return finish(problem)
        if isinstance(wait, threading.Event):
            poll(wait, time.monotonic() + 20)
        else:
            AppHelper.callLater(wait, advance)

    def poll(event, deadline) -> None:
        if event.is_set():
            advance()
        elif time.monotonic() > deadline:
            finish(TimeoutError("ScreenCaptureKit did not answer"))
        else:
            AppHelper.callLater(0.03, poll, event, deadline)
    AppHelper.callAfter(advance)


# --- cutting and encoding ----------------------------------------------------------------------------------------------------------

def encode(takes: list, scale: float) -> list[Path]:
    """The 16:9 clip is H.264 with a fine moving grain, which keeps 8 bits from showing the gradient's steps; the full take is 10-bit HEVC."""
    OUT.mkdir(parents=True, exist_ok=True)
    made = []
    for name, title, raw, crop in takes:
        number = list(SCENES).index(name) + 1   # the scene's place in the reel, also when only some scenes are recorded again
        x, y, w = (round(v * scale / 2) * 2 for v in crop)
        h = round(w * 9 / 16 / 2) * 2
        colour = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
        clip = OUT / f"{number} {title} 16x9.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.3", "-i", str(raw), "-vf", f"fps=60,crop={w}:{h}:{x}:{y},scale=1920:1080:flags=lanczos,noise=alls=2:allf=t",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-tune", "grain", "-pix_fmt", "yuv420p", *colour, "-movflags", "+faststart", str(clip)], check=True)
        full = OUT / f"{number} {title} full.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.3", "-i", str(raw), "-vf", "fps=60,format=p010le", "-c:v", "hevc_videotoolbox", "-profile:v", "main10",
                        "-q:v", "80", "-tag:v", "hvc1", *colour, "-movflags", "+faststart", str(full)], check=True)
        made += [clip, full]
    wide = [OUT / f"{number} {title} 16x9.mp4" for number, (title, _, _) in enumerate(SCENES.values(), 1)]
    if all(p.exists() for p in wide):   # the scenes one after another (same encoding, so they are joined without encoding again)
        listing = RAW / "reel.txt"
        listing.write_text("".join(f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n" for p in wide))
        whole = OUT / "Cornet reel 16x9.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(whole)], check=True)
        made.append(whole)
    return made


def main() -> int:
    names = sys.argv[1:] or list(SCENES)
    unknown = [n for n in names if n not in SCENES]
    if unknown:
        print(f"unknown scene {unknown}; the scenes are: {', '.join(SCENES)}")
        return 2
    if not CGPreflightScreenCaptureAccess():
        print("Screen Recording is off for this terminal. Allow it in System Settings > Privacy & Security > Screen & System Audio Recording "
              "(switch on the terminal app this runs in), quit and reopen the terminal, then run this again.")
        return 1
    if shutil.which("ffmpeg") is None:
        print("ffmpeg is needed to cut and encode the clips: brew install ffmpeg")
        return 1
    RAW.mkdir(parents=True, exist_ok=True)
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(1)   # accessory: no Dock icon
    fonts.register()
    selfhide.enabled = True   # Cornet's windows are left out of captures unless this is on (Settings > Show Cornet in screen recordings)
    screen = NSScreen.mainScreen() or NSScreen.screens()[0]
    for module in (notch_module, conversation, notice_card):   # every window on this display, wherever the pointer is
        module.screen_under_cursor = lambda: screen
    permissions.denied = lambda name: False   # the welcome window's permission steps as a first run shows them
    stage = Stage(screen, NSWorkspace.sharedWorkspace().frontmostApplication())
    recorder, takes, outcome = Recorder(screen), [], {}

    def finish(problem) -> None:
        outcome.setdefault("problem", problem)
        app.stop_(None)
        app.postEvent_atStart_(NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            15, (0, 0), 0, 0, 0, None, 0, 0, 0), True)   # an application-defined event, so that run() sees the stop at once
    signal.signal(signal.SIGINT, lambda *_: finish(KeyboardInterrupt()))   # handled at the next bit of Python: the voice timer runs 30 times a second
    try:
        drive(reel(names, stage, recorder, takes), finish)
        app.run()
    finally:
        stopped = recorder.stop()
        deadline = time.monotonic() + 5
        while not stopped.is_set() and time.monotonic() < deadline:
            settle(0.05)
        stage.timer.invalidate()
        stage.clear()
        stage.give_back_keyboard()
        settle(0.2)
    if outcome.get("problem") is not None or len(takes) < len(names):
        raise outcome.get("problem") or RuntimeError("stopped before the last scene")
    for path in encode(takes, screen.backingScaleFactor()):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
