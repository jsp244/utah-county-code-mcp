"""countycode MCP server: Utah county codes and ordinances, read-only.

Streamable HTTP at http://COUNTYCODE_HOST:COUNTYCODE_PORT/mcp (default 127.0.0.1:8096). GET /health for a status line.
COUNTYCODE_ALLOWED_HOSTS: comma-separated Host names clients may use (DNS-rebinding protection).

People outside your network come in through a separate nginx entrance (see deploy/nginx-countycode.conf.example), which
marks their requests with X-Countycode-Gate: external and passes their token in X-Countycode-Token. Those requests need
a current token from COUNTYCODE_TOKENS (managed with the countycode-token command); requests from your own network do not.
"""
import hashlib
import hmac
import json
import os
import re
from datetime import date
from typing import Annotated, Literal, Optional

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import Field
from starlette.responses import JSONResponse

import embedder

HERE = os.path.dirname(os.path.abspath(__file__))
DSN = os.environ.get("COUNTYCODE_DSN", "dbname=countycode")
HOST = os.environ.get("COUNTYCODE_HOST", "127.0.0.1")
PORT = int(os.environ.get("COUNTYCODE_PORT", "8096"))
NAMES = [h.strip() for h in os.environ.get("COUNTYCODE_ALLOWED_HOSTS", "").split(",") if h.strip()]
TOKENS = os.environ.get("COUNTYCODE_TOKENS", "/etc/countycode/tokens.json")
RENEW = os.environ.get("COUNTYCODE_RENEW_MESSAGE", "Ask the person who gave you this address to renew it.")
MAX_CHARS = 40000
SOURCES = json.load(open(os.path.join(HERE, "sources.json"), encoding="utf-8"))
CODES = {c["id"]: c for c in SOURCES["codes"]}
COUNTIES = sorted({c["county"] for c in SOURCES["codes"]})
MISSING = SOURCES.get("not_included", {})

pool = ConnectionPool(DSN, min_size=1, max_size=8, open=False,
                      kwargs={"row_factory": dict_row, "options": "-c default_transaction_read_only=on -c statement_timeout=20000"})


def us(iso):
    y, m, dd = iso.split("-")
    return f"{int(m)}/{int(dd)}/{y}"


def static_note(c):
    return (f"{c['county']} County's code here is a static copy of the version published {us(c['as_of'])}, saved by hand "
            f"(its publisher blocks automatic copying), so it is not updated nightly. {c.get('lag', '')}").strip()


def _instructions():
    have = ", ".join(COUNTIES)
    static = "".join("\n" + static_note(c) for c in CODES.values() if c.get("manual"))
    return f"""Codes and ordinances of Utah counties, copied nightly from where each county publishes them.
Included: {have} counties.{static}
Not included (their codes cannot be fetched automatically): {", ".join(sorted(MISSING))}.
Use these tools for any question about what a Utah county's ordinances say; do not answer from memory.
- Say which county's code you quote, give the section number (Wasatch County Code 16.01.07(B)) and its link.
- Read the whole section with get_county_section before stating what it requires; search results show only a passage.
- Check the code's definitions chapter (search "definitions" with the county).
- Online codes can lag behind newly adopted ordinances. Each answer says when the copy was made.
- These are county ordinances for unincorporated areas; cities have their own codes, which are not here.
- For state law use the Utah Code tools if available. list_counties shows what is covered."""


mcp = FastMCP("countycode", instructions=_instructions(), stateless_http=True, json_response=True, host=HOST, port=PORT,
              transport_security=TransportSecuritySettings(
                  enable_dns_rebinding_protection=True,
                  allowed_hosts=["127.0.0.1:*", "localhost:*"] + [x for h in NAMES for x in (h, h + ":*")],
                  allowed_origins=["http://127.0.0.1:*", "http://localhost:*"] + [f"{p}://{h}{port}" for h in NAMES for p in ("http", "https") for port in ("", ":*")]))
RO = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

# ---------------------------------------------------------------- helpers

NUM = re.compile(r"(?<![\w.\-])(\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?){0,4})((?:\([0-9A-Za-z]{1,6}\))*)")


def d(x):
    return f"{x.month}/{x.day}/{x.year}"


