"""Build the ModLens app with PyInstaller for the OS you run it on.

    pip install -r requirements.txt pyinstaller
    python tools/build.py

Output: dist/ModLens/ (Windows, Linux) or dist/ModLens.app (macOS).
Installers are made from it by the scripts in packaging/.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
subprocess.check_call([sys.executable, os.path.join(ROOT, "packaging", "make_icons.py")])

icon = {"win32": os.path.join(ROOT, "packaging", "build", "icon.ico"),
        "darwin": os.path.join(ROOT, "modlens", "assets", "icon.png")}.get(sys.platform)
args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
        "--name", "ModLens", "--collect-submodules", "pymodbus",
        "--hidden-import", "serial.tools.list_ports",
        "--add-data", os.path.join(ROOT, "modlens", "assets") + os.pathsep + "modlens/assets",
        "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build", "pyinstaller"),
        "--specpath", os.path.join(ROOT, "build")]
if icon:
    args += ["--icon", icon]
if sys.platform == "darwin":
    args += ["--osx-bundle-identifier", "com.energytracks.modlens"]
args.append(os.path.join(ROOT, "packaging", "launcher.py"))
print(" ".join(args))
sys.exit(subprocess.call(args, cwd=ROOT))
