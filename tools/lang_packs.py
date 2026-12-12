"""The downloadable languages (Settings > General > More languages): lang-packs/<code>.json, one dictionary each in the
same form as lang/<code>.json (English text -> translation), and lang-packs/languages.json, the list the app reads,
with each file's size and SHA-256. The app downloads only from this folder of the project's own repository, and only a
file whose size and hash match the list.

Spanish, Portuguese (Brazil), French and German are kept complete in lang/<code>.json (tools/lang_check.py): this copies
them into lang-packs/ (their filled-in entries) before it makes the list, and --check fails if a copy is out of date.

python tools/lang_packs.py            write the copies and languages.json from the files
python tools/lang_packs.py --check    fail if a pack breaks a rule, or the list doesn't match the files (CI runs this)

Rules for a pack: its code is in NAMES below; every entry is text -> text; every English text is one the app has (the
keys of lang/de.json, which is always complete); a translation keeps exactly the {placeholders}, tags and entities of
its English. A pack may lag behind the app: texts it hasn't got yet show in English."""
import hashlib, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKS = os.path.join(ROOT, "lang-packs")
LIST = os.path.join(PACKS, "languages.json")
SOURCE = os.path.join(ROOT, "lang")
KEPT = ("es", "pt-BR", "fr", "de")  # complete in lang/, copied into lang-packs/
# code: (its own name, as the list shows it; its name in English)
NAMES = {"it": ("Italiano", "Italian"), "ja": ("日本語", "Japanese"), "ru": ("Русский", "Russian"), "nl": ("Nederlands", "Dutch"),
         "pl": ("Polski", "Polish"), "uk": ("Українська", "Ukrainian"), "tr": ("Türkçe", "Turkish"), "cs": ("Čeština", "Czech"),
         "sv": ("Svenska", "Swedish"), "da": ("Dansk", "Danish"), "nb": ("Norsk bokmål", "Norwegian"), "fi": ("Suomi", "Finnish"),
         "hu": ("Magyar", "Hungarian"), "ro": ("Română", "Romanian"), "bg": ("Български", "Bulgarian"), "el": ("Ελληνικά", "Greek"),
         "pt-PT": ("Português (Portugal)", "Portuguese (Portugal)"), "zh-CN": ("简体中文", "Chinese (Simplified)"),
         "zh-TW": ("繁體中文", "Chinese (Traditional)"), "ko": ("한국어", "Korean"), "th": ("ไทย", "Thai"), "vi": ("Tiếng Việt", "Vietnamese"),
         "id": ("Bahasa Indonesia", "Indonesian"), "sk": ("Slovenčina", "Slovak"), "hr": ("Hrvatski", "Croatian"), "ca": ("Català", "Catalan"),
         "hi": ("हिन्दी", "Hindi"), "ms": ("Bahasa Melayu", "Malay"), "es": ("Español", "Spanish"),
         "pt-BR": ("Português (Brasil)", "Portuguese (Brazil)"), "fr": ("Français", "French"), "de": ("Deutsch", "German")}
MARKS = (re.compile(r"\{\w+\}"), re.compile(r"<[^>]*>|&#?\w+;"))
marks = lambda t: [sorted(m.findall(t)) for m in MARKS]


def copies():
    """{path: bytes} of each kept language's pack, made from lang/<code>.json."""
    out = {}
    for code in KEPT:
        words = json.load(open(os.path.join(SOURCE, code + ".json"), encoding="utf-8"))
        out[os.path.join(PACKS, code + ".json")] = (json.dumps({k: v for k, v in words.items() if v}, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    return out


def build():
    """The list from the files, and the problems found."""
    english = set(json.load(open(os.path.join(SOURCE, "de.json"), encoding="utf-8")))
    entries, problems = [], []
    for f in sorted(os.listdir(PACKS)):
        if f == "languages.json":
            continue
        code, ext = os.path.splitext(f)
        if ext != ".json" or code not in NAMES:
            problems.append(f"{f}: not a language this tool knows (add its code to NAMES)")
            continue
        data = open(os.path.join(PACKS, f), "rb").read()
        try:
            words = json.loads(data.decode("utf-8"))
        except ValueError as e:
            problems.append(f"{f}: not JSON ({e})")
            continue
        if not isinstance(words, dict):
            problems.append(f"{f}: not a dictionary")
            continue
        for en, t in words.items():
            if not isinstance(t, str) or not t.strip():
                problems.append(f"{f}: {en[:60]!r} has no translation")
            elif en not in english:
                problems.append(f"{f}: {en[:60]!r} isn't a text the app has")
            elif marks(t) != marks(en):
                problems.append(f"{f}: {en[:60]!r} doesn't keep its placeholders and tags")
        name, eng = NAMES[code]
        entries.append({"code": code, "name": name, "english": eng, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                        "texts": len(words)})
    entries.sort(key=lambda e: e["english"])
    return (json.dumps({"languages": entries}, ensure_ascii=False, indent=1) + "\n").encode("utf-8"), problems, len(english)


def main():
    made = copies()
    if "--check" not in sys.argv:
        for path, data in made.items():
            open(path, "wb").write(data)
    listing, problems, total = build()
    problems += [f"{os.path.basename(p)}: out of date with lang/: run python tools/lang_packs.py" for p, d in made.items()
                 if not os.path.isfile(p) or open(p, "rb").read() != d]
    for p in problems:
        print("  " + p)
    if "--check" in sys.argv:
        old = open(LIST, "rb").read() if os.path.isfile(LIST) else b""
        if old != listing:
            problems.append("languages.json doesn't match the files: run python tools/lang_packs.py")
            print("  " + problems[-1])
        print(f"{len(json.loads(listing)['languages'])} languages; " + ("all good" if not problems else f"{len(problems)} problem(s)"))
        sys.exit(1 if problems else 0)
    open(LIST, "wb").write(listing)
    for e in json.loads(listing)["languages"]:
        print(f"{e['code']:6} {e['english']:24} {e['texts']} of {total} texts")


if __name__ == "__main__":
    main()