def county_of(text):
    """'Wasatch County Code 16.01.07' -> ('Wasatch', rest). Accepts 'wasatch', 'Wasatch County'."""
    t = text or ""
    for c in sorted(COUNTIES + list(MISSING), key=len, reverse=True):
        if c == "Utah":
            m = re.search(r"\butah\s+county\b", t, re.I)
        else:
            m = re.search(rf"\b{re.escape(c)}\b(\s+county\b)?", t, re.I)
        if m:
            return c, (t[:m.start()] + " " + t[m.end():]).strip()
    return None, t


def codes_for(county, code=None, text=""):
    """The code ids to look in."""
    if code:
        c = code.strip().lower()
        hits = [k for k, v in CODES.items() if c in (k, v["name"].lower(), v.get("short", "").lower())]
        if hits:
            return hits
    ids = [k for k, v in CODES.items() if not county or v["county"].lower() == county.lower()]
    t = text.lower()
    if re.search(r"land\s+use", t):
        lu = [k for k in ids if "land use" in CODES[k]["name"].lower()]
        ids = lu or ids
    for k in list(ids):
        s = CODES[k].get("short")
        if s and re.search(rf"\b{re.escape(s)}\b", text):
            return [k]
    return ids


def read_cite(text, county=None, code=None):
    """-> (code ids, number or heading, subsection label, county or None)"""
    c, rest = county_of(text)
    county = county or c
    if county and county not in COUNTIES and county.title() in MISSING:
        county = county.title()
    rest = rest.replace("§", " ").replace("–", "-").replace("‑", "-")
    rest = re.sub(r"\b(code|ordinance|ordinances|land use|section|sec\.?|chapter|title|county|of|the)\b", " ", rest, flags=re.I)
    ids = codes_for(county, code, text)
    a = re.search(r"(?:(\d+(?:-\d+[A-Z]?)?)\s*,?\s*)?\bappendix\s+([A-Z0-9]{1,3})\b", rest, re.I)
    if a:  # "Title 11 Appendix A" -> cite "11 Appendix A"
        return ids, f"{a.group(1) or ''} Appendix {a.group(2).upper()}".strip(), "", county
    m = NUM.search(rest)
    if m:
        return ids, m.group(1), m.group(2) or "", county
    return ids, " ".join(rest.split()), "", county


def name_of(r):
    return f"{CODES[r['code']]['name'] if r['code'] in CODES else r['county'] + ' County'} {r['cite']}"


def where(r):
    bits = [CODES[r["code"]]["name"] if r["code"] in CODES else r["county"]]
    for kind, num, nm in (r["path"] or []):
        bits.append(" ".join(x for x in (kind.title() if kind else "", num, nm) if x))
    return " > ".join(bits)


def fresh(cur, ids=None):
    """How current the copy is. ids: the codes an answer comes from (codes saved by hand are named only then)."""
    ids = list(ids) if ids else [k for k, v in CODES.items() if not v.get("manual")]
    auto = [i for i in ids if not CODES.get(i, {}).get("manual")]
    out = []
    if auto:
        cur.execute("SELECT min(checked_at) c FROM code WHERE id = ANY(%s)", (auto,))
        c = cur.fetchone()["c"]
        if c:
            out.append(f"Copied from the county's published code, last checked {d(c)}; newly adopted ordinances may not be in it yet.")
    for i in ids:
        if CODES.get(i, {}).get("manual"):
            out.append(static_note(CODES[i]))
    return " ".join(out) or "The database is empty."


def missing_note(county):
    if county in MISSING:
        return f"{county} County is not in this database: {MISSING[county]}. Read it at the county's website."
    return None


def subsection(body, labels, want):
    lines = body.split("\n")
    out, hit = [], False
    w = want.lower()
    for t, lab in zip(lines, labels):
        l = lab.lower()
        if l == w or l.startswith(w):
            out.append(t)
            hit = True
        elif not hit and (lab == "" or w.startswith(l)):
            out.append(t)
    return "\n".join(out) if hit else None


_model = {}


def embed_query(cur, q):
    if not embedder.enabled():
        raise RuntimeError("embeddings are off")
    if "m" not in _model:
        cur.execute("SELECT value FROM meta WHERE key='embed_model'")
        r = cur.fetchone()
        _model["m"] = r["value"] if r else embedder.MODEL
    return json.dumps(embedder.embed([embedder.query(q, _model["m"])], _model["m"], timeout=15)[0])


