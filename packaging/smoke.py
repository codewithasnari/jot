"""Installs dist/Jot-Setup.exe for real, uses it, and removes it again. Meant for a throwaway computer such as GitHub's."""
import ctypes
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import time
import winreg
from ctypes import wintypes

if not os.environ.get("CI"):
    sys.exit("This installs and removes Jot, so it only runs on a build machine.")
loader = importlib.machinery.SourceFileLoader("jot", "jot.pyw")
jot = importlib.util.module_from_spec(importlib.util.spec_from_loader("jot", loader))
loader.exec_module(jot)
app = os.path.join(os.environ["LOCALAPPDATA"], "Jot")
exe, program = os.path.join(app, "Jot.exe"), os.path.join(app, "jot.pyw")
notes = os.path.join(os.path.expanduser("~"), "Notes")


def run(*command, **options):
    return subprocess.run(command, stdout=subprocess.PIPE, timeout=120, **options).stdout.decode()


def check(name, good):
    print("ok  " if good else "FAIL", name, flush=True)
    if not good:
        sys.exit(1)


subprocess.run(["dist/Jot-Setup.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=300)
size = sum(os.path.getsize(os.path.join(d, f)) for d, _, names in os.walk(app) for f in names)
print(f"installer {os.path.getsize('dist/Jot-Setup.exe') / 1e6:.1f} MB, installed {size / 1e6:.1f} MB")
check("installed", os.path.exists(exe) and os.path.exists(program))
check("shortcuts", all(os.path.exists(p) for p in (
    os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Jot.lnk"), os.path.expandvars(r"%USERPROFILE%\Desktop\Jot.lnk"))))
check(".jot files open in Jot", winreg.QueryValue(winreg.HKEY_CURRENT_USER, r"Software\Classes\Jot.Note\shell\open\command") == f'"{exe}" "%1"')
start = time.time()
check("self-test", run(exe, "--self-test").strip() == jot.VERSION)
print(f"self-test took {time.time() - start:.1f} s")
asked = [{"id": 1, "method": "initialize", "params": {}}, {"id": 2, "method": "tools/call", "params": {
    "name": "create_note", "arguments": {"name": "Smoke", "text": "caf\u00e9 \U0001f600"}}}]
answers = run(exe, "--mcp", input="".join(json.dumps({"jsonrpc": "2.0", **a}) + "\n" for a in asked).encode()).splitlines()
check("MCP", len(answers) == 2 and not json.loads(answers[1])["result"]["isError"])
with open(os.path.join(notes, "Smoke.jot"), encoding="utf-8") as f:
    check("MCP note", f.read() == "caf\u00e9 \U0001f600")


def update(version, damage=b""):
    """What the Update button does, run by the installed program itself."""
    with open("jot.pyw", "rb") as f:
        code = f.read().replace(f'VERSION = "{jot.VERSION}"'.encode(), f'VERSION = "{version}"'.encode()) + damage
    with open("new.pyw", "wb") as f:
        f.write(code)
    real, jot.download = jot.download, lambda url, limit: code
    python, sys.executable = sys.executable, exe
    try:
        return jot.install_update({"version": version, "url": "https://x", "digest": "sha256:" + hashlib.sha256(code).hexdigest()}, program)
    finally:
        jot.download, sys.executable = real, python


check("a broken update is refused", update("9.8.0", b"\nbroken(\n") and run(exe, "--version").strip() == jot.VERSION)
check("an update works", update("9.9.0") is None and run(exe, "--version").strip() == "9.9.0")

window = subprocess.Popen([exe, os.path.join(notes, "Smoke.jot")])
found, titles = [], set()
user32 = ctypes.windll.user32


@ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
def look(handle, _):
    owner, title = wintypes.DWORD(), ctypes.create_unicode_buffer(200)
    user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
    user32.GetWindowTextW(handle, title, 200)
    if owner.value == window.pid:
        titles.add(title.value)
        if title.value == "Smoke.jot - Jot":
            found.append(handle)
    return True


@ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
def describe(handle, _):
    """Prints the text inside each window of Jot, such as an error message."""
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
    if owner.value == window.pid:
        for control in (0, 65535):
            text = ctypes.create_unicode_buffer(2000)
            if user32.GetDlgItemTextW(handle, control, text, 2000):
                print("message:", text.value)
    return True


end = time.time() + 30
while not found and time.time() < end:
    user32.EnumWindows(look, 0)
    time.sleep(.1)
if not found:
    print("exit code:", window.poll(), "windows:", titles)
    user32.EnumWindows(describe, 0)
check("window opens the note", found)
time.sleep(3)
print(run("tasklist", "/fi", f"PID eq {window.pid}", "/fo", "csv", "/nh").strip())
user32.PostMessageW(found[0], 0x0010, 0, 0)  # WM_CLOSE
check("window closes", window.wait(20) == 0)

subprocess.run([os.path.join(app, "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], check=True, timeout=120)
end = time.time() + 30
while os.path.exists(program) and time.time() < end:
    time.sleep(.5)
time.sleep(2)
check("uninstall removes the program", not os.path.exists(exe) and not os.path.exists(program))
check("uninstall keeps the notes", os.path.exists(os.path.join(notes, "Smoke.jot")))
