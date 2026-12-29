#!/usr/bin/python3
"""Jot: a small formatted notepad. One file, standard library only. F1 lists the shortcuts."""
import json
import os
import re
import sys
import time
import tkinter as tk
from bisect import bisect_left
from collections import Counter
from functools import lru_cache
from itertools import groupby
from types import SimpleNamespace
from tkinter import filedialog, font, messagebox, simpledialog

VERSION = "1.1.0"
REPO = "codewithasnari/jot"  # its GitHub releases are where updates come from
WINDOWS = sys.platform == "win32"
HERE = os.path.dirname(os.path.realpath(__file__))
APP_ID = "Jot.Notepad"  # keeps Windows from grouping Jot with other Python programs
HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("APPDATA") if WINDOWS else
                      os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "jot.json")
DEFAULT_NOTE = os.path.join(HOME, "Notes", "notes.jot")
NOTE_TYPES = (".jot", ".md", ".markdown", ".txt")

# ---------- Markdown <-> runs. A run is (text, flags); flags are letters from "bisu" plus one highlight and one text colour. ----------

LIST = re.compile(r"(\t*)(•|☐|☑|\d+\.)\t")  # how a list line looks in the editor
MD_LIST = re.compile(r"([ \t]*)(?:[-*+](?: \[([ xX])\])?|(\d+\.)) ")
BODY = r"(?:\\.|[^\\])+?"
# flag: (name, CSS colour in the file, colour on screen, colour on screen in dark mode)
PENS = {"y": ("Yellow", "yellow", "#ffee70", "#665a00"), "g": ("Green", "lightgreen", "#b5efaa", "#24592a"),
        "c": ("Blue", "lightblue", "#b3e0fb", "#1d4f73"), "p": ("Pink", "pink", "#ffc4dc", "#7a2f50"),
        "o": ("Orange", "orange", "#ffcf8f", "#7a4a10")}
INKS = {"R": ("Red", "red", "#c62828", "#ff8a80"), "O": ("Orange", "darkorange", "#b85c00", "#ffb266"),
        "G": ("Green", "green", "#2e7d32", "#81d08a"), "B": ("Blue", "blue", "#1f5fd0", "#82b1ff"),
        "V": ("Purple", "purple", "#7b2fa8", "#d0a2f7"), "E": ("Grey", "gray", "#706c63", "#a09c92")}
COLORS = {"h": PENS, "shift+h": INKS}  # by shortcut
LINK = re.compile(r"""(?<![\w/.])(?:https?://|www\.)(?:\([^\s<>"()]*\)|[^\s<>"()])+(?<![.,;:!?'*~\[\]{}])""", re.IGNORECASE)
WORD = r"(?:[\w'’]+|[^\w\s'’]+)?"  # letters, or a run of punctuation
MARKER = r"(?:[-+] |#{1,3} |\[[ xX]\] )"  # text that would start a list, heading or checkbox
RULE = re.compile(r"\s*(?:\*\s*){3,}|\s*~{3,}\s*")  # lines such as *** stay as they are
INLINE = re.compile(
    r"(?P<slashes>\\+)(?![\\*~<`])"  # a backslash is only special in front of these
    r"|\\(?P<escaped>[\\*~<`])"
    rf"|\*\*(?=\S)(?P<b>{BODY})(?<=\S)\*\*(?!\*)"
    rf"|\*(?![\s*])(?P<i>{BODY})(?<![\s*])\*(?!\*)"
    rf"|~~(?=\S)(?P<s>{BODY})(?<=\S)~~"
    rf"|<(?P<tag>[bisu])>(?P<html>{BODY})</(?P=tag)>"
    rf"|<mark(?: style=\"background:(?P<pen>{'|'.join(css for _, css, *_ in PENS.values())})\")?>(?P<mark>{BODY})</mark>"
    rf"|<span style=\"color:(?P<ink>{'|'.join(css for _, css, *_ in INKS.values())})\">(?P<span>{BODY})</span>"
    r"|(?<!`)(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`)")  # code in backticks is left alone
SIGNS = {"•": "-", "☐": "- [ ]", "☑": "- [x]"}
MARKS = {"b": "**", "s": "~~", "i": "*"}


def merge(runs):
    return [("".join(t for t, _ in g), f) for f, g in groupby((r for r in runs if r[0]), lambda r: r[1])]


def with_flag(flags, flag, on=True):
    """A colour replaces the one before it; every other flag adds up."""
    drop = next((set(group) for group in COLORS.values() if flag in group), {flag})
    return "".join(sorted(set(flags) - drop | ({flag} if on else set())))


