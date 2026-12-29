"""Is every source in the register, data/sources.csv, and do the page SOURCES.md and the loader's own list, app/sources.json, say the same?

Run in the repository:  python tests/sources_test.py        (needs no database, no network and no packages)

A new code in app/sources.json needs a line in both files. So does a new table that takes facts from outside; a table that is made from the
others belongs into MADE below.
"""
import csv
import json
import os
import re
import sys
import urllib.parse

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
COLUMNS = "id name publisher address feeds program how often run original back limits".split()
MADE = {"chunk", "change", "lex", "meta"}  # search pieces, differences the nightly update noticed, word counts, settings
READER = {"mco": "mco.py", "pdf": "docs.py", "docx": "docs.py", "municode": "municode.py"}
bad = 0


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def check(ok, what, *more):
    global bad
    bad += not ok
    print(("ok    " if ok else "WRONG ") + what, *([] if ok else more))


if not os.path.exists(os.path.join(ROOT, "data", "sources.csv")):
    sys.exit("Run this in the repository: the register, data/sources.csv, is not installed with the program.")
rows, page = list(csv.DictReader(read("data", "sources.csv").splitlines())), read("SOURCES.md")
line, codes = {r["id"]: r for r in rows}, {c["id"]: c for c in json.loads(read("app", "sources.json"))["codes"]}
tables = set(re.findall(r"(?m)^CREATE TABLE IF NOT EXISTS (\w+)", read("app", "schema.sql")))
fed = {t for r in rows for t in r["feeds"].split()}

check(list(rows[0]) == COLUMNS and len(line) == len(rows), "the register has its columns, and no name twice")
empty = [(r["id"], c) for r in rows for c in COLUMNS if not r[c]]
check(not empty, "every line says where the source is, how it is read, where a copy lies and how a record leads back", empty)
check(fed | MADE == tables and not fed & MADE, "every table has a source, or is made from the others", tables - fed - MADE, (fed | MADE) - tables, fed & MADE)
gone = [f for r in rows for f in r["program"].split() if not os.path.exists(os.path.join(ROOT, "app", f))]
check(not gone, "every program named there exists", gone)

# The register and the loader's list say the same: names, readers and addresses.
check(set(line) == set(codes), "every code of app/sources.json has a line, and no line is left over", set(codes) ^ set(line))
both = [(line[i], c) for i, c in codes.items() if i in line]
lost = [r["id"] for r, c in both if (r["name"].split(" (")[0], READER[c["kind"]]) != (c["name"].split(" (")[0], r["program"].split()[-1])]
check(not lost, "with the same name and the reader that fits", lost)


def places(c):
    """The addresses that app/sources.json gives for a code."""
    if c["kind"] == "mco":
        return [f"https://{c['site']}.municipalcodeonline.com/book?type={c['book']}"]
    files = c.get("files") or []
    return [c["page"]] + ([c["index"]["url"]] if c.get("index") else []) + ([f["url"] for f in files] if isinstance(files, list) else [])


lost = [(r["id"], u) for r, c in both for u in places(c) if u not in r["address"]]
check(not lost, "and with every address that the loader opens", lost)
parts = set(re.findall(r'f"\{base\}(/[\w/]+)\?', read("app", "mco.py")))
lost = [(r["id"], p) for r, c in both if c["kind"] == "mco" for p in parts if p + "?type=" + c["book"] not in r["address"]]
check(len(parts) >= 3 and not lost, "the data addresses of Municipal Code Online are there too", lost or parts)

# The page and the register say the same.
lost = [r["id"] for r in rows if f"`{r['id']}`" not in page] + [u for r in rows for u in re.findall(r"https?://[^\s;,)]+", r["address"]) if u not in page]
check(not lost, "every source and every address of the register is on the page", lost)
back, last = (page.split(f"\n## {h}\n")[1].split("\n## ")[0] for h in ("From a record back to its source", "Last check"))
check(all(f"`{t}`" in back for t in tables), "the page says for every table how a record leads back", [t for t in tables if f"`{t}`" not in back])
check(re.match(r"\s*\*\*[A-Z][a-z]+ \d+, 20\d\d\.\*\*", last) and all(f"| `{t}` |" in last for t in fed), "the last check has a date and a count for every table with facts",
      [t for t in fed if f"| `{t}` |" not in last])

# The files behind the codes: one line each, with a whole checksum.
files = re.findall(r"(?m)^\| `([\w-]+)` \| (?:<([^>]+)>|`([^`]+)`[^|]*) \| `([^`]*)` \|$", page.split("\n## The files behind the codes\n")[1])
short = [f for f in files if not re.fullmatch(r"[0-9a-f]{64}", f[3])]
check(files and not short, "every file on the page has a checksum", short)
lost = [i for i, c in codes.items() if c["kind"] != "mco" and i not in {f[0] for f in files}]
check(not lost, "every code that comes in files has its files on the page", lost)
lost = [f for c in codes.values() if c["kind"] == "municode" for f in c["files"].values() if os.path.basename(f) not in {x[2] for x in files}]
check(not lost, "so do the files saved by hand", lost)
lost = [(f[0], f[1]) for f in files if f[1] and codes[f[0]].get("index") and not re.search(codes[f[0]]["index"]["match"], urllib.parse.unquote(f[1]), re.I)]
check(not lost, "every address there fits the pattern by which the loader finds the file", lost)

# Nothing private: no names or addresses of a home network.
private = re.findall(r"\S*\.lan\b\S*|\b(?:192\.168|10\.\d+|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b", page + " ".join(v for r in rows for v in r.values()))
check(not private, "nothing private is in the two files", private)

print("PASS" if not bad else f"FAIL: {bad} wrong")
sys.exit(bool(bad))
