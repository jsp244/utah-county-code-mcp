"""Keep the countycode database in step with the county codes listed in sources.json.

  load.py init                 create the tables (safe to run again)
  load.py update               fetch every code, store the differences, embed new text
                               (--codes wasatch-code,cache-code limits it; --seed DIR reads saved files instead;
                               --reparse reads unchanged codes again after a parser change, recording no changes).
                               Codes saved by hand (kind municode) are read from COUNTYCODE_MANUAL_DIR, never fetched,
                               and skipped quietly when their files are not there.
  load.py embed                embed whatever has no embedding yet
  load.py reembed              start over with the model in COUNTYCODE_EMBED_MODEL (after changing models)
  load.py words                recount the words for keyword search
  load.py stats

Settings come from the environment (see countycode.env.example): COUNTYCODE_DSN, COUNTYCODE_EMBED_*, COUNTYCODE_NOTIFY_*.
"""
import argparse
import collections
import glob
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

import common
import docs
import embedder
import mco
import municode
from robots import Rules

HERE = os.path.dirname(os.path.abspath(__file__))
DSN = os.environ.get("COUNTYCODE_DSN", "dbname=countycode")
PAUSE = collections.defaultdict(lambda: 2.0)  # seconds between two requests to one host; a longer wait in its robots.txt wins
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"}
NOTIFY_URL = os.environ.get("COUNTYCODE_NOTIFY_URL", "").strip()
NOTIFY_DIR = os.environ.get("COUNTYCODE_NOTIFY_DIR", "").strip()
NOTIFY_TOPIC = os.environ.get("COUNTYCODE_NOTIFY_TOPIC", "countycode")
_last, _robots = collections.defaultdict(float), {}  # when a host was asked last; its rules in this run, None if they cannot be read
_known = {}  # [time, text] of the last robots.txt of each host (kept in table meta)


def log(*a):
    print(*a, flush=True)


def sources():
    return json.load(open(os.path.join(HERE, "sources.json"), encoding="utf-8"))


def robots(host):
    """The rules in a host's robots.txt, read once per run. An answer 4xx means that there are none (RFC 9309, 2.3.1.3). When the file cannot be
    read (no answer, 429, 5xx), the answer of the night before counts; without one, nothing on that host is open in this run."""
    if host not in _robots:
        at, text = _known.get(host, (0, None))
        if time.time() - at > 36 * 3600:
            text = None
        try:
            st, body, _ = get(f"https://{host}/robots.txt", tries=4 if text is None else 1)
            text = body.decode("utf-8", "replace") if st == 200 else ""
            _known[host] = [time.time(), text]
        except RuntimeError as e:
            log(f"  {e}:", "the host is closed for this run" if text is None else f"its rules of {datetime.fromtimestamp(at):%m/%d %H:%M} still count")
        _robots[host] = None if text is None else Rules(text)
        PAUSE[host] = max(PAUSE[host], _robots[host].pause if _robots[host] else 0)
    if not _robots[host]:
        raise RuntimeError(f"{host} is closed for this run, its robots.txt cannot be read")
    return _robots[host]


def is_open(url):
    """False for an address that the site closes to programs."""
    return url.endswith("/robots.txt") or robots(url.split("/")[2]).allows(url)


def wait(host):
    """Until this host may be asked again."""
    time.sleep(max(0, PAUSE[host] - (time.time() - _last[host])))
    _last[host] = time.time()