def scope(county, code, title):
    """SQL condition + args limiting to a county, a code and a title or chapter."""
    sql, args = "", []
    ids = codes_for(county, code, "") if (county or code) else None
    if ids is not None:
        sql += " AND s.code = ANY(%s)"
        args.append(ids)
    if title:
        t = title.strip()
        sql += " AND (lower(s.cite) = lower(%s) OR s.cite ILIKE %s OR s.cite ILIKE %s OR s.parent ILIKE %s)"
        args += [t, t + ".%", t + "-%", t]
    return sql, args


# Weights chosen with tests/rank_eval.py (EmbeddingGemma 2). The *_ALONE pair replaces W_ALL and W_ANY when no
# embedding service answers, so keyword search carries the load.
RRF, W_MEANING, W_ALL, W_ANY = 20, 1.0, 0.0, 0.3
W_ALL_ALONE, W_ANY_ALONE = 0.5, 0.7
VEC = "embedding"
ALL_WORDS = """SELECT s.id FROM section s, websearch_to_tsquery('english', %s) q WHERE s.is_current AND s.has_text AND s.tsv @@ q{cond}
               ORDER BY ts_rank_cd(s.tsv, q, 1) DESC LIMIT 60"""
ANY_WORD = """WITH q AS (SELECT l.word, ln((SELECT count(*) FROM section WHERE is_current AND has_text)::float / l.ndoc) idf
                          FROM lex l WHERE l.word = ANY(tsvector_to_array(to_tsvector('english', %s))))
              SELECT s.id FROM q JOIN section s ON s.tsv @@ quote_literal(q.word)::tsquery WHERE s.is_current AND s.has_text{cond}
              GROUP BY s.id ORDER BY sum(q.idf * CASE WHEN s.tsv @@ (quote_literal(q.word) || ':A')::tsquery THEN 2.5 ELSE 1 END)
                                     / (4 + ln(1 + length(s.body))) DESC LIMIT 60"""


def county_arg(county):
    if not county:
        return None, None
    c, _ = county_of(county)
    c = c or county.strip().title()
    if c not in COUNTIES:
        return c, missing_note(c) or f"No county named {county!r}. Counties here: {', '.join(COUNTIES)}."
    return c, None


# ---------------------------------------------------------------- tools

@mcp.tool(annotations=RO)
def list_counties() -> str:
    """Which Utah counties' codes are here, how many sections each has, when they were last checked, and which counties are not included and why."""
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM code ORDER BY county, name")
        rows = {r["id"]: r for r in cur.fetchall()}
        out = ["Included:"]
        for cid, c in sorted(CODES.items(), key=lambda x: (x[1]["county"], x[1]["name"])):
            r = rows.get(cid)
            if c.get("manual"):
                out.append(f"- {c['county']} County: {c['name']}" + (
                    f", {r['sections']} sections: a static copy of the version published {us(c['as_of'])}"
                    + (f" ({c['version']})" if c.get("version") else "") + f", saved by hand, not updated nightly. {c.get('lag', '')} {r['url']}"
                    if r else " (a copy saved by hand; not loaded on this server)"))
                continue
            out.append(f"- {c['county']} County: {c['name']}" + (f", {r['sections']} sections, checked {d(r['checked_at'])}. {r['url']}" if r else " (not loaded yet)"))
        out.append("\nNot included (read these on the county's own website):")
        out += [f"- {k} County: {v}" for k, v in sorted(MISSING.items())]
        out.append("\nCity ordinances are not included. For state law, use the Utah Code tools if available.")
        return "\n".join(out)


