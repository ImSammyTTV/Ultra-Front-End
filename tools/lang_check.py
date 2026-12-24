"""Keeps the translations in lang/<code>.json in step with the English texts in the code. Standard library only.

The English text is the key. It's collected from T("..."), Tn(n, "...", "...") and N("...") in app/*.js and the in-game menu
(app/overlay.html), from index.html's own words (text, placeholder, title and aria-label, as tStatic() in app.js translates
them), and from T(), Tn() and N() in server.py, hud.py and steam_download.py. Tv() is the one for texts made at run time, and isn't read.
Read after those (so the dictionaries' order stays as it was): the app's own add-ons in the store (addon-store/<id>/addon.js) and the title and
description in each one's addon.json, and the Setup program: app/setup.html (its own words and its script) and
the T() calls in setup_ui.py.

Fails (exit 1) when a T/Tn/N call has no plain literal text, when a dictionary misses a key or has one the code no longer
uses, or when a translation changes the {placeholders} or HTML tags of its English. An empty translation is fine: that
text stays English. Run: python tools/lang_check.py        --write: add the missing keys (empty), drop the unused ones
"""
import ast
import html.parser
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")
LANG_DIR = os.path.join(ROOT, "lang")  # the dictionaries kept complete here; tools/lang_packs.py copies them into lang-packs/
JS_FILES = ["app.js", "quickaccess.js", "addons.js", "library.js"]  # in this order, so a dictionary reads roughly as the page does
PY_FILES = ["server.py", "hud.py", "steam_download.py"]
STORE_DIR = os.path.join(ROOT, "addon-store")
OWN_ADDONS = ["bambu", "themes", "weather"]  # the app's own add-ons in the store: their words are in the dictionaries like the rest of the app's
SETUP_FILES = ["setup_ui.py"]  # (app/setup.html is read too)
NAMES = {"T": 1, "N": 1, "Tn": 3}  # how many arguments are read; Tn's first is the number, and isn't text
PLACEHOLDER = re.compile(r"\{\w+\}")
MARKUP = re.compile(r"<[^>]*>|&#?\w+;")


# ---------- JavaScript: strings, comments and regular expressions blanked, so only real calls are found
def js_mask(src):
    """The source with the inside of every string, template text, comment and regular expression replaced by spaces (line
    breaks kept, so positions and line numbers stay), and the code inside a template's ${} left as it is."""
    out, i, n = list(src), 0, len(src)
    stack = []  # brace depth of each template ${} the scan is inside
    prev = ""  # the last code character, to tell a regular expression's / from a division

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    def template(i):  # from just after a ` (or a ${}'s closing }): to the closing ` or the next ${
        start = i
        while i < n:
            c = src[i]
            if c == "\\":
                i += 2
                continue
            if c == "`":
                blank(start, i)
                return i + 1, False
            if c == "$" and src[i + 1:i + 2] == "{":
                blank(start, i)
                return i + 2, True
            i += 1
        blank(start, n)
        return n, False

    while i < n:
        c = src[i]
        if c in "'\"":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            blank(i + 1, j)
            i, prev = j + 1, "a"
        elif c == "`":
            i, opened = template(i + 1)
            if opened:
                stack.append(0)
            prev = "a"
        elif c == "/" and src[i + 1:i + 2] == "/":
            j = src.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif c == "/" and src[i + 1:i + 2] == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
        elif c == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%<>~^" or re.search(r"\b(return|typeof|case|of|in)\s*$", src[max(0, i - 12):i])):
            j, cls = i + 1, False
            while j < n and src[j] != "\n" and (cls or src[j] != "/"):
                if src[j] == "\\":
                    j += 1
                elif src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                j += 1
            blank(i + 1, j)
            i, prev = j + 1, "a"
        elif c == "{" and stack:
            stack[-1] += 1
            i, prev = i + 1, c
        elif c == "}" and stack:
            if stack[-1] == 0:
                stack.pop()
                i, opened = template(i + 1)
                if opened:
                    stack.append(0)
                prev = "a"
            else:
                stack[-1] -= 1
                i, prev = i + 1, c
        else:
            if not c.isspace():
                prev = c
            i += 1
    return "".join(out)