def parse_inline(md, flags="", nested=False):
    runs, pos = [], 0
    for m in INLINE.finditer(md):
        runs.append((md[pos:m.start()], flags))
        pos = m.end()
        if m["slashes"]:  # at the end of a marked piece, a closing mark follows, so they come in pairs
            runs.append((m[0][:len(m[0]) // 2] if nested and pos == len(md) else m[0], flags))
        elif m["escaped"]:
            runs.append((m["escaped"], flags))
        elif m["ticks"]:
            runs.append((m[0], flags))
        else:
            if m["mark"]:
                flag, body = next((k for k, p in PENS.items() if p[1] == m["pen"]), "y"), m["mark"]
            elif m["span"]:
                flag, body = next(k for k, p in INKS.items() if p[1] == m["ink"]), m["span"]
            else:
                flag, body = next(x for x in (("b", m["b"]), ("i", m["i"]), ("s", m["s"]), (m["tag"], m["html"])) if x[1])
            runs += parse_inline(body, with_flag(flags, flag), True)
    return runs + [(md[pos:], flags)]


def opens_fence(style, runs):
    return not style and bool(runs) and not runs[0][1] and runs[0][0].lstrip().startswith("```")


@lru_cache(10000)
def parse_line(md, unit=2):
    """One Markdown line -> (style, runs). unit: how many spaces make one list level."""
    if RULE.fullmatch(md):
        return "", [(md, "")]
    prefix, style, whole = "", "", md
    if m := MD_LIST.match(md):
        level = m[1].count("\t") + m[1].count(" ") // unit
        prefix = "\t" * level + (m[3] or {None: "•", " ": "☐"}.get(m[2], "☑")) + "\t"
        md = md[m.end():]
    if m := re.match(r"(#{1,3}) ", md):
        style, md = f"h{len(m[1])}", md[m.end():]
    elif m := re.fullmatch(r"<small>(.*)</small>", md):
        style, md = "small", m[1]
    md = re.sub(rf"^(\s*)\\(?=\\*{MARKER})|^(\s*\d+)\\(?=\\*\. )", r"\1\2", md)
    try:
        runs = parse_inline(md)
    except RecursionError:  # thousands of marks inside each other: show the line as it is
        runs = [(md, "")]
    runs = merge([(prefix, "")] + runs)
    if opens_fence(style, runs) and not whole.lstrip().startswith("```"):
        return "", [(whole, "")]  # it would turn into the start of a code block, so its backslashes stay visible
    return style, runs


def wrap(runs, order, html, esc):
    if not order:
        text = "".join(t for t, _ in runs)
        return re.sub(r"\\+(?=[*~<`]|$)|[*~<`]", lambda m: m[0] * 2 if m[0][0] == "\\" else "\\" + m[0],
                      text) if esc else text
    out = ""
    for on, group in groupby(runs, lambda r: order[0] in r[1]):
        inner = wrap(list(group), order[1:], html, esc)
        if on and order[0] in PENS:
            css = "" if order[0] == "y" else f' style="background:{PENS[order[0]][1]}"'
            inner = f"<mark{css}>{inner}</mark>"
        elif on and order[0] in INKS:
            inner = f'<span style="color:{INKS[order[0]][1]}">{inner}</span>'
        elif on and (html or order[0] == "u"):
            inner = f"<{order[0]}>{inner}</{order[0]}>"
        elif on:
            inner = MARKS[order[0]] + inner + MARKS[order[0]]
        out += inner
    return out


def format_line(style, runs):
    """Inverse of parse_line. Escapes only when the plain form would read back differently."""
    text = "".join(t for t, _ in runs)
    if not style and not any(f for _, f in runs) and not re.search(r"[\\*~<\t]|^\s*[-+#\[\d]", text):
        return text  # ordinary text, the common case: nothing to encode
    m = LIST.match(text)
    prefix = m[0] if m else ""
    body, skip = [], len(prefix)
    for t, f in runs:
        body.append((t[skip:], f))
        skip = max(0, skip - len(t))
    body = merge(body)
    want = style, merge([(prefix, "")] + body)
    lead = ""
    if m:
        lead = m[1] + SIGNS.get(m[2], m[2]) + " "
    for html, esc in ((False, False), (False, True), (True, True)):
        md = wrap(body, "bsui" + "".join([*PENS, *INKS]), html, esc)
        if esc:
            tail, flags = body[-1] if body else ("", "")
            if not flags and (slashes := len(tail) - len(tail.rstrip("\\"))):
                md = md[:-slashes]  # nothing follows, so these need no doubling
            md = re.sub(rf"^(\s*)(?=\\*{MARKER})|^(\s*\d+)(?=\\*\. )", r"\1\2\\", md)
        if style:
            md = f"<small>{md}</small>" if style == "small" else "#" * int(style[1]) + " " + md
        if parse_line(lead + md) == want:
            break
    return lead + md


format_cached = lru_cache(10000)(format_line)  # runs must be a tuple here


def fenced(lines):
    """Indexes of lines in closed ``` blocks. They stay literal; formatting there is not saved."""
    raw, start = set(), None
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            if start is None:
                start = i
            else:
                raw.update(range(start, i + 1))
                start = None
    return raw


BIN = "Recycle Bin" if WINDOWS else "Trash"


def trash(path):
    """Move a file to the Recycle Bin or Trash, so it can be restored."""
    if WINDOWS:
        import ctypes
        from ctypes import wintypes

        class Operation(ctypes.Structure):
            _fields_ = [("window", wintypes.HWND), ("action", wintypes.UINT), ("source", ctypes.c_void_p),
                        ("target", ctypes.c_void_p), ("flags", ctypes.c_ushort), ("aborted", wintypes.BOOL),
                        ("names", ctypes.c_void_p), ("title", ctypes.c_void_p)]
        source = ctypes.create_unicode_buffer(path + "\0")  # the list of files ends with two nulls
        # Undoable, no extra dialogs, but still warn if this drive has no Recycle Bin.
        job = Operation(None, 3, ctypes.addressof(source), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000)
        status = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(job))
        if status:
            raise OSError(f"Windows error {status}")
        return
    import shutil
    from urllib.parse import quote
    base = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "Trash")
    for folder in ("files", "info"):
        os.makedirs(os.path.join(base, folder), mode=0o700, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(path))
    n = 1
    while True:
        name = f"{stem}{f' {n}' if n > 1 else ''}{ext}"
        info = os.path.join(base, "info", name + ".trashinfo")
        target = os.path.join(base, "files", name)
        if not os.path.lexists(target):
            try:
                with open(info, "x", encoding="utf-8") as f:
                    f.write(f"[Trash Info]\nPath={quote(path)}\nDeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
                break
            except FileExistsError:
                pass
        n += 1
    try:
        shutil.move(path, target)
    except OSError:
        os.remove(info)
        raise


# ---------- Link previews. Nothing here runs, or is even imported, until a link is clicked. ----------

def fetch_page(url):
    """(title, summary, image bytes or None) for a web address. Runs in a thread, so it must not raise."""
    import urllib.parse
    import urllib.request
    from html.parser import HTMLParser

    def get(address, accept, limit):
        address = urllib.parse.quote(address, safe="%/:=&?~#+!$,;'@()*[]")
        if not address.lower().startswith(("http://", "https://")):
            raise ValueError("not a web address")
        request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0", "Accept": accept})
        with urllib.request.build_opener(NoFtp).open(request, timeout=10) as reply:
            return reply.read(limit), reply.headers, reply.geturl()

    class NoFtp(urllib.request.FTPHandler):
        def ftp_open(self, req):
            raise ValueError("not a web address")

    class Head(HTMLParser):
        title, meta, inside = "", {}, False

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            self.inside = tag == "title" and not self.title
            if tag == "meta" and attrs.get("content"):
                self.meta.setdefault((attrs.get("property") or attrs.get("name") or "").lower(), attrs["content"])

        def handle_endtag(self, tag):
            self.inside = False

        def handle_data(self, data):
            if self.inside:
                self.title += data

    pictures = "image/png,image/jpeg,image/gif"
    try:
        data, headers, final = get(url, "text/html," + pictures, 8_000_000)
        kind = headers.get_content_type()
        if kind.startswith("image/"):
            return urllib.parse.unquote(final.split("?")[0].rsplit("/", 1)[-1]), "", data
        if "html" not in kind:
            return final, f"No preview for this kind of file ({kind}).", None
        head = Head()
        head.meta = {}
        head.feed(data.decode(headers.get_content_charset() or "utf-8", "replace"))
        first = lambda *names: next((head.meta[n] for n in names if n in head.meta), "")
        image = first("og:image", "og:image:url", "twitter:image")
        if image:
            try:
                image = get(urllib.parse.urljoin(final, image), pictures, 8_000_000)[0]
            except Exception:
                image = None  # the title and summary are still useful
        clean = lambda text: " ".join(text.split())
        return (clean(first("og:title") or head.title) or final,
                clean(first("og:description", "description", "twitter:description"))[:400], image or None)
    except Exception as err:
        return url, f"No preview: {str(err).strip('<>')}", None


def fit(width, height, box):
    scale = min(box[0] / width, box[1] / height, 2)
    return max(1, round(width * scale)), max(1, round(height * scale))


def scale_on_windows(data, box):
    """Image bytes -> PPM bytes that fit the box, using GDI+. Tk itself cannot read JPEG or scale smoothly."""
    import ctypes
    gdi, void = ctypes.windll.gdiplus, ctypes.c_void_p

    def check(status):
        if status:
            raise ValueError(f"GDI+ error {status}")

    class Startup(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("callback", void), ("a", ctypes.c_int), ("b", ctypes.c_int)]

    make_stream = ctypes.windll.shlwapi.SHCreateMemStream
    make_stream.restype = void
    token, image, bitmap, canvas = ctypes.c_size_t(), void(), void(), void()
    w, h = ctypes.c_uint(), ctypes.c_uint()
    check(gdi.GdiplusStartup(ctypes.byref(token), ctypes.byref(Startup(1)), None))
    stream = void(make_stream(data, len(data)))
    try:
        check(gdi.GdipLoadImageFromStream(stream, ctypes.byref(image)))
        gdi.GdipGetImageWidth(image, ctypes.byref(w))
        gdi.GdipGetImageHeight(image, ctypes.byref(h))
        check_size(w.value, h.value)
        width, height = fit(w.value, h.value, box)
        width = max(4, width // 4 * 4)  # rows must be a multiple of four bytes
        pixels = ctypes.create_string_buffer(width * 3 * height)
        check(gdi.GdipCreateBitmapFromScan0(width, height, width * 3, 0x21808, pixels, ctypes.byref(bitmap)))
        check(gdi.GdipGetImageGraphicsContext(bitmap, ctypes.byref(canvas)))
        gdi.GdipGraphicsClear(canvas, ctypes.c_uint(0xFF000000 | int(C.paper[1:], 16)))
        gdi.GdipSetInterpolationMode(canvas, 7)
        gdi.GdipSetPixelOffsetMode(canvas, 2)
        check(gdi.GdipDrawImageRectI(canvas, image, 0, 0, width, height))
        gdi.GdipFlush(canvas, 1)
        rgb = bytearray(pixels.raw)
        rgb[0::3], rgb[2::3] = rgb[2::3], rgb[0::3]
        return b"P6 %d %d 255\n" % (width, height) + rgb
    finally:
        if canvas:
            gdi.GdipDeleteGraphics(canvas)
        for item in (bitmap, image):
            if item:
                gdi.GdipDisposeImage(item)
        if stream:
            methods = ctypes.cast(stream, ctypes.POINTER(ctypes.POINTER(void)))[0]
            ctypes.WINFUNCTYPE(ctypes.c_ulong, void)(methods[2])(stream)
        gdi.GdiplusShutdown(token)


def check_size(width, height):
    if width * height > 25_000_000:
        raise ValueError("picture too large")


def picture(root, data, box):
    """A Tk image that fits the box, or None if this system cannot read it."""
    try:
        if WINDOWS:
            return tk.PhotoImage(master=root, data=scale_on_windows(data, box))
        try:
            import io
            from PIL import Image
        except ImportError:  # without Pillow: PNG only, in whole-number steps
            if data[:8] != b"\x89PNG\r\n\x1a\n":
                return None  # other formats can hide their real size
            check_size(int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big"))
            image = tk.PhotoImage(master=root, data=data)
            step = -(-max(image.width() / box[0], image.height() / box[1]) // 1)
            return image.subsample(int(max(1, step)))
        image = Image.open(io.BytesIO(data))
        check_size(*image.size)
        out = io.BytesIO()
        image.convert("RGBA").resize(fit(*image.size, box)).save(out, "PNG")
        return tk.PhotoImage(master=root, data=out.getvalue())
    except Exception:
        return None  # a broken or unusual picture must not break the preview


# ---------- Editor ----------

MANY = -1
SIZES = {"small": .82, "": 1, "h3": 1.2, "h2": 1.5, "h1": 2}
# Each colour must be unique within its theme: switching replaces colours by value.
THEMES = {
    False: dict(ink="#1f2328", paper="#ffffff", dim="#626a73", bar="#f3f4f6", on="#dbe6f5", sash="#d5d9df",
                select="#c5dbf7", idle="#e3e8ee", link="#1a5bcc", found="#ffe99c", here="#ffb454"),
    True: dict(ink="#e6e7ea", paper="#1e1f22", dim="#9da1a8", bar="#2a2b2f", on="#38455c", sash="#3c3e44",
               select="#2f4a6b", idle="#343c45", link="#8ab8ff", found="#6b5a10", here="#a8620f")}
for theme, column in ((False, 2), (True, 3)):
    THEMES[theme].update({flag: look[column] for group in COLORS.values() for flag, look in group.items()})
C = SimpleNamespace(dark=False, **THEMES[False])  # the colours in use


def use_theme(dark):
    C.__dict__.update(THEMES[dark], dark=dark)


def system_dark():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return not winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
    except (ImportError, OSError):
        return False


def menu_look():
    return dict(bg=C.bar, fg=C.ink, activebackground=C.on, activeforeground=C.ink)

# Some Tk builds report "." where others report "period".
SYMBOLS = {".": "period", ",": "comma", "/": "slash", ">": "greater", "<": "less", "=": "equal", "+": "plus", "-": "minus"}
CTRL, SHIFT, ALT = 4, 1, 0x20000 if WINDOWS else 8


class Jot:
    def __init__(self, root, path=None):
        self.root = root
        try:
            with open(CONFIG, encoding="utf-8") as f:
                self.cfg = dict(json.load(f))
        except (OSError, ValueError, TypeError):
            self.cfg = {}
        dark = self.cfg.get("dark")  # None: never chosen, so follow the system
        use_theme(system_dark() if dark is None else bool(dark))
        self.zoom = self.cfg.get("zoom", 100)
        self.fonts, self.pending, self.clip, self.timer = {}, None, None, None
        self.path, self.tabs, self.left, self.modal = None, [], {}, False  # left: undo and cursor of hidden tabs
        self.family = self.cfg.get("font") or (
            "Segoe UI" if WINDOWS else font.nametofont("TkDefaultFont").actual("family"))
        self.size = self.cfg.get("size", 11)
        self.only, self.last, self.at, self.quiet_edit = None, None, "1.0", False  # see "undo" below
        self.problem = self.warned = self.search_window = self.versions_window = None
        self.closed, self.boxes, self.loading, self.page, self.photo, self.drawing = [], {}, None, None, None, None
        self.wide = int(root.tk.call("string", "length", "😀")) - 1  # Tk 8.6 counts an emoji as two columns

        # key, toolbar label, description, action
        self.commands = [
            ("b", "B", "Bold", lambda: self.toggle("b")),
            ("i", "I", "Italic", lambda: self.toggle("i")),
            ("u", "U", "Underline", lambda: self.toggle("u")),
            ("shift+x", "S", "Strikethrough", lambda: self.toggle("s")),
            ("h", "ab", "Highlight", lambda: self.paint("h")),
            ("shift+h", "A", "Text color", lambda: self.paint("shift+h")),
            ("1", "H1", "Title", lambda: self.set_size("h1")),
            ("2", "H2", "Heading", lambda: self.set_size("h2")),
            ("3", "H3", "Subheading", lambda: self.set_size("h3")),
            ("greater", "", "Bigger line", lambda: self.step_size(1)),
            ("less", "", "Smaller line", lambda: self.step_size(-1)),
            ("period", "•", "Bullet list", lambda: self.toggle_list("•")),
            ("slash", "1.", "Numbered list", lambda: self.toggle_list("1.")),
            ("l", "☐", "Checklist", lambda: self.toggle_list("☐")),
            ("return", "", "Tick or untick", self.tick),
            ("z", "", "Undo", self.undo),
            ("y", "", "Redo", self.redo),
            ("x", "", "Cut", self.cut),
            ("c", "", "Copy", self.copy),
            ("v", "", "Paste", self.paste),
            ("a", "", "Select all", self.select_all),
            ("f", "", "Find", self.open_find),
            ("n", "", "New tab", self.new),
            ("o", "", "Open", self.open_dialog),
            ("s", "", "Save", self.save_now),
            ("w", "", "Close tab", self.close_tab),
            ("shift+t", "", "Reopen closed tab", self.reopen_tab),
            ("k", "", "Preview link", self.preview_at_cursor),
            ("tab", "", "Next tab", lambda: self.next_tab(1)),
            ("iso_left_tab", "", "Previous tab", lambda: self.next_tab(-1)),
            ("shift+s", "", "Save as", self.save_as),
            ("t", "Pin", "Keep on top", self.pin),
            ("d", "", "Dark mode", self.toggle_dark),
            ("r", "", "Replace", self.open_replace),
            ("shift+f", "", "Search all notes", self.open_search),
            ("plus", "", "Zoom in", lambda: self.set_zoom(self.zoom + 10)),
            ("minus", "", "Zoom out", lambda: self.set_zoom(self.zoom - 10)),
            ("0", "", "Reset zoom", lambda: self.set_zoom(100)),
        ]
        self.pen, self.pen_button = {"h": "y", "shift+h": "R"}, {}
        self.keys = {k: f for k, _, _, f in self.commands}
        self.keys.update({
            "backspace": lambda: self.delete_word(-1), "delete": lambda: self.delete_word(1),
            "shift+z": self.redo, "kp_enter": self.tick, "equal": self.keys["plus"], "kp_add": self.keys["plus"],
            "kp_subtract": self.keys["minus"], "kp_0": self.keys["0"]})

        self.auto_update = tk.BooleanVar(root, bool(self.cfg.get("updates", True)))
        self.offer, self.checking, self.newest = None, False, VERSION  # newest: also counts an update waiting for a restart
        # Not a native menu bar: Windows would keep that white in dark mode.
        self.menubar = tk.Frame(root, bg=C.bar)
        self.menubar.pack(side="top", fill="x")
        for name, keys in (("File", "n o - s shift+s - versions rename delete - w shift+t - exit"), ("Edit", "z y - x c v - a - f r shift+f"),
                           ("Format", "b i u shift+x - h h* shift+h shift+h* - 1 2 3 greater less - period slash l return"),
                           ("View", "plus minus 0 - d font - tab iso_left_tab - k t"), ("Help", "f1 connect - update auto - about")):
            top = tk.Menubutton(self.menubar, text=name, underline=0 if name != "Format" else 1, bg=C.bar, fg=C.ink,
                                activebackground=C.on, activeforeground=C.ink, relief="flat", bd=0,
                                highlightthickness=0, padx="6p", pady="3p")
            top.config(menu=self.command_menu(top, keys))
            top.pack(side="left")
        root.configure(bg=C.bar)
        root.minsize(260, 160)
        bar = tk.Frame(root, bg=C.bar)
        bar.pack(side="bottom", fill="x")
        self.status = tk.Label(bar, bg=C.bar, fg=C.dim, anchor="e")
        for key, label, desc, action in self.commands:
            if label:
                b = tk.Button(bar, text=label, command=lambda a=action: self.run(a), bg=C.bar, fg=C.ink,
                              activebackground=C.paper, activeforeground=C.ink, relief="flat", bd=0, highlightthickness=0,
                              padx="4p", pady="3p", takefocus=0)
                b.pack(side="left")
                b.bind("<Enter>", lambda e, d=desc, k=key: self.say(f"{d}  {self.key_name(k)}"))
                b.bind("<Leave>", lambda e: self.say())
                if key == "t":
                    self.pin_button = b
                elif key in COLORS:
                    self.pen_button[key] = b
                    self.show_pen(key)
                    more = tk.Menubutton(bar, text="▾", bg=C.bar, fg=C.ink, activebackground=C.paper, activeforeground=C.ink, relief="flat", bd=0,
                                         highlightthickness=0, padx="3p", pady="3p", direction="above")
                    more.config(menu=self.pen_menu(more, key))
                    more.pack(side="left")
                    more.bind("<Enter>", lambda e, d=desc: self.say(d + ": pick a color"), add=True)
                    more.bind("<Leave>", lambda e: self.say(), add=True)
        self.status.pack(side="right", fill="x", expand=True, padx="6p")
        self.bar, self.findbar, self.query = bar, tk.Frame(root, bg=C.bar), tk.StringVar(root)
        self.new_text, self.replacebar = tk.StringVar(root), tk.Frame(self.findbar, bg=C.bar)
        findrow = tk.Frame(self.findbar, bg=C.bar)
        findrow.pack(side="top", fill="x")

        def row(parent, label, variable, buttons):
            tk.Label(parent, text=label, bg=C.bar, fg=C.ink, padx="6p", width=7, anchor="w").pack(side="left")
            for text, action in buttons:
                tk.Button(parent, text=text, command=action, bg=C.bar, fg=C.ink, activebackground=C.paper,
                          activeforeground=C.ink, relief="flat", bd=0, highlightthickness=0, padx="6p",
                          takefocus=0).pack(side="right")
            entry = tk.Entry(parent, textvariable=variable, bg=C.paper, fg=C.ink, insertbackground=C.ink,
                             selectbackground=C.select, selectforeground=C.ink, relief="flat", width=10)
            entry.pack(side="left", fill="x", expand=True, pady="4p")
            return entry
        self.entry = row(findrow, "Find", self.query, (
            ("×", self.close_find), ("↓", lambda: self.find(1)), ("↑", lambda: self.find(-1))))
        self.new_entry = row(self.replacebar, "Replace", self.new_text, (
            ("All", lambda: self.run(self.replace_all)), ("Replace", lambda: self.run(self.replace_one))))
        self.found = tk.Label(findrow, bg=C.bar, fg=C.dim, padx="6p")
        self.found.pack(side="right", before=self.entry)
        self.new_entry.bind("<Return>", lambda e: self.run(self.replace_one))
        self.new_entry.bind("<Escape>", lambda e: self.close_find())
        self.query.trace_add("write", lambda *_: self.find(0))
        for event, action in (("<Return>", lambda: self.find(1)), ("<Shift-Return>", lambda: self.find(-1)),
                              ("<F3>", lambda: self.find(1)), ("<Shift-F3>", lambda: self.find(-1)),
                              ("<Escape>", self.close_find), ("<Control-BackSpace>", self.delete_query_word),
                              ("<Control-f>", self.open_find), ("<Control-r>", self.open_replace),
                              ("<Control-a>", lambda: self.entry.select_range(0, "end"))):
            self.entry.bind(event, lambda e, a=action: (a(), "break")[1])
        self.tabbar = tk.Frame(root, bg=C.bar)
        self.tabbar.pack(side="top", fill="x")
        self.tab_menu = tk.Menu(root, tearoff=False, **menu_look())
        self.tabbar.bind("<Configure>", lambda e: self.draw_tabs())
        self.panes = tk.PanedWindow(root, orient="vertical", bg=C.sash, bd=0, sashwidth=6, sashrelief="flat")
        body = tk.Frame(self.panes, bg=C.paper)
        self.panes.add(body, stretch="always", minsize=60)
        self.build_preview()
        scroll = tk.Scrollbar(body)
        scroll.pack(side="right", fill="y")
        self.w = w = tk.Text(body, wrap="word", bg=C.paper, fg=C.ink, insertbackground=C.ink, bd=0,
                             highlightthickness=0, padx="14p", pady="10p", insertwidth=2, width=1, height=1,
                             selectbackground=C.select, selectforeground=C.ink, inactiveselectbackground=C.idle,
                             yscrollcommand=scroll.set)
        w.pack(side="left", fill="both", expand=True)
        self.panes.pack(side="top", fill="both", expand=True)
        scroll.config(command=w.yview)
        w.tag_configure("done", foreground=C.dim, overstrike=True)
        w.tag_configure("link", foreground=C.link, underline=True)
        w.tag_bind("link", "<Enter>", lambda e: (w.config(cursor="hand2"), self.say("Click: preview   Ctrl+click: open")))
        w.tag_bind("link", "<Leave>", lambda e: (w.config(cursor="xterm"), self.say()))
        w.tag_bind("link", "<ButtonRelease-1>", self.on_link)
        w.tag_configure("found", background=C.found, foreground=C.ink)
        w.tag_configure("here", background=C.here, foreground=C.ink)
        self.set_zoom(self.zoom)
        if not self.font("", "").measure("☐"):
            print("Jot: this Python's Tk has no modern font support, so text looks rough and checkboxes are "
                  "invisible. On Ubuntu/Debian: sudo apt install python3-tk, then use /usr/bin/python3.", file=sys.stderr)

        w.bind("<Key>", self.on_key)
        w.bind("<Button-1>", self.on_click)
        w.bind("<<Modified>>", self.on_modified)
        context = self.command_menu(w, "x c v - b i u h* shift+h* - k - a f")
        w.bind("<Button-3>", lambda e: self.on_right_click(e, context))
        for virtual, action in (("<<Copy>>", self.copy), ("<<Cut>>", self.cut), ("<<Paste>>", self.paste)):
            w.bind(virtual, lambda e, a=action: self.run(a))
        w.bind("<Control-MouseWheel>", lambda e: self.set_zoom(self.zoom + (10 if e.delta > 0 else -10)))
        w.bind("<Control-Button-4>", lambda e: self.set_zoom(self.zoom + 10))
        w.bind("<Control-Button-5>", lambda e: self.set_zoom(self.zoom - 10))
        w.bind("<FocusIn>", self.on_focus)
        root.protocol("WM_DELETE_WINDOW", self.close)

        root.bind("<Map>", lambda e: e.widget is root and self.theme_window(root))
        self.restore_geometry()
        self.pin(self.cfg.get("pin", False))
        older = DEFAULT_NOTE[:-4] + ".md"  # the default name before .jot existed
        default = older if os.path.exists(older) and not os.path.exists(DEFAULT_NOTE) else DEFAULT_NOTE
        for p in self.cfg.get("tabs") or []:
            if isinstance(p, str) and os.path.exists(p) and p not in self.tabs:
                self.tabs.append(p)  # read from disk only when clicked
        if not any(self.show_tab(p) for p in (path, self.cfg.get("file"), default) if p):
            sys.exit(1)
        w.focus_set()

    # ----- appearance

    def say(self, text=None):
        self.status.config(text=text or self.problem or f"{self.zoom}%")

    def command_menu(self, parent, keys):
        about = {key: (desc, action) for key, _, desc, action in self.commands}
        menu = tk.Menu(parent, tearoff=False, **menu_look())
        for key in keys.split():
            if key == "-":
                menu.add_separator()
            elif key == "exit":
                menu.add_command(label="Exit", command=self.close)
            elif key[-1] == "*":
                menu.add_cascade(label="Text colors" if key == "shift+h*" else "Highlight colors",
                                 menu=self.pen_menu(menu, key[:-1]))
            elif key == "versions":
                menu.add_command(label="Older versions...", command=self.open_versions)
            elif key == "rename":
                menu.add_command(label="Rename...", accelerator="F2", command=self.rename)
            elif key == "delete":
                menu.add_command(label="Delete note...", command=self.delete_note)
            elif key == "font":
                menu.add_command(label="Font...", command=self.choose_font)
            elif key == "connect":
                menu.add_command(label="Connect an AI app...", command=self.open_connect)
            elif key == "update":
                menu.add_command(label="Check for updates", command=lambda: self.check_updates(asked=True))
            elif key == "auto":
                menu.add_checkbutton(label="Tell me about new versions", variable=self.auto_update,
                                     command=self.remember, selectcolor=C.ink)
            elif key == "about":
                menu.add_command(label=f"Jot {VERSION}", state="disabled")
            elif key == "f1":
                menu.add_command(label="Shortcuts", accelerator="F1", command=self.help)
            else:
                desc, action = about[key]
                dots = "..." if key in ("o", "shift+s") else ""
                menu.add_command(label=desc + dots, accelerator=self.key_name(key),
                                 command=lambda a=action: self.run(a))
        return menu

    def pen_menu(self, parent, kind):
        menu = tk.Menu(parent, tearoff=False, **menu_look())
        for flag, (name, *_) in COLORS[kind].items():
            color = getattr(C, flag)
            look = {"background": color, "foreground": C.ink} if kind == "h" else {"foreground": color}
            menu.add_command(label=name, command=lambda f=flag: self.run(lambda: self.paint(kind, f, True)), **look)
        menu.add_command(label="No highlight" if kind == "h" else "Normal color",
                         command=lambda: self.run(lambda: self.paint(kind, on=False)))
        return menu

    def show_pen(self, kind):
        self.pen_button[kind].config(**{"bg" if kind == "h" else "fg": getattr(C, self.pen[kind])})

    def toggle_dark(self):
        old = dict(vars(C))
        use_theme(not C.dark)
        self.cfg["dark"] = C.dark
        swap = {old[k]: v for k, v in vars(C).items() if k != "dark"}

        def recolor(widget):
            for option in widget.keys():
                if (color := str(widget.cget(option))) in swap:
                    widget.config({option: swap[color]})
            if isinstance(widget, tk.Menu):
                for i in range((widget.index("end") or 0) + 1):
                    for option in ("background", "foreground"):
                        if widget.type(i) not in ("separator", "tearoff") and (
                                color := str(widget.entrycget(i, option))) in swap:
                            widget.entryconfig(i, {option: swap[color]})
            for child in widget.winfo_children():
                recolor(child)
        recolor(self.root)
        for tag in self.w.tag_names():
            for option in ("background", "foreground"):
                if (color := str(self.w.tag_cget(tag, option))) in swap:
                    self.w.tag_config(tag, {option: swap[color]})
        for window in (self.root, *self.root.winfo_children()):
            if window.winfo_class() in ("Jot", "Tk", "Toplevel"):
                self.theme_window(window)
        self.redraw()
        self.remember()

    def theme_window(self, window):
        """Windows draws the title bar and scrollbars itself, so ask it to match."""
        if not WINDOWS:
            return
        import ctypes
        from ctypes import wintypes
        window.update_idletasks()
        frame = wintypes.HWND(int(window.wm_frame(), 16))
        dark = ctypes.c_int(C.dark)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(frame, 20, ctypes.byref(dark), 4)

        def scrollbars(widget):
            if isinstance(widget, tk.Scrollbar):
                ctypes.windll.uxtheme.SetWindowTheme(wintypes.HWND(widget.winfo_id()),
                                                     "DarkMode_Explorer" if C.dark else "Explorer", None)
            for child in widget.winfo_children():
                scrollbars(child)
        scrollbars(window)

    def choose_font(self):
        """The system's own font window. It sets the font of the whole app, not of one note."""
        call = self.root.tk.call
        call("tk", "fontchooser", "configure", "-parent", self.root, "-font", (self.family, self.size),
             "-command", self.root.register(self.set_font))
        call("tk", "fontchooser", "show")

    def set_font(self, chosen):
        call = self.root.tk.call
        self.family = str(call("font", "actual", chosen, "-family"))
        self.size = max(6, min(40, abs(int(call("font", "actual", chosen, "-size")))))
        self.set_zoom(self.zoom)
        self.remember()

    @staticmethod
    def key_name(key):
        names = {"greater": "Shift+>", "less": "Shift+<", "period": ".", "slash": "/", "return": "Enter",
                 "plus": "+", "minus": "-", "iso_left_tab": "Shift+Tab"}
        return "Ctrl+" + names.get(key, key.title())

    def restore_geometry(self):
        m = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", str(self.cfg.get("geometry")))
        if not m:
            return self.root.geometry("520x600")
        width, height, x, y = map(int, m.groups())
        r = self.root
        left, top = r.winfo_vrootx(), r.winfo_vrooty()
        right = left + (r.winfo_vrootwidth() or r.winfo_screenwidth())
        bottom = top + (r.winfo_vrootheight() or r.winfo_screenheight())
        visible = left - width + 80 < x < right - 80 and top - 10 <= y < bottom - 80
        r.geometry(f"{width}x{height}" + (f"+{x}+{y}" if visible else ""))

    def set_zoom(self, zoom):
        self.zoom = max(50, min(400, int(zoom)))
        for (style, _), f in self.fonts.items():
            f.config(family=self.family, size=self.points(style))
        base = self.font("", "")
        step = base.measure("0") * 3
        self.w.config(font=base, tabs=(step,), spacing3=round(base.metrics("linespace") * .2))
        for level in range(1, 12):
            self.w.tag_configure(f"L{level}", lmargin2=step * level)
        self.say()
        return "break"

    def points(self, style):
        return max(4, round(self.size * SIZES[style] * self.zoom / 100))

    def font(self, style, flags):
        key = style, "".join(c for c in flags if c in "bi")
        if key not in self.fonts:
            self.fonts[key] = font.Font(self.root, family=self.family, size=self.points(style),
                                        weight="bold" if "b" in flags or style[:1] == "h" else "normal",
                                        slant="italic" if "i" in flags else "roman")
        return self.fonts[key]

    def tag(self, style, flags):
        """Every character carries at most one run tag, which holds its whole look."""
        name = f"r:{style}:{flags}"
        if name not in self.w.tag_names():
            self.w.tag_configure(name, font=self.font(style, flags), underline="u" in flags, overstrike="s" in flags,
                                 background=next((getattr(C, f) for f in flags if f in PENS), ""),
                                 foreground=next((getattr(C, f) for f in flags if f in INKS), ""))
            for over in ("link", "found", "here", "sel"):
                self.w.tag_raise(over)
        return name

    # ----- reading and styling the text

    @staticmethod
    def look(tags):
        return next((tuple(t.split(":")[1:]) for t in tags if t.startswith("r:")), ("", ""))

    def runs(self, start, end):
        """[(index, text, (style, flags))] between two indexes."""
        out, active = [], set(self.w.tag_names(start))
        for kind, value, index in self.w.dump(start, end, text=True, tag=True):
            if kind == "tagon":
                active.add(value)
            elif kind == "tagoff":
                active.discard(value)
            else:
                out.append((index, value, self.look(active)))
        return out

    def restyle(self, start, end, change):
        start, end = self.w.index(start), self.w.index(end)
        runs = self.runs(start, end) if self.w.compare(start, "<", end) else []
        for (a, _, look), b in zip(runs, [r[0] for r in runs[1:]] + [end]):
            if change(*look) != look:
                self.w.tag_remove(self.tag(*look), a, b)
                self.w.tag_add(self.tag(*change(*look)), a, b)

    def line(self, n):
        return self.w.get(f"{n}.0", f"{n}.end")

    def cursor(self):
        return tuple(map(int, self.w.index("insert").split(".")))

    def selected(self):
        return bool(self.w.tag_ranges("sel"))

    def lines(self):
        """Line numbers the selection touches, or the cursor line."""
        if not self.selected():
            return [self.cursor()[0]]
        first = int(self.w.index("sel.first").split(".")[0])
        last, col = map(int, self.w.index("sel.last").split("."))
        return list(range(first, last + (col > 0 or last == first)))

    def spans(self):
        """The selected text line by line, without list markers and line breaks."""
        first, last = (tuple(map(int, self.w.index(i).split("."))) for i in ("sel.first", "sel.last"))
        out = []
        for n in self.lines():
            a = max(first, (n, self.prefix(n)))
            b = min(last, tuple(map(int, self.w.index(f"{n}.end").split("."))))
            if a < b:
                out.append((f"{a[0]}.{a[1]}", f"{b[0]}.{b[1]}"))
        return out

    def prefix(self, n):
        m = LIST.match(self.line(n))
        return len(m[0]) if m else 0

    def current(self):
        """(style, flags) the next typed character gets."""
        if self.pending and self.pending[0] == self.w.index("insert"):
            return self.pending[1]
        n, col = self.cursor()
        style = self.look(self.w.tag_names(f"{n}.0"))[0]
        return style, self.look(self.w.tag_names("insert-1c" if col > self.prefix(n) else "insert"))[1]

    def fix(self, n=None, renumber=True):
        """Bring one line back in order: one size, hanging indent, done colour, list numbers."""
        n = n or self.cursor()[0]
        a, b = f"{n}.0", f"{n + 1}.0"
        style = self.look(self.w.tag_names(a))[0]
        self.restyle(a, b, lambda s, f: (style, f))
        # A highlighted line break would paint across the whole window, and markers are not saved with flags.
        for x, y in ((a, f"{n}.{self.prefix(n)}"), (f"{n}.end", b)):
            self.restyle(x, y, lambda s, f: (s, ""))
        for t in self.w.tag_names():
            if t in ("done", "link") or t[0] == "L":
                self.w.tag_remove(t, a, b)
        if m := LIST.match(self.line(n)):
            self.w.tag_add(f"L{min(11, len(m[1]) + 1)}", a, b)
            if m[2] == "☑":
                self.w.tag_add("done", f"{a}+{len(m[0])}c", f"{n}.end")
            if renumber:
                self.renumber(n)
        self.mark_links(n, self.line(n))

    def fix_all(self, lines):
        """fix() for many lines, going through each list only once."""
        for n in lines:
            self.fix(n, renumber=False)
        done = 0
        for n in lines:
            if n > done and LIST.match(self.line(n)):
                done = self.renumber(n)

    def columns(self, line):
        """A function from a position in a Python string to its column in the text box."""
        if not self.wide or max(line, default="") <= chr(0xFFFF):
            return lambda i: i
        table = [0]
        for c in line:
            table.append(table[-1] + (1 + self.wide if c > chr(0xFFFF) else 1))
        return table.__getitem__

    def snap(self, index):
        """Tk 8.6 can put the cursor inside an emoji, where typing would break it: step out."""
        n, col = map(int, self.w.index(index).split("."))
        line = self.line(n)
        column = self.columns(line)
        return f"{n}.{max(column(i) for i in range(len(line) + 1) if column(i) <= col)}"

    def mark_links(self, n, line):
        for m in LINK.finditer(line):
            column = self.columns(line)
            self.w.tag_add("link", f"{n}.{column(m.start())}", f"{n}.{column(m.end())}")

    def renumber(self, n):
        """Number the list around line n. Returns the last line of that list."""
        while n > 1 and LIST.match(self.line(n - 1)):
            n -= 1
        counts, first = {}, True
        while m := LIST.match(self.line(n)):
            level = len(m[1])
            counts = {k: v for k, v in counts.items() if k <= level}
            if m[2][-1] == ".":
                number = int(m[2][:-1])
                expected = counts[level] + 1 if level in counts else number if first else 1
                counts[level] = expected
                if number >= 1000 and (first or number != expected):
                    expected = number  # more likely a year than a list number, so do not count on from it
                    del counts[level]
                if number != expected:
                    self.replace_marker(n, m, f"{expected}.")
            else:
                counts.pop(level, None)
            first = False
            n += 1
        return n - 1

    def replace_marker(self, n, m, marker):
        a = f"{n}.{len(m[1])}"
        tags = self.w.tag_names(a)
        # Insert before deleting so a cursor after the marker stays after it.
        self.w.insert(f"{n}.{m.end(2)}", marker, tags)
        self.w.delete(a, f"{n}.{m.end(2)}")

    # ----- editing commands

    def run(self, action):
        """Run a command as its own undo step."""
        if action not in (self.undo, self.redo):  # those two keep the books themselves
            self.snapshot()
            self.at, self.only = self.w.index("insert"), MANY
        action()
        self.last = None
        self.schedule()
        self.w.see("insert")
        return "break"

    def erase(self):
        """Delete the selection. A list marker goes whole or not at all."""
        (a, x), (b, y) = (tuple(map(int, self.w.index(i).split("."))) for i in ("sel.first", "sel.last"))
        if a == b and x < self.prefix(a) and y <= self.prefix(a):
            x, y = 0, self.prefix(a)
        elif 0 < x < self.prefix(a):
            x = self.prefix(a)
        top = None if x or (a > 1 and LIST.match(self.line(a - 1))) else LIST.match(self.line(a))
        if b > a and y < self.prefix(b):
            y = self.prefix(b) if x else 0
        if (a, x) < (b, y):
            self.w.delete(f"{a}.{x}", f"{b}.{y}")
        self.mark(MANY)
        self.w.tag_remove("sel", "1.0", "end")
        self.w.mark_set("insert", f"{a}.{x}")
        now = LIST.match(self.line(a))
        if top and now and b > a and top[1] == now[1] and top[2][-1] == now[2][-1] == ".":
            self.replace_marker(a, now, top[2])  # the list still starts at the number it started with
        self.fix(a)

    def insert(self, text, look=None):
        if self.selected():
            self.erase()
        n, col = self.cursor()
        if col < self.prefix(n) and text != "\n":
            self.w.mark_set("insert", f"{n}.{self.prefix(n)}")
        self.quietly(lambda: self.w.insert("insert", text, self.tag(*(look or self.current()))))
        self.mark(MANY if "\n" in text else self.cursor()[0])
        self.fix(renumber="\n" in text)
        self.schedule()
        self.w.see("insert")

    def plain_note(self):
        if self.plain:
            self.say("Plain text file: Ctrl+Shift+S as .jot to format")
        return self.plain

    def toggle(self, flag, on=None):
        """Switch a flag on the selection, or on what is typed next. on=None flips it."""
        if self.plain_note():
            return
        if self.selected():
            spans = self.spans()
            if on is None:
                on = not all(flag in look[1] for a, b in spans for _, text, look in self.runs(a, b) if text.strip())
            for a, b in spans:
                self.restyle(a, b, lambda s, f: (s, with_flag(f, flag, on)))
        else:
            style, flags = self.current()
            on = flag not in flags if on is None else on
            self.pending = self.w.index("insert"), (style, with_flag(flags, flag, on))

    def paint(self, kind, flag=None, on=None):
        """Highlight or colour the selection, or what is typed next."""
        self.pen[kind] = flag or self.pen[kind]
        self.show_pen(kind)
        self.toggle(self.pen[kind], on)
        self.w.tag_remove("sel", "1.0", "end")  # the selection colour would hide the result

    def set_size(self, size):
        if self.plain_note():
            return
        lines = self.lines()
        if all(self.look(self.w.tag_names(f"{n}.0"))[0] == size for n in lines):
            size = ""
        flags = self.current()[1]
        for n in lines:
            self.restyle(f"{n}.0", f"{n + 1}.0", lambda s, f: (size, f))
        self.pending = self.w.index("insert"), (size, flags)

    def step_size(self, step):
        names = list(SIZES)
        now = names.index(self.current()[0])
        new = max(0, min(len(names) - 1, now + step))
        if new != now:
            self.set_size(names[new])

    def toggle_list(self, marker):
        lines = self.lines()
        lines = [n for n in lines if self.line(n).strip()] or lines
        found = {n: LIST.match(self.line(n)) for n in lines}
        kind = "1" if marker[-1] == "." else "☐☑" if marker == "☐" else marker
        off = all(m and (m[2][-1] == "." if kind == "1" else m[2] in kind) for m in found.values())
        for n, m in found.items():
            style = self.look(self.w.tag_names(f"{n}.0"))[0]
            if off:
                self.w.delete(f"{n}.0", f"{n}.{len(m[0])}")
            elif m:
                self.replace_marker(n, m, marker)
            else:
                indent = len(re.match(r"\t*", self.line(n))[0])
                self.w.insert(f"{n}.{indent}", marker + "\t", self.tag(style, ""))
        self.fix_all(lines)

    def tick(self):
        for n in self.lines():
            if (m := LIST.match(self.line(n))) and m[2] in "☐☑":
                self.replace_marker(n, m, "☑" if m[2] == "☐" else "☐")
                self.fix(n)

    def indent(self, step):
        lines = self.lines()
        if step > 0 and len(lines) == 1 and not self.prefix(lines[0]):
            return self.insert("\t")
        for n in lines:
            if step > 0:
                self.w.insert(f"{n}.0", "\t", self.w.tag_names(f"{n}.0"))
            elif self.line(n)[:1] == "\t":
                self.w.delete(f"{n}.0")
        self.fix_all(lines)

    def newline(self):
        if self.selected():
            self.erase()
        n, col = self.cursor()
        if 0 < col < self.prefix(n):
            col = self.prefix(n)
            self.w.mark_set("insert", f"{n}.{col}")
        m = LIST.match(self.line(n))
        if m and col >= len(m[0]) and not self.line(n)[len(m[0]):].strip():
            # Enter on an empty item steps out of the list.
            return self.indent(-1) if m[1] else self.toggle_list(m[2] if m[2] in "•☐" else "1." if m[2][-1] == "." else "☐")
        style, flags = self.current()
        at_end = self.w.compare("insert", "==", "insert lineend")
        self.insert("\n")
        if at_end and style[:1] == "h":
            style = ""  # a heading is one line; the next one is body text
            self.restyle("insert", f"{n + 2}.0", lambda s, f: ("", f))
        if m and col >= len(m[0]):
            marker = "1." if m[2][-1] == "." else "☐" if m[2] == "☑" else m[2]
            self.w.insert("insert", f"{m[1]}{marker}\t", self.tag(style, ""))
        self.fix(n)
        self.fix(n + 1)
        self.pending = self.w.index("insert"), (style, flags)

    def autoformat(self):
        """Typing "- ", "1. ", "[] " or "# " at the start of a line formats it."""
        n, col = self.cursor()
        m = re.fullmatch(r"\t*(-|\*|\d{1,3}\.|\[ ?\]|#{1,3}) ", self.w.get(f"{n}.0", "insert"))
        if not m or self.plain:
            return
        if sum(line.lstrip().startswith("```") for line in self.w.get("1.0", f"{n}.0").split("\n")) % 2:
            return  # inside a code block
        self.snapshot()
        self.at = self.w.index("insert")
        self.mark(MANY)
        self.w.delete(f"{n}.{m.start(1)}", "insert")
        if m[1][0] == "#":
            self.set_size(f"h{len(m[1])}")
        else:
            self.toggle_list({"-": "•", "*": "•"}.get(m[1], m[1] if m[1][-1] == "." else "☐"))
        self.snapshot()
        self.last = None

    def copy(self):
        if self.selected():
            text = self.w.get("sel.first", "sel.last")
            self.clip = text, [(t, look) for _, t, look in self.runs("sel.first", "sel.last")]
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

    def delete_word(self, step):
        w = self.w
        n, col = self.cursor()
        start = self.prefix(n)
        size = lambda text: self.columns(text)(len(text))
        if self.selected():
            return self.erase()
        elif step < 0:
            if col > start:
                word = re.search(WORD + r"\s*$", w.get(f"{n}.{start}", "insert"))[0]
                w.delete(f"{n}.{col - size(word)}", "insert")
            elif col:
                w.delete(f"{n}.0", "insert")  # the list marker goes as one piece
            elif n > 1:
                w.delete("insert-1c")
        else:
            col = max(col, start)
            rest = w.get(f"{n}.{col}", f"{n}.end")
            if rest:
                w.delete(f"{n}.{col}", f"{n}.{col + size(re.match(WORD + r'\s*', rest)[0])}")
            elif not self.line(n) and w.compare(f"{n}.end", "<", "end-1c"):
                w.delete(f"{n}.0", f"{n + 1}.0")  # an empty line just goes; the next keeps its marker
            elif w.compare(f"{n}.end", "<", "end-1c"):
                w.delete(f"{n}.end", f"{n + 1}.{self.prefix(n + 1)}")  # join the next line, without its marker
        self.fix()

    def delete_query_word(self):
        if self.entry.selection_present():
            return self.entry.delete("sel.first", "sel.last")
        before = str(self.root.tk.call("string", "range", self.query.get(), 0, self.entry.index("insert") - 1))
        rest = re.sub(WORD + r"\s*$", "", before, count=1)
        self.entry.delete(self.columns(rest)(len(rest)), "insert")

    def line_start(self, select):
        """Home on a list line stops after the marker, like Word."""
        n, _ = self.cursor()
        start = self.prefix(n)
        if start and self.w.compare("insert display linestart", "==", f"{n}.0"):
            self.w.tk.call("tk::TextKeySelect" if select else "tk::TextSetCursor", self.w, f"{n}.{start}")
            return "break"

    def cut(self):
        if self.selected():
            self.copy()
            self.erase()

    def paste(self):
        try:
            text = self.root.clipboard_get().replace("\r\n", "\n").replace("\r", "\n")
        except tk.TclError:
            return  # empty clipboard, or an image
        # Our own copy keeps its formatting; anything else comes in as plain text.
        ours = self.clip and self.clip[0] == text and not self.plain
        if self.selected():
            self.erase()
        first, look = self.cursor()[0], self.current()
        for t, l in self.clip[1] if ours else [(text, look)]:
            self.w.insert("insert", t, self.tag(*l))
        self.fix_all(range(first, self.cursor()[0] + 1))

    def select_all(self):
        self.w.tag_add("sel", "1.0", "end-1c")

    # ----- links

    def build_preview(self):
        self.preview = p = tk.Frame(self.panes, bg=C.paper)
        p.pack_propagate(False)  # the divider sets the size, not the picture
        head = tk.Frame(p, bg=C.paper)
        head.pack(side="top", fill="x")
        for text, action in (("×", self.close_preview), ("Open in browser", lambda: self.browse(self.url))):
            tk.Button(head, text=text, command=action, bg=C.paper, fg=C.ink, activebackground=C.bar, activeforeground=C.ink, relief="flat", bd=0,
                      highlightthickness=0, padx="6p", pady="3p", takefocus=0).pack(side="right")
        bold = font.nametofont("TkDefaultFont").copy()
        bold.config(weight="bold")
        self.title_font = bold
        self.page_title = tk.Label(head, bg=C.paper, fg=C.ink, font=bold, anchor="w", padx="8p")
        self.page_title.pack(side="left", fill="x", expand=True)
        self.page_text = tk.Label(p, bg=C.paper, fg=C.dim, anchor="w", justify="left", padx="8p")
        self.page_text.pack(side="top", fill="x")
        self.page_image = tk.Label(p, bg=C.paper, bd=0)
        self.page_image.pack(side="top", fill="both", expand=True, padx="8p", pady="6p")
        p.bind("<Configure>", lambda e: self.page_text.config(wraplength=max(50, e.width - 30)))
        self.page_image.bind("<Configure>", lambda e: self.redraw_soon())

    def link_at(self, index):
        span = self.w.tag_prevrange("link", f"{index}+1c")
        if span and self.w.compare(index, "<=", span[1]):
            url = self.w.get(*span)
            return url if url.lower().startswith("http") else "https://" + url

    def on_link(self, e):
        if not self.selected() and (url := self.link_at("current")):
            self.browse(url) if e.state & CTRL else self.show_preview(url)

    def preview_at_cursor(self):
        url = self.link_at("insert")
        self.show_preview(url) if url else self.say("Put the cursor on a link first")

    @staticmethod
    def browse(url):
        import webbrowser
        webbrowser.open(url)

    def show_preview(self, url):
        import threading
        self.url = self.loading = url
        if not self.preview.winfo_manager():
            self.panes.add(self.preview, stretch="never", minsize=80, height=self.cfg.get("preview", 260))
        self.show_page(url, "Loading...", None)
        result = []
        threading.Thread(target=lambda: result.append(fetch_page(url)), daemon=True).start()
        self.wait_for_page(url, result)

    def wait_for_page(self, url, result):
        if self.loading != url:
            return  # closed, or another link was clicked
        if not result:
            return self.root.after(100, self.wait_for_page, url, result)
        self.loading = None
        self.show_page(*result[0])

    def show_page(self, title, text, image):
        self.page = image
        self.page_title.config(text=title)
        self.page_text.config(text=text)
        self.redraw()

    def redraw_soon(self):
        if self.drawing:
            self.root.after_cancel(self.drawing)
        self.drawing = self.root.after(60, self.redraw)

    def redraw(self):
        self.drawing = None
        box = self.page_image.winfo_width(), self.page_image.winfo_height()
        self.photo = picture(self.root, self.page, box) if self.page and min(box) > 10 else None
        self.page_image.config(image=self.photo or "")

    def close_preview(self):
        self.cfg["preview"] = self.preview.winfo_height()
        self.panes.forget(self.preview)
        self.loading = self.page = self.photo = None
        self.page_image.config(image="")
        self.w.focus_set()

    # ----- find

    def open_find(self):
        if self.selected() and "\n" not in (text := self.w.get("sel.first", "sel.last")):
            self.w.mark_set("insert", "sel.first")
            self.query.set(text)
        self.replacebar.pack_forget()
        self.findbar.pack(side="bottom", fill="x", after=self.bar)
        self.entry.focus_set()
        self.entry.select_range(0, "end")
        self.find(0)

    def close_find(self):
        here = self.w.tag_ranges("here")
        if here:  # leave the match selected, ready to edit
            self.w.tag_remove("sel", "1.0", "end")
            self.w.tag_add("sel", *here)
        for tag in ("found", "here"):
            self.w.tag_remove(tag, "1.0", "end")
        self.findbar.pack_forget()
        self.w.focus_set()

    @staticmethod
    def spans_in(line, query):
        """Where the text is in a line, leaving out its list marker."""
        marker = LIST.match(line)
        return [m.span() for m in re.finditer(re.escape(query), line, re.IGNORECASE)
                if m.end() > m.start() >= (marker.end() if marker else 0)]

    def matches(self, query):
        # Not Tk's own search: Tk 8.6 on Linux crashes when asked to find an emoji.
        out = []
        for n, line in enumerate(self.w.get("1.0", "end-1c").split("\n"), 1):
            if spans := self.spans_in(line, query):
                column = self.columns(line)
                out += [(f"{n}.{column(a)}", f"{n}.{column(b)}") for a, b in spans]
        return out

    def open_replace(self):
        self.open_find()
        self.replacebar.pack(side="top", fill="x")
        if self.query.get():
            self.new_entry.focus_set()

    def swap_text(self, start, end):
        """Replace a piece of text and return where the new text ends."""
        text = self.new_text.get().replace("\n", " ")
        look = self.look(self.w.tag_names(start))
        self.w.delete(start, end)
        self.w.insert(start, text, self.tag(*look))
        n, col = map(int, start.split("."))
        return f"{n}.{col + self.columns(text)(len(text))}"

    def replace_one(self):
        here = self.w.tag_ranges("here")
        if here:
            self.w.mark_set("insert", self.swap_text(*map(str, here)))
            self.fix()
        self.find(0)

    def replace_all(self):
        query, new, count, changed = self.query.get(), self.new_text.get().replace("\n", " "), 0, []
        for n, line in enumerate(self.w.get("1.0", "end-1c").split("\n") if query else [], 1):
            spans = self.spans_in(line, query)
            if not spans:
                continue
            looks = [look for _, text, look in self.runs(f"{n}.0", f"{n}.end") for _ in text]
            letters = list(zip(line, looks))
            for a, b in reversed(spans):
                letters[a:b] = [(c, looks[a]) for c in new]
            args = []
            for look, group in groupby(letters, lambda x: x[1]):
                args += "".join(c for c, _ in group), self.tag(*look)
            self.w.delete(f"{n}.0", f"{n}.end")
            if args:
                self.w.insert(f"{n}.0", *args)
            count += len(spans)
            changed.append(n)
        self.fix_all(changed)
        self.find(0)
        self.found.config(text=f"{count} replaced")

    # ----- all notes

    def open_search(self):
        """List every note, or every line that contains the search text."""
        if self.search_window and self.search_window.top.winfo_exists():
            self.search_window.top.destroy()
        self.save()
        folder = os.path.realpath(os.path.dirname(DEFAULT_NOTE))
        paths = set(self.tabs)
        if os.path.isdir(folder):
            paths |= {os.path.join(folder, f) for f in os.listdir(folder)
                      if f.lower().endswith(NOTE_TYPES)}
        notes = []
        for path in paths:
            try:
                changed = os.path.getmtime(path)
                with open(path, encoding="utf-8") as f:
                    lines = f.read(2_000_000).split("\n")
            except (OSError, UnicodeDecodeError):
                continue
            if is_formatted(path):  # search what is seen, not the codes around it
                lines = ["".join(t for t, _ in parse_line(line)[1]).replace("\t", " ").strip() for line in lines]
            notes.append((changed, path, lines))
        notes.sort(reverse=True)
        top = tk.Toplevel(self.root, bg=C.bar)
        top.title("All notes")
        top.geometry(f"460x380+{self.root.winfo_rootx() + 30}+{self.root.winfo_rooty() + 30}")
        top.transient(self.root)
        query, hits = tk.StringVar(top), []
        entry = tk.Entry(top, textvariable=query, bg=C.paper, fg=C.ink, insertbackground=C.ink, relief="flat",
                         selectbackground=C.select, selectforeground=C.ink)
        entry.pack(fill="x", padx="8p", pady="8p", ipady="3p")
        scroll = tk.Scrollbar(top)
        scroll.pack(side="right", fill="y")
        box = tk.Listbox(top, bg=C.paper, fg=C.ink, selectbackground=C.select, selectforeground=C.ink, bd=0,
                         highlightthickness=0, activestyle="none", yscrollcommand=scroll.set)
        box.pack(fill="both", expand=True)
        scroll.config(command=box.yview)

        def refresh(*_):
            text = query.get().lower()
            hits.clear()
            box.delete(0, "end")
            for _, path, lines in notes:
                name = os.path.basename(path)
                if not text or text in name.lower():
                    hits.append((path, None))
                    box.insert("end", f"{name}   {next((line for line in lines if line), '')[:80]}")
                if text:
                    for n, line in enumerate(lines, 1):
                        if text in line.lower() and len(hits) < 300:
                            hits.append((path, n))
                            box.insert("end", f"{name}:  {line[max(0, line.lower().index(text) - 30):][:100]}")
            if hits:
                box.selection_set(0)

        def move(step):
            now = (box.curselection() or (0,))[0]
            new = max(0, min(len(hits) - 1, now + step))
            box.selection_clear(0, "end")
            box.selection_set(new)
            box.see(new)
            return "break"

        def go(_=None):
            if not box.curselection():
                return
            path, n = hits[box.curselection()[0]]
            text = query.get()
            top.destroy()
            self.w.focus_set()
            if path not in self.tabs and not os.path.exists(path):
                return self.say("That note is gone")
            if self.show_tab(path) and n:
                self.w.tag_remove("sel", "1.0", "end")
                self.w.mark_set("insert", f"{n}.0")
                self.query.set(text)
                self.open_find()
        query.trace_add("write", refresh)
        entry.bind("<Down>", lambda e: move(1))
        entry.bind("<Up>", lambda e: move(-1))
        for widget in (entry, box):
            widget.bind("<Return>", go)
            widget.bind("<Escape>", lambda e: top.destroy())
        box.bind("<Double-Button-1>", go)
        refresh()
        self.theme_window(top)
        entry.focus_set()
        self.search_window = SimpleNamespace(top=top, query=query, hits=hits, go=go, move=move)

    def find(self, step):
        """Highlight every match and go to the next (1), previous (-1) or nearest (0) one."""
        w, query = self.w, self.query.get()
        for tag in ("found", "here"):
            w.tag_remove(tag, "1.0", "end")
        if not query:
            return self.found.config(text="")
        pairs = self.matches(query)
        hits, ends = [a for a, _ in pairs], [b for _, b in pairs]
        if not hits:
            return self.found.config(text="No matches")
        at = self.cursor()
        places = [tuple(map(int, h.split("."))) for h in hits]
        if step < 0:
            n = max((i for i, p in enumerate(places) if p < at), default=len(hits) - 1)
        else:
            n = min((i for i, p in enumerate(places) if p > at or (p == at and not step)), default=0)
        near = slice(max(0, n - 250), n + 250)  # colouring thousands of matches at once is slow
        w.tag_add("found", *(i for pair in zip(hits[near], ends[near]) for i in pair))
        w.tag_add("here", hits[n], ends[n])
        w.tag_raise("here")
        w.mark_set("insert", hits[n])
        w.see(hits[n])
        self.found.config(text=f"{n + 1} of {len(hits)}")

    # ----- events

    def on_key(self, e):
        ctrl, shift, alt = e.state & CTRL, e.state & SHIFT, e.state & ALT
        key = SYMBOLS.get(e.keysym, e.keysym).lower()
        if ctrl and not alt:
            if shift:
                key = {"period": "greater", "comma": "less", "tab": "iso_left_tab"}.get(key, "shift+" + key if len(key) == 1 else key)
            if key in self.keys:
                return self.run(self.keys[key])
            # Swallow Tk's Emacs-style defaults (Ctrl+K deletes a line); keep arrows, Home, End...
            return "break" if len(key) == 1 else None
        if key == "escape" and self.findbar.winfo_manager():
            return self.close_find()
        if key == "escape" and self.preview.winfo_manager():
            return self.close_preview()
        if key == "f3" and not self.findbar.winfo_manager():
            self.open_find()
            return "break"
        if key == "f3":
            return self.find(-1 if shift else 1)
        if key == "f1":
            return self.help()
        if key == "f2":
            self.rename()
            return "break"
        if key in ("home", "kp_home"):
            return self.line_start(shift)
        if key in ("return", "kp_enter"):
            return self.run(self.newline)
        if key in ("tab", "iso_left_tab"):
            return self.run(lambda: self.indent(-1 if shift or key != "tab" else 1))
        if key in ("left", "kp_left") and (shift or not self.selected()):
            n, col = self.cursor()
            if col and col == self.prefix(n):  # step over the list marker
                self.w.tk.call("tk::TextKeySelect" if shift else "tk::TextSetCursor", self.w,
                               f"{n - 1}.end" if n > 1 else f"{n}.{col}")
                return "break"
        if key in ("right", "kp_right") and not shift and not self.selected():
            n = self.cursor()[0]
            if self.w.compare("insert", "==", "insert lineend") and self.w.compare(f"{n}.end", "<", "end-1c") and self.prefix(n + 1):
                self.w.mark_set("insert", f"{n + 1}.{self.prefix(n + 1)}")
                self.w.see("insert")
                return "break"
        if key in ("backspace", "delete"):
            if self.selected():
                return self.run(self.erase)
            n, col = self.cursor()
            if col < self.prefix(n):
                col = self.prefix(n)
                self.w.mark_set("insert", f"{n}.{col}")
            if key == "delete":
                if self.w.compare("insert", "==", "insert lineend"):
                    return self.run(lambda: self.delete_word(1))  # joins the next line without its marker
                span = "insert", "insert+1c"
            elif col == self.prefix(n):  # takes the list marker, or joins this line to the one above
                return self.run(lambda: self.delete_word(-1))
            else:
                span = "insert-1c", "insert"
            self.group(key, self.w.get(*span))
            self.quietly(lambda: self.w.delete(*span))
            self.mark(n)
            self.fix(renumber=False)
            self.last = key, self.w.index("insert"), self.last[2], self.last[3]
            self.schedule()
            self.w.see("insert")
            return "break"
        elif e.char and e.char.isprintable() and bool(ctrl) == bool(alt):  # Ctrl+Alt together is AltGr
            self.group("type", e.char)
            self.insert(e.char)
            self.last = "type", self.w.index("insert"), self.last[2], self.last[3]
            if e.char == " ":
                self.autoformat()
            return "break"

    def on_click(self, e):
        i = self.w.index(f"@{e.x},{e.y}")
        n, col = map(int, i.split("."))
        m, box = LIST.match(self.line(n)), self.w.bbox(i)
        if m and m[2] in "☐☑" and col == len(m[1]) and box and box[0] <= e.x <= box[0] + box[2]:
            self.w.mark_set("insert", f"{n}.end")
            self.w.tag_remove("sel", "1.0", "end")
            self.w.focus_set()
            return self.run(self.tick)

    def on_right_click(self, e, menu):
        self.w.focus_set()
        at = f"@{e.x},{e.y}"
        if not (self.selected() and self.w.compare("sel.first", "<=", at) and self.w.compare(at, "<", "sel.last")):
            self.w.tag_remove("sel", "1.0", "end")
            self.w.mark_set("insert", at)
        menu.tk_popup(e.x_root, e.y_root)
        return "break"

    def on_modified(self, _):
        if self.w.edit_modified() and not self.quiet_edit:
            self.w.edit_modified(False)
            self.mark(MANY)
            self.schedule()

    def schedule(self):
        if not self.timer:
            self.timer = self.root.after(800, self.autosave)

    def autosave(self):
        self.timer = None
        if self.modal:
            self.schedule()  # wait until the open question is answered
        else:
            self.save()

    def changed_outside(self):
        """True if another program changed the text of the file, not just its date."""
        now = self.mtime()
        if now in (None, self.known):
            return False
        try:
            if self.read(self.path) == self.disk:
                self.known = now
                return False
        except (OSError, UnicodeDecodeError):
            pass
        return True

    def on_focus(self, _):
        # Pick up edits made by another program, unless there is unsaved work here.
        if not self.modal and self.changed_outside() and self.mtime() != self.warned and self.text() == self.saved:
            self.warned = self.mtime()  # if it cannot be read, say so once and not on every click
            cursor = self.w.index("insert")
            if self.reload():
                self.w.mark_set("insert", self.snap(cursor))
                self.w.see("insert")

    # ----- undo. Tk's own undo forgets formatting, so each step stores the lines it changed, as Markdown.
    # self.state is the note after the last step. self.only says what changed since: None (nothing),
    # a line number (only that line) or MANY.

    @property
    def dirty(self):
        if self.w.edit_modified() and not self.quiet_edit:  # changed, but Tk has not told on_modified yet
            self.on_modified(None)
        return self.only is not None

    def mark(self, n):
        self.only = n if self.only in (None, n) else MANY

    def quietly(self, edit):
        """Make an edit whose extent is known, so on_modified need not assume the worst."""
        self.dirty  # notices a change that is still waiting
        self.quiet_edit = True
        try:
            edit()
        finally:
            self.w.edit_modified(False)
            self.quiet_edit = False

    def group(self, kind, char):
        """Before typing or deleting one character: start a new undo step at each word."""
        here, space = self.w.index("insert"), char.isspace()
        last = self.last
        if last and last[0] == kind and last[1] == here and last[3] < 30 and (
                last[2] == space or (space if kind == "type" else not space)):
            self.last = kind, here, space, last[3] + 1
        else:
            self.snapshot()
            self.last = kind, here, space, 1
        if not self.dirty:
            self.at = here

    def text(self):
        if self.plain:
            return self.w.get("1.0", "end-1c")
        lines = [[]]
        for _, text, look in self.runs("1.0", "end-1c"):
            for i, part in enumerate(text.split("\n")):
                if i:
                    lines.append([])
                if part or not i:  # what follows a line break belongs to the next run
                    lines[-1].append((part, look))
        raw = ["".join(t for t, _ in line) for line in lines]
        keep = fenced([text if "```" in text and line and opens_fence(line[0][1][0], merge((t, look[1]) for t, look in line))
                       else "" for text, line in zip(raw, lines)])
        # In a code block only list signs are turned back: they were typed before the block was closed.
        return "\n".join(re.sub(r"^(\t*)([•☐☑])\t", lambda m: m[1] + SIGNS[m[2]] + " ", raw[i]) if i in keep or not line else
                         format_cached(line[0][1][0], tuple((t, look[1]) for t, look in line))
                         for i, line in enumerate(lines))

    def now(self):
        """The note as Markdown lines. Reads only the changed line when it can."""
        if not self.dirty:
            return self.state
        n = self.only
        if n != MANY and n <= len(self.state) and "```" not in self.state[n - 1] + self.line(n):
            if self.plain:
                line = self.line(n)
            elif any("```" in line for line in self.state) and n - 1 in fenced(self.state):
                return self.text().split("\n")
            else:
                runs = tuple((t, look[1]) for _, t, look in self.runs(f"{n}.0", f"{n}.end"))
                if not runs and self.w.compare(f"{n}.end", "<", "end-1c"):
                    runs = (("", ""),)  # an empty line still has a size, except the last one
                line = format_cached(self.look(self.w.tag_names(f"{n}.0"))[0], runs) if runs else ""
            return self.state[:n - 1] + [line] + self.state[n:]
        return self.text().split("\n")

    def snapshot(self):
        """Close the current undo step."""
        if self.dirty:
            self.record(self.now(), self.at)
            self.only = None

    def record(self, new, before):
        old = self.state
        if new == old:
            return
        a = 0
        while a < min(len(old), len(new)) and old[a] == new[a]:
            a += 1
        z = 0
        while z < min(len(old), len(new)) - a and old[-1 - z] == new[-1 - z]:
            z += 1
        if a + z in (len(old), len(new)):  # keep a line on both sides, so a step never works on nothing
            a, z = (a - 1, z) if a else (a, z - 1)
        self.steps.append((a, old[a:len(old) - z], new[a:len(new) - z], before, self.w.index("insert")))
        del self.steps[:-2000]
        self.undone.clear()
        self.state = new

    def swap_lines(self, a, old, new, cursor):
        """Put the lines `new` where `old` is now, in the state and on screen."""
        last = a + len(old) == len(self.state)
        self.state = self.state[:a] + new + self.state[a + len(old):]

        def edit():
            if any("```" in line for line in old + new):  # may change how other lines are read
                return self.show("\n".join(self.state), cursor)
            raw = range(len(self.state)) if self.plain else fenced(self.state) if any(
                "```" in line for line in self.state) else ()
            args, style = self.tagged(new, [i + a in raw for i in range(len(new))], 2, last)
            self.w.delete(f"{a + 1}.0", "end-1c" if last else f"{a + 1 + len(old)}.0")
            if args:
                self.w.insert(f"{a + 1}.0", *args)
            if last:
                self.restyle("end-1c", "end", lambda s, f: (style, ""))
            for n in range(a + 1, a + 1 + len(new)):
                self.decorate(n, self.line(n))
        self.quietly(edit)
        self.only = self.last = self.pending = None
        self.w.tag_remove("sel", "1.0", "end")
        self.w.mark_set("insert", cursor)
        self.w.see("insert")

    def tagged(self, lines, raw, unit, last):
        """Markdown lines -> (arguments for Text.insert, style of the last line)."""
        args, style = [], ""
        for i, line in enumerate(lines):
            style, runs = ("", [(line, "")]) if raw[i] else parse_line(line, unit)
            for t, f in runs:
                args += t, self.tag(style, f)
            if i < len(lines) - 1 or not last:
                args += "\n", self.tag(style, "")
        return args, style

    def decorate(self, n, line):
        self.mark_links(n, line)
        if m := LIST.match(line):
            self.w.tag_add(f"L{min(11, len(m[1]) + 1)}", f"{n}.0", f"{n + 1}.0")
            if m[2] == "☑":
                self.w.tag_add("done", f"{n}.{len(m[0])}", f"{n}.end")

    def show(self, text, cursor="1.0"):
        w = self.w
        lines = text.split("\n")
        raw = set(range(len(lines))) if self.plain else fenced(lines)
        spaces = [len(m[1]) for i, line in enumerate(lines)
                  if i not in raw and (m := MD_LIST.match(line)) and m[1] and "\t" not in m[1]]
        unit = max(2, min(4, min(spaces, default=2)))  # other programs indent lists by 2, 3 or 4
        args, style = self.tagged(lines, [i in raw for i in range(len(lines))], unit, True)
        top = w.yview()[0]
        w.delete("1.0", "end")
        if args:
            w.insert("1.0", *args)
        self.restyle("end-1c", "end", lambda s, f: (style, ""))
        for n, line in enumerate(w.get("1.0", "end-1c").split("\n"), 1):
            self.decorate(n, line)
        w.mark_set("insert", cursor)
        w.yview_moveto(top)
        w.see("insert")

    def undo(self):
        self.snapshot()
        if self.steps:
            a, old, new, before, _ = step = self.steps.pop()
            self.undone.append(step)
            self.swap_lines(a, new, old, before)

    def redo(self):
        self.snapshot()
        if self.undone:
            a, old, new, _, after = step = self.undone.pop()
            self.steps.append(step)
            self.swap_lines(a, old, new, after)

    # ----- tabs. There is one text box; a hidden tab is only its file, undo steps and cursor.

    def show_tab(self, path):
        path = os.path.realpath(path)
        if path == self.path:
            return True
        if self.path:
            self.snapshot()
            if not self.save():
                return False
            self.left[self.path] = self.saved, self.steps, self.undone, self.w.index("insert"), self.w.yview()[0]
        old = self.path
        if self.findbar.winfo_manager():
            self.close_find()
        if not self.open(path):
            return False
        if path not in self.tabs:
            self.tabs.insert(self.tabs.index(old) + 1 if old in self.tabs else len(self.tabs), path)
        saved, steps, undone, cursor, top = self.left.pop(path, (None, None, None, None, 0))
        if saved == self.saved:  # otherwise the file changed meanwhile, so old undo steps do not fit
            self.steps, self.undone = steps, undone
            self.w.mark_set("insert", cursor)
        self.w.yview_moveto(top)
        self.draw_tabs()
        self.remember()
        return True

    def next_tab(self, step):
        self.show_tab(self.tabs[(self.tabs.index(self.path) + step) % len(self.tabs)])

    def close_tab(self, path=None):
        """Close a tab. The note itself stays on disk."""
        path = path or self.path
        if len(self.tabs) == 1:
            return self.close()
        if path == self.path:
            i = self.tabs.index(path)
            if not self.show_tab(self.tabs[i + 1 if i + 1 < len(self.tabs) else i - 1]):
                return
        self.tabs.remove(path)
        self.closed.append(path)
        self.left.pop(path, None)
        self.draw_tabs()
        self.remember()
        self.say("Tab closed, note kept")

    def reopen_tab(self):
        while self.closed:
            path = self.closed.pop()
            if os.path.exists(path) and path not in self.tabs:
                return self.show_tab(path)
        self.say("No closed tab to reopen")

    def on_tab_menu(self, e, path):
        menu = self.tab_menu
        menu.delete(0, "end")
        for label, action in (("Rename...", self.rename), ("Delete note...", self.delete_note),
                              ("Close tab", self.close_tab)):
            menu.add_command(label=label, command=lambda a=action: a(path))
        menu.tk_popup(e.x_root, e.y_root)

    def rename(self, path=None):
        path = path or self.path
        old, ext = os.path.splitext(os.path.basename(path))
        name = self.ask(simpledialog.askstring, "Rename", "New name:", initialvalue=old, parent=self.root)
        name = (name or "").strip()
        if name.lower().endswith(ext.lower()):
            name = name[:len(name) - len(ext)].strip()
        if not name or name == old:
            return
        target = os.path.join(os.path.dirname(path), name + ext)
        same = os.path.normcase(target) == os.path.normcase(path)  # only capital letters changed
        problem = None
        if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.I):
            problem = 'A name cannot contain  < > : " / \\ | ? *'
        elif not same and (os.path.exists(target) or target in self.tabs):
            problem = f"There is already a note called {name}."
        if not problem:
            if path == self.path and not self.save():
                return
            try:
                if os.path.exists(path):  # an empty new note has no file yet
                    os.rename(path, target)
                    move_versions(path, target)
            except OSError as err:
                problem = f"Could not rename it: {err.strerror}"
        if problem:
            return self.ask(messagebox.showerror, "Jot", problem)
        self.tabs[self.tabs.index(path)] = target
        if path in self.left:
            self.left[target] = self.left.pop(path)
        if path == self.path:
            self.path = target  # self.known stays: renaming keeps the date, and hides no outside change
            self.root.title(f"{os.path.basename(target)} - Jot")
        self.draw_tabs()
        self.remember()

    def delete_note(self, path=None):
        path = path or self.path
        name = os.path.basename(path)
        if path == self.path and not self.save():
            return  # what is in the bin must be the latest text
        if os.path.exists(path):
            if not self.ask(messagebox.askyesno, "Jot", f"Move {name} to the {BIN}?"):
                return
            try:
                self.ask(trash, path)
            except OSError as err:
                return self.ask(messagebox.showerror, "Jot", f"Could not delete {name}\n\n{err}")
            if os.path.exists(path):
                return  # cancelled in the system's own warning
        if len(self.tabs) == 1:
            self.new()  # keep the window open
        self.close_tab(path)
        self.say(f"{name} moved to the {BIN}")

    def drag_tab(self, path, x):
        others = [p for p in self.tabs if p != path]
        middle = lambda box: box.winfo_rootx() + box.winfo_width() / 2
        i = sum(middle(self.boxes[p]) < x for p in others)
        if others and i != self.tabs.index(path):
            self.tabs = others[:i] + [path] + others[i:]
            place = {"before": self.boxes[others[i]]} if i < len(others) else {"after": self.boxes[others[-1]]}
            self.boxes[path].pack(side="left", padx=(0, 1), **place)
            self.root.update_idletasks()

    def drop_tab(self, path):
        self.show_tab(path)
        self.remember()

    def draw_tabs(self):
        for child in self.tabbar.winfo_children():
            child.destroy()
        # Shrink the names when there are many tabs, so every tab stays reachable.
        room = self.tabbar.winfo_width() / (len(self.tabs) + 1)
        letters = max(1, min(18, int(room / font.nametofont("TkDefaultFont").measure("n")) - 5))
        for path in self.tabs:
            on = path == self.path
            name = os.path.basename(path)
            name = name[:-4] if name.lower().endswith(".jot") else name
            box = tk.Frame(self.tabbar, bg=C.paper if on else C.bar)
            box.pack(side="left", padx=(0, 1))
            self.boxes[path] = box
            label = tk.Label(box, text=name if len(name) <= letters else name[:letters - 1] + "…",
                             bg=box["bg"], fg=C.ink if on else C.dim, padx="5p", pady="3p")
            label.pack(side="left")
            shut = tk.Label(box, text="×", bg=box["bg"], fg=C.dim, padx="3p")
            shut.pack(side="left")
            label.bind("<B1-Motion>", lambda e, p=path: self.drag_tab(p, e.x_root))
            label.bind("<ButtonRelease-1>", lambda e, p=path: self.drop_tab(p))
            label.bind("<Enter>", lambda e, p=path: self.say(os.path.basename(p)))
            label.bind("<Leave>", lambda e: self.say())
            shut.bind("<ButtonRelease-1>", lambda e, p=path: self.close_tab(p))
            for part in (label, shut):
                part.bind("<Button-3>", lambda e, p=path: self.on_tab_menu(e, p))
                part.bind("<Button-2>", lambda e, p=path: self.close_tab(p))
        plus = tk.Label(self.tabbar, text="+", bg=C.bar, fg=C.ink, padx="7p", pady="3p")
        plus.pack(side="left")
        plus.bind("<Button-1>", lambda e: self.new())

    # ----- one window: a second start of Jot passes its file to the first, then quits

    def listen(self):
        call, self.incoming = self.root.tk.call, {}
        self.token = os.urandom(16).hex()  # so only this user's programs can open tabs
        on_line = self.root.register(self.on_message)

        def on_connect(channel, *_):
            call("fconfigure", channel, "-blocking", 0)
            call("fileevent", channel, "readable", (on_line, channel))
            self.root.after(5000, self.hang_up, channel)
        try:
            server = call("socket", "-server", self.root.register(on_connect), "-myaddr", "127.0.0.1", 0)
            port = self.root.tk.splitlist(call("fconfigure", server, "-sockname"))[2]
            os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
            with open(os.open(port_file(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                f.write(f"{port} {self.token}")
        except (OSError, tk.TclError):
            pass  # Jot still works, just without sharing one window

    def hang_up(self, channel):
        self.incoming.pop(channel, None)
        try:
            self.root.tk.call("close", channel)
        except tk.TclError:
            pass  # already closed

    def on_message(self, channel):
        call = self.root.tk.call
        try:
            # Not "gets": that keeps reading for as long as a program keeps sending.
            line = self.incoming[channel] = self.incoming.get(channel, "") + str(call("read", channel, 4096))
            if "\n" not in line and not int(call("eof", channel)) and len(line) < 65536:
                return
            token, path = json.loads(line)
            if token == self.token and (path is None or isinstance(path, str)):
                call("puts", channel, "ok")
                self.root.after_idle(self.receive, path)
        except (ValueError, TypeError, tk.TclError):
            pass
        self.hang_up(channel)

    def receive(self, path):
        if self.modal:  # never switch notes underneath an open dialog
            return self.root.after(300, self.receive, path)
        if path:
            self.show_tab(path)
        if self.root.state() == "iconic":
            self.root.deiconify()
        self.root.lift()
        self.w.focus_force()

    def ask(self, dialog, *args, **options):
        before, self.modal = self.modal, True
        try:
            return dialog(*args, **options)
        finally:
            self.modal = before

    # ----- files

    @property
    def plain(self):
        return not is_formatted(self.path)

    def mtime(self):
        try:
            return os.stat(self.path).st_mtime_ns
        except OSError:
            return None

    def reload(self):
        """Load what another program wrote, as a step that can be undone."""
        self.snapshot()
        steps, undone, state, at = self.steps, self.undone, self.state, self.w.index("insert")
        store_version(self.path, "\n".join(state))
        if not self.open(self.path):
            return False
        theirs, self.state, self.steps, self.undone = self.state, state, steps, undone
        self.record(theirs, at)
        return True

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()

    def open(self, path):
        path = os.path.realpath(path)
        try:
            text = self.read(path) if os.path.exists(path) else ""
        except (OSError, UnicodeDecodeError) as err:
            self.ask(messagebox.showerror, "Jot", f"Could not open {path}\n\n{err}")
            return False
        self.path, self.known, self.disk = path, None, text
        self.known = self.mtime()
        self.eol = "\r\n" if "\r\n" in text else "\n"
        self.show(text.replace("\r\n", "\n"))
        self.saved = self.text()  # compare with what we would write, so opening never rewrites a file
        self.steps, self.undone, self.pending = [], [], None
        self.state, self.only, self.last = self.saved.split("\n"), None, None
        self.w.edit_modified(False)
        self.peak, self.lost, self.kept = self.saved, 0, last_version(path)
        self.root.title(f"{os.path.basename(path)} - Jot")
        return True

    def save(self):
        """Write the note if it changed. Returns False if the text is not safely on disk."""
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        text = "\n".join(self.now())
        if text == self.saved:
            if self.problem:
                self.problem = None
                self.say()
            return True
        if self.changed_outside():
            if not self.ask(messagebox.askyesno, "Jot", f"{os.path.basename(self.path)} was changed by another program.\n\n"
                            "Yes: keep the version in this window.\nNo: load the version on disk."):
                return self.reload()
            try:
                store_version(self.path, self.read(self.path))
            except (OSError, UnicodeDecodeError):
                pass
            self.known = self.mtime()  # answered: a retry must not ask again
        self.keep_version(text)
        temp = self.path + ".jot-tmp"
        disk = text.replace("\n", self.eol).encode("utf-8", "replace")
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            exists = os.path.exists(self.path)
            if exists and not os.access(self.path, os.W_OK):
                raise PermissionError(13, "the file is read-only")
            with open(temp, "wb") as f:
                f.write(disk)
                f.flush()
                os.fsync(f.fileno())
            if exists:
                os.chmod(temp, os.stat(self.path).st_mode)
            os.replace(temp, self.path)  # a crash or power cut cannot leave half a note
        except OSError as err:
            try:
                os.remove(temp)
            except OSError:
                pass
            self.problem = f"NOT SAVED: {err.strerror}"
            self.say()
            self.timer = self.root.after(5000, self.autosave)  # keep trying
            return False
        self.saved, self.known, self.disk = text, self.mtime(), disk.decode("utf-8")
        if self.problem:
            self.problem = None
            self.say("Saved")
        return True

    def keep_version(self, text):
        """Before saving: keep the old text every ten minutes, and whenever text is being removed or replaced."""
        gone = lost_letters(self.saved or "", text)
        self.lost += gone
        if gone >= 40:
            store_version(self.path, self.saved)
        elif self.lost >= 40 or (self.peak.strip() and not text.strip()):  # bit by bit
            store_version(self.path, self.peak)
        elif time.time() - self.kept > 600:
            store_version(self.path, self.disk)
        else:
            if len(text) >= len(self.peak):
                self.peak = text
            return
        self.peak, self.lost, self.kept = text, 0, time.time()

    def open_versions(self):
        """Look at earlier versions of this note and bring one back."""
        if self.versions_window and self.versions_window.top.winfo_exists():
            self.versions_window.top.destroy()
        self.save()
        path, folder = self.path, version_folder(self.path)
        files = list_versions(path)
        if not files:
            return self.ask(messagebox.showinfo, "Jot", "There are no older versions of this note yet.\n\n"
                            "Jot keeps one every ten minutes while you write, and whenever you remove text.")
        top = tk.Toplevel(self.root, bg=C.bar)
        top.title(f"Older versions of {os.path.basename(path)}")
        top.geometry(f"640x420+{self.root.winfo_rootx() + 30}+{self.root.winfo_rooty() + 30}")
        top.transient(self.root)
        look = dict(bg=C.paper, fg=C.ink, selectbackground=C.select, selectforeground=C.ink, bd=0, highlightthickness=0)
        foot = tk.Frame(top, bg=C.bar)
        foot.pack(side="bottom", fill="x")
        box = tk.Listbox(top, width=20, activestyle="none", exportselection=False, **look)
        box.pack(side="left", fill="y", padx=(0, 6))
        view = tk.Text(top, wrap="word", padx="8p", pady="6p", width=1, height=1, state="disabled",
                       font=self.font("", ""), tabs=self.w.cget("tabs"), **look)
        view.pack(side="left", fill="both", expand=True)
        for name in files:
            box.insert("end", time.strftime("%d %b %Y  %H:%M", time.strptime(name[:15], "%Y%m%d-%H%M%S")))

        def chosen():
            with open(os.path.join(folder, files[box.curselection()[0]]), encoding="utf-8", newline="") as f:
                return f.read().replace("\r\n", "\n")

        def preview(_=None):
            try:
                text = chosen()
            except (OSError, IndexError):
                return
            if not self.plain:
                text = "\n".join("".join(t for t, _ in parse_line(line)[1]) for line in text.split("\n"))
            view.config(state="normal")
            view.delete("1.0", "end")
            view.insert("1.0", text)
            view.config(state="disabled")

        def restore(_=None):
            try:
                text = chosen()
            except (OSError, IndexError):
                return
            top.destroy()
            if self.show_tab(path):
                store_version(path, "\n".join(self.now()))
                self.run(lambda: self.show(text))
                self.snapshot()
                self.w.focus_set()
                self.say("Restored. Ctrl+Z undoes it")
        for text, action in (("Restore this version", restore), ("Close", top.destroy)):
            tk.Button(foot, text=text, command=action, bg=C.bar, fg=C.ink, activebackground=C.paper,
                      activeforeground=C.ink, relief="flat", bd=0, padx="8p", pady="5p").pack(side="left")
        box.bind("<<ListboxSelect>>", preview)
        box.bind("<Double-Button-1>", restore)
        box.bind("<Return>", restore)
        top.bind("<Escape>", lambda e: top.destroy())
        box.selection_set(0)
        preview()
        self.theme_window(top)
        box.focus_set()
        self.versions_window = SimpleNamespace(top=top, box=box, view=view, preview=preview, restore=restore)

    def save_now(self):
        if self.untitled():
            return self.save_as()  # already saved, so this is the moment to name it
        if self.save():
            self.say("Saved")

    def ask_path(self, title):
        return self.ask(filedialog.asksaveasfilename, title=title, defaultextension=".jot", initialdir=os.path.dirname(self.path),
                                            filetypes=[("Jot note", "*.jot"), ("Markdown", "*.md"), ("Plain text", "*.txt")])

    def new(self):
        """An untitled note. Its file appears once something is typed."""
        folder, n = os.path.realpath(os.path.dirname(DEFAULT_NOTE)), 1
        while (path := os.path.join(folder, f"Untitled{f' {n}' if n > 1 else ''}.jot")) in self.tabs or os.path.exists(path):
            n += 1
        self.show_tab(path)

    def untitled(self):
        return (os.path.dirname(self.path) == os.path.realpath(os.path.dirname(DEFAULT_NOTE))
                and re.fullmatch(r"Untitled( \d+)?\.jot", os.path.basename(self.path)))

    def save_as(self):
        if path := self.ask_path("Save as"):
            self.snapshot()
            old, draft, plain = (self.path, self.known, self.saved, self.disk, self.peak, self.kept), self.untitled(), self.plain
            self.path, self.saved = os.path.realpath(path), None
            self.known = self.mtime()  # the dialog already confirmed replacing it
            if self.path != old[0]:
                try:
                    self.disk = self.read(self.path)  # what is replaced goes to its older versions
                    store_version(self.path, self.disk)
                except (OSError, UnicodeDecodeError):
                    self.disk = ""
                self.peak, self.kept = "", time.time()
            if self.plain != plain:
                self.only = MANY  # the same note reads differently in the other format
            if not self.save():
                self.path, self.known, self.saved, self.disk, self.peak, self.kept = old
                self.only = MANY
                return
            if draft and not self.plain and self.path != old[0] and os.path.exists(old[0]):
                os.remove(old[0])  # naming a draft moves it; the text is safely in the new file
                move_versions(old[0], self.path)
            if self.path != old[0]:
                if self.path in self.tabs:
                    self.tabs.remove(self.path)
                    self.left.pop(self.path, None)
                self.tabs[self.tabs.index(old[0])] = self.path
            if self.plain != plain:
                self.open(self.path)
            self.root.title(f"{os.path.basename(self.path)} - Jot")
            self.draw_tabs()
            self.remember()

    def open_dialog(self):
        if self.save() and (path := self.ask(
                filedialog.askopenfilename,
                initialdir=os.path.dirname(self.path),
                filetypes=[("Notes", "*.jot *.md *.markdown *.txt"), ("All files", "*")])):
            self.show_tab(path)

    # ----- window

    # ----- updates. Jot asks GitHub at most once a day, and changes nothing until Update is clicked.

    def watch_updates(self):
        """Started by main(), and only for an installed copy."""
        if self.auto_update.get() and not 0 <= time.time() - self.cfg.get("checked", 0) < 86400:
            self.check_updates()
        self.root.after(3600_000, self.watch_updates)

    def in_background(self, work, done):
        import threading
        result = []
        threading.Thread(target=lambda: result.append(work()), daemon=True).start()

        def poll():
            done(result[0]) if result else self.root.after(100, poll)
        poll()

    def check_updates(self, asked=False):
        if self.checking:
            return
        self.checking = True
        if asked:
            self.say("Checking for updates...")

        def done(found):
            self.checking = False
            if isinstance(found, dict):
                self.cfg["checked"] = time.time()
                self.remember()
                if newer(found["version"], self.newest):
                    if asked or found["version"] != self.cfg.get("skip"):
                        self.show_offer(found)
                    return self.say()
            if asked:
                self.say()
                self.ask(messagebox.showinfo, "Jot", f"You have the newest version, Jot {self.newest}." if isinstance(found, dict)
                         else f"Could not check for updates.\n\n{found}")
        self.in_background(latest_release, done)

    def update_bar(self, text, buttons):
        """One line under the menus. It never takes the keyboard away from the note."""
        self.close_offer()
        self.offer = offer = tk.Frame(self.root, bg=C.on)
        label = tk.Label(offer, text=text, bg=C.on, fg=C.ink, anchor="w", padx="8p", pady="5p")
        parts = []
        for name, action in reversed(buttons):  # the main one comes first
            main = not parts
            parts.append(tk.Button(
                offer, text=name, command=action, bg=C.link if main else C.on, fg=C.paper if main else C.ink,
                activebackground=C.ink if main else C.bar, activeforeground=C.paper if main else C.ink, relief="flat",
                bd=0, highlightthickness=0, padx="8p", pady="2p", takefocus=0))
        rows, before = [], [0]

        def arrange(_=None):
            """On one line if it fits, otherwise the buttons go below the text."""
            width = self.root.winfo_width()
            if width == before[0]:
                return
            before[0] = width
            for row in rows:
                row.destroy()
            need = [part.winfo_reqwidth() + 12 for part in parts]
            wide, used = label.winfo_reqwidth() + sum(need) <= width, 0
            rows[:] = [tk.Frame(offer, bg=C.on)]
            label.pack(in_=rows[0], side="left", fill="x", expand=True)
            for part, size in zip(parts, need):
                if not wide and (len(rows) == 1 or used + size > width):
                    rows.append(tk.Frame(offer, bg=C.on))
                    used = 0
                used += size
                part.pack(in_=rows[-1], side="left", padx="3p", pady="3p")
            for row in rows:
                row.pack(side="top", fill="x")
                row.lower()  # the text and buttons belong to the bar itself, so they must stay in front
        offer.bind("<Configure>", arrange)
        arrange()
        offer.pack(side="top", fill="x", after=self.menubar)

    def close_offer(self):
        if self.offer:
            self.offer.destroy()
        self.offer = None

    def show_offer(self, found):
        def skip():
            self.cfg["skip"] = found["version"]
            self.remember()
            self.close_offer()

        def news():
            self.ask(messagebox.showinfo, f"New in Jot {found['version']}", found["notes"][:1500] or "No details were given.")

        def update():
            self.update_bar(f"Getting Jot {found['version']}...", [])
            self.in_background(lambda: install_update(found), done)

        def done(problem):
            if problem:
                self.update_bar("The update did not work. Your Jot is unchanged.",
                                [("Close", self.close_offer), ("Why?", lambda: self.ask(messagebox.showinfo, "Jot", problem)),
                                 ("Try again", update)])
            else:
                self.newest = found["version"]
                self.update_bar(f"Jot {found['version']} is installed.",
                                [("Later", self.close_offer), ("Restart now", self.restart)])
        self.update_bar(f"Jot {found['version']} is available", [
            ("Skip this version", skip), ("Not now", self.close_offer), ("What's new", news), ("Update", update)])

    def restart(self):
        if self.close():
            import subprocess
            subprocess.Popen([sys.executable, os.path.realpath(__file__)], close_fds=True)

    def open_connect(self):
        """What to paste into an AI app so that it can use the notes."""
        command = [sys.executable, os.path.realpath(__file__), "--mcp"]
        if getattr(sys, "frozen", False):  # Jot.exe, which knows where its program is
            del command[1]
        elif WINDOWS:  # pythonw.exe has no input and output of its own
            command[0] = os.path.join(os.path.dirname(sys.executable), "python.exe")
        top = tk.Toplevel(self.root, bg=C.bar)
        top.title("Connect an AI app")
        top.geometry(f"+{self.root.winfo_rootx() + 30}+{self.root.winfo_rooty() + 30}")
        top.transient(self.root)

        def label(text, color):
            tk.Label(top, text=text, bg=C.bar, fg=color, justify="left", anchor="w", wraplength="400p").pack(
                fill="x", padx="10p", pady=("8p", "2p"))

        def copy(text):
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.say("Copied")
        label("The app can list, search and read the notes in your Notes folder, start new ones and add to them. "
              "It cannot delete or replace anything. What it reads is sent to the company behind that app.", C.ink)
        config = json.dumps({"mcpServers": {"jot": {"command": command[0], "args": command[1:]}}}, indent=2)
        for title, text, height in (
                ("Claude Code: run this in a terminal",
                 "claude mcp add --scope user jot -- " + " ".join(f'"{part}"' for part in command[:-1]) + " --mcp", 3),
                ("Other apps (Claude Desktop, Cursor...): add this to their MCP settings", config, 14)):
            label(title, C.dim)
            box = tk.Text(top, height=height, width=64, wrap="char", bg=C.paper, fg=C.ink, relief="flat", padx="6p", pady="4p",
                          highlightthickness=0, font="TkFixedFont", selectbackground=C.select, selectforeground=C.ink)
            box.insert("1.0", text)
            box.config(state="disabled")
            box.pack(fill="x", padx="10p")
            tk.Button(top, text="Copy", command=lambda t=text: copy(t), bg=C.on, fg=C.ink, activebackground=C.paper,
                      activeforeground=C.ink, relief="flat", bd=0, padx="10p", pady="2p").pack(anchor="e", padx="10p", pady="4p")
        top.bind("<Escape>", lambda e: top.destroy())
        self.theme_window(top)
        top.focus_set()
        self.connect_window = top

    def pin(self, on=None):
        self.pinned = not self.pinned if on is None else on
        self.root.attributes("-topmost", self.pinned)
        self.pin_button.config(bg=C.on if self.pinned else C.bar)

    def help(self):
        rows = [f"{self.key_name(k)}:  {d}" for k, _, d, _ in self.commands]
        self.ask(messagebox.showinfo, "Jot shortcuts", "\n".join(rows + [
            "Ctrl+wheel:  Zoom", "Tab / Shift+Tab:  Indent list", "Ctrl+Backspace / Ctrl+Delete:  Delete a word", "File > Older versions:  Get lost text back", "F2:  Rename note", "F3 / Shift+F3:  Next / previous match", "",
            "Or start a line with  -  1.  []  #  ##  ###  and a space.", "Notes save themselves as you type."]))
        return "break"

    def close(self):
        if not self.save() and not self.ask(messagebox.askyesno, "Jot", "This note could not be saved. Close and lose the changes?"):
            return
        self.remember()
        try:
            with open(port_file()) as f:
                ours = f.read().endswith(getattr(self, "token", " "))
            if ours:
                os.remove(port_file())
        except OSError:
            pass
        self.root.destroy()
        return True

    def remember(self):
        if not self.root.winfo_viewable():
            return  # still starting: the window has no real size yet
        try:
            os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump({"file": self.path, "tabs": [p for p in self.tabs if os.path.exists(p)],
                           "geometry": self.root.geometry(), "zoom": self.zoom, "pin": self.pinned,
                           "font": self.family, "size": self.size, "dark": self.cfg.get("dark"),
                           "updates": self.auto_update.get(), "skip": self.cfg.get("skip"), "checked": self.cfg.get("checked", 0),
                           "preview": self.preview.winfo_height() if self.preview.winfo_manager()
                           else self.cfg.get("preview", 260)}, f)
        except OSError:
            pass  # only window preferences


# ---------- Older versions, kept next to the settings: one folder per note ----------

def version_folder(path):
    import hashlib
    name = hashlib.sha256(os.path.normcase(path).encode("utf-8", "replace")).hexdigest()[:24]
    return os.path.join(os.path.dirname(CONFIG), "jot-history", name)


def list_versions(path):
    """File names, newest first."""
    try:
        return sorted((f for f in os.listdir(version_folder(path))
                       if re.fullmatch(r"\d{8}-\d{6}-\d+", f) and version_time(f)), reverse=True)
    except OSError:
        return []


def version_time(name):
    try:
        return time.strptime(name[:15], "%Y%m%d-%H%M%S")
    except ValueError:
        return None  # not one of ours


def last_version(path):
    names = list_versions(path)
    try:
        return time.mktime(version_time(names[0])) if names else 0
    except (OverflowError, ValueError):
        return 0


def lost_letters(old, new):
    """Roughly how many letters of the old text are in none of the new lines. Moved text is not lost."""
    old, new = Counter(old.split("\n")), Counter(new.split("\n"))
    before, after = (" ".join(lines.elements()).split() for lines in (old - new, new - old))
    was, now = "".join(before), "".join(after)
    if len(now) - len(was) < 200:
        rest = iter(now)
        if all(letter in rest for letter in was):  # every letter is still there, in order: only typing
            return 0
    before, after = Counter(before), Counter(after)
    added = sorted(after - before)

    def unfinished(word):  # "hel" when it has become "hello"
        i = bisect_left(added, word)
        return i < len(added) and added[i].startswith(word)
    return sum(len(word) * n for word, n in (before - after).items() if not unfinished(word))


def store_version(path, text):
    if not text.strip():
        return
    folder, names, data = version_folder(path), list_versions(path), text.encode("utf-8", "replace")
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        if names:
            with open(os.path.join(folder, names[0]), "rb") as f:
                if f.read() == data:
                    return
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 0
        while (name := f"{stamp}-{n:03}") in names:
            n += 1
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
        # Keep the newest 100, then one for each day, and nothing older than 90 days.
        days, oldest = set(), time.strftime("%Y%m%d", time.localtime(time.time() - 90 * 86400))
        for i, old in enumerate([name] + names):
            if i >= 100 and (old[:8] in days or old[:8] < oldest):
                os.remove(os.path.join(folder, old))
            days.add(old[:8])
    except OSError:
        pass  # a missing copy must not stop the note itself from being saved


def move_versions(path, target):
    """Versions follow a renamed note. If the new name has some already, both sets are kept."""
    source, folder = version_folder(path), version_folder(target)
    if source == folder:
        return
    try:
        if not os.path.isdir(folder):
            return os.rename(source, folder)
        taken = set(os.listdir(folder))
        for name in list_versions(path):
            new, n = name, 0
            while new in taken:
                n += 1
                new = f"{name[:15]}-{n:03}"
            os.rename(os.path.join(source, name), os.path.join(folder, new))
            taken.add(new)
        os.rmdir(source)
    except OSError:
        pass  # there are none


def is_formatted(path):
    return path.lower().endswith((".jot", ".md", ".markdown"))


# ---------- Updates ----------

def newer(a, b):
    def parts(version):
        return [int(n) for n in re.findall(r"\d+", version)[:3]]
    return parts(a) > parts(b)


def download(url, limit):
    import urllib.request
    if not url.startswith("https://"):
        raise ValueError("not a secure address")
    request = urllib.request.Request(url, headers={"User-Agent": "Jot", "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=20) as answer:
        data = answer.read(limit + 1)
    if len(data) > limit:
        raise ValueError("the download is too big")
    return data


def latest_release():
    """The newest release, or a text saying what went wrong. Runs in a thread, so it must not raise."""
    try:
        info = json.loads(download(f"https://api.github.com/repos/{REPO}/releases/latest", 1_000_000))
        app = next(a for a in info["assets"] if a["name"] == "jot.pyw")
        return {"version": info["tag_name"].lstrip("v"), "notes": info.get("body") or "",
                "url": app["browser_download_url"], "digest": app["digest"]}
    except StopIteration:
        return "The newest release has no jot.pyw in it."
    except Exception as err:
        return str(err)


def install_update(found, target=None):
    """Replace this program with the new one. Returns what went wrong, or None. Runs in a thread."""
    import hashlib
    import shutil
    import subprocess
    target = target or os.path.realpath(__file__)
    new = target + ".new"
    try:
        data = download(found["url"], 5_000_000)
        if "sha256:" + hashlib.sha256(data).hexdigest() != found["digest"]:
            raise ValueError("The download was damaged.")
        with open(new, "wb") as f:
            f.write(data)
        # It has to start on this computer before it may replace the version that works.
        check = subprocess.run([sys.executable, new, "--self-test"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=30, creationflags=0x08000000 if WINDOWS else 0)
        if check.stdout.decode(errors="replace").strip() != found["version"]:
            raise ValueError("The new version does not start on this computer.")
        shutil.copyfile(target, target + ".old")
        os.replace(new, target)
    except Exception as err:
        try:
            os.remove(new)
        except OSError:
            pass
        return str(err) or type(err).__name__


# ---------- MCP: lets an AI app use the notes. The app starts "jot.pyw --mcp" itself and talks over stdin and stdout. ----------

def note_file(name, must_exist=True):
    """The file for a note's name. Only files directly in the Notes folder count."""
    folder = os.path.realpath(os.path.dirname(DEFAULT_NOTE))
    name = str(name).strip()
    if not name or name[0] == "." or name[-1] == "." or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or re.match(
            r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name, re.IGNORECASE):
        raise ValueError("That is not a note name. Use a name from list_notes, without folders.")
    if not name.lower().endswith(NOTE_TYPES):
        name += ".jot"
    path = os.path.join(folder, name)
    if os.path.dirname(os.path.realpath(path)) != folder:
        raise ValueError("That note is outside the Notes folder.")
    if must_exist and not os.path.isfile(path):
        raise ValueError(f"There is no note called {name}.")
    return path


def note_names():
    folder = os.path.dirname(DEFAULT_NOTE)
    names = []
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if not name.lower().endswith(NOTE_TYPES):
            continue
        try:
            names.append((os.path.getmtime(note_file(name)), os.path.basename(note_file(name))))
        except (ValueError, OSError):
            pass
    return [(name, time.strftime("%Y-%m-%d %H:%M", time.localtime(changed))) for changed, name in sorted(names, reverse=True)]


def read_note(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def mcp_list():
    return "\n".join(f"{name}  (changed {changed})" for name, changed in note_names()) or "There are no notes yet."


def mcp_search(text):
    hits = []
    for name, _ in note_names():
        try:
            lines = read_note(note_file(name)).splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        hits += [f"{name}, line {n}: {line.strip()[:300]}" for n, line in enumerate(lines, 1) if text.lower() in line.lower()]
    more = f"\n({len(hits) - 100} more)" if len(hits) > 100 else ""
    return "\n".join(hits[:100]) + more or "Nothing found."


def mcp_read(name, start_line=1):
    lines = read_note(note_file(name)).splitlines()
    out, size = [], 0
    for n, line in enumerate(lines[max(0, start_line - 1):], max(1, start_line)):
        if not out and len(line) > 50_000:
            line = line[:50_000] + " (this line is longer)"
        if out and size + len(line) > 50_000:
            return "\n".join(out) + f"\n(The note goes on: read again with start_line {n}.)"
        out.append(line)
        size += len(line) + 1
    return "\n".join(out) or "(empty)"


def mcp_create(name, text):
    path = note_file(name, must_exist=False)
    data = text.encode()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "xb") as f:
            f.write(data)
    except FileExistsError:
        raise ValueError("There already is a note with that name. Use add_to_note, or another name.") from None
    return f"Created {os.path.basename(path)}."


def mcp_add(name, text):
    path = note_file(name)
    old = read_note(path)
    eol = "\r\n" if "\r\n" in old else "\n"
    gap = eol if old and not old.endswith("\n") else ""
    data = (gap + text.replace("\r\n", "\n").replace("\n", eol)).encode()
    store_version(path, old)
    with open(path, "ab") as f:  # only ever adds, so nothing can be lost
        f.write(data)
    return f"Added to {os.path.basename(path)}."


NAME = {"name": {"type": "string", "description": "The note's file name, as in list_notes"}}
TEXT = {"text": {"type": "string", "description": "Markdown: - bullets, 1. numbers, - [ ] checkboxes, # headings, **bold**"}}
MCP_TOOLS = {  # name: (function, description, arguments, required ones, only reads)
    "list_notes": (mcp_list, "List the user's Jot notes, newest first.", {}, [], True),
    "search_notes": (mcp_search, "Find lines containing some text in all of the user's Jot notes.",
                     {"text": {"type": "string"}}, ["text"], True),
    "read_note": (mcp_read, "Read one Jot note as Markdown.",
                  {**NAME, "start_line": {"type": "integer", "minimum": 1}}, ["name"], True),
    "create_note": (mcp_create, "Create a new Jot note. Never replaces an existing one.", {**NAME, **TEXT}, ["name", "text"], False),
    "add_to_note": (mcp_add, "Add text at the end of an existing Jot note.", {**NAME, **TEXT}, ["name", "text"], False)}


def mcp_answer(method, params):
    if method == "initialize":
        known = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        asked = params.get("protocolVersion")
        return {"protocolVersion": asked if asked in known else known[-1], "capabilities": {"tools": {}},
                "serverInfo": {"name": "jot", "version": VERSION}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": about,
                           "inputSchema": {"type": "object", "properties": arguments, "required": required},
                           "annotations": {"readOnlyHint": reads, "destructiveHint": False, "openWorldHint": False}}
                          for name, (_, about, arguments, required, reads) in MCP_TOOLS.items()]}
    if method == "tools/call":
        if params.get("name") not in MCP_TOOLS:
            raise KeyError("no such tool")
        action, _, arguments, required, _ = MCP_TOOLS[params["name"]]
        given = params.get("arguments") or {}
        try:
            for key in required:
                if key not in given:
                    raise ValueError(f"{key} is missing")
            for key, value in given.items():
                if key not in arguments:
                    raise ValueError(f"unknown argument {key}")
                if type(value) is not (int if arguments[key]["type"] == "integer" else str):
                    raise ValueError(f"{key} has the wrong type")
            text, failed = action(**given), False
        except (OSError, ValueError) as err:
            text, failed = str(err), True
        return {"content": [{"type": "text", "text": text}], "isError": failed}
    raise KeyError("no such method")


def serve_mcp(source, out):
    """One JSON message per line, both ways, until the app closes the connection."""
    for line in source:
        if not line.strip():
            continue
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("not a request")
            if "id" not in message or "method" not in message:
                continue  # a notification, which gets no answer
            reply["id"] = message["id"]
            if not isinstance(message.get("params") or {}, dict):
                reply["error"] = {"code": -32602, "message": "params must be an object"}
                raise StopIteration
            reply["result"] = mcp_answer(message["method"], message.get("params") or {})
        except StopIteration:
            pass  # the error is already in the reply
        except KeyError as err:
            reply["error"] = {"code": -32601, "message": err.args[0]}
        except ValueError as err:
            reply["error"] = {"code": -32700, "message": str(err)}
        except Exception as err:
            reply["error"] = {"code": -32603, "message": f"{type(err).__name__}: {err}"}
        out.write(json.dumps(reply).encode() + b"\n")
        out.flush()


def port_file():
    return os.path.join(os.path.dirname(CONFIG), "jot.port")


def hand_over(path):
    """True if a running Jot took the file."""
    try:
        with open(port_file()) as f:
            port, token = f.read().split()
        import socket
        if WINDOWS:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # let the other window come to the front
        with socket.create_connection(("127.0.0.1", int(port)), 5) as c:
            c.sendall(json.dumps([token, path and os.path.abspath(path)]).encode() + b"\n")
            return c.makefile().readline() == "ok\n"
    except (OSError, ValueError):
        return False


def set_shortcut_id(path):
    """Give a Windows shortcut the same app ID as the window, so pinning Jot to the taskbar works."""
    import ctypes
    from ctypes import wintypes
    from uuid import UUID

    def guid(text):
        return (ctypes.c_byte * 16).from_buffer_copy(UUID(text).bytes_le)

    class Key(ctypes.Structure):
        _fields_ = [("format", ctypes.c_byte * 16), ("id", wintypes.DWORD)]

    class Value(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3),
                    ("text", ctypes.c_wchar_p), ("padding", ctypes.c_void_p)]

    ctypes.windll.ole32.CoInitialize(None)
    store = ctypes.c_void_p()
    ctypes.oledll.shell32.SHGetPropertyStoreFromParsingName(
        ctypes.c_wchar_p(path), None, 2, guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), ctypes.byref(store))
    methods = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(methods[2])
    set_value = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(Key),
                                   ctypes.POINTER(Value))(methods[6])
    commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(methods[7])
    try:
        key = Key(guid("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), 5)  # System.AppUserModel.ID
        set_value(store, ctypes.byref(key), ctypes.byref(Value(type=31, text=APP_ID)))
        commit(store)
    finally:
        release(store)


def self_test():
    """What a new version must manage before it replaces the old one: open a window and save a note."""
    global CONFIG, DEFAULT_NOTE
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        CONFIG, DEFAULT_NOTE = os.path.join(folder, "jot.json"), os.path.join(folder, "test.jot")
        root = tk.Tk()
        root.withdraw()
        app = Jot(root)
        app.insert("works")
        root.update()
        if app.save() and app.read(app.path) == "works":
            print(VERSION)
        root.destroy()


def installed_path():
    base = os.environ["LOCALAPPDATA"] if WINDOWS else os.path.join(HOME, ".local", "share")
    return os.path.join(base, "Jot", "jot.pyw")


def install():
    """Copy Jot to the user's programs and add desktop and menu shortcuts."""
    import shutil
    import subprocess
    target = installed_path()
    base = os.path.dirname(os.path.dirname(target))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    folder = os.path.dirname(target)
    if not (os.path.exists(target) and os.path.samefile(__file__, target)):
        shutil.copyfile(__file__, target)
        for name in ("jot.ico", "jot.png"):
            shutil.copyfile(os.path.join(HERE, name), os.path.join(folder, name))
    if WINDOWS:
        python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        icon = os.path.join(folder, "jot.ico")
        script = ("$w = New-Object -ComObject WScript.Shell;"
                  "foreach ($place in 'Desktop', 'Programs') {"  # Programs is the Start menu
                  "$s = $w.CreateShortcut([Environment]::GetFolderPath($place) + '\\Jot.lnk');"
                  "$s.TargetPath = $env:JOT_PY; $s.Arguments = '\"' + $env:JOT_APP + '\"';"
                  "$s.IconLocation = $env:JOT_ICON; $s.Save(); $s.FullName }")
        made = subprocess.run(["powershell", "-NoProfile", "-Command",
                               "[Console]::OutputEncoding = [Text.Encoding]::UTF8;" + script],
                              check=True, stdout=subprocess.PIPE, encoding="utf-8",
                              env={**os.environ, "JOT_PY": python, "JOT_APP": target, "JOT_ICON": icon})
        for shortcut in made.stdout.splitlines():
            set_shortcut_id(shortcut)
        import ctypes
        import winreg
        # Double-clicking a .jot file opens it in Jot, for this user only.
        for key, value in ((".jot", "Jot.Note"), ("Jot.Note", "Jot note"), (r"Jot.Note\DefaultIcon", icon),
                           (r"Jot.Note\shell\open\command", f'"{python}" "{target}" "%1"')):
            winreg.SetValue(winreg.HKEY_CURRENT_USER, "Software\\Classes\\" + key, winreg.REG_SZ, value)
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # tell Explorer
    else:
        entry = (f'[Desktop Entry]\nType=Application\nName=Jot\nComment=Lightweight notepad\n'
                 f'Exec="{sys.executable}" "{target}" %f\nIcon={os.path.join(folder, "jot.png")}\nStartupWMClass=Jot\n'
                 f'Categories=Utility;TextEditor;\nMimeType=text/markdown;text/plain;\n')
        places = [os.path.join(base, "applications")]
        if os.path.isdir(os.path.join(HOME, "Desktop")):
            places.append(os.path.join(HOME, "Desktop"))
        for place in places:
            os.makedirs(place, exist_ok=True)
            path = os.path.join(place, "jot.desktop")
            with open(path, "w", encoding="utf-8") as f:
                f.write(entry)
            os.chmod(path, 0o755)
    print("Installed to", target)


def main():
    if "--install" in sys.argv:
        return install()
    if "--version" in sys.argv:
        return print(VERSION)
    if "--self-test" in sys.argv:
        return self_test()
    if "--mcp" in sys.argv:
        return serve_mcp(sys.stdin.buffer, sys.stdout.buffer)
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if hand_over(path):
        return
    if WINDOWS:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    root = tk.Tk(className="Jot")
    try:
        if WINDOWS:
            root.iconbitmap(default=os.path.join(HERE, "jot.ico"))
        else:
            root.iconphoto(True, tk.PhotoImage(file=os.path.join(HERE, "jot.png")))
    except tk.TclError:
        pass  # a missing logo must not stop the notepad
    app = Jot(root, path)
    app.listen()
    if os.path.normcase(os.path.realpath(__file__)) == os.path.normcase(os.path.realpath(installed_path())):
        root.after(5000, app.watch_updates)  # a copy run from elsewhere is never replaced
    root.mainloop()


if __name__ == "__main__":
    main()