class Redirects(urllib.request.HTTPRedirectHandler):
    """A site can send us on, even to another host (Tooele County's files lie with its web company). The rules there count as well."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_open(newurl):
            raise RuntimeError(f"robots.txt closes to programs where {req.full_url} leads: {newurl}")
        wait(newurl.split("/")[2])
        return super().redirect_request(req, fp, code, msg, headers, newurl)


FOLLOW = urllib.request.build_opener(Redirects)


def get(url, headers=None, tries=4):
    """(status, body, headers); 304, 404 and 410 are returned, other failures are retried. Never asks for an address that is closed to programs."""
    url = url.replace(" ", "%20")
    if not is_open(url):
        raise RuntimeError(f"robots.txt closes this address to programs: {url}")
    rules = url.endswith("/robots.txt")
    for i in range(tries):
        wait(url.split("/")[2])
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with (urllib.request.urlopen if rules else FOLLOW.open)(req, timeout=180) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            if e.code in (304, 404, 410) or rules and 400 <= e.code < 500 and e.code != 429:
                return e.code, b"", e.headers
            err = e
        except (OSError, http.client.HTTPException) as e:
            err = e
        if i + 1 < tries:
            log("  retry", i + 1, url, err)
            time.sleep(20 * (i + 1))
    raise RuntimeError(f"cannot read {url}: {err}")


def notify(title, body, prio="default", tags="scroll"):
    if NOTIFY_URL:
        try:
            req = urllib.request.Request(NOTIFY_URL, body.encode(), {"Title": title.encode("ascii", "replace").decode(), "Priority": prio, "Tags": tags})
            urllib.request.urlopen(req, timeout=30).read()
        except OSError as e:
            log("notify failed:", e)
    if NOTIFY_DIR:
        try:
            os.makedirs(NOTIFY_DIR, exist_ok=True)
            f = f"{NOTIFY_DIR}/{int(time.time())}.{os.getpid()}.{len(body)}"
            with open(f + ".tmp", "w") as h:
                h.write("\n".join([NOTIFY_TOPIC, prio, tags, title, body]) + "\n")
            os.rename(f + ".tmp", f + ".msg")
        except OSError as e:
            log("notify failed:", e)


# ---------------------------------------------------------------- reading one code

def read_code(code, seed=None):
    """-> (sha256 of what was downloaded, records, last_modified)"""
    if code["kind"] == "mco":
        if seed:
            d = os.path.join(seed, code["id"])
            top = json.load(open(f"{d}/_top.json", encoding="utf-8"))
            files = sorted(glob.glob(f"{d}/[0-9]*.json"))
            raw = [open(f, "rb").read() for f in files]
            contents = [json.loads(b).get("Text") or "" for b in raw]
            code.setdefault("listtype", json.load(open(f"{d}/_meta.json")).get("listtype") if os.path.exists(f"{d}/_meta.json") else None)
        else:
            top, contents, raw = mco.fetch(get, code)
        h = hashlib.sha256()
        for b in raw:
            h.update(hashlib.sha256(b).digest())
        h.update((code.get("listtype") or "").encode())
        return h.hexdigest(), (lambda: mco.records(code, top, contents)), None
    if code["kind"] in ("pdf", "docx"):
        return docs.read(get, code, seed)
    if code["kind"] == "municode":
        return municode.read(code)
    raise RuntimeError(f"unknown kind {code['kind']}")


# ---------------------------------------------------------------- storing

COLS = ("code county cite node_id kind depth parent path path_text catchline heading body labels history ord_links "
        "has_text sort_pos hash url page").split()


def store(cur, code, recs, first, reparse=False):
    """Write the differences between the database and a freshly read code. Returns the change list."""
    cur.execute("SELECT id, cite, hash, catchline, body, sort_pos, heading, url, node_id, page FROM section WHERE code=%s AND is_current", (code["id"],))
    old, by_cite = collections.defaultdict(list), collections.defaultdict(list)
    for r in cur.fetchall():
        old[(r[1], r[2])].append(r)
        by_cite[r[1]].append(r)
    new_ids, touched, now_cites, moved = {}, set(), collections.defaultdict(list), 0
    for s in recs:
        s["county"] = code["county"]
        s["code"] = code["id"]
        s["path_text"] = " > ".join(" ".join(x for x in p if x) for p in s["path"])
        s.setdefault("page", None)
        now_cites[s["cite"]].append(s)
        k = (s["cite"], s["hash"])
        if old.get(k):
            r, now = old[k].pop(), (s["sort_pos"], s["heading"], s["url"], s["node_id"], s["page"])
            if r[5:] != now:  # the same text in another place, or under another address: no change of the law
                cur.execute("UPDATE section SET sort_pos=%s, heading=%s, url=%s, node_id=%s, page=%s WHERE id=%s", (*now, r[0]))
                moved += r[7] != s["url"]
            continue
        touched.add(s["cite"])
        vals = [Jsonb(s[c]) if c in ("path", "ord_links") else s[c] for c in COLS]
        cur.execute(f"INSERT INTO section ({','.join(COLS)}) VALUES ({','.join(['%s'] * len(COLS))}) RETURNING id", vals)
        sid = cur.fetchone()[0]
        new_ids.setdefault(s["cite"], sid)
        if s["has_text"]:
            cur.executemany("INSERT INTO chunk (section_id, seq, label, body) VALUES (%s,%s,%s,%s)",
                            [(sid, i, a, b) for i, (a, b) in enumerate(common.chunks(s["rows"]))])
        if s.get("xrefs"):
            cur.executemany("INSERT INTO xref (section_id, from_label, to_cite, kind) VALUES (%s,%s,%s,%s)",
                            [(sid, a, b, c) for a, b, c in dict.fromkeys(s["xrefs"])])
    if moved:
        log(f"{code['id']}: {moved} sections have a new address")
    gone = [r for rows in old.values() for r in rows]
    for r in gone:
        touched.add(r[1])
        if reparse:  # the same source read again by a changed parser: the old reading is not a version of the law
            cur.execute("DELETE FROM section WHERE id=%s", (r[0],))
            continue
        cur.execute("UPDATE section SET is_current=false, removed_at=now() WHERE id=%s", (r[0],))
        cur.execute("DELETE FROM chunk WHERE section_id=%s", (r[0],))
    changes = []
    if not first and not reparse:
        for c in sorted(touched):
            was, now = by_cite.get(c, []), now_cites.get(c, [])
            if not was:
                kind = "added"
            elif not now:
                kind = "removed"
            elif {r[4] for r in was} == {s["body"] for s in now}:
                kind = "heading changed"
            else:
                kind = "text changed"
            catch = now[0]["catchline"] if now else was[0][3]
            lost = [r[0] for r in gone if r[1] == c]
            cur.execute("INSERT INTO change (code, county, cite, kind, catchline, old_id, new_id) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (code["id"], code["county"], c, kind, catch, lost[0] if lost else None, new_ids.get(c)))
            changes.append((code["id"], c, kind, catch))
    return changes


def code_url(code):
    if code["kind"] == "municode":
        return code["page"]
    if code["kind"] == "mco":
        return f"https://{code['site']}.municipalcodeonline.com/book?type={code['book']}"
    return code.get("page") or code["files"][0]["url"]


def update(conn, seed=None, only=None, reparse=False):
    cur = conn.cursor()
    codes = [c for c in sources()["codes"] if not only or c["id"] in only]
    _known.update(json.loads(get_meta(conn, "robots") or "{}") | _known)
    cur.execute("SELECT id, sha256 FROM code")
    known = dict(cur.fetchall())
    changes, failed = [], []
    for code in codes:
        try:
            try:
                sha, make, lm = read_code(code, seed)
            except municode.FilesMissing as e:
                log(f"{code['id']}: skipped, {e}")
                continue
            if sha == known.get(code["id"]) and not reparse:
                cur.execute("UPDATE code SET checked_at=now() WHERE id=%s", (code["id"],))
                conn.commit()
                log(f"{code['id']}: unchanged")
                continue
            recs = make()
            if len([r for r in recs if r["has_text"]]) < (1 if code.get("split") == "whole" else 5):
                raise RuntimeError(f"only {len(recs)} sections read: the source looks broken, keeping what is stored")
            got = store(cur, code, recs, first=code["id"] not in known, reparse=reparse)
            cur.execute("INSERT INTO code (id, county, name, kind, url, last_modified, sha256, sections, checked_at, loaded_at) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now(),now()) ON CONFLICT (id) DO UPDATE SET county=excluded.county, name=excluded.name, "
                        "kind=excluded.kind, url=excluded.url, last_modified=excluded.last_modified, sha256=excluded.sha256, "
                        "sections=excluded.sections, checked_at=now(), loaded_at=now()",
                        (code["id"], code["county"], code["name"], code["kind"], code_url(code), lm, sha, sum(r["has_text"] for r in recs)))
            conn.commit()
            changes += got
            log(f"{code['id']}: {len(recs)} headings, {sum(r['has_text'] for r in recs)} with text, {len(got)} changes")
        except Exception as e:  # one bad code must not stop the others
            conn.rollback()
            failed.append(f"{code['id']}: {e}")
            log("FAILED", failed[-1])
    # A code that left sources.json: mark its sections removed.
    listed = {c["id"] for c in sources()["codes"]}
    for cid in ([] if only else set(known) - listed):
        cur.execute("SELECT county FROM code WHERE id=%s", (cid,))
        got = store(cur, {"id": cid, "county": cur.fetchone()[0]}, [], first=False)
        cur.execute("DELETE FROM code WHERE id=%s", (cid,))
        conn.commit()
        changes += got
        log(f"{cid}: no longer listed, {len(got)} sections removed")
    set_meta(conn, "robots", json.dumps(_known))
    conn.commit()
    return changes, failed


# ---------------------------------------------------------------- embeddings

def get_meta(conn, k):
    r = conn.execute("SELECT value FROM meta WHERE key=%s", (k,)).fetchone()
    return r[0] if r else None


def set_meta(conn, k, v):
    conn.execute("INSERT INTO meta VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (k, v))


def embed_missing(conn, batch=32):
    if not embedder.enabled():
        log("embeddings off (COUNTYCODE_EMBED_URL is empty)")
        return 0
    have = get_meta(conn, "embed_model")
    if have and have != embedder.MODEL:
        raise RuntimeError(f"the stored embeddings come from {have}, COUNTYCODE_EMBED_MODEL is {embedder.MODEL}: run load.py reembed")
    if not have:
        set_meta(conn, "embed_model", embedder.MODEL)
        conn.commit()
    cur, n, t = conn.cursor(), 0, time.time()
    while True:
        cur.execute("SELECT c.id, c.body, s.county, s.cite, s.catchline, s.path_text, c.label FROM chunk c JOIN section s ON s.id=c.section_id "
                    "WHERE c.embedding IS NULL ORDER BY c.id LIMIT %s", (batch,))
        rows = cur.fetchall()
        if not rows:
            break
        vecs = embedder.embed([embedder.document(f"{r[2]} County {r[3]}", r[4], r[5], r[1]) for r in rows])
        cur.executemany("UPDATE chunk SET embedding=%s::vector WHERE id=%s", [(json.dumps(v), r[0]) for v, r in zip(vecs, rows)])
        conn.commit()
        n += len(rows)
        if n % (batch * 50) == 0:
            log(f"  embedded {n} in {time.time() - t:.0f} s")
    log(f"embedded {n} pieces in {time.time() - t:.0f} s")
    return n


def reembed(conn):
    """Throw away every embedding and make them again with the configured model (and size)."""
    dim = conn.execute("SELECT atttypmod FROM pg_attribute WHERE attrelid='chunk'::regclass AND attname='embedding'").fetchone()[0]
    conn.execute("DROP INDEX IF EXISTS chunk_vec")
    conn.execute("UPDATE chunk SET embedding = NULL")
    if dim != embedder.DIM:
        conn.execute(f"ALTER TABLE chunk ALTER COLUMN embedding TYPE vector({embedder.DIM})")
    set_meta(conn, "embed_model", embedder.MODEL)
    conn.commit()
    n = embed_missing(conn)
    conn.execute("CREATE INDEX IF NOT EXISTS chunk_vec ON chunk USING hnsw (embedding vector_cosine_ops)")
    conn.commit()
    return n


def count_words(conn):
    conn.execute("DELETE FROM lex")
    conn.execute("INSERT INTO lex SELECT word, ndoc FROM ts_stat('SELECT tsv FROM section WHERE is_current AND has_text')")
    conn.commit()


# ---------------------------------------------------------------- commands

def report(changes, failed):
    if changes:
        kinds = collections.Counter(k for _, _, k, _ in changes)
        head = ", ".join(f"{n} {k}" for k, n in kinds.most_common())
        codes = collections.Counter(c for c, _, _, _ in changes)
        lines = [head, "Codes: " + ", ".join(f"{t} ({n})" for t, n in codes.most_common())]
        lines += [f"{c} {k}: {catch[:90]}" for _, c, k, catch in changes[:12]]
        if len(changes) > 12:
            lines.append(f"... and {len(changes) - 12} more (county_recent_changes tool).")
        notify(f"County codes: {len(changes)} sections changed", "\n".join(lines))
    if failed:
        notify(f"countycode: {len(failed)} problems in the update", "\n".join(failed[:10]) + "\nLog: journalctl -u countycode-update", "high", "warning")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "update", "embed", "reembed", "words", "stats"])
    ap.add_argument("--codes", help="update: only these codes (ids from sources.json), e.g. wasatch-code,cache-code")
    ap.add_argument("--seed", help="update: read saved downloads from this folder instead of fetching")
    ap.add_argument("--no-notify", "--no-push", action="store_true")
    ap.add_argument("--reparse", action="store_true", help="update: read every code again even if unchanged (after a parser or "
                    "sources.json change); replaces the stored reading without recording changes")
    a = ap.parse_args()
    conn = psycopg.connect(DSN)
    if a.cmd == "init":
        sql = open(os.path.join(HERE, "schema.sql")).read()
        conn.execute(sql.replace("vector(768)", f"vector({embedder.DIM})"))
        conn.commit()
    elif a.cmd == "update":
        only = {t.strip() for t in a.codes.split(",")} if a.codes else None
        changes, failed = update(conn, a.seed, only, a.reparse)
        for what, fn in (("embeddings", embed_missing), ("word counts", count_words)):
            try:
                fn(conn)
            except Exception as e:
                conn.rollback()
                failed.append(f"{what}: {e}")
                log("FAILED", failed[-1])
        log(f"{len(changes)} changes, {len(failed)} failures")
        if not a.no_notify:
            report(changes, failed)
        if failed:
            sys.exit(1)
    elif a.cmd == "embed":
        embed_missing(conn)
    elif a.cmd == "reembed":
        log(reembed(conn), "pieces embedded with", embedder.MODEL)
    elif a.cmd == "words":
        count_words(conn)
    if a.cmd in ("stats", "init"):
        for q in ("SELECT code, count(*) FILTER (WHERE is_current), count(*) FILTER (WHERE is_current AND has_text) FROM section GROUP BY 1 ORDER BY 1",
                  "SELECT 'pieces', count(*), count(embedding) FROM chunk",
                  "SELECT 'citations ' || kind, count(*), count(DISTINCT to_cite) FROM xref GROUP BY kind",
                  "SELECT 'changes', count(*), max(seen_at)::date FROM change",
                  "SELECT id, checked_at::timestamp(0)::text, coalesce(note, '') FROM code ORDER BY 1",
                  "SELECT key, left(value, 90), '' FROM meta ORDER BY 1"):
            for r in conn.execute(q).fetchall():
                log(*r)


if __name__ == "__main__":
    main()
