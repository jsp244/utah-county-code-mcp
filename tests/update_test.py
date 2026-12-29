"""What the update asks the counties' sites for, and what it does when a file moves to another address. No network: a pretend web answers.

It needs an empty scratch database whose name has "test" in it (change_test.py shows how to make one):
  COUNTYCODE_DSN=dbname=countycode_test python tests/update_test.py
"""
import email.message
import io
import json
import os
import sys
import urllib.request
import urllib.response
from unittest import mock

if "test" not in os.environ.get("COUNTYCODE_DSN", ""):
    sys.exit("Point COUNTYCODE_DSN at a scratch database.")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "app"), os.path.join(HERE, "..")]  # in the repository, and as installed
import docs, load, psycopg  # noqa: E402

bad = 0
web, asked, naps = {}, [], []  # web = {address: page, HTTP status, "address that it leads to" or an error}


def check(name, ok, *more):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", name, *([] if ok else more))


class Pretend(urllib.request.HTTPSHandler):
    def https_open(self, req):
        asked.append(req.full_url)
        a, m = web.get(req.full_url, 404), email.message.Message()
        if isinstance(a, Exception):
            raise a
        if isinstance(a, str):
            m["Location"] = a
        r = urllib.response.addinfourl(io.BytesIO(a if isinstance(a, bytes) else b""), m, req.full_url, a if isinstance(a, int) else 302 if isinstance(a, str) else 200)
        r.msg = "pretend"
        return r


urllib.request.install_opener(urllib.request.build_opener(Pretend))
load.FOLLOW = urllib.request.build_opener(load.Redirects, Pretend)
mock.patch("time.sleep", naps.append).start()


def night(hours=None):
    """Forget what only one run knows. hours = since the run before; None = there was none."""
    load._robots.clear(), load._last.clear(), load.PAUSE.clear(), asked.clear(), naps.clear()
    if hours is None:
        load._known.clear()
    for k in load._known.values():
        k[0] -= (hours or 0) * 3600


def visit(*urls, hours=None):
    """What one run gets from these addresses: the page, the status or the error."""
    night(hours)
    out = []
    for u in urls:
        try:
            st, b, _ = load.get(u)
            out.append(b.decode() if st == 200 else st)
        except RuntimeError as e:
            out.append(str(e))
    return out


# robots.txt: read first, once per site, and obeyed.
S, X = "https://www.sanpetecountyutah.gov", "https://x.example"
web.update({S + "/robots.txt": b"User-agent: *\nDisallow: /admin\nCrawl-delay: 10\n", S + "/a": b"a", S + "/admin/b": b"b", X + "/c": b"c"})
got = visit(S + "/a", S + "/admin/b", S + "/a", X + "/c")
check("a closed address is refused without asking for it", got == ["a", f"robots.txt closes this address to programs: {S}/admin/b", "a", "c"] and asked == [S + "/robots.txt", S + "/a", S + "/a", X + "/robots.txt", X + "/c"], got, asked)
check("10 seconds between two requests where the site asks for them, 2 elsewhere, none between two sites", [round(n) for n in naps] == [0, 10, 10, 0, 2], naps)
for a in (400, 401, 403, 404, 410, 451):
    web[X + "/robots.txt"] = a
    got = visit(X + "/c", X + "/c")
    check(f"robots.txt answers {a}: there are no rules, and it is asked once", got == ["c", "c"] and asked.count(X + "/robots.txt") == 1, got, asked)
for a in (429, 500, 503, TimeoutError("timed out")):
    web[X + "/robots.txt"] = a
    got = visit(X + "/c", X + "/c")
    check(f"robots.txt answers {a!r}: the site is closed for this run", all("x.example is closed for this run" in g for g in got) and asked == [X + "/robots.txt"] * 4, got, asked)
visit(S + "/a")
web[S + "/robots.txt"] = 503
got = visit(S + "/a", S + "/admin/b", hours=24.4)
check("the next night it cannot be read: the rules of the night before count, with their pause", got[0] == "a" and "closes this address" in got[1] and [round(n) for n in naps] == [0, 10] and asked == [S + "/robots.txt", S + "/a"], got, asked, naps)
got = visit(S + "/a", hours=24.4)
check("... not those of two nights before", "is closed for this run" in got[0] and S + "/a" not in asked, got, asked)

# A site that sends us on: the rules of the other site count too. Tooele County's files lie with its web company.
T, C = "https://tooeleco.gov", "https://cms3.revize.com"
web.update({T + "/robots.txt": C + "/revize/t/robots.txt", C + "/robots.txt": b"User-agent: *\nAllow: /*.pdf$\nDisallow: /\n", T + "/My%20Files/5.pdf": C + "/revize/t/My Files/5.pdf", T + "/My%20Files/5.pdf?t=1": C + "/revize/t/My Files/5.pdf?t=1",
            C + "/revize/t/My%20Files/5.pdf": b"five", C + "/revize/t/My%20Files/5.pdf?t=1": b"five"})
