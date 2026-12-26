import sys

import pytest

from cornet.tools import pysandbox, workshop

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the sandbox is macOS's")


def run(tmp_path, code, **kw):
    return pysandbox.run(code, workshop.new_folder(tmp_path), **kw)


def test_it_runs_python_in_the_folder_and_reports_what_it_wrote(tmp_path):
    result = run(tmp_path, "print('hello')\nopen('out/a.txt','w').write('x' * 10)\n")
    assert result.ok and result.text == "hello" and result.files == [("out/a.txt", 10)]


def test_numpy_pillow_and_vtracer_make_a_halftone_and_an_svg_from_a_picture(tmp_path):
    code = '''
import numpy as np, vtracer
from PIL import Image
y, x = np.mgrid[0:96, 0:96]
Image.fromarray((np.hypot(x - 48, y - 48) * 4).clip(0, 255).astype("uint8")).save("in/ball.png")
img = Image.open("in/ball.png").convert("L")
img.convert("1").save("out/dither.png")                      # Floyd-Steinberg dither
vtracer.convert_file("out/dither.png", "out/trace.svg", vtracer.Config.bw())
print("svg bytes", len(open("out/trace.svg").read()))
'''
    result = run(tmp_path, code)
    assert result.ok, result.text
    assert {n for n, _ in result.files} == {"out/dither.png", "out/trace.svg"}


@pytest.mark.parametrize("code, word", [
    ("open('/tmp/cornet-leak.txt', 'w').write('x')", "denied|Permission"),
    ("import os; print(os.listdir('/Users'))", "Permission|denied"),
    ("import socket; socket.create_connection(('93.184.216.34', 80), 3)", "no network"),
    ("import subprocess; subprocess.run(['/bin/ls'])", "other programs"),
    ("import os; os.system('echo hi')", "other programs"),
    ("import ctypes; ctypes.CDLL(None).system(b'/bin/echo hi > out/e.txt'); print(open('out/e.txt').read())", "No such file|Error"),
])
def test_it_cannot_reach_the_network_other_programs_or_the_persons_files(tmp_path, code, word):
    import re
    result = run(tmp_path, code)
    assert not result.ok and re.search(word, result.text), result.text
    assert not __import__("pathlib").Path("/tmp/cornet-leak.txt").exists()


def test_a_run_that_never_ends_is_killed_and_too_much_code_is_refused(tmp_path):
    result = run(tmp_path, "while True:\n    pass\n", timeout=3)
    assert not result.ok and "stopped after 3 seconds" in result.text
    assert "at most" in run(tmp_path, "x = 1\n" * 5000).text


def test_a_runaway_file_is_stopped_by_the_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(workshop, "MAX_FILE_BYTES", 1_000_000)
    result = run(tmp_path, "open('out/big.bin','wb').write(b'x' * 5_000_000)")
    assert not result.ok


def test_the_profile_lets_a_program_see_that_folders_exist_but_not_list_or_read_the_persons_files():
    text = pysandbox.profile(__import__("pathlib").Path("/tmp"))
    assert "(allow file-read-metadata)" in text and '(deny file-read* (subpath "/Users")' in text and "(deny network*)" in text and "(deny process-exec*)" in text
