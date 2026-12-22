"""Build the installer for the OS you run this on.

Windows -> installers/ModLens-<v>-Setup.exe   (needs Inno Setup 6)
Linux   -> installers/modlens_<v>_<arch>.deb
macOS   -> installers/ModLens-<v>-macOS-<arch>.dmg
"""
import glob
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from modlens import __version__  # noqa: E402

if sys.platform == "win32":
    subprocess.check_call([sys.executable, os.path.join(ROOT, "tools", "build.py")])
    candidates = glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe")) + \
        glob.glob(r"C:\Program Files*\Inno Setup 6\ISCC.exe")
    if not candidates:
        sys.exit("Inno Setup 6 not found. Install it:  winget install JRSoftware.InnoSetup")
    subprocess.check_call([candidates[0], f"/DAppVersion={__version__}",
                           os.path.join(ROOT, "packaging", "windows", "modlens.iss")])
elif sys.platform == "darwin":
    subprocess.check_call(["bash", os.path.join(ROOT, "packaging", "macos", "build_dmg.sh")])
else:
    subprocess.check_call(["bash", os.path.join(ROOT, "packaging", "linux", "build_deb.sh")])
