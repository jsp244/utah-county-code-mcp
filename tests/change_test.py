"""Load one code into a scratch database, then an edited copy, and check what the update records.
Needs a scratch database:
  runuser -u postgres -- psql -c "create database countycode_test owner countycode encoding 'UTF8' locale 'C.UTF-8' template template0"
  runuser -u postgres -- psql -d countycode_test -c "create extension vector; create extension pg_trgm"
Run:  runuser -u countycode -- /opt/countycode/venv/bin/python /opt/countycode/tests/change_test.py     (then drop the database)
It downloads the Cache County Code (about 20 requests, 2 seconds apart).
"""
import os
import re
import sys

os.environ["COUNTYCODE_DSN"] = "dbname=countycode_test"
APP = os.environ.get("COUNTYCODE_APP", "/opt/countycode")
sys.path.insert(0, APP)
import load, mco, psycopg  # noqa: E402

conn = psycopg.connect("dbname=countycode_test")
conn.execute(open(APP + "/schema.sql").read())
conn.commit()
cur = conn.cursor()
code = next(c for c in load.sources()["codes"] if c["id"] == "cache-code")
top, contents, _ = mco.fetch(load.get, code)


def put(texts, first):
    got = load.store(cur, code, mco.records(code, top, texts), first)
    conn.commit()
    return got


put(contents, True)
x = list(contents)
i = next(k for k, t in enumerate(x) if "6.08.010:_LICENSING_OF_DOGS" in t)
t = x[i]
# 1. change words in 6.08.010, 2. remove 6.08.130, 3. add 6.08.135, 4. rename the heading of 6.08.120
a = t.index("#name=6.08.010:_LICENSING_OF_DOGS'>")
b = t.index("<div><div class='phx-name", a)
seg = t[a:b]
seg2 = re.sub(r"\bdog\b", "cat", seg, count=1)
assert seg2 != seg
t = t[:a] + seg2 + t[b:]
m = re.search(r"<div><div class='phx-name '><a [^>]*href='#name=6\.08\.130:[^']*'>.*?(?=<div><div class='phx-name )", t, re.S)
gone = m.group(0)
t = t.replace(gone, gone.replace("6.08.130:", "6.08.135:").replace("DOG KENNELS", "TEST SECTION"), 1)
t = re.sub(r"(class='phx-name '><a [^>]*>)6\.08\.120: DISTURBING", r"\g<1>6.08.120: BOTHERING", t, count=1)
x[i] = t
got = {(c, k) for _, c, k, _ in put(x, False)}
want = {("6.08.010", "text changed"), ("6.08.130", "removed"), ("6.08.135", "added"), ("6.08.120", "heading changed")}
print("changes recorded:", sorted(got))
kept = cur.execute("select count(*) from section where cite='6.08.010' and not is_current").fetchone()[0]
again = put(x, False)
ok = want <= got and kept == 1 and again == []
print("old text kept:", kept == 1, "| second run records nothing:", again == [])
print("PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
