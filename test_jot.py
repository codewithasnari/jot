"""Run: python test_jot.py   (needs a display; on a headless box: xvfb-run -a python3 test_jot.py)"""
import http.server
import os
import random
import socket
import tempfile
import threading
import time
import tkinter as tk
import types
import unittest
import zlib
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
jot = types.ModuleType("jot")
jot.__file__ = os.path.join(HERE, "jot.pyw")
SourceFileLoader("jot", jot.__file__).exec_module(jot)


if jot.WINDOWS:  # a desktop of their own, so the test windows cannot catch what someone is typing
    import ctypes
    ctypes.windll.user32.CreateDesktopW.restype = ctypes.c_void_p
    desktop = ctypes.windll.user32.CreateDesktopW("jot-test", None, None, 0, 0x10000000, None)
    if not ctypes.windll.user32.SetThreadDesktop(ctypes.c_void_p(desktop)):
        raise OSError("no separate desktop for the tests")


class Markdown(unittest.TestCase):
    def round_trips(self, seed):
        """Random formatting must survive save and load."""
        rnd = random.Random(seed)
        bits = ["a", "b c", " ", "*", "**", "~~", "\\", "\\\\", "<", "<u>", "</b>", "- ", "# ", "1. ", "[ ] ", "+", "é😀",
                "\t", "`", "``", "`x*`", "* * *", "</small>", "."]
        for _ in range(7500):
            runs = [("".join(rnd.choices(bits, k=rnd.randint(1, 3))),
                     "".join(sorted([c for c in "bisu" if rnd.random() < .3] + rnd.choice([[], [], *map(list, jot.PENS)])
                                    + rnd.choice([[], [], *map(list, jot.INKS)])))) for _ in range(rnd.randint(1, 4))]
            prefix = rnd.choice(["", "", "•\t", "\t☐\t", "☑\t", "12.\t"])
            runs = jot.merge([(prefix, "")] + runs)
            style = rnd.choice(list(jot.SIZES))
            md = jot.format_line(style, runs)
            self.assertEqual(jot.parse_line(md), (style, runs), md)

    def test_round_trips_1(self):
        self.round_trips(1)

    def test_round_trips_2(self):
        self.round_trips(2)

    def test_round_trips_3(self):
        self.round_trips(3)

    def test_round_trips_4(self):
        self.round_trips(4)

    def test_ordinary_text_is_not_escaped(self):
        for line in ("2 * 3 * 4", r"C:\new\file", "a_b <c> ~x", "-5 degrees", "#tag", "---", "\tcode", ""):
            self.assertEqual(jot.format_line(*jot.parse_line(line)), line)


    def test_other_programs_files_survive(self):
        for line in ("`<b>bold</b>` and `a*b*c`", r"a\.b \d+\.\d+", r"\\server\share", r"x \\\\", "*****", "~~~~~", "* * *",
                     r"\- not a list", r"1\. x", "1984. Orwell", "``a`b``", r"$\alpha$ \\", "_x_ [a](b_c) | t |", "***"):
            self.assertEqual(jot.format_line(*jot.parse_line(line)), line)

    def test_absurd_nesting_does_not_crash(self):
        line = "<b>" * 3000 + "x" + "</b>" * 3000
        self.assertIn("x", jot.parse_line(line)[1][0][0])


