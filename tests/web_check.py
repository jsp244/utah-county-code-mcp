"""Compare random stored sections with the publisher's own page for each section (a separate request from the
title-sized downloads the loader reads). Every word on the page must be in the stored text, in the same order.
Run:  runuser -u countycode -- /opt/countycode/venv/bin/python /opt/countycode/tests/web_check.py [count] [seed]"""
import html
import json
import os
import random
import re
import sys

sys.path.insert(0, os.environ.get("COUNTYCODE_APP", "/opt/countycode"))
import load, mco, psycopg  # noqa: E402

n = int(sys.argv[1]) if len(sys.argv) > 1 else 25
random.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 7)
c = psycopg.connect(os.environ.get("COUNTYCODE_DSN", "dbname=countycode"))
codes = {x["id"]: x for x in load.sources()["codes"]}
rows = c.execute("select code, cite, node_id, catchline, body, labels from section s where is_current and has_text "
                 "and kind='section' and code = any(%s) order by id", ([k for k, v in codes.items() if v["kind"] == "mco"],)).fetchall()
norm = lambda s: re.sub(r"[^0-9a-z]", "", html.unescape(s).lower())


def ours(body, labels):
    """Stored text without the list numbers the loader adds (the site draws those with its stylesheet)."""
    out = []
    for line, lab in zip(body.split("\n"), labels):
        t = line.strip()
        last = re.findall(r"\(([^()]*)\)", lab)
        if last:
            t = re.sub(r"^(?:\(" + re.escape(last[-1]) + r"\)|" + re.escape(last[-1]) + r"\.)\s?", "", t)
        t = re.sub(r"^•\s?", "", t)
        out.append(t)
    t = "\n".join(out)
    return re.sub(r"\[image[^\]]*\]", " ", t).replace("^", "")


ok = bad = 0
for code, cite, node, catch, body, labels in random.sample(rows, min(n, len(rows))):
    page = mco.section_html(load.get, codes[code], node)
    if page is None:
        print("?", code, cite, "page not found")
        bad += 1
        continue
    page = re.sub(r"(?s)<div><div class='phx-name.*?</div></div>", " ", page, count=1)
    page = re.sub(r"(?s)<div class='phx-docs'>.*?</div>", " ", page)
    a, b = norm(mco.plain(page)), norm(ours(body, labels))
    good = a == b
    ok += good
    bad += not good
    if not good:
        i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
        print("DIFF", code, cite, f"page {len(a)} chars, stored {len(b)}", "| page:", a[max(0, i - 20):i + 40], "| stored:", b[max(0, i - 20):i + 40])
print("match", ok, "problem", bad)