JS_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


def js_string(src, i):
    """The JavaScript string literal starting at i ('...', "..." or a `...` without ${}): (its text, the index after it),
    or (None, i) when there isn't one."""
    q = src[i:i + 1]
    if q not in ("'", '"', "`"):
        return None, i
    text, j = [], i + 1
    while j < len(src):
        c = src[j]
        if c == q:
            return "".join(text), j + 1
        if c == "\n" and q != "`" or q == "`" and src.startswith("${", j):
            return None, i
        if c == "\\":
            e = src[j + 1]
            if e == "u" and src[j + 2] == "{":
                k = src.index("}", j)
                text.append(chr(int(src[j + 3:k], 16)))
                j = k + 1
            elif e == "u":
                text.append(chr(int(src[j + 2:j + 6], 16)))
                j += 6
            elif e == "x":
                text.append(chr(int(src[j + 2:j + 4], 16)))
                j += 4
            elif e == "\n":
                j += 2
            else:
                text.append(JS_ESCAPES.get(e, e))
                j += 2
            continue
        text.append(c)
        j += 1
    return None, i


def js_keys(src, where, line0=0):
    """(key, place) for each T/Tn/N call in a piece of JavaScript, and the problems found."""
    masked, keys, problems = js_mask(src), [], []
    for m in re.finditer(r"(?<![\w$.])(Tn|T|N)\s*\(", masked):
        if re.search(r"\bfunction\s*$", masked[:m.start()]):
            continue
        line = line0 + src.count("\n", 0, m.start()) + 1
        i, args = m.end(), []
        for k in range(NAMES[m[1]]):
            while src[i].isspace():
                i += 1
            if m[1] == "Tn" and k == 0:  # the number: skipped to the comma after it
                depth = 0
                while i < len(masked) and not (depth == 0 and masked[i] in ",)"):
                    depth += masked[i] in "([{"
                    depth -= masked[i] in ")]}"
                    i += 1
                i += 1
                continue
            text, end = js_string(src, i)
            rest = masked[end:end + 40].lstrip()
            if text is None or not rest.startswith((",", ")")):  # ('a' + b is not a literal)
                problems.append(f"{where}:{line}: {m[1]}() needs plain literal text (Tv() is the one for a text made at run time)")
                break
            args.append(text)
            i = end
            while src[i].isspace():
                i += 1
            i += 1  # the comma
        keys += [(a, f"{where}:{line}") for a in args]
    return keys, problems


