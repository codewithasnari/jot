<div align="center">

<img src="jot.png" width="96" alt="">

# Jot

**A light notepad with real formatting, for Windows and Linux.**

[![Tests](https://github.com/codewithasnari/jot/actions/workflows/tests.yml/badge.svg)](https://github.com/codewithasnari/jot/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/codewithasnari/jot)](https://github.com/codewithasnari/jot/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Install](#install) · [Shortcuts](#shortcuts) · [AI apps](#use-your-notes-from-an-ai-app) · [Updates](#updates)

<img src="docs/demo.gif" width="640" alt="Typing a to-do list in Jot: lists and checkboxes form as you type, then a highlight, dark mode and undo">

</div>

## Why Jot

- **Light.** One Python file and no packages to install. It uses about 40 MB of memory, and nothing keeps running after you close it.
- **Formats as you type.** Start a line with `- `, `1. `, `[] ` or `# ` and it becomes a list, a checkbox or a heading.
- **Hard to lose text.** Notes save by themselves, undo goes back word by word, and older versions of each note are kept.
- **Your files stay yours.** Notes are Markdown in a normal folder. Any text editor can open them.

It also has tabs, a highlighter, text colors, link previews, find and replace, search across all notes, zoom, and dark mode.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/dark.png">
  <img src="docs/light.png" width="640" alt="A trip note in Jot with headings, checkboxes, a numbered plan and highlighted text">
</picture>

## Install

Download `jot.zip` from the [latest release](https://github.com/codewithasnari/jot/releases/latest) or from [Sideload Lab](https://download.codewithasnari.com/jot), and unzip it.

**Windows:** install [Python](https://www.python.org/downloads/) 3.8 or newer if you don't have it, then double-click **Install Jot**.

**Ubuntu and Debian:** in the unzipped folder, run

```sh
sudo apt install python3-tk
/usr/bin/python3 jot.pyw --install
```

This copies Jot to your user folder and adds it to the desktop and the Start or app menu. To try it without installing, open `jot.pyw` directly.

## Shortcuts

| Keys | What it does |
|---|---|
| `Ctrl+.` `Ctrl+/` `Ctrl+L` | Bullets, numbers, checklist |
| `Ctrl+Enter` | Tick or untick |
| `Ctrl+B` `Ctrl+I` `Ctrl+U` `Ctrl+Shift+X` | Bold, italic, underline, strikethrough |
| `Ctrl+H` `Ctrl+Shift+H` | Highlight, text color |
| `Ctrl+1` `Ctrl+2` `Ctrl+3` | Title, heading, subheading |
| `Ctrl+N` `Ctrl+W` `Ctrl+Shift+T` | New tab, close tab, reopen tab |
| `Ctrl+F` `Ctrl+R` `Ctrl+Shift+F` | Find, replace, search all notes |
| `Ctrl` with `+`, `-` or the mouse wheel | Zoom |
| `Ctrl+D` `Ctrl+T` | Dark mode, keep on top |

Press `F1` in Jot for all of them.

## Your notes

Notes are saved in the `Notes` folder in your home folder. The default type is `.jot`, which is Markdown inside; you can also save as `.md`, or as `.txt` without formatting.

Erased something? **File > Older versions** brings it back. Closing a tab never deletes a note.

## Use your notes from an AI app

Jot has a small [MCP](https://modelcontextprotocol.io) server built in, so apps such as Claude Code, Claude Desktop and Cursor can work with your notes. **Help > Connect an AI app** shows exactly what to paste.

| Tool | What it does |
|---|---|
| `list_notes` `search_notes` `read_note` | Find and read notes |
| `create_note` | Start a new note; never replaces one |
| `add_to_note` | Add to the end of a note |

It cannot delete or replace notes, and only sees the `Notes` folder. What an app reads is sent to the company behind that app. The server runs only while the app uses it.

## Updates

When there is a new version, a bar appears in Jot: **Update**, **Not now** or **Skip this version**. Nothing changes unless you click Update, and a new version has to start on your computer before it replaces the old one.

**Help > Tell me about new versions** turns the check off.

## Privacy

No account and no tracking. Jot goes online in two cases only: to preview a link you click, and once a day to ask GitHub whether there is a new version.

## Development

Everything is in [`jot.pyw`](jot.pyw), using only Python's standard library.

```sh
python test_jot.py                  # Windows
xvfb-run -a python3 test_jot.py     # Linux without a screen
```

On Linux, install `python3-pil` as well to see JPEG pictures in link previews.

To publish a version, raise `VERSION` in `jot.pyw`, then:

```sh
zip jot.zip jot.pyw jot.ico jot.png "Install Jot.cmd"
gh release create v1.1.0 jot.pyw jot.zip --notes "What changed"
```

The tag must match `VERSION`; the update button downloads the file called `jot.pyw`.

## License

[MIT](LICENSE)
