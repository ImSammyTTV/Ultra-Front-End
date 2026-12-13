"""Builds the add-on store's list (addon-store/store.json) from the add-ons in addon-store/. Standard library only.

The store is the addon-store/ folder on the main branch: one folder per add-on (its id), with addon.json, its script
and its icon. The app reads store.json from there, and installs an add-on only when every file it downloads has the
size and SHA-256 written here. So an add-on is in the store when its folder AND this list are on main, and a file
changed without running this again simply stops installing.

    python tools/addon_store.py            check every add-on and write store.json
    python tools/addon_store.py --check    change nothing; exit 1 if an add-on breaks a rule or store.json is out of date

The rules are the same ones the app applies to the list (server.py, "the add-on store"): keep the two in step.
"""
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(ROOT, "addon-store")
ID = re.compile(r"[a-z0-9][a-z0-9\-]{1,39}")
FILE = re.compile(r"[A-Za-z0-9][\w\-. ]{0,59}\.(js|json|css|png|jpg|jpeg|webp|gif|txt|md|mp3|ogg|wav)", re.I | re.A)
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)
MAX_FILE, MAX_TOTAL, MAX_FILES = 3 * 1024 * 1024, 12 * 1024 * 1024, 40


def builtin_ids():
    with open(os.path.join(ROOT, "app", "addons", "catalog.json"), encoding="utf-8") as f:
        return {str(a.get("id")) for a in json.load(f)}


def entry(aid, problems):
    """One add-on's line of the list, or None (with what is wrong added to problems)."""
    folder = os.path.join(STORE, aid)
    bad = lambda why: problems.append(f"{aid}: {why}")
    if not ID.fullmatch(aid) or RESERVED.fullmatch(aid):
        return bad("the folder's name must be the add-on's id: 2 to 40 of a-z, 0-9 and -, starting with a letter or digit")
    if aid in builtin_ids():
        return bad("an add-on that ships with the app already has this id")
    try:
        with open(os.path.join(folder, "addon.json"), encoding="utf-8-sig") as f:
            meta = json.load(f)
    except (OSError, ValueError) as e:
        return bad(f"addon.json can't be read ({e})")
    if not isinstance(meta, dict) or meta.get("id") != aid:
        return bad('addon.json must have "id" equal to the folder\'s name')
    names = sorted(os.listdir(folder), key=str.lower)
    script, icon = str(meta.get("script") or "addon.js"), str(meta.get("icon") or "")
    files, total = [], 0
    for name in names:
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            return bad(f"{name}: no folders inside an add-on")
        if not FILE.fullmatch(name) or RESERVED.fullmatch(name):
            return bad(f"{name}: not a file name or type the store takes")
        with open(path, "rb") as f:
            data = f.read()
        if not 0 < len(data) <= MAX_FILE:
            return bad(f"{name}: empty, or bigger than {MAX_FILE // 1024 // 1024} MB")
        total += len(data)
        files.append({"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    lower = {n.lower() for n in names}
    if len(lower) != len(names):
        return bad("two files whose names differ only in capitals")
    if not 0 < len(files) <= MAX_FILES or total > MAX_TOTAL:
        return bad(f"at most {MAX_FILES} files and {MAX_TOTAL // 1024 // 1024} MB in all")
    if not script.lower().endswith(".js") or script.lower() not in lower:
        return bad(f'its script "{script}" isn\'t in the folder')
    if icon and icon.lower() not in lower:
        return bad(f'its icon "{icon}" isn\'t in the folder')
    for key, most in (("title", 60), ("description", 300), ("author", 60), ("version", 20)):
        if not isinstance(meta.get(key), str) or not meta[key].strip() or len(meta[key]) > most:
            return bad(f'addon.json needs "{key}" (at most {most} characters)')
    if "supporters" in meta and not isinstance(meta["supporters"], bool):
        return bad('"supporters" in addon.json is true or false')
    return {"id": aid, "title": meta["title"], "description": meta["description"], "author": meta["author"], "version": meta["version"],
            "script": script, "icon": icon, "files": files,
            # for Ko-fi supporters and testers only: installs and runs with an access key (Settings › About › Dev builds)
            **({"supporters": True} if meta.get("supporters") is True else {})}


def main():
    check = "--check" in sys.argv[1:]
    problems, addons = [], []
    for aid in sorted(os.listdir(STORE)):
        if os.path.isdir(os.path.join(STORE, aid)):
            e = entry(aid, problems)
            if e:
                addons.append(e)
    text = json.dumps({"addons": addons}, indent=2, ensure_ascii=False) + "\n"
    path = os.path.join(STORE, "store.json")
    try:
        with open(path, encoding="utf-8", newline="") as f:
            current = f.read()
    except OSError:
        current = ""
    for p in problems:
        print("PROBLEM  " + p)
    if check:
        if current != text:
            print("store.json is out of date: run python tools/addon_store.py")
        return 1 if problems or current != text else 0
    if problems:
        print("store.json was not written")
        return 1
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print(f"{len(addons)} add-on(s) in the store: " + ", ".join(f"{a['id']} {a['version']}" for a in addons))
    return 0


if __name__ == "__main__":
    sys.exit(main())