@mcp.tool(annotations=RO)
def search_county_code(
    query: Annotated[str, Field(description="A question or topic in plain words, or in exact mode the literal words to look for.")],
    county: Annotated[Optional[str], Field(description="Limit to one county, e.g. 'Wasatch'. Strongly recommended: each county's rules differ.")] = None,
    mode: Annotated[Literal["smart", "exact"], Field(description="smart ranks by meaning and keywords. exact lists EVERY section containing the literal words, with a true total: use it for 'which sections mention X' and before saying that nothing does.")] = "smart",
    title: Annotated[Optional[str], Field(description="Limit to a title or chapter of the county's code, e.g. '16' or '16.27'.")] = None,
    code: Annotated[Optional[str], Field(description="Limit to one code of the county, e.g. 'Utah County Land Use Ordinance'.")] = None,
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> str:
    """Search the county codes. Returns passages with county and section numbers; read the full section with get_county_section."""
    c, err = county_arg(county)
    if err:
        return err
    cond, args = scope(c, code, title)
    with pool.connection() as conn, conn.cursor() as cur:
        if mode == "exact":
            q = " ".join(query.strip().strip('"').split())
            if len(q) < 3:
                return "Give at least 3 characters."
            pat = "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"
            base = f"FROM section s WHERE s.is_current AND s.has_text AND (s.catchline || E'\\n' || s.body) ILIKE %s{cond}"
            cur.execute(f"SELECT count(*) n, count(DISTINCT s.code) k {base}", [pat] + args)
            n = cur.fetchone()
            cur.execute(f"SELECT s.* {base} ORDER BY s.county, s.code, s.sort_pos LIMIT %s OFFSET %s", [pat] + args + [limit, offset])
            rows = cur.fetchall()
            out = [f'"{q}" appears in {n["n"]} current sections' + (f" of {n['k']} codes" if n["k"] > 1 else "") +
                   (f"; showing {offset + 1} to {offset + len(rows)}" if rows else "") + ". " + fresh(cur, {r["code"] for r in rows})]
            for r in rows:
                hits = [t.strip() for t in r["body"].split("\n") if q.lower() in t.lower()]
                shown = []
                for t in hits[:3]:
                    i = t.lower().find(q.lower())
                    a, b = max(0, i - 160), i + len(q) + 160
                    shown.append("  > " + ("..." if a else "") + t[a:b] + ("..." if b < len(t) else ""))
                if len(hits) > 3:
                    shown.append(f"  > (+{len(hits) - 3} more places in this section)")
                out.append(f"\n{name_of(r)} {r['catchline']}\n" + "\n".join(shown or ["  > (in the heading)"]))
            if offset + len(rows) < n["n"]:
                out.append(f"\nMore: offset={offset + len(rows)}")
            if not c:
                out.append("(All counties searched. Add county= to keep to one.)")
            return "\n".join(out)

        score, best, notes = {}, {}, []
        ids, num, sub, cc = read_cite(query, c, code)
        if NUM.fullmatch(num or "") and re.search(r"\d[.\-]\d", num):
            cur.execute("SELECT s.id FROM section s WHERE s.is_current AND lower(s.cite)=lower(%s) AND s.code = ANY(%s)", (num, ids))
            for r in cur.fetchall():
                score[r["id"]] = 10.0
        have_vec = False
        try:
            vec = embed_query(cur, query)
            cur.execute("SET LOCAL hnsw.ef_search = 200")
            cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
            cur.execute(f"SELECT c.section_id, c.label, c.body FROM chunk c JOIN section s ON s.id=c.section_id WHERE s.is_current{cond} "
                        f"ORDER BY c.{VEC} <=> %s::vector LIMIT 120", args + [vec])
            rank = 0
            for r in cur.fetchall():
                if r["section_id"] not in best:
                    best[r["section_id"]] = r
                    rank += 1
                    score[r["section_id"]] = score.get(r["section_id"], 0) + W_MEANING / (RRF + rank)
            have_vec = rank > 0
        except Exception as e:
            conn.rollback()
            if embedder.enabled():
                notes.append(f"(Meaning-based search is unavailable right now, keyword results only: {type(e).__name__})")
        for weight, sql, a in ((W_ALL if have_vec else W_ALL_ALONE, ALL_WORDS, [query] + args), (W_ANY if have_vec else W_ANY_ALONE, ANY_WORD, [query] + args)):
            if not weight:
                continue
            cur.execute(sql.format(cond=cond), a)
            for i, r in enumerate(cur.fetchall(), 1):
                score[r["id"]] = score.get(r["id"], 0) + weight / (RRF + i)
        order = sorted(score, key=lambda i: -score[i])[offset:offset + limit]
        cur.execute("SELECT * FROM section WHERE id = ANY(%s)", (order,))
        rows = {r["id"]: r for r in cur.fetchall()}
        out = notes + [f"{len(order)} sections, best match first. These are passages, not whole sections. " + fresh(cur, {r["code"] for r in rows.values()})]
        for i in order:
            r = rows[i]
            b = best.get(i)
            if b is None:
                cur.execute("SELECT label, body FROM chunk WHERE section_id=%s ORDER BY ts_rank_cd(to_tsvector('english', body), "
                            "(SELECT string_agg(quote_literal(l), ' | ')::tsquery FROM unnest(tsvector_to_array(to_tsvector('english', %s))) l)) DESC, seq LIMIT 1",
                            (i, query))
                b = cur.fetchone() or {"label": "", "body": ""}
            t = b["body"]
            t = t if len(t) <= 900 else t[:900].rsplit(" ", 1)[0] + " ..."
            out.append(f"\n{name_of(r)} {r['catchline']}\n{where(r)}\n{r['url']}\n" + (f"Passage from {b['label']}:\n" if b["label"] else "") + t)
        if not order:
            return "\n".join(notes + ["Nothing found. Try other words, or mode='exact' for a literal phrase."])
        if not c:
            out.append("\n(All counties searched. Add county= to keep to one: each county's rules differ.)")
        return "\n".join(out)


@mcp.tool(annotations=RO)
def get_county_section(
    cite: Annotated[str, Field(description="A section, e.g. 'Wasatch County Code 16.01.07', '16.01.07(B)(2)' with county='Wasatch', 'Weber 104-22-6.120'. A title or chapter ('16', '16.27') gives its table of contents.")],
    county: Annotated[Optional[str], Field(description="The county, if the citation does not name it.")] = None,
    code: Annotated[Optional[str], Field(description="Which of the county's codes, if it has more than one (e.g. 'Utah County Land Use Ordinance').")] = None,
    offset: Annotated[int, Field(ge=0, description="For very long sections: where to continue.")] = 0,
) -> str:
    """Full text of a county code section (or one subsection), with its adoption and amendment history and link; a title or chapter gives its table of contents."""
    c, err = county_arg(county)
    if err:
        return err
    ids, num, sub, cc = read_cite(cite, c, code)
    if cc and cc not in COUNTIES:
        return missing_note(cc)
    if not num and not (c or cc or code):
        return f"I could not read {cite!r} as a citation. Examples: 'Wasatch County Code 16.01.07', '17.07.030' with county='Cache'."
    with pool.connection() as conn, conn.cursor() as cur:
        if not num:  # just a county or a code: its table of contents
            out = []
            for i in ids:
                cur.execute("SELECT cite, catchline FROM section WHERE is_current AND code=%s AND parent IS NULL ORDER BY sort_pos", (i,))
                rows = cur.fetchall()
                out.append(f"{CODES[i]['name']} ({len(rows)} parts at the top level):")
                out += [f"  {r['cite']} {r['catchline'][:120]}" if r["cite"] != r["catchline"] else f"  {r['cite'][:140]}" for r in rows[:150]]
            return "\n".join(out) + "\nAsk for one of these to see what it holds."
        cur.execute("SELECT * FROM section WHERE is_current AND lower(cite)=lower(%s) AND code = ANY(%s) ORDER BY code, sort_pos", (num, ids))
        rows = cur.fetchall()
        if not rows:
            cur.execute("SELECT * FROM section WHERE is_current AND code = ANY(%s) AND (lower(catchline)=lower(%s) OR lower(heading)=lower(%s)) ORDER BY code, sort_pos", (ids, num, num))
            rows = cur.fetchall()
        if not rows and num.lower().startswith("appendix"):
            cur.execute("SELECT * FROM section WHERE is_current AND code = ANY(%s) AND lower(cite) LIKE %s ORDER BY code, sort_pos", (ids, "% " + num.lower()))
            rows = cur.fetchall()
            if len(rows) > 1:
                return f"There is more than one {num}; say which:\n" + "\n".join(f"- {name_of(r)} {r['catchline']} ({where(r)})" for r in rows)
        if len({r["code"] for r in rows}) > 1:
            return (f"{num} is in {len({r['code'] for r in rows})} codes; say which county:\n" +
                    "\n".join(f"- {name_of(r)} {r['catchline']}" for r in rows))
        if not rows:
            cur.execute("SELECT * FROM section WHERE NOT is_current AND lower(cite)=lower(%s) AND code = ANY(%s) ORDER BY removed_at DESC LIMIT 1", (num, ids))
            old = cur.fetchone()
            stem = re.split(r"[.\-](?=[^.\-]*$)", num)[0] if re.search(r"[.\-]", num) else num
            cur.execute("SELECT DISTINCT code, cite, catchline, sort_pos FROM section WHERE is_current AND code = ANY(%s) AND (cite ILIKE %s OR cite ILIKE %s) ORDER BY code, sort_pos LIMIT 15",
                        (ids, stem + ".%", stem + "-%"))
            near = cur.fetchall()
            out = [f"{num} is not a section of the current " + (" or ".join(CODES[i]["name"] for i in ids) if len(ids) <= 3 else "county codes here") + "."]
            if old:
                out.append(f"It was in the code until about {d(old['removed_at'])}: {old['catchline']}. county_section_history shows the old text.")
            if near:
                out.append(f"Sections that do exist under {stem}:")
                out += [f"- {CODES[r['code']]['county']} {r['cite']} {r['catchline']}" for r in near]
            if not c and not cc:
                out.append("Name the county: section numbers repeat from county to county.")
            out.append("A missing number is not proof the ordinance never existed: codes are renumbered, and new ordinances reach the online code late. Try search_county_code.")
            return "\n".join(out)
        r = rows[0]
        cur.execute("SELECT * FROM section WHERE is_current AND code=%s AND parent=%s ORDER BY sort_pos", (r["code"], r["cite"]))
        kids = cur.fetchall()
        body, lead = r["body"], ""
        if sub:
            part = subsection(body, r["labels"], sub)
            if part is None:
                lead = f"({num} has no subsection {sub}; the whole section follows.)\n\n"
            else:
                body = part
        shown = body[offset:offset + MAX_CHARS]
        more = len(body) - offset - len(shown)
        if more > 0 and "\n" in shown:
            shown = shown.rsplit("\n", 1)[0]
            more = len(body) - offset - len(shown)
        out = [f"{lead}{name_of(r)}{sub if sub and body is not r['body'] else ''}. {r['catchline']}", where(r), ""]
        if shown.strip():
            out += [shown, ""]
        if more > 0:
            out.append(f"[{more} characters left: call again with offset={offset + len(shown)}, or ask for one subsection]")
        if kids:
            out.append(f"Contents ({len(kids)}):")
            out += [f"  {k['cite']} {k['catchline'][:140]}" for k in kids[:400]]
        if r["history"]:
            out.append("History: " + r["history"])
        links = r["ord_links"] or []
        if links:
            out.append("Ordinances linked: " + "; ".join(f"{a} {b}" for a, b in links[:6]) + (f" (+{len(links) - 6} more)" if len(links) > 6 else ""))
        if r["page"]:
            out.append(f"Starts on page {r['page']} of the published file.")
        out.append(f"Official text: {r['url']} . {fresh(cur, [r['code']])}")
        return "\n".join(out)


@mcp.tool(annotations=RO)
def county_cited_by(
    cite: Annotated[str, Field(description="A county section ('Wasatch 16.27.010') or, with of='utah', a Utah Code section ('17-79-503').")],
    county: Annotated[Optional[str], Field(description="The county, for a county section; for of='utah', limits the answer to one county.")] = None,
    of: Annotated[Literal["county", "utah"], Field(description="county: sections of the same code that cite this section. utah: county sections that cite this Utah Code section.")] = "county",
    limit: Annotated[int, Field(ge=1, le=200)] = 60,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> str:
    """Which county code sections cite a given county section, chapter or title, or a given Utah Code section."""
    c, err = county_arg(county)
    if err:
        return err
    with pool.connection() as conn, conn.cursor() as cur:
        if of == "utah":
            m = re.search(r"\d{1,2}[A-Z]?-\d{1,3}[a-z]{0,2}(?:\.\d+)?(?:-\d{1,4}(?:\.\d+)?)?", cite)
            if not m:
                return f"I could not read {cite!r} as a Utah Code section."
            n = m.group(0)
            cur.execute("""SELECT s.code, s.county, s.cite, s.catchline, min(s.sort_pos) p, array_agg(DISTINCT x.from_label || ' -> ' || x.to_cite) refs
                           FROM xref x JOIN section s ON s.id=x.section_id WHERE s.is_current AND x.kind='utah' AND (x.to_cite = %s OR x.to_cite LIKE %s)"""
                        + (" AND s.county = %s" if c else "") + " GROUP BY 1,2,3,4 ORDER BY 2,1,5", [n, n + "-%"] + ([c] if c else []))
            what = f"Utah Code {n}"
        else:
            ids, num, sub, cc = read_cite(cite, c, None)
            if cc and cc not in COUNTIES:
                return missing_note(cc)
            if len(ids) > 1 and not (c or cc):
                return "Name the county: section numbers repeat from county to county."
            cur.execute("""SELECT s.code, s.county, s.cite, s.catchline, min(s.sort_pos) p, array_agg(DISTINCT x.from_label || ' -> ' || x.to_cite) refs
                           FROM xref x JOIN section s ON s.id=x.section_id WHERE s.is_current AND x.kind='county' AND s.code = ANY(%s)
                           AND (lower(x.to_cite) = lower(%s) OR x.to_cite ILIKE %s OR x.to_cite ILIKE %s) AND lower(s.cite) <> lower(%s)
                           GROUP BY 1,2,3,4 ORDER BY 1,5""", (ids, num, num + ".%", num + "-%", num))
            what = f"{', '.join(CODES[i]['name'] for i in ids)} {num}"
        rows = cur.fetchall()
        out = [f"{len(rows)} current county sections cite {what} or a section inside it. " + fresh(cur, {r["code"] for r in rows})]
        for r in rows[offset:offset + limit]:
            refs = [x[4:] if x.startswith(" -> ") else x for x in r["refs"]]
            out.append(f"{CODES[r['code']]['name'] if r['code'] in CODES else r['county']} {r['cite']} {r['catchline'][:140]}\n    at " +
                       "; ".join(refs[:6]) + (f"; +{len(refs) - 6} more" if len(refs) > 6 else ""))
        if len(rows) > offset + limit:
            out.append(f"More: offset={offset + limit}")
        out.append("Citations are found by their numbers in the text (and the publisher's links); phrases like \"this chapter\" are not counted, "
                   "and a Utah Code number counts only where 'Utah Code' or 'UCA' is written next to it.")
        return "\n".join(out)


@mcp.tool(annotations=RO)
def county_section_history(
    cite: Annotated[str, Field(description="A county section, e.g. 'Wasatch 16.01.07'.")],
    county: Annotated[Optional[str], Field(description="The county, if the citation does not name it.")] = None,
    show_old_text: Annotated[bool, Field(description="Include the full text of earlier versions kept in this database.")] = False,
) -> str:
    """The adoption and amendment history the county publishes for a section (with links to the ordinances where given), and every change this database has seen."""
    c, err = county_arg(county)
    if err:
        return err
    ids, num, sub, cc = read_cite(cite, c, None)
    if cc and cc not in COUNTIES:
        return missing_note(cc)
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM section WHERE lower(cite)=lower(%s) AND code = ANY(%s) ORDER BY is_current DESC, first_seen DESC", (num, ids))
        rows = cur.fetchall()
        if not rows:
            return f"{num} is not in " + ("these codes" if len(ids) > 1 else CODES[ids[0]]["name"] if ids else "this database") + "."
        if len({r["code"] for r in rows}) > 1:
            return "Name the county: " + ", ".join(sorted({CODES[r['code']]['name'] for r in rows})) + f" all have {num}."
        out = []
        for r in rows:
            if r["is_current"]:
                out.append(f"{name_of(r)}. {r['catchline']}\nHistory as published: {r['history'] or 'none given'}")
                for a, b in (r["ord_links"] or []):
                    out.append(f"  {a}: {b}")
        cur.execute("SELECT seen_at, kind FROM change WHERE lower(cite)=lower(%s) AND code=%s ORDER BY seen_at", (num, rows[0]["code"]))
        for r in cur.fetchall():
            out.append(f"{d(r['seen_at'])}: {r['kind']} (seen by the nightly update)")
        for r in rows:
            if not r["is_current"]:
                out.append(f"Earlier version kept here, published until about {d(r['removed_at'])}.")
                if show_old_text:
                    out.append(r["body"][:MAX_CHARS])
        cur.execute("SELECT min(first_seen) f FROM section WHERE code=%s", (rows[0]["code"],))
        out.append(f"This database keeps every version published since {d(cur.fetchone()['f'])}.")
        return "\n".join(out)


@mcp.tool(annotations=RO)
def county_recent_changes(
    days: Annotated[int, Field(ge=1, le=3650)] = 30,
    county: Annotated[Optional[str], Field(description="Limit to one county.")] = None,
    limit: Annotated[int, Field(ge=1, le=300)] = 100,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> str:
    """Sections the nightly update saw added, changed or removed in the published county codes, newest first."""
    c, err = county_arg(county)
    if err:
        return err
    with pool.connection() as conn, conn.cursor() as cur:
        cond, args = "seen_at > now() - make_interval(days => %s)", [days]
        if c:
            cond += " AND county = %s"
            args.append(c)
        cur.execute(f"SELECT count(*) n FROM change WHERE {cond}", args)
        n = cur.fetchone()["n"]
        cur.execute(f"SELECT * FROM change WHERE {cond} ORDER BY seen_at DESC, id LIMIT %s OFFSET %s", args + [limit, offset])
        rows = cur.fetchall()
        cur.execute("SELECT min(first_seen) f FROM section")
        f = cur.fetchone()["f"]
        out = [f"{n} changes in the last {days} days" + (f" (this database began {d(f)})" if f else "") + ". " + fresh(cur)]
        out += [f"{d(r['seen_at'])} {CODES[r['code']]['name'] if r['code'] in CODES else r['county']} {r['cite']} {r['kind']}: {r['catchline'][:140]}" for r in rows]
        if offset + len(rows) < n:
            out.append(f"More: offset={offset + len(rows)}")
        return "\n".join(out)


# ---------------------------------------------------------------- outside access

_tokens = {"mtime": None, "list": []}


def token_list():
    try:
        m = os.stat(TOKENS).st_mtime
    except OSError:
        _tokens.update(mtime=None, list=[])
        return []
    if m != _tokens["mtime"]:
        with open(TOKENS) as f:
            _tokens.update(mtime=m, list=json.load(f).get("tokens", []))
    return _tokens["list"]


def check_token(tok):
    """(name, None) when the token is current; (None, message) otherwise. A token is good through its expiry day."""
    h = hashlib.sha256(tok.encode()).hexdigest()
    for t in token_list():
        if hmac.compare_digest(t["sha256"], h):
            exp = date.fromisoformat(t["expires"]) if t.get("expires") else None
            if exp and exp < date.today():
                return None, f"This access expired on {d(exp)}. {RENEW}"
            return t["name"], None
    return None, f"This access address is not valid. {RENEW}"


async def refuse(scope, receive, send, err):
    """Answer a refused request as an MCP error for that request, so the person's assistant shows the reason
    (MCP clients hide the body of an HTTP error status). Non-POST requests get a plain 403."""
    status, rid = 403, None
    if scope.get("method") == "POST":
        raw, more = b"", True
        while more and len(raw) < 70000:
            m = await receive()
            raw += m.get("body", b"")
            more = m.get("more_body", False)
        try:
            msg = json.loads(raw or b"null")
            msg = msg[0] if isinstance(msg, list) and msg else msg
            rid = msg.get("id") if isinstance(msg, dict) else None
            status = 200 if rid is not None else 202
        except ValueError:
            pass
    body = json.dumps({"jsonrpc": "2.0", "id": rid, "error": {"code": -32001, "message": err}}).encode() if status != 202 else b""
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


class Gate:
    """Lets requests from the outside entrance through only with a current token."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            hdr = dict(scope.get("headers") or [])
            if hdr.get(b"x-countycode-gate") == b"external":
                try:
                    name, err = check_token(hdr.get(b"x-countycode-token", b"").decode("latin-1"))
                except (OSError, ValueError, KeyError) as e:
                    name, err = None, f"Access check failed ({type(e).__name__}). {RENEW}"
                if err:
                    await refuse(scope, receive, send, err)
                    print(f"outside request refused: {err}", flush=True)
                    return
                print(f"outside request: {name} {scope.get('method')} {scope.get('path')}", flush=True)
        await self.app(scope, receive, send)


@mcp.custom_route("/health", methods=["GET"])
async def health(request):
    try:
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FILTER (WHERE has_text) sections, count(DISTINCT code) codes FROM section WHERE is_current")
            r = cur.fetchone()
            cur.execute("SELECT count(*) FILTER (WHERE embedding IS NULL) waiting, count(*) pieces FROM chunk")
            r |= cur.fetchone()
            cur.execute("SELECT min(checked_at)::text checked FROM code")
            r |= cur.fetchone()
        return JSONResponse({"ok": True, **r})
    except Exception as e:
        return JSONResponse({"ok": False, "error": type(e).__name__}, status_code=503)


if __name__ == "__main__":
    import uvicorn
    pool.open()
    uvicorn.run(Gate(mcp.streamable_http_app()), host=HOST, port=PORT, log_level="warning")
