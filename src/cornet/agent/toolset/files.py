"""The workshop tools: make a picture, show files. Everything lands in the request's own folder (tools/workshop.py)."""

import time
from pathlib import Path

from strands import tool

from cornet.tools import ownfiles

ASPECTS = ("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3")


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""

    @tool
    def generate_image(prompt: str, aspect: str = "1:1", reference: str = "") -> str:
        """Make ONE picture from a description with Google's Gemini image model, with the person's own Gemini key (each picture may cost them, so make the
        one that was asked for, not several to choose from). prompt: say the subject, the style, the colours and the framing, with any text that must appear.
        aspect: 1:1, 16:9, 9:16, 4:3, 3:4, 3:2 or 2:3. reference: the name of a picture in this request's folder (in/ or out/) to base it on, such as a
        screenshot or a downloaded image, for a similar look or an edit; empty for none. The picture is saved in this request's out/ folder; use show_files
        to show it, or run_python to process it. If it comes back not made, say so plainly: do not retry the same request or reword it to get round a refusal."""
        if cornet.image_fn is None:
            return "pictures cannot be made here"
        if aspect not in ASPECTS:
            return f"aspect must be one of {', '.join(ASPECTS)}"
        return cornet.image_fn(prompt.strip(), aspect, reference.strip())

    @tool
    def show_files(files: list[str], note: str = "") -> str:
        """Show the person files you made, on the card, each with a thumbnail and ways to open it, save it and find it in Finder. files: names in this request's
        folder, such as out/image-1.png. Show only the finished results, not the steps. note: one short line about what they are."""
        if cornet.files_fn is None:
            return "files cannot be shown here"
        return cornet.files_fn(list(files)[:8], note.strip()[:200])

    @tool
    def run_python(code: str, purpose: str) -> str:
        """Run Python 3.13 on this Mac to process pictures and files: dithering, halftone, resizing, cropping, colour changes, tracing a picture into an SVG, small calculations.
        It runs by itself, with no network and no other programs, in this request's folder only, with the standard library plus numpy, PIL (Pillow) and vtracer. Read inputs
        from in/ (and pictures made by generate_image in out/), write results to out/. Example: Image.open("in/a.png").convert("L").convert("1").save("out/dither.png"), then
        vtracer.convert_file("out/dither.png", "out/trace.svg", vtracer.Config.bw()) (Config.bw is for black and white, Config.poster for flat colours, Config.photo for photos).
        Draw halftone or dot patterns as SVG circles directly: tracing thousands of dots makes a huge file. purpose: a few words saying what it is for. Returns what the code
        printed and the files now in out/. At most 90 seconds. Use it for files only: to change what is on the screen use the screen tools."""
        if cornet.python_fn is None:
            return "Python cannot be run here"
        return cornet.python_fn(code, purpose.strip()[:120])

    @tool
    def bring_file(source: str) -> str:
        """Copy a picture or file into this request's folder (as in/<name>) so run_python and generate_image can use it. source is one of: a path to the person's own file in
        their Desktop, Downloads, Documents or Pictures folder (find the name with Finder or find_text first; ask if you cannot tell which file they mean); the https address of
        a picture file on the web (the image itself, from a page you read or have open: a page's own address is not a picture); "downloads:latest" for the file the person's browser just saved to Downloads (use it right after a download: do not look for the file by script); or "screen" for what is on the screen now.
        Nothing else can be brought in."""
        if cornet.bring_fn is None:
            return "files cannot be brought in here"
        return cornet.bring_fn(source)

    @tool
    def zip_files(paths: list[str], name: str = "files") -> str:
        """Put several files, or a whole folder, into ONE zip file, so they can be sent, uploaded or shared as a single file. Do this whenever more than one file is to be shared or
        uploaded. paths: full paths of files or folders you made (the paths you were told about, or in this request's folder). name: what to call the zip, without .zip. The zip is saved in this
        request's out/ folder and its full path is returned: use that path with choose_file to attach it, or open_path to show it."""
        try:
            made = ownfiles.zip_paths([str(Path(p)) if Path(p).is_absolute() else str(cornet.work() / p) for p in paths], name, cornet.work() / "out")
        except ValueError as problem:
            return str(problem)
        return f"zipped {len(paths)} item(s) into {made} ({made.stat().st_size // 1024} KB)"

    @tool
    def open_path(path: str, reveal: bool = False) -> str:
        """Open a file or folder you made with the app that handles it, or show it in Finder (reveal=true). path: its full path. Use this, not Terminal or a script, to open or show something
        you made."""
        why = ownfiles.open_path(path, reveal)
        return "opened" if not why else f"not opened: {why}"

    @tool
    def choose_file(path: str) -> str:
        """Pick a file in a macOS file picker that is open now (the window an upload button or File > Open shows). path: the full path of the file, which must exist. It goes to the folder by
        typing the path (Command-Shift-G), selects the file and confirms. Look afterwards: the picker should have closed and the page should show the file. Never type a file name into the
        picker's search box: that searches the whole Mac. If no picker is open, open one first."""
        target = Path(path).expanduser()
        if not target.is_absolute() or not target.exists():
            return f"{path} is not the full path of a file that exists."

        def run() -> str | None:
            for action, data in (("press_key", {"key": "g", "modifiers": ["cmd", "shift"]}), ("type_text", {"text": str(target)}),
                                 ("press_key", {"key": "return", "modifiers": []}), ("press_key", {"key": "return", "modifiers": []})):
                problem = cornet.act_fn(action, data)
                if problem:
                    return problem
                time.sleep(0.7)
            return None
        return cornet.observed(f"chose {target.name} in the file picker", run, key=("choose_file", str(target)))

    return [generate_image, show_files, run_python, bring_file, zip_files, open_path, choose_file]
