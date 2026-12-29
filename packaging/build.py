"""Builds dist/Jot (Jot.exe with everything it needs). Windows, with PyInstaller installed."""
import shutil
import sys

import PyInstaller.__main__

# jot.pyw is not looked at by PyInstaller, and later versions may use more of the standard library, so include it.
SKIP = {"antigravity", "this", "idlelib", "test", "lib2to3", "turtledemo", "turtle", "ensurepip", "venv", "pydoc_data"}
PACKAGES = ("ctypes", "email", "encodings", "html", "http", "json", "tkinter", "urllib", "xml", "concurrent",
            "collections", "importlib", "logging", "multiprocessing", "sqlite3", "asyncio", "unittest")
options = ["packaging/launcher.py", "--name=Jot", "--windowed", "--onedir", "--noconfirm", "--clean", "--icon=jot.ico"]
options += [f"--hidden-import={name}" for name in sorted(sys.stdlib_module_names - SKIP) if not name.startswith("_")]
options += [f"--collect-submodules={name}" for name in PACKAGES]
PyInstaller.__main__.run(options)
for name in ("jot.pyw", "jot.ico", "jot.png", "LICENSE"):
    shutil.copy(name, "dist/Jot")
