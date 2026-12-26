"""Where Cornet's own files are.

ROOT is the folder that holds models.toml, fonts/, skills/, voice_samples/ and (from source) vendor/: the repository root when
running from a checkout (this file is src/cornet/paths.py), the bundle's data folder inside Cornet.app (PyInstaller unpacks the
data there, sys._MEIPASS). Before the package layout every module lived in that folder, and found these files beside itself.
"""

import sys
from pathlib import Path

ROOT = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