class Editor(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        jot.CONFIG = os.path.join(self.dir.name, "cfg", "jot.json")
        jot.DEFAULT_NOTE = os.path.join(self.dir.name, "Notes", "notes.jot")
        jot.system_dark = lambda: False
        self.root = tk.Tk()
        self.app = jot.Jot(self.root)
        self.root.update()

    def tearDown(self):
        if self.app.timer:
            self.root.after_cancel(self.app.timer)
        self.root.destroy()
        self.dir.cleanup()

    def key(self, keysym, state=0, char=""):
        e = types.SimpleNamespace(keysym=keysym, state=state, char=char)
        return self.app.on_key(e)

    def type(self, text):
        for c in text:
            self.key("Return") if c == "\n" else self.key("space" if c == " " else c, char=c)

    def ctrl(self, keysym, shift=False):
        self.key(keysym, jot.CTRL | (jot.SHIFT if shift else 0))

    def md(self):
        return self.app.text()

    def test_lists(self):
        self.ctrl("period")
        self.type("one\ntwo\n\nplain\n1. a\nb\nc")
        self.assertEqual(self.md(), "- one\n- two\nplain\n1. a\n2. b\n3. c")
        self.app.w.mark_set("insert", "4.end")
        self.type("\nnew")
        self.assertEqual(self.md().split("\n")[3:], ["1. a", "2. new", "3. b", "4. c"])
        self.key("Tab")
        self.assertEqual(self.md().split("\n")[3:], ["1. a", "\t1. new", "2. b", "3. c"])
        self.key("Tab", jot.SHIFT)
        self.ctrl("slash")
        self.assertEqual(self.md().split("\n")[4], "new")

    def test_checklist(self):
        self.type("[] milk")
        self.ctrl("Return")
        self.type("\neggs")
        self.assertEqual(self.md(), "- [x] milk\n- [ ] eggs")

    def test_headings_and_inline(self):
        self.ctrl("1")
        self.type("Title\nbody ")
        self.ctrl("b")
        self.type("bold")
        self.ctrl("b")
        self.type(" end")
        self.assertEqual(self.md(), "# Title\nbody **bold** end")
        self.ctrl("greater", shift=True)
        self.assertEqual(self.md().split("\n")[1], "### body **bold** end")
        self.ctrl("period", shift=True)  # some layouts report the unshifted key
        self.assertEqual(self.md().split("\n")[1], "## body **bold** end")

    def test_enter_after_heading_with_emoji(self):
        self.app.show("# hi 😀")
        self.app.w.mark_set("insert", "1.end")
        self.type("\nbody")
        self.assertEqual(self.md(), "# hi 😀\nbody")

    def test_highlighter(self):
        self.type("- one\ntwo")
        self.ctrl("a")
        self.ctrl("h")
        self.assertEqual(self.md(), "- <mark>one</mark>\n- <mark>two</mark>")
        self.assertEqual({look[1] for _, text, look in self.app.runs("1.0", "end") if text.strip() in ("•", "")},
                         {""})  # markers and line breaks stay clean
        self.ctrl("a")
        self.app.paint("h", "p", True)
        pink = '- <mark style="background:pink">one</mark>\n- <mark style="background:pink">two</mark>'
        self.assertEqual(self.md(), pink)
        self.app.save()
        self.app.open(self.app.path)
        self.assertEqual(self.md(), pink)
        self.ctrl("a")
        self.ctrl("h")
        self.assertEqual(self.md(), "- one\n- two")
        self.app.w.mark_set("insert", "end-1c")
        self.ctrl("h")
        self.type("x")
        self.ctrl("h")
        self.type("y\nz")
        self.assertEqual(self.md(), '- one\n- two<mark style="background:pink">x</mark>y\n- z')

    def test_bold_toggles_off_across_a_list(self):
        self.type("- one\ntwo")
        for expected in ("- **one**\n- **two**", "- one\n- two"):
            self.ctrl("a")
            self.ctrl("b")
            self.assertEqual(self.md(), expected)

    def test_real_word_keys(self):
        w = self.app.w
        w.focus_force()
        self.root.update()

        def press(*events):
            for event in events:
                w.event_generate(event)
                self.root.update()
        back, forward = "<Control-BackSpace>", "<Control-Delete>"
        self.app.show("- say **don't** stop 😀 now!\n- next", "1.end")
        for expected in ("say **don't** stop 😀 now", "say **don't** stop 😀 ", "say **don't** stop ", "say **don't** ",
                         "say "):
            press(back)
            self.assertEqual(self.md(), f"- {expected}\n- next")
        press("<Control-z>")
        self.assertEqual(self.md(), "- say **don't** \n- next")
        self.app.show("- one two\n- next", "1.6")
        for expected in ("- one \n- next", "- one next", "- one "):
            press(forward)
            self.assertEqual(self.md(), expected)
        press(forward)  # nothing left to delete
        self.assertEqual(self.md(), "- one ")
        press(back)
        self.assertEqual(self.md(), "- ")
        press(back)
        self.assertEqual(self.md(), "")
        press(back)
        self.app.show("a\nb", "2.0")
        press(back)
        self.assertEqual(self.md(), "ab")
        self.app.show("one two three", "1.end")
        press("<Control-Left>")
        self.assertEqual(w.index("insert"), "1.8")
        press("<Control-Shift-Left>")
        self.assertEqual(w.get("sel.first", "sel.last"), "two ")
        press(back)
        self.assertEqual(self.md(), "one three")
        self.app.show("- item", "1.end")
        press("<Shift-Home>")
        self.assertEqual(w.get("sel.first", "sel.last"), "item")

    def test_word_delete_in_find_box(self):
        self.ctrl("f")
        self.app.query.set("two words")
        self.app.entry.icursor("end")
        self.app.delete_query_word()
        self.assertEqual(self.app.query.get(), "two ")

    def test_right_click(self):
        w, popped = self.app.w, []
        menu = types.SimpleNamespace(tk_popup=lambda x, y: popped.append(1))
        self.app.show("hello world")
        self.root.update()
        w.tag_add("sel", "1.0", "1.5")
        for index, kept in (("1.2", True), ("1.8", False)):
            x, y, width, height = w.bbox(index)
            self.app.on_right_click(types.SimpleNamespace(x=x + 1, y=y + height // 2, x_root=0, y_root=0), menu)
            self.assertEqual(self.app.selected(), kept)
        self.assertEqual((w.index("insert"), len(popped)), ("1.8", 2))

    def test_text_color(self):
        self.type("word")
        self.ctrl("a")
        self.ctrl("h")
        self.ctrl("a")
        self.ctrl("h", shift=True)
        self.assertEqual(self.md(), '<mark><span style="color:red">word</span></mark>')
        self.ctrl("a")
        self.app.paint("shift+h", "B", True)
        self.assertEqual(self.md(), '<mark><span style="color:blue">word</span></mark>')
        self.ctrl("a")
        self.app.paint("shift+h", on=False)
        self.assertEqual(self.md(), "<mark>word</mark>")

    def test_font_choice(self):
        self.app.set_font(("Courier", 20, "bold"))
        again = self.app.font("", "").actual()
        self.assertEqual((again["weight"], self.app.size), ("normal", 20))
        self.assertEqual(self.app.font("", "").cget("size"), 20)

    def test_links_are_found(self):
        cases = {"see https://a.com/x?y=1, ok": "https://a.com/x?y=1", "(www.b.org)": "www.b.org",
                 "😀 http://c.de/W_(x).": "http://c.de/W_(x)", "[t](https://d.io/a)": "https://d.io/a",
                 "https:// awww.x.com": None}
        for text, link in cases.items():
            self.app.show(text)
            spans = [str(i) for i in self.app.w.tag_ranges("link")]
            self.assertEqual(self.app.w.get(*spans) if spans else None, link)
        self.app.show("")
        self.type("www.typed.com x")
        self.assertEqual(self.app.link_at("1.3"), "https://www.typed.com")
        self.assertIsNone(self.app.link_at("1.14"))
        self.assertEqual(self.md(), "www.typed.com x")

    def wait(self, done):
        end = time.time() + 15
        while not done():
            self.assertLess(time.time(), end)
            self.root.update()
            time.sleep(.01)

    def test_preview_shows_page_and_scales_picture(self):
        with open(os.path.join(HERE, "jot.png"), "rb") as f:
            png = f.read()
        pages = {"/": ("text/html; charset=utf-8", '<title>T</title><meta property="og:title" content="Hé &amp; co">'
                       '<meta name="description" content="About  it"><meta property="og:image" content="/p.png">'.encode()),
                 "/p.png": ("image/png", png), "/bad": ("text/html", b"<title>Only title</title>"
                                                         b'<meta property="og:image" content="file:///etc/passwd">')}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                kind, body = pages.get(self.path, (None, b""))
                self.send_response(200 if kind else 404)
                self.send_header("Content-Type", kind or "text/plain")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base, app = f"http://127.0.0.1:{server.server_port}", self.app
        try:
            self.root.geometry("500x600")
            app.show_preview(base + "/")
            self.wait(lambda: not app.loading and app.photo and not app.drawing)
            self.assertEqual((app.page_title.cget("text"), app.page_text.cget("text")), ("Hé & co", "About it"))
            before = app.photo.height()
            app.panes.sash_place(0, 0, 420)  # drag the divider down
            self.root.update()
            self.wait(lambda: not app.drawing)
            self.assertLess(app.photo.height(), before)
            for path, title, image in (("/bad", "Only title", None), ("/p.png", "p.png", png)):
                self.assertEqual(jot.fetch_page(base + path), (title, "", image))
            self.assertIn("404", jot.fetch_page(base + "/gone")[1])
            self.assertIn("No preview", jot.fetch_page("file:///etc/passwd")[1])
            self.key("Escape")
            self.assertFalse(app.preview.winfo_manager())
        finally:
            server.shutdown()
            server.server_close()

    def test_real_link_clicks(self):
        w, seen = self.app.w, []
        self.app.show_preview = lambda url: seen.append(("preview", url))
        self.app.browse = lambda url: seen.append(("open", url))
        self.app.show("go https://a.com now")
        self.root.geometry("500x400")
        self.root.update()
        for index, state in (("1.6", 0), ("1.6", 4), ("1.1", 0), ("1.end", 0)):
            x, y, width, height = w.bbox(index)
            x, y = x + 2, y + height // 2
            for event in ("<Motion>", "<Button-1>", "<ButtonRelease-1>"):
                extra = 0x100 if "Release" in event else 0
                w.event_generate(event, x=x, y=y, state=state | extra)
                self.root.update()
        self.assertEqual(seen, [("preview", "https://a.com"), ("open", "https://a.com")])

    def test_real_tab_drag(self):
        self.ctrl("n")
        self.root.update()
        first, second = self.app.tabs
        label = self.app.boxes[first].winfo_children()[0]
        far = self.app.boxes[second].winfo_rootx() + self.app.boxes[second].winfo_width() - 3
        label.event_generate("<Button-1>", x=3, y=3)
        for x in (far, far - 1):
            label.event_generate("<B1-Motion>", x=x - label.winfo_rootx(), y=3, rootx=x, rooty=label.winfo_rooty())
            self.root.update()
        label.event_generate("<ButtonRelease-1>", x=3, y=3)
        self.root.update()
        self.assertEqual((self.app.tabs, self.app.path), ([second, first], first))

    def test_broken_picture_is_ignored(self):
        self.assertIsNone(jot.picture(self.root, b"not a picture", (100, 100)))

    def rename_to(self, name, path=None):
        jot.simpledialog.askstring = lambda *a, **k: name
        self.app.rename(path)

    def test_rename(self):
        errors = []
        jot.messagebox.showerror = lambda *a: errors.append(a[1])
        self.type("one")
        self.ctrl("n")
        self.rename_to("Empty")  # has no file yet
        self.type("two")
        self.rename_to("Plans.jot")
        self.type("?")
        jot.messagebox.askyesno = lambda *a: self.fail(a)  # a rename is not a change by another program
        self.app.save()
        self.key("BackSpace")
        self.assertEqual(self.names(), ["notes.jot", "Plans.jot"])
        self.rename_to("plans")
        self.rename_to("Shop", self.app.tabs[0])  # a tab in the background
        self.assertEqual((self.names(), errors), (["Shop.jot", "plans.jot"], []))
        for bad in ("shop" if jot.WINDOWS else "Shop", "a/b", "a:b", "nul", "..\\x"):
            self.rename_to(bad)
        self.assertEqual((self.names(), len(errors)), (["Shop.jot", "plans.jot"], 5))
        self.rename_to(None)
        self.type("!")
        self.app.save()
        folder = os.path.join(self.dir.name, "Notes")
        self.assertEqual(sorted(os.listdir(folder)), ["Shop.jot", "plans.jot"])
        with open(self.app.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "two!")
        self.ctrl("Tab")
        self.ctrl("z")
        self.assertEqual(self.md(), "")  # undo survived the rename

    def test_delete_note(self):
        binned = []

        def fake(path):
            with open(path, encoding="utf-8") as f:
                binned.append(f.read())
            os.remove(path)
        real, jot.trash = jot.trash, fake
        try:
            self.type("one")
            self.ctrl("n")
            self.type("two")
            first, second = self.app.tabs
            jot.messagebox.askyesno = lambda *a: False
            self.app.delete_note()
            self.assertEqual((len(self.app.tabs), binned), (2, []))
            jot.messagebox.askyesno = lambda *a: True
            self.app.delete_note()
            self.assertEqual((self.app.tabs, self.md(), binned), ([first], "one", ["two"]))
            self.app.delete_note()  # the last one: the window stays, with an empty note
            self.assertEqual((len(self.app.tabs), self.md(), binned), (1, "", ["two", "one"]))
            self.app.save()
            self.assertEqual(os.listdir(os.path.dirname(first)), [])  # nothing came back
        finally:
            jot.trash = real

    @unittest.skipIf(jot.WINDOWS, "would leave a file in the real Recycle Bin")
    def test_linux_trash(self):
        os.environ["XDG_DATA_HOME"] = self.dir.name
        path = os.path.join(self.dir.name, "é x.jot")
        for text in ("1", "2"):
            with open(path, "w") as f:
                f.write(text)
            jot.trash(path)
        base = os.path.join(self.dir.name, "Trash")
        self.assertEqual(sorted(os.listdir(base + "/files")), ["é x 2.jot", "é x.jot"])
        with open(base + "/info/é x.jot.trashinfo") as f:
            self.assertIn("%C3%A9%20x.jot\n", f.read())

    def test_dark_mode(self):
        for theme in jot.THEMES.values():
            self.assertEqual(len(set(theme.values())), len(theme))
        app = self.app
        app.show("- [x] a\nb <mark>c</mark> https://a.com")
        before = self.md()

        def colors(widget):
            out = [(str(widget), k, str(widget.cget(k))) for k in widget.keys() if str(widget.cget(k)).startswith("#")]
            return out + [c for child in widget.winfo_children() for c in colors(child)]
        light = colors(self.root)
        self.ctrl("d")
        self.assertTrue(jot.C.dark)
        self.assertEqual(app.w.cget("bg"), jot.THEMES[True]["paper"])
        self.assertEqual(app.w.tag_cget("r::y", "background"), jot.PENS["y"][3])
        left = {c for _, _, c in colors(self.root)} & set(jot.THEMES[False].values())
        self.assertEqual(left, set())
        self.root.update()
        app.remember()
        with open(jot.CONFIG, encoding="utf-8") as f:
            self.assertIn('"dark": true', f.read())
        self.ctrl("d")
        self.assertEqual((colors(self.root), self.md()), (light, before))

    def test_replace(self):
        self.app.run(lambda: self.app.show("- **Cat** cat 😀 cat\n1. scatter\n• "))
        self.ctrl("r")
        self.app.query.set("cat")
        self.app.new_text.set("catcat")
        self.app.run(self.app.replace_one)
        self.assertEqual(self.md().split("\n")[0], "- **catcat** cat 😀 cat")
        self.assertEqual(self.app.found.cget("text"), "3 of 5")
        self.ctrl("z")
        self.app.new_text.set("dog")
        self.app.run(self.app.replace_all)
        self.assertEqual(self.md().split("\n")[:2], ["- **dog** dog 😀 dog", "1. sdogter"])
        self.assertEqual(self.app.found.cget("text"), "4 replaced")
        self.ctrl("z")
        self.assertEqual(self.md().split("\n")[0], "- **Cat** cat 😀 cat")
        self.app.query.set("1.")
        self.assertEqual(self.app.found.cget("text"), "No matches")  # list numbers are not text

    def test_search_all_notes(self):
        self.type("nothing")
        self.app.save()
        path = os.path.join(self.dir.name, "Notes", "old.jot")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Trip\n- buy **mi**lk")
        with open(os.path.join(self.dir.name, "Notes", "bad.txt"), "wb") as f:
            f.write(b"\xff\xfe\x00")
        self.ctrl("f", shift=True)
        window = self.app.search_window
        self.assertEqual(sorted(os.path.basename(p) for p, _ in window.hits), ["notes.jot", "old.jot"])
        window.query.set("MILK")
        path = os.path.realpath(path)  # Windows may give a short form of the temp folder
        self.assertEqual(window.hits, [(path, 2)])
        window.go()
        self.assertEqual((self.app.path, self.app.w.index("insert")), (path, "2.6"))
        self.assertEqual(self.app.found.cget("text"), "1 of 1")

    def load(self, text, name="x.md"):
        path = os.path.join(self.dir.name, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        self.app.open(path)
        return path

    def test_replace_all_while_numbers_change(self):
        self.load("\n".join(["1. foo foo"] * 12))
        self.app.query.set("foo")
        self.app.new_text.set("bar")
        self.app.run(self.app.replace_all)
        self.assertEqual(self.md(), "\n".join(f"{n}. bar bar" for n in range(1, 13)))

    def test_code_block_is_left_alone(self):
        self.type("```\n# install\n- name: y\n1. z\n```")
        self.assertEqual(self.md(), "```\n# install\n- name: y\n1. z\n```")
        self.load("- a\n- [x] b\n```")  # closing a block later must not change what is in it
        self.app.w.insert("1.0", "```\n")
        self.assertEqual(self.md(), "```\n- a\n- [x] b\n```")

    def test_plain_text_keeps_typed_lists(self):
        self.load("", "todo.txt")
        self.type("- milk\n1. one\n[] x")
        self.assertEqual(self.md(), "- milk\n1. one\n[] x")

    def test_indent_of_other_programs(self):
        for spaces in (2, 3, 4):
            self.load("- a\n" + " " * spaces + "- b\n" + " " * spaces * 2 + "- c")
            self.app.w.insert("end-1c", "!")
            self.assertEqual(self.md(), "- a\n\t- b\n\t\t- c!")

    def test_years_are_not_renumbered(self):
        self.load("1984. Orwell\n2001. Clarke")
        self.app.fix(2)
        self.assertEqual(self.md(), "1984. Orwell\n2001. Clarke")

    def test_list_markers_do_not_leak_into_text(self):
        for before, at, keys, after in (
                ("text\n- item", "1.end", ["Delete"], "textitem"),
                ("1. one\n2. two\n3. x", "1.end", ["Delete"], "1. onetwo\n2. x"),
                ("a\n- item", "2.1", ["BackSpace"], "a\nitem"),
                ("a\n- item", "2.1", ["Return"], "a\n- \n- item"),
                ("a\n- item", "2.2", ["Left", "BackSpace"], "\n- item")):
            self.load(before)
            self.app.w.mark_set("insert", at)
            for key in keys:
                if self.key(key) != "break" and key == "BackSpace":
                    self.app.w.delete("insert-1c")
            self.assertEqual(self.md(), after, before)
        for start, end, after in (("1.1", "2.0", "aitem\n- z"), ("1.1", "2.1", "aitem\n- z"), ("1.0", "2.0", "- item\n- z"),
                                  ("2.1", "2.3", "ab\n- tem\n- z"), ("2.3", "3.1", "ab\n- iz")):
            self.load("ab\n- item\n- z")
            self.app.w.tag_add("sel", start, end)
            self.key("Delete")
            self.assertEqual(self.md(), after, (start, end))

    def test_small_list_edits(self):
        app = self.app
        self.load("2024. Review\n1. a\n2. b")
        app.w.mark_set("insert", "end-1c")
        self.type("\nc")
        self.assertEqual(self.md(), "2024. Review\n1. a\n2. b\n3. c")
        self.load("\n- item\n- two")
        app.w.mark_set("insert", "1.0")
        self.key("Delete")
        self.assertEqual(self.md(), "- item\n- two")
        self.load("1. one\n2. two\n3. three")
        app.w.tag_add("sel", "1.0", "2.0")
        self.key("Delete")
        self.assertEqual(self.md(), "1. two\n2. three")
        self.load("a\n- item")
        app.w.tag_add("sel", "2.0", "2.1")
        self.key("BackSpace")
        self.assertEqual(self.md(), "a\nitem")
        self.load("a\n- item")
        app.w.mark_set("insert", "1.end")
        self.key("Right")
        self.assertEqual(app.w.index("insert"), "2.2")

    def test_conflict_is_asked_once(self):
        path = self.load("x")
        with open(path, "w") as f:
            f.write("theirs")
        os.utime(path, (1, 1))
        os.chmod(path, 0o444)
        asked = []
        jot.messagebox.askyesno = lambda *a: asked.append(1) or True
        self.type("y")
        self.assertEqual((self.app.save(), self.app.save(), len(asked)), (False, False, 1))
        os.chmod(path, 0o644)
        self.assertTrue(self.app.save())

    def history(self):
        """Undo to the start and redo to the end, returning every text seen on the way back."""
        self.app.snapshot()
        seen = [self.md()]
        while self.app.steps:
            self.ctrl("z")
            seen.append(self.md())
        for text in reversed(seen[:-1]):
            self.ctrl("y")
            self.assertEqual(self.md(), text)
        return seen

    def test_undo_goes_word_by_word(self):
        self.type("one two  three.\nfour")
        for _ in range(7):
            self.key("BackSpace")
        self.assertEqual(self.md(), "one two  thre")
        self.assertEqual(self.history(), [
            "one two  thre", "one two  three.", "one two  three.\n", "one two  three.\nfour", "one two  three.\n",
            "one two  three.", "one two  ", "one ", ""])

    def test_undo_is_not_cut_by_autosave(self):
        self.type("hel")
        self.app.save()
        self.type("lo")
        self.assertEqual(self.history(), ["hello", ""])

    def test_undo_separates_places_and_puts_cursor_back(self):
        self.type("aaa bbb")
        self.app.w.mark_set("insert", "1.1")
        self.type("x")
        self.app.w.mark_set("insert", "1.end")
        self.type("y")
        self.ctrl("z")
        self.assertEqual((self.md(), self.app.w.index("insert")), ("axaa bbb", "1.8"))
        self.ctrl("z")
        self.assertEqual((self.md(), self.app.w.index("insert")), ("aaa bbb", "1.1"))

    def test_typing_after_undo_drops_redo_only_then(self):
        self.type("a b")
        self.ctrl("z")
        self.ctrl("equal")  # zooming is not an edit
        self.ctrl("y")
        self.assertEqual(self.md(), "a b")
        self.ctrl("z")
        self.type("c")
        self.ctrl("y")
        self.assertEqual(self.md(), "a c")

    def test_many_undo_steps(self):
        self.type("".join(f"w{i}\n" for i in range(300)))  # a step for each word and each Enter
        for _ in range(500):
            self.ctrl("z")
        self.assertEqual(self.md(), "".join(f"w{i}\n" for i in range(50)))

    def test_undo_any_mix_of_actions(self):
        for seed in range(int(os.environ.get("JOT_SEEDS", "6"))):
            rnd, app = random.Random(seed), self.app
            self.load("# T\n- a **b**\n1. x\n2. y\n```\n- raw\n```\nend")
            start = self.md()
            app.query.set("a")
            app.new_text.set("zz")
            actions = [lambda: self.type(rnd.choice(["ab c", " ", "x", "- ", "3. ", "`", "\n", "😀"])),
                       lambda: self.key(rnd.choice(["BackSpace", "Delete", "Return", "Tab"])),
                       lambda: self.ctrl(rnd.choice(["b", "h", "1", "period", "slash", "l", "BackSpace", "Delete", "v", "c", "x"])),
                       lambda: app.run(rnd.choice([app.replace_one, app.replace_all])), app.save,
                       lambda: self.ctrl(rnd.choice(["z", "y"]))]
            for _ in range(60):
                w = app.w
                w.tag_remove("sel", "1.0", "end")
                last = int(w.index("end-1c").split(".")[0])
                w.mark_set("insert", app.snap(f"{rnd.randint(1, last)}.{rnd.randint(0, 6)}"))
                if rnd.random() < .3:
                    w.tag_add("sel", *sorted((w.index("insert"), app.snap(f"{rnd.randint(1, last)}.2")),
                                             key=lambda i: tuple(map(int, i.split(".")))))
                rnd.choice(actions)()
                self.assertEqual("\n".join(app.now()), app.text())  # the quick way must agree with the full one
            app.snapshot()
            self.assertEqual(self.history()[-1], start)

    def test_undo_reaches_past_an_outside_change(self):
        path = self.load("mine")
        self.type("x")
        self.app.save()
        with open(path, "w") as f:
            f.write("theirs")
        os.utime(path, (1, 1))
        self.app.on_focus(None)
        self.assertEqual(self.md(), "theirs")
        self.ctrl("z")
        self.assertEqual(self.md(), "xmine")
        self.ctrl("z")
        self.assertEqual(self.md(), "mine")

    def test_undo_survives_naming_a_note(self):
        self.app.new()
        self.type("one two")
        jot.filedialog.asksaveasfilename = lambda **k: os.path.join(self.dir.name, "named.jot")
        self.ctrl("s")
        self.ctrl("z")
        self.assertEqual(self.md(), "one ")

    def test_numbered_list_from_any_number(self):
        self.type("5. five\nsix")
        self.assertEqual(self.md(), "5. five\n6. six")

    def test_erased_text_can_be_brought_back(self):
        app, long = self.app, "- **keep** this important text " + "word " * 20
        self.load(long)
        for _ in range(12):  # slowly, with a save after each bit
            app.w.delete("end-9c", "end-1c")
            self.root.update()
            app.save()
        app.w.delete("1.0", "end")
        self.root.update()
        app.save()
        path = app.path
        app.open(path)  # as after a restart: undo is empty
        self.assertEqual((self.md(), app.steps), ("", []))
        app.open_versions()
        window = app.versions_window
        texts = []
        for i in range(window.box.size()):
            window.box.selection_clear(0, "end")
            window.box.selection_set(i)
            window.preview()
            texts.append(window.view.get("1.0", "end-1c"))
        best = max(range(len(texts)), key=lambda i: len(texts[i]))
        self.assertIn("keep this important text", texts[best])
        window.box.selection_clear(0, "end")
        window.box.selection_set(best)
        window.restore()
        self.assertEqual(self.md(), long)
        self.ctrl("z")
        self.assertEqual(self.md(), "")

    def test_versions_follow_a_rename_and_stay_few(self):
        path = self.load("x" * 100)
        self.app.tabs[0] = self.app.path
        for i in range(130):
            jot.store_version(self.app.path, f"text {i}")
        self.assertEqual(len(jot.list_versions(self.app.path)), 100)
        self.rename_to("other")
        self.assertEqual(len(jot.list_versions(self.app.path)), 100)
        self.assertEqual(jot.list_versions(os.path.realpath(path)), [])

    def test_replaced_files_are_kept(self):
        target = os.path.join(self.dir.name, "old.jot")
        with open(target, "w") as f:
            f.write("old text")
        jot.filedialog.asksaveasfilename = lambda **k: target
        self.type("new")
        self.app.save_as()
        folder = jot.version_folder(os.path.realpath(target))
        with open(os.path.join(folder, jot.list_versions(os.path.realpath(target))[0])) as f:
            self.assertEqual(f.read(), "old text")

    def test_word_delete_at_start_and_after_emoji(self):
        self.load("hello")
        self.app.w.mark_set("insert", "1.0")
        self.ctrl("BackSpace")
        self.assertEqual(self.md(), "hello")
        self.app.query.set("😀 cat dog")
        self.app.entry.icursor("end")
        self.app.delete_query_word()
        self.assertEqual(self.app.query.get(), "😀 cat ")

    def test_rename_does_not_hide_an_outside_change(self):
        path = self.load("mine")
        self.app.tabs[0] = self.app.path
        with open(path, "w") as f:
            f.write("theirs")
        os.utime(path, (1, 1))
        self.rename_to("new")
        asked = []
        jot.messagebox.askyesno = lambda *a: asked.append(1) or False
        self.type("!")
        self.app.save()
        self.assertEqual((len(asked), self.md()), (1, "theirs"))

    def test_new_date_alone_changes_nothing(self):
        path = self.load("a\nb\nc")
        self.app.w.mark_set("insert", "2.1")
        self.type("x")
        self.app.save()
        steps = len(self.app.steps)
        os.utime(path, (1, 1))
        self.app.on_focus(None)
        self.assertEqual((len(self.app.steps), self.app.w.index("insert")), (steps, "2.2"))
        os.utime(path, (2, 2))
        jot.messagebox.askyesno = lambda *a: self.fail("asked")
        self.type("y")
        self.assertTrue(self.app.save())

    def test_unreadable_file_is_reported_once(self):
        path = self.load("ok")
        with open(path, "wb") as f:
            f.write(b"\xff\xfe")
        os.utime(path, (1, 1))
        shown = []
        jot.messagebox.showerror = lambda *a: shown.append(1)
        for _ in range(5):
            self.app.on_focus(None)
        self.assertEqual((len(shown), self.md()), (1, "ok"))

    def test_failed_save_as_keeps_formatting(self):
        self.app.show("**bold** plain")
        self.app.save()
        blocker = os.path.join(self.dir.name, "file")
        open(blocker, "w").close()
        jot.filedialog.asksaveasfilename = lambda **k: os.path.join(blocker, "x.txt")
        self.app.save_as()
        self.assertIn("NOT SAVED", self.app.status.cget("text"))
        self.app.w.mark_set("insert", "end")
        self.type("!")
        self.ctrl("z")
        self.assertEqual(self.md(), "**bold** plain")
        self.assertTrue(self.app.save())
        self.assertNotIn("NOT SAVED", self.app.status.cget("text"))

    def test_read_only_note(self):
        path = self.load("x")
        os.chmod(path, 0o444)
        self.type("y")
        self.assertFalse(self.app.save())
        self.assertFalse(os.path.exists(path + ".jot-tmp"))
        os.chmod(path, 0o644)
        self.assertTrue(self.app.save())

    def test_one_search_window_and_missing_note(self):
        self.type("x")
        self.app.save()
        for _ in range(3):
            self.app.open_search()
        self.assertEqual(sum(isinstance(c, tk.Toplevel) for c in self.root.winfo_children()), 1)
        window = self.app.search_window
        window.hits[0] = (os.path.join(self.dir.name, "gone.jot"), None)
        window.go()
        self.assertEqual(len(self.app.tabs), 1)

    def test_f3_opens_find(self):
        self.app.query.set("x")
        self.app.close_find()
        self.key("F3")
        self.assertTrue(self.app.findbar.winfo_manager())

    def test_huge_picture_is_refused(self):
        def chunk(kind, data):
            return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
        side = (20000).to_bytes(4, "big")
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", side * 2 + b"\x01\0\0\0\0")
               + chunk(b"IDAT", zlib.compress(b"\0" * 2501 * 20000)) + chunk(b"IEND", b""))
        start = time.time()
        self.assertIsNone(jot.picture(self.root, png, (200, 200)))
        self.assertLess(time.time() - start, .5)

    def test_hand_over_ignores_floods(self):
        self.app.listen()
        with open(jot.port_file()) as f:
            port, token = f.read().split()
        with socket.create_connection(("127.0.0.1", int(port))) as c:
            c.settimeout(10)
            flooded = []

            def flood():
                try:
                    for _ in range(200):
                        c.sendall(b"x" * 65536)
                except OSError:
                    flooded.append("closed")
            thread = threading.Thread(target=flood)
            thread.start()
            self.wait(lambda: not thread.is_alive())
            thread.join(10)
            self.assertEqual(flooded, ["closed"])
        with socket.create_connection(("127.0.0.1", int(port))) as c:
            c.sendall(jot.json.dumps([token, 5]).encode() + b"\n")
            self.wait(lambda: not self.root.update() and True)

    def offered(self, **found):
        found = {"version": "9.0.0", "notes": "Faster", "url": "https://x/jot.pyw", "digest": "", **found}
        jot.latest_release = lambda: found
        self.app.check_updates()
        self.wait(lambda: not self.app.checking)

    def buttons(self):
        return {b.cget("text"): b for b in self.app.offer.winfo_children() if b.winfo_class() == "Button"} if self.app.offer else {}

    def test_update_can_be_refused(self):
        real = jot.latest_release
        self.addCleanup(setattr, jot, "latest_release", real)
        self.offered(version=jot.VERSION)
        self.assertEqual(self.buttons(), {})
        self.offered()
        self.assertEqual(set(self.buttons()), {"Update", "What's new", "Not now", "Skip this version"})
        self.buttons()["Not now"].invoke()
        self.assertIsNone(self.app.offer)
        self.offered()
        self.buttons()["Skip this version"].invoke()
        self.offered()
        self.assertIsNone(self.app.offer)
        with open(jot.CONFIG) as f:
            self.assertEqual(jot.json.load(f)["skip"], "9.0.0")
        self.offered(version="9.0.1")
        self.assertIn("Update", self.buttons())
        calls = []
        self.app.check_updates = lambda: calls.append(1)
        self.app.watch_updates()  # checked a moment ago
        self.app.cfg["checked"] = 0
        self.app.watch_updates()
        self.app.auto_update.set(False)
        self.app.watch_updates()
        self.assertEqual(calls, [1])

    def test_update_bar_fits_a_narrow_window(self):
        self.addCleanup(setattr, jot, "latest_release", jot.latest_release)
        rows = []
        for width in (1000, 420, 260):
            self.root.geometry(f"{width}x400")
            self.root.update()
            if not self.app.offer:
                self.offered()
            for _ in range(3):
                self.root.update()
            buttons = self.buttons().values()
            for b in buttons:
                self.assertTrue(b.winfo_viewable())
                self.assertGreaterEqual(b.winfo_width(), b.winfo_reqwidth())
                self.assertLessEqual(b.winfo_rootx() + b.winfo_width(), self.root.winfo_rootx() + self.root.winfo_width())
            rows.append(len({b.winfo_rooty() for b in buttons}))
        self.assertEqual(rows[0], 1)
        self.assertGreater(rows[2], 1)

    def test_update_replaces_only_with_a_working_version(self):
        import hashlib
        self.addCleanup(setattr, jot, "download", jot.download)
        target = os.path.join(self.dir.name, "jot.pyw")

        def attempt(code, digest=None):
            with open(target, "w") as f:
                f.write("old")
            jot.download = lambda url, limit: code
            problem = jot.install_update({"version": "9.0.0", "url": "https://x", "digest": digest or
                                          "sha256:" + hashlib.sha256(code).hexdigest()}, target)
            with open(target) as f:
                return problem, f.read(), os.path.exists(target + ".new")
        self.assertEqual(attempt(b"print('9.0.0')"), (None, "print('9.0.0')", False))
        with open(target + ".old") as f:
            self.assertEqual(f.read(), "old")
        for bad in (attempt(b"print('9.0.0')", "sha256:0"), attempt(b"broken("), attempt(b"print('8.0.0')")):
            self.assertTrue(bad[0])
            self.assertEqual(bad[1:], ("old", False))
        self.assertTrue(jot.newer("1.10.0", "1.9.9"))
        self.assertFalse(jot.newer("1.0", "1.0.0"))

    def mcp(self, *messages):
        import io
        out = io.BytesIO()
        jot.serve_mcp([m if isinstance(m, bytes) else jot.json.dumps({"jsonrpc": "2.0", **m}).encode() for m in messages], out)
        return [jot.json.loads(line) for line in out.getvalue().splitlines()]

    def tool(self, name, /, **arguments):
        result = self.mcp({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})[0]["result"]
        return result["isError"], result["content"][0]["text"]

    def test_mcp_tools(self):
        self.assertEqual(self.tool("create_note", name="Shop", text="- milk 😀"), (False, "Created Shop.jot."))
        self.assertTrue(self.tool("create_note", name="Shop", text="gone")[0])
        self.assertEqual(self.tool("add_to_note", name="Shop.jot", text="- eggs"), (False, "Added to Shop.jot."))
        self.assertEqual(self.tool("read_note", name="Shop"), (False, "- milk 😀\n- eggs"))
        self.assertEqual(self.tool("search_notes", text="EGG"), (False, "Shop.jot, line 2: - eggs"))
        self.assertIn("Shop.jot", self.tool("list_notes")[1])
        self.assertEqual(len(jot.list_versions(jot.note_file("Shop"))), 1)
        self.tool("create_note", name="Long", text="\n".join(["x" * 100] * 600))
        self.assertIn("start_line 496", self.tool("read_note", name="Long")[1])

    def test_mcp_stays_in_the_notes_folder(self):
        with open(os.path.join(self.dir.name, "secret.txt"), "w") as f:
            f.write("secret")
        for name in ("../secret.txt", "..\\secret.txt", os.path.join(self.dir.name, "secret.txt"), "", ".", "..", "nul.txt", "a:b.txt"):
            for tool, more in (("read_note", {}), ("create_note", {"text": "x"}), ("add_to_note", {"text": "x"})):
                self.assertTrue(self.tool(tool, name=name, **more)[0], name)
        if not jot.WINDOWS:
            os.makedirs(os.path.dirname(jot.DEFAULT_NOTE), exist_ok=True)
            os.symlink(os.path.join(self.dir.name, "secret.txt"), os.path.join(os.path.dirname(jot.DEFAULT_NOTE), "link.txt"))
            self.assertTrue(self.tool("read_note", name="link.txt")[0])
            self.assertNotIn("link", self.tool("list_notes")[1])

    def test_mcp_protocol(self):
        answers = self.mcp({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                           {"method": "notifications/initialized"}, {"id": "a", "method": "tools/list"},
                           {"id": 3, "method": "nope"}, b"garbage", b"[]", {"id": 4, "method": "ping"})
        self.assertEqual(answers[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual((answers[1]["id"], len(answers[1]["result"]["tools"])), ("a", 5))
        self.assertEqual([a.get("error", {}).get("code") for a in answers[2:]], [-32601, -32700, -32700, None])
        self.assertTrue(self.tool("read_note", name=5)[0])
        self.assertTrue(self.tool("read_note", name="x", extra="y")[0])

    def test_text_tk_has_not_reported_yet_is_saved(self):
        app, path = self.app, self.load("one\ntwo")
        app.w.insert("1.0", "PASTED ")  # as a middle-click does, with the change event still waiting
        app.undo()
        self.assertEqual(self.md(), "one\ntwo")
        app.redo()
        self.assertEqual(self.md(), "PASTED one\ntwo")
        app.w.insert("2.0", "MORE ")
        app.save()
        with open(path) as f:
            self.assertEqual(f.read(), "PASTED one\nMORE two")

    def versions(self, path=None):
        path = path or self.app.path
        out = []
        for name in jot.list_versions(path):
            with open(os.path.join(jot.version_folder(path), name), encoding="utf-8") as f:
                out.append(f.read())
        return out

    def test_replaced_text_and_outside_changes_keep_a_version(self):
        old = "a careful paragraph that took quite some time to write down"
        path = self.load(old)
        self.app.kept = jot.time.time()
        self.app.w.delete("1.0", "end")
        self.app.w.insert("1.0", "x" * 200)
        self.app.save()
        self.assertIn(old, self.versions())
        with open(path, "w") as f:
            f.write("older copy")
        os.utime(path, (1, 1))
        self.app.on_focus(None)
        self.assertEqual(self.md(), "older copy")
        self.assertIn("x" * 200, self.versions())
        self.assertGreater(jot.lost_letters(old, old.replace("a", "o")), 20)
        self.assertEqual(jot.lost_letters("hel wor\nmoved line", "moved line\nhello world"), 0)

    def test_ordinary_writing_keeps_few_versions(self):
        self.load("start")
        self.app.kept = jot.time.time()
        for i in range(60):
            self.type(f" word{i} an")
            self.app.save()  # in the middle of a word
            self.type("other")
            self.app.save()
        self.assertLessEqual(len(self.versions()), 1)

    def test_rename_onto_a_name_with_history(self):
        self.load("mine")
        self.app.tabs[0] = self.app.path
        other = os.path.join(os.path.dirname(self.app.path), "other" + os.path.splitext(self.app.path)[1])
        jot.store_version(self.app.path, "my old text")
        jot.store_version(other, "a deleted note")
        self.rename_to("other")
        self.assertEqual(set(self.versions(other)), {"my old text", "a deleted note"})

    def test_lines_that_only_look_like_fences(self):
        for fence in ("\\`\\`\\`", "\\```", "**```**", "# ```"):
            text = f"{fence}\n**bold**\n{fence}\nend"
            self.load(text)
            self.app.w.mark_set("insert", "4.end")
            self.type("x")
            self.assertEqual(self.md(), text + "x")
        self.load("```\n**raw**\n```")
        self.assertEqual(self.app.w.get("2.0", "2.end"), "**raw**")

    def test_new_version_must_open_its_window(self):
        import subprocess
        import sys
        run = subprocess.run([sys.executable, os.path.join(HERE, "jot.pyw"), "--self-test"], stdout=subprocess.PIPE, timeout=30)
        self.assertEqual(run.stdout.decode().strip(), jot.VERSION)

    def test_waiting_restart_is_not_offered_again(self):
        self.addCleanup(setattr, jot, "latest_release", jot.latest_release)
        self.addCleanup(setattr, jot, "install_update", jot.install_update)
        jot.install_update = lambda found: None
        self.offered()
        self.buttons()["Update"].invoke()
        self.wait(lambda: "Restart now" in self.buttons())
        self.offered()
        self.assertIn("Restart now", self.buttons())
        self.offered(version="9.1.0")
        self.assertIn("Update", self.buttons())

    def test_mcp_odd_input(self):
        self.assertTrue(self.tool("create_note", name="Odd", text="\ud800")[0])
        self.assertFalse(self.tool("create_note", name="Odd", text="fine")[0])
        self.assertTrue(self.tool("add_to_note", name="Odd", text="\ud800")[0])
        self.assertEqual(self.tool("read_note", name="Odd"), (False, "fine"))
        self.tool("create_note", name="Wide", text="x" * 300000)
        self.assertLess(len(self.tool("read_note", name="Wide")[1]), 50100)
        with open(os.path.join(os.path.dirname(jot.DEFAULT_NOTE), "Odd"), "w"):
            pass
        self.assertEqual(self.tool("list_notes")[1].count("Odd"), 1)
        self.assertEqual(self.mcp({"id": 7, "method": "tools/list", "params": [1]})[0]["id"], 7)

    def test_stray_file_among_versions(self):
        path = self.load("text")
        folder = jot.version_folder(os.path.realpath(path))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "99999999-999999-000"), "w"):
            pass
        self.assertTrue(self.app.open(path))

    def test_drag_and_reopen_tabs(self):
        self.type("a")
        for text in ("b", "c"):
            self.ctrl("n")
            self.type(text)
        self.app.save()
        self.root.update()
        first, _, last = self.app.tabs
        box = self.app.boxes[last]
        self.app.drag_tab(first, box.winfo_rootx() + box.winfo_width() - 2)
        self.assertEqual(self.app.tabs[-1], first)
        self.app.drag_tab(first, box.winfo_rootx() - 5000)
        self.assertEqual(self.app.tabs[0], first)
        self.app.drop_tab(first)
        self.assertEqual(self.md(), "a")
        self.ctrl("w")
        self.assertNotIn(first, self.app.tabs)
        self.ctrl("t", shift=True)
        self.assertEqual((self.app.path, self.md()), (first, "a"))
        self.ctrl("t", shift=True)  # nothing left
        self.assertEqual(len(self.app.tabs), 3)

    def test_undo_restores_formatting(self):
        self.type("hello")
        self.ctrl("a")
        self.ctrl("b")
        self.ctrl("x")
        self.assertEqual(self.md(), "")
        self.ctrl("z")
        self.assertEqual(self.md(), "**hello**")
        self.ctrl("z")
        self.assertEqual(self.md(), "hello")
        self.ctrl("y")
        self.assertEqual(self.md(), "**hello**")

    def test_copy_paste_keeps_formatting(self):
        self.type("- hi")
        self.ctrl("a")
        self.ctrl("i")
        self.ctrl("c")
        self.app.w.tag_remove("sel", "1.0", "end")
        self.app.w.mark_set("insert", "end")
        self.type("\n\n")
        self.ctrl("v")
        self.assertEqual(self.md(), "- *hi*\n- *hi*")

    def test_zoom(self):
        before = self.app.font("", "").actual("size")
        for _ in range(5):
            self.ctrl("equal")
        self.assertEqual(self.app.zoom, 150)
        self.assertGreater(self.app.font("", "").actual("size"), before)
        for _ in range(50):
            self.ctrl("minus")
        self.assertEqual(self.app.zoom, 50)
        self.ctrl("0")
        self.assertEqual(self.app.zoom, 100)

    def test_real_key_and_wheel_events(self):
        w = self.app.w
        w.focus_force()
        self.root.update()
        for event in ("<Control-period>", "<Key-a>", "<Return>", "<Key-b>", "<BackSpace>", "<BackSpace>"):
            w.event_generate(event)
            self.root.update()
        self.assertEqual(self.md(), "- a\n")
        w.event_generate("<Control-slash>")
        self.root.update()
        self.assertEqual(self.md(), "- a\n1. ")
        for event, zoom in (("<Control-equal>", 110), ("<Control-minus>", 100), ("<Control-minus>", 90)):
            w.event_generate(event)
            self.root.update()
            self.assertEqual(self.app.zoom, zoom)
        if self.root.tk.call("info", "patchlevel") >= "9" or jot.WINDOWS:
            w.event_generate("<Control-MouseWheel>", delta=120)
        else:
            w.event_generate("<Control-Button-4>")
        self.root.update()
        self.assertEqual(self.app.zoom, 100)

    def test_autosaves_without_being_asked(self):
        self.type("kept")
        done = tk.BooleanVar(self.root)
        self.root.after(1100, done.set, True)
        self.root.wait_variable(done)
        with open(jot.DEFAULT_NOTE, encoding="utf-8") as f:
            self.assertEqual(f.read(), "kept")

    def test_opening_never_rewrites_and_keeps_line_endings(self):
        path = os.path.join(self.dir.name, "x.md")
        original = b"* star\r\n```\r\n* code **x**\r\n```\r\n"
        with open(path, "wb") as f:
            f.write(original)
        self.app.open(path)
        self.app.save()
        with open(path, "rb") as f:
            self.assertEqual(f.read(), original)
        self.app.w.mark_set("insert", "end")
        self.type("z")
        self.app.save()
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"- star\r\n```\r\n* code **x**\r\n```\r\nz")

    def test_older_default_note_still_opens(self):
        older = jot.DEFAULT_NOTE[:-4] + ".md"
        os.makedirs(os.path.dirname(older), exist_ok=True)
        with open(older, "w") as f:
            f.write("**old**")
        root = tk.Tk()
        try:
            self.assertEqual(jot.Jot(root).text(), "**old**")
        finally:
            root.destroy()

    def test_save_as_moves_between_jot_and_md(self):
        self.type("[] ")
        self.ctrl("b")
        self.type("x")
        for name in ("a.md", "b.jot"):
            path = os.path.join(self.dir.name, name)
            jot.filedialog.asksaveasfilename = lambda **k: path
            self.ctrl("s", shift=True)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "- [ ] **x**")
            self.assertEqual(self.md(), "- [ ] **x**")

    def test_menus(self):
        menus = {b.cget("text"): b.nametowidget(b.cget("menu")) for b in self.app.menubar.winfo_children()}
        self.assertEqual(list(menus), ["File", "Edit", "Format", "View", "Help"])
        self.type("hi")
        menus["Edit"].invoke("Select all")
        menus["Format"].invoke("Bold")
        path = os.path.join(self.dir.name, "menu.jot")
        jot.filedialog.asksaveasfilename = lambda **k: path
        menus["File"].invoke("Save as...")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "**hi**")
        menus["View"].invoke("Zoom in")
        self.assertEqual(self.app.zoom, 110)

    def test_find(self):
        app = self.app
        app.show("Milk\n**mi**lk 😀 -x [a]\nnone\nMILK")
        app.snapshot()
        before = self.md()
        self.ctrl("f")
        seen = []
        app.query.set("milk")
        for step in (1, 1, 1, -1):
            seen.append((app.found.cget("text"), app.w.index("insert")))
            app.find(step)
        self.assertEqual(seen, [("1 of 3", "1.0"), ("2 of 3", "2.0"), ("3 of 3", "4.0"), ("1 of 3", "1.0")])
        self.assertEqual(app.found.cget("text"), "3 of 3")
        app.close_find()
        self.assertEqual(app.w.get("sel.first", "sel.last"), "MILK")
        app.query.set("-x")  # the emoji before it must not shift the highlight
        self.assertEqual(app.w.get("here.first", "here.last"), "-x")
        for query, text in (("-x [a]", "1 of 1"), ("😀", "1 of 1"), (".", "No matches"), ("", "")):
            app.query.set(query)
            self.assertEqual(app.found.cget("text"), text)
        self.assertEqual(self.md(), before)

    def test_real_find_keys(self):
        self.type("a\nb\na")
        self.app.w.mark_set("insert", "1.0")
        self.ctrl("f")
        self.app.entry.focus_force()
        self.root.update()
        for event, text in (("<Key-a>", "1 of 2"), ("<Return>", "2 of 2"), ("<Shift-Return>", "1 of 2")):
            self.app.entry.event_generate(event)
            self.root.update()
            self.assertEqual(self.app.found.cget("text"), text)
        self.app.entry.event_generate("<Escape>")
        self.root.update()
        self.assertFalse(self.app.findbar.winfo_manager())
        self.assertEqual(self.md(), "a\nb\na")

    def names(self):
        return [os.path.basename(p) for p in self.app.tabs]

    def test_tabs_keep_their_own_text_undo_and_cursor(self):
        self.type("one")
        self.ctrl("a")
        self.ctrl("b")
        self.app.w.mark_set("insert", "1.1")
        self.ctrl("n")
        self.type("two")
        self.ctrl("Tab")
        self.assertEqual((self.md(), self.app.w.index("insert")), ("**one**", "1.1"))
        self.ctrl("z")
        self.assertEqual(self.md(), "one")
        self.ctrl("Tab", shift=True)
        self.assertEqual(self.md(), "two")
        self.assertEqual(self.names(), ["notes.jot", "Untitled.jot"])
        self.ctrl("w")
        self.assertEqual((self.names(), self.md()), (["notes.jot"], "one"))
        with open(os.path.join(self.dir.name, "Notes", "Untitled.jot"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "two")

    def test_unsaved_tab_is_not_left_or_closed(self):
        self.app.new()
        self.type("x")
        path = self.app.path
        os.makedirs(path)  # makes the save fail
        self.app.mtime = lambda: None
        self.app.close_tab()
        self.assertEqual((self.app.path, self.md(), len(self.app.tabs)), (path, "x", 2))

    def test_naming_a_draft_moves_it(self):
        self.app.new()
        self.type("x")
        self.app.save()
        path = os.path.join(self.dir.name, "named.jot")
        jot.filedialog.asksaveasfilename = lambda **k: path
        self.ctrl("s")
        self.assertEqual(self.names(), ["notes.jot", "named.jot"])
        self.assertEqual(self.md(), "x")
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "Notes", "Untitled.jot")))

    def test_tabs_come_back_after_restart(self):
        self.type("one")
        self.ctrl("n")
        self.type("two")
        self.app.save()
        self.app.remember()
        root = tk.Tk()
        try:
            again = jot.Jot(root)
            self.assertEqual((again.tabs, again.text()), (self.app.tabs, "two"))
        finally:
            root.destroy()

    def test_second_start_opens_a_tab_here(self):
        path = os.path.join(self.dir.name, "é x.jot")
        with open(path, "w") as f:
            f.write("hello")
        self.assertFalse(jot.hand_over(path))
        self.app.listen()
        with open(jot.port_file()) as f:
            real = f.read()
        for content, expected in ((real[:-1] + "!", False), (real, True)):
            with open(jot.port_file(), "w") as f:
                f.write(content)
            result = []
            thread = threading.Thread(target=lambda: result.append(jot.hand_over(path)))
            thread.start()
            while thread.is_alive():
                self.root.update()
            self.root.update()
            self.assertEqual(result, [expected])
            self.assertEqual(self.md() == "hello", expected)

    def test_plain_text_stays_literal(self):
        path = os.path.join(self.dir.name, "x.txt")
        with open(path, "w") as f:
            f.write("**a** \\\\srv\\x")
        self.app.open(path)
        self.type("# ")
        self.assertEqual(self.md(), "# **a** \\\\srv\\x")

    def test_change_on_disk_is_not_silently_overwritten(self):
        self.type("mine")
        self.app.save()
        with open(self.app.path, "w") as f:
            f.write("theirs")
        os.utime(self.app.path, (1, 1))
        self.type("!")
        asked = []
        jot.messagebox.askyesno = lambda *a: asked.append(a) or False
        self.app.save()
        self.assertEqual((len(asked), self.md()), (1, "theirs"))

    def test_failed_save_is_reported(self):
        self.type("x")
        self.app.path = os.path.join(self.dir.name, "cfgfile", "n.md")
        open(os.path.join(self.dir.name, "cfgfile"), "w").close()
        self.assertFalse(self.app.save())
        self.assertIn("NOT SAVED", self.app.status.cget("text"))


if __name__ == "__main__":
    unittest.main()
