"""Prints the layout of the Amazon Games databases on this PC: file names, table names, column names and row counts.
It prints no titles, ids or paths of games, and opens every file read-only (on a copy). Run: python tools/amazon_layout_check.py"""
import glob
import os
import shutil
import sqlite3
import tempfile

folder = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Amazon Games", "Data", "Games", "Sql")
files = sorted(glob.glob(os.path.join(folder, "*")))
print("folder found:", os.path.isdir(folder))
for f in files:
    print("\nfile:", os.path.basename(f), os.path.getsize(f), "bytes")
    if not f.lower().endswith((".sqlite", ".db", ".sqlite3")):
        continue
    with tempfile.TemporaryDirectory() as tmp:
        c = os.path.join(tmp, "copy.sqlite")
        try:
            shutil.copyfile(f, c)
            for ext in ("-wal", "-shm"):
                if os.path.isfile(f + ext):
                    shutil.copyfile(f + ext, c + ext)
            db = sqlite3.connect("file:" + c.replace("\\", "/") + "?mode=ro", uri=True)
            for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                cols = [r[1] + ":" + r[2] for r in db.execute('PRAGMA table_info("%s")' % t)]
                n = db.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
                print(" table", t, "rows", n, "columns", ", ".join(cols))
            db.close()
        except Exception as e:
            print(" could not read:", type(e).__name__, e)
