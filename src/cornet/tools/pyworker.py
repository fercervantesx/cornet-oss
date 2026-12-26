"""The program that runs the agent's Python inside the sandbox (tools/pysandbox.py). Started as `Cornet --py-worker job.py` in the app and as
`python -I -m cornet.tools.pyworker job.py` from a checkout. It has no network, no other programs and one folder to write in; on top of that the audit hook below
says so in words the model can act on, before the sandbox only says "operation not permitted"."""

import runpy
import sys

# What the agent's code may import, besides the standard library: these are bundled so the frozen app has them (PyInstaller finds an import only where one is written).
import numpy  # noqa: F401
import PIL.Image  # noqa: F401
import PIL.ImageDraw  # noqa: F401
import PIL.ImageFilter  # noqa: F401
import PIL.ImageFont  # noqa: F401
import PIL.ImageOps  # noqa: F401
import vtracer  # noqa: F401
import array, base64, colorsys, csv, decimal, fractions, itertools, json, math, random, re, statistics, textwrap, xml.etree.ElementTree, zlib  # noqa: E401,F401

REFUSED = {
    "socket.connect": "there is no network here",
    "socket.getaddrinfo": "there is no network here",
    "subprocess.Popen": "other programs cannot be run here",
    "os.system": "other programs cannot be run here",
    "os.exec": "other programs cannot be run here",
    "os.fork": "other programs cannot be run here",
    "os.posix_spawn": "other programs cannot be run here",
}


def hook(event: str, args: tuple) -> None:
    if event in REFUSED:
        raise PermissionError(f"{REFUSED[event]}: this Python runs on its own, with numpy, PIL (Pillow) and vtracer, in this request's folder only")


def main(job: str) -> None:
    sys.addaudithook(hook)
    sys.argv = [job]
    runpy.run_path(job, run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1])