got = visit(T + "/My Files/5.pdf")
check("an address that leads to an open one is read", got == ["five"] and asked == [T + "/robots.txt", C + "/revize/t/robots.txt", T + "/My%20Files/5.pdf", C + "/robots.txt", C + "/revize/t/My%20Files/5.pdf"], got, asked)
got = visit(T + "/My Files/5.pdf?t=1")
check("one that leads to a closed one is not", "robots.txt closes to programs where" in got[0] and C + "/revize/t/My%20Files/5.pdf?t=1" not in asked, got, asked)
web.update({X + "/robots.txt": X + "/not-found.html", X + "/not-found.html": b"<html><body>Not found</body></html>"})
got = visit(X + "/c")
check("a robots.txt that leads to a page for people: no rules", got == ["c"], got, asked)

# The addresses in sources.json.
codes = {c["id"]: c for c in load.sources()["codes"]}
link = '<a href="https://tooeleco.gov/Document Center/Department/Land Use Ordinance/chapter5.pdf?t=%s">Chapter %s</a>'
got = docs.links(lambda u: (200, (link % ("202404081048090", 5) + link % ("202612180915560", "5 again")).encode(), None), codes["tooele-land-use"]["index"])
check("Tooele County's files are asked for without their version stamp, which is closed to programs", got == [{"url": "https://tooeleco.gov/Document Center/Department/Land Use Ordinance/chapter5.pdf", "title": "Chapter 5"}], got)
check("Sanpete County's files come from the county's own site", {f["url"].split("/")[2] for c in codes.values() if c["county"] == "Sanpete" for f in c["files"]} == {"www.sanpetecountyutah.gov"})

# A file that moves to another address.
conn = psycopg.connect(load.DSN)
conn.execute(open(os.path.join(os.path.dirname(load.__file__), "schema.sql")).read())
conn.commit()
q = lambda s: conn.execute(s).fetchall()
assert not q("SELECT 1 FROM code"), "the scratch database is not empty"
OLD, NEW = "https://old.example/DocumentCenter/View/363", "https://new.example/DocumentCenter/View/363/Subdivision-Ordinance-PDF"
code = {"id": "test-code", "county": "Test", "name": "Test County Code", "kind": "pdf", "page": "https://new.example/page", "files": [{"url": OLD, "title": "Code"}]}
paper = lambda **new: b"%PDF" + "\n".join(f"1-1-{i}. Title of section {i}.\n{new.get(f's{i}', 'The words')} of section {i} stand here." for i in range(1, 7)).encode()
opened = []


def pages(data):
    opened.append(data)
    return [(1, data[4:].decode())], False


def update(hours=24):
    night(hours)
    with mock.patch.object(load, "sources", lambda: {"codes": [code]}), mock.patch.object(docs, "pdf_pages", pages):
        return load.update(conn)


places = lambda current: {(u.split("#")[0], n.split("#")[0]) for u, n in q(f"SELECT url, node_id FROM section WHERE is_current={current}")}
web.update({OLD: paper(), NEW: paper()})
got = update(None)
check("a code is loaded", got == ([], []) and places(True) == {(OLD, OLD)} and q("SELECT count(*) FROM section") == [(6,)], got, places(True))
ids = q("SELECT id, first_seen FROM section ORDER BY id")
code["files"][0]["url"] = NEW
got = update()
check("its file moves: every section has the new address, and that is no change of the law", got == ([], []) and places(True) == {(NEW, NEW)} and q("SELECT count(*) FROM change") == [(0,)], got, places(True))
check("... they are the same records as before", q("SELECT id, first_seen FROM section ORDER BY id") == ids)
opened.clear()
got = update()
check("... the night after nothing is to be done", got == ([], []) and not opened, got)
code["files"][0]["url"], web[OLD] = OLD, paper(s3="Other words")
got = update()
check("it moves and one section changes: that one is the change", [x[1:3] for x in got[0]] == [("1-1-3", "text changed")] and places(True) == {(OLD, OLD)}, got, places(True))
check("... and its old text keeps the address where it stood", places(False) == {(NEW, NEW)}, places(False))
check("the rules of the sites are kept for the next night", set(json.loads(load.get_meta(conn, "robots"))) >= {"old.example", "new.example"})
web["https://old.example/robots.txt"], web[OLD] = 503, paper()
got = update(24.4)
check("a site whose robots.txt fails one night is read by the rules of the night before", [x[1:3] for x in got[0]] == [("1-1-3", "text changed")] and not got[1], got)
got = update(24.4)
check("... the second night it is closed: the update says so and keeps what it has", not got[0] and "old.example is closed for this run" in " ".join(got[1]) and q("SELECT count(*) FROM section WHERE is_current") == [(6,)], got)
print("ALL PASS" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
