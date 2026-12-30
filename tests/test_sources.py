"""The source text of the app's files, which PySide6 has Python read: not kept for days, and still quoted by an
error. Each in a process of its own."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

ROOT = Path(__file__).resolve().parents[1]


def run(script, *args):
    """What `script` prints, and what it says on stderr."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    done = subprocess.run([sys.executable, "-c", script, *args], cwd=ROOT, capture_output=True, text=True,
                          timeout=120, env=env)
    assert done.returncode == 0, done.stderr[-3000:]
    return done.stdout.strip(), done.stderr


def test_python_does_not_keep_the_source_of_all_it_imports():
    out, _ = run("import linecache, sys, g502hub.gui.app\n"
                 "print(len(linecache.cache), sum(name.startswith('g502hub') for name in sys.modules))")
    kept, modules = map(int, out.split())
    assert kept <= 5 and modules > 40


ERRORS = """
import asyncio, linecache, sys, threading
import g502hub.gui.app
from g502hub import rules
from g502hub.gui import theme
from PySide6.QtCore import QCoreApplication, QTimer

if sys.argv[1] == "python's own":
    linecache.cache = {}
app = QCoreApplication([])

def in_a_slot():
    theme.icon("no-such-icon", size="not a number")

def in_a_thread():
    try:
        rules.Rule.from_dict(None)
    except Exception as e:
        raise RuntimeError("while reading a rule") from e

def in_the_window_watcher():
    rules.first_match([None], object())

QTimer.singleShot(0, in_a_slot)
QTimer.singleShot(50, app.quit)
app.exec()
thread = threading.Thread(target=in_a_thread, name="a thread")
thread.start()
thread.join()
loop = asyncio.new_event_loop()
loop.call_soon(in_the_window_watcher)
loop.call_soon(loop.stop)
loop.run_forever()
print(len(linecache.cache))
"""


def test_an_error_still_quotes_the_lines_it_came_from():
    """In a slot, in a thread and in the loop that watches the windows, long after the files were imported:
    the same words as with all of them kept."""
    _, with_all = run(ERRORS, "python's own")
    kept, said = run(ERRORS, "the app's")
    assert int(kept) <= 5
    assert said == with_all
    lines = said.splitlines()
    ours = [i for i, line in enumerate(lines) if f'File "{ROOT}' in line]
    assert len(ours) >= 3
    for i in ours:  # each place in the app's own files with the line that's there
        path, number = re.search(r'File "(.+?)", line (\d+)', lines[i]).groups()
        assert lines[i + 1].strip() == Path(path).read_text().splitlines()[int(number) - 1].strip()


@pytest.mark.parametrize("other", ["linecache.cache = collections.OrderedDict()", "del linecache.cache"])
def test_a_python_that_keeps_sources_another_way_is_left_alone(other):
    out, _ = run(f"import collections, linecache\n{other}\nbefore = vars(linecache).get('cache')\n"
                 "import g502hub.gui\nprint(vars(linecache).get('cache') is before)")
    assert out == "True"


def test_a_source_that_is_gone_from_the_store_is_no_error():
    out, _ = run("import linecache\nimport g502hub.gui\nimport asyncio, email, json, os, re, tokenize, traceback\n"
                 "for m in (asyncio, email, json, os, re, tokenize, traceback):\n"
                 "    assert linecache.getline(m.__file__, 1) == open(m.__file__).readline()\n"
                 "first, last = linecache.cache[asyncio.__file__], linecache.cache[traceback.__file__]\n"
                 "print(len(linecache.cache), len(first), first[2], last[2][0] == linecache.getline(traceback.__file__, 1))")
    assert out == "5 4 [] True"