# ---------- index.html: its own words, as tStatic() in app.js translates them
class PageWords(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.words, self.body, self.skip = [], False, 0

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.body = True
        if tag in ("script", "style"):
            self.skip += 1
        if self.body:
            for name, value in attrs:
                if name in ("placeholder", "title", "aria-label") and value and re.search("[a-z]", value):
                    self.words.append((value, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data):
        s = data.strip()
        if self.body and not self.skip and re.search("[a-z]", s):
            self.words.append((s, self.getpos()[0]))


# ---------- Python: T/Tn/N calls read from the syntax tree
def py_keys(src, where):
    keys, problems = [], []
    for node in ast.walk(ast.parse(src)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in NAMES):
            continue
        texts = node.args[1:3] if node.func.id == "Tn" else node.args[:1]
        if len(texts) != NAMES[node.func.id] - (node.func.id == "Tn") or not all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in texts):
            problems.append(f"{where}:{node.lineno}: {node.func.id}() needs plain literal text (Tv() is the one for a text made at run time)")
            continue
        keys += [(a.value, f"{where}:{node.lineno}", node.lineno, node.col_offset) for a in texts]
    keys.sort(key=lambda k: (k[2], k[3]))  # (ast.walk isn't in source order)
    return [k[:2] for k in keys], problems


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def collect():
    """Every key in order of first appearance, with where it's first used, and the problems found."""
    keys, problems = [], []
    for name in JS_FILES:
        found, bad = js_keys(read(os.path.join(APP, name)), "app/" + name)
        keys += found
        problems += bad
    page = PageWords()
    page.feed(read(os.path.join(APP, "index.html")))
    keys += [(w, f"app/index.html:{line}") for w, line in page.words]
    overlay = read(os.path.join(APP, "overlay.html"))
    for m in re.finditer(r"<script>(.*?)</script>", overlay, re.S):
        found, bad = js_keys(m[1], "app/overlay.html", overlay.count("\n", 0, m.start(1)))
        keys += found
        problems += bad
    for name in PY_FILES:
        found, bad = py_keys(read(os.path.join(ROOT, name)), name)
        keys += found
        problems += bad
    for aid in OWN_ADDONS:
        found, bad = js_keys(read(os.path.join(STORE_DIR, aid, "addon.js")), f"addon-store/{aid}/addon.js")
        keys += found
        problems += bad
    for aid in OWN_ADDONS:
        try:
            entry = json.loads(read(os.path.join(STORE_DIR, aid, "addon.json")))
            keys += [(entry[f], f"addon-store/{aid}/addon.json") for f in ("title", "description") if entry.get(f)]
        except (ValueError, KeyError, TypeError):
            problems.append(f"addon-store/{aid}/addon.json: can't be read")
    setup = read(os.path.join(APP, "setup.html"))
    page = PageWords()
    page.feed(setup)
    keys += [(w, f"app/setup.html:{line}") for w, line in page.words]
    for m in re.finditer(r"<script>(.*?)</script>", setup, re.S):
        found, bad = js_keys(m[1], "app/setup.html", setup.count("\n", 0, m.start(1)))
        keys += found
        problems += bad
    for name in SETUP_FILES:
        found, bad = py_keys(read(os.path.join(ROOT, name)), name)
        keys += found
        problems += bad
    first = {}
    for k, place in keys:
        first.setdefault(k, place)
    return first, problems


def markers(text):
    return sorted(PLACEHOLDER.findall(text)), sorted(MARKUP.findall(text))


def main():
    write = "--write" in sys.argv[1:]
    keys, problems = collect()
    print(f"{len(keys)} English texts in the code")
    for code in sorted(f[:-5] for f in os.listdir(LANG_DIR) if f.endswith(".json")):
        path = os.path.join(LANG_DIR, code + ".json")
        raw = read(path)
        try:
            data = json.loads(raw)
        except ValueError as e:
            problems.append(f"lang/{code}.json: not valid JSON ({e})")
            continue
        if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
            problems.append(f"lang/{code}.json: should be one object of English text to translation (text)")
            continue
        missing = [k for k in keys if k not in data]
        unused = [k for k in data if k not in keys]
        filled = sum(1 for k in keys if data.get(k))
        for k, v in data.items():
            if v and k in keys and markers(k) != markers(v):
                problems.append(f"lang/{code}.json: {json.dumps(k, ensure_ascii=False)} changes its placeholders or tags "
                                f"({' '.join(sum(markers(k), [])) or 'none'} in English)")
        if write and (missing or unused):
            eol = "\r\n" if "\r\n" in raw else "\n"
            text = json.dumps({k: data.get(k, "") for k in keys}, ensure_ascii=False, indent=2).replace("\n", eol) + eol
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            print(f"{code}: {len(missing)} added, {len(unused)} removed, {filled} of {len(keys)} translated")
            continue
        print(f"{code}: {filled} of {len(keys)} translated")
        problems += [f"lang/{code}.json: missing {json.dumps(k, ensure_ascii=False)} (first used at {keys[k]})" for k in missing]
        problems += [f"lang/{code}.json: unused {json.dumps(k, ensure_ascii=False)}" for k in unused]
    for p in problems:
        print(p)
    if problems:
        print(f"{len(problems)} problems" + ("" if write else " (python tools/lang_check.py --write adds missing keys and drops unused ones)"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
