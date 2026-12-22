"""Codes published on Municode Library (library.municode.com), read from files saved by hand.

Municode does not allow automatic downloads, so a code from there is a static copy: it changes only when someone
saves new files. sources.json names them under "files", as paths inside COUNTYCODE_MANUAL_DIR:
  export  the spreadsheet the code's Export button makes: one row per heading, with the columns Url, NodeId, Title,
          Subtitle and Content (plain text, list labels on lines of their own, table cells one per line).
  fill    optional: a JSON list of {"nodeId", "html"} with the HTML of the sections whose spreadsheet cell says only
          "Content is too large for cell." (the section's text as its page shows it).
  pdf     optional: the code's publication PDF. A table is laid out in rows and columns from its text, but only when
          that text holds exactly the characters of the spreadsheet's cells; otherwise the cells are listed.
"""
import collections
import hashlib
import html as htmlmod
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET

import mco
from common import sha, squeeze, utah_refs

MANUAL_DIR = os.environ.get("COUNTYCODE_MANUAL_DIR", "/var/lib/countycode/manual")
TOO_LARGE = "Content is too large for cell."
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
HISTORY = re.compile(r"^\((?:Ord|Ords|Res|Ordinance|Resolution)\b.*\)$", re.I)


class FilesMissing(Exception):
    """The hand-saved files of a code are not on this server."""


# ---------------------------------------------------------------- the spreadsheet

def sheet(data):
    """The first sheet of an .xlsx file as a list of {column name: text}."""
    z = zipfile.ZipFile(io.BytesIO(data))
    strings = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(NS + "si"):
            strings.append("".join(t.text or "" for t in si.iter(NS + "t")))
    rows = []
    for r in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(NS + "row"):
        vals = {}
        for c in r.iter(NS + "c"):
            col = re.match(r"[A-Z]+", c.get("r", "A")).group()
            t, v = c.get("t"), c.find(NS + "v")
            if t == "s":
                vals[col] = strings[int(v.text)]
            elif t == "inlineStr":
                vals[col] = "".join(x.text or "" for x in c.iter(NS + "t"))
            else:
                vals[col] = v.text if v is not None and v.text else ""
        rows.append(vals)
    if not rows:
        return []
    names = {col: name.strip() for col, name in rows[0].items()}
    return [{names.get(col, col): val for col, val in r.items()} for r in rows[1:]]


# ---------------------------------------------------------------- list labels and their depth

LABEL = re.compile(r"^(?:\((?P<p>[A-Za-z]{1,5}|\d{1,3})\)|(?P<d>[A-Za-z]{1,5}|\d{1,3})\.|(?P<b>[•·▪◦]))$")
ROMAN = re.compile(r"^(?=[ivxlc]+$)c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})$")


def roman_value(s):
    vals = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
    n = 0
    for a, b in zip(s, s[1:] + " "):
        n += -vals[a] if b != " " and vals[b] > vals[a] else vals[a]
    return n


def candidates(label):
    """What a label could be: [((format, style), value)], e.g. 'i.' -> lower alpha 9 or lower roman 1."""
    m = LABEL.match(label)
    if not m:
        return []
    if m.group("b"):
        return [(("•", "•"), 0)]
    core = m.group("p") or m.group("d")
    fmt = "()" if m.group("p") else "."
    if core.isdigit():
        return [((fmt, "1"), int(core))]
    if not (core.islower() or core.isupper()):
        return []
    low = core.lower()
    out = []
    if len(set(low)) == 1:  # a, b, ... z, aa, bb, ...
        out.append(((fmt, "a" if core.islower() else "A"), ord(low[0]) - 96 + 26 * (len(low) - 1)))
    if ROMAN.match(low):
        out.append(((fmt, "i" if core.islower() else "I"), roman_value(low)))
    return out


class Levels:
    """Works out how deep each list label sits from the order the labels come in: a label that is the next one of an
    open list goes back to that list's level; a label that starts a list (a, 1, i) opens a level below."""

    def __init__(self):
        self.stack = []  # [(format, style), value, label core]

    def place(self, label):
        cands = candidates(label)
        core = label.strip("().")
        for j in range(len(self.stack) - 1, -1, -1):
            for key, val in cands:
                if self.stack[j][0] == key and (val == self.stack[j][1] + 1 or key[0] == "•"):
                    del self.stack[j:]
                    self.stack.append([key, val, core])
                    return
        for key, val in cands:
            if val == 1:  # a new list; one of a style already open starts over at that level
                j = next((j for j in range(len(self.stack)) if self.stack[j][0] == key), len(self.stack))
                del self.stack[j:]
                self.stack.append([key, val, core])
                return
        for j in range(len(self.stack) - 1, -1, -1):  # a gap in the numbering (a repealed item): same list
            for key, val in cands:
                if self.stack[j][0] == key:
                    del self.stack[j:]
                    self.stack.append([key, val, core])
                    return
        self.stack.append([cands[0][0], cands[0][1], core])

    def path(self):
        return "".join(f"({c})" for _, _, c in self.stack if c != "•")

    def depth(self):
        return len(self.stack)


def is_label(text):
    return bool(candidates(text))


# ---------------------------------------------------------------- tables from the PDF's layout

FOOT = re.compile(r"(?:^|\s)(?:T\d+[A-Z]?:\d+(?:\.\d+)?|\[\d+\]|CCT:\d+|[ivxlc]+)$")
HEAD_NUM = re.compile(r"\s{2,}(?:\d+-\d+[A-Z]?-\d+(?:-\d+)?|APPENDIX [A-Z])$|^(?:\d+-\d+[A-Z]?-\d+(?:-\d+)?|APPENDIX [A-Z])\s{2,}")
START = re.compile(r"^(\d+-\d+[A-Z]?-\d+(?:-\d+)?):\s")
FOOT_LINE = re.compile(r"^\s*(?:Supp\. No\. \d+\s+)?(?:T\d+[A-Z]?:\d+(?:\.\d+)?|CCT:\d+|\[\d+\])\s*$")
SKIP_CHARS = set(" \t\xa0-\u00ad\u2010\u2011")  # spaces, and hyphens (the PDF breaks words at line ends)


class Layout:
    """The publication PDF as layout text, without page headers and footers."""

    def __init__(self, pdf):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "code.pdf"), os.path.join(d, "code.txt")
            open(src, "wb").write(pdf)
            subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", "-layout", src, dst], capture_output=True, timeout=600)
            txt = open(dst, encoding="utf-8", errors="replace").read() if os.path.exists(dst) else ""
        self.lines = []
        for page in txt.split("\f"):
            ls = page.split("\n")
            nz = [k for k, x in enumerate(ls) if x.strip()]
            drop = set()
            if nz:
                first, last = ls[nz[0]].strip(), ls[nz[-1]].strip()
                if FOOT.search(last) and len(last) < 40:
                    drop.add(nz[-1])
                if ":" not in first and (re.search(r"\bCODE\b", first) or HEAD_NUM.search(first)):
                    drop.add(nz[0])
            self.lines += [x.rstrip() for k, x in enumerate(ls) if k not in drop and not FOOT_LINE.match(x)]
        self.starts = {}
        for k, x in enumerate(self.lines):
            m = START.match(x)
            if m:
                self.starts[m.group(1)] = k  # the last one: the chapter's contents list comes first

    def table(self, num, cells):
        """The layout lines that hold exactly these cells' characters, or None."""
        want = collections.Counter(ch for c in cells for ch in c if ch not in SKIP_CHARS)
        first = cells[0].split()[:3]
        if not first:
            return None
        start = self.starts.get(num, 0)
        stop = min(len(self.lines), start + 20000)
        for i in range(start, stop):
            if self.lines[i].split()[:len(first)] != first:
                continue
            have = collections.Counter()
            for j in range(i, min(len(self.lines), i + 4000)):
                have.update(ch for ch in self.lines[j] if ch not in SKIP_CHARS)
                if all(have[c] >= n for c, n in want.items()):
                    keep = [x for x in self.lines[i:j + 1] if x.strip()]
                    if have != want:  # the header row printed again after a page break
                        head = " ".join(keep[0].split())
                        again = [x for x in keep[1:] if " ".join(x.split()) == head]
                        extra = collections.Counter(ch for x in again for ch in x if ch not in SKIP_CHARS)
                        if not again or have - extra != want:
                            break
                        keep = keep[:1] + [x for x in keep[1:] if " ".join(x.split()) != head]
                    cut = min(len(x) - len(x.lstrip()) for x in keep)
                    return [x[cut:] for x in keep]
        return None


def table_rows(cells, laid):
    """Group the spreadsheet's cells into the rows the printed table shows. A cell that begins later on the current
    row's printed line is its next column; one that begins a later line starts a row; one that begins inside a
    later line continues the cell before it (a cell of two paragraphs). None unless every row has the full number
    of columns or is a single cell (a heading or note across the table)."""
    def start(c):
        return " ".join(c.split()[:2])

    flat = [" ".join(x.split()) for x in laid]
    out, q, at = [], -1, 0
    for c in cells:
        s = start(c)
        k = flat[q].find(s, at) if out else -1
        if k >= 0:
            out[-1].append(c)
            at = k + len(s)
            continue
        nxt = next((n for n in range(q + 1, len(flat)) if flat[n].startswith(s)), None)
        inside = out and any(s in flat[n] for n in range(q, min(len(flat), q + 80)))
        if nxt is not None and not (inside and nxt - q > 40):
            out.append([c])
            q, at = nxt, len(s)
        elif inside:
            out[-1][-1] += " " + c
        else:
            return None
    width = max((len(r) for r in out), default=0)
    if width < 2 or any(len(r) not in (1, width) for r in out):
        return None
    return out


# ---------------------------------------------------------------- one section's text

DEFINED = re.compile(r"^[A-Z][A-Za-z0-9 ,/()'&.\-]{1,90}:\s|^[\"\u201c][^\"\u201d]{1,90}[\"\u201d]\s+(?:means|shall mean|is|includes)\b")


def export_rows(content, num=None, layout=None, definitions=False):
    """Spreadsheet text -> ([(label path, depth, text)], history lines). In a definitions section an unlabeled
    paragraph that starts with a term ("BUILDING: ...") is a new definition, at the top level."""
    lines = htmlmod.unescape(content.replace("\r\n", "\n").replace("\r", "\n")).split("\n")
    blocks, cur = [], []
    for k, x in enumerate(lines):
        s = x.strip()
        if s:
            cur.append((len(x) - len(x.lstrip(" ")) if k else None, s))
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    known = [i for b in blocks for i, _ in b if i is not None]
    base = min(known) if known else 0

    def indent(b):
        return b[0][0] if b[0][0] is not None else (b[1][0] if len(b) > 1 else base)

    rows, lv, pending = [], Levels(), None
    i = 0
    while i < len(blocks):
        b = blocks[i]
        text = squeeze(" ".join(s for _, s in b))
        if indent(b) >= base + 12:  # a table: one cell per block
            cells = []
            while i < len(blocks) and indent(blocks[i]) >= base + 12:
                cells.append(squeeze(" ".join(s for _, s in blocks[i])))
                i += 1
            if pending:
                rows.append((lv.path(), lv.depth(), pending))
                pending = None
            laid = layout.table(num, cells) if layout else None
            grid = table_rows(cells, laid) if laid else None
            d = lv.depth() + 1
            if grid:
                rows += [(lv.path(), d, " | ".join(r)) for r in grid]
            elif laid:
                rows.append((lv.path(), d, "[Table as laid out in the printed code:]"))
                rows += [(lv.path(), d, x) for x in laid]
            else:
                rows.append((lv.path(), d, "[Table: its cells follow, one per line, row by row]"))
                rows += [(lv.path(), d, c) for c in cells]
            continue
        i += 1
        if len(b) == 1 and is_label(text):
            if pending:
                rows.append((lv.path(), lv.depth(), pending))
            lv.place(text)
            pending = text
            continue
        if definitions and not pending and DEFINED.match(text):
            lv.stack.clear()
        rows.append((lv.path(), lv.depth(), f"{pending} {text}" if pending else text))
        pending = None
    if pending:
        rows.append((lv.path(), lv.depth(), pending))
    history = []
    while rows and HISTORY.match(rows[-1][2]):  # the closing note is the section's history
        history.insert(0, rows.pop()[2])
    return rows, history


CLASS = re.compile(r"^(incr|content|b|bc|historynote)(\d+)$")


def html_rows(html_text):
    """The HTML of a section as its page shows it -> (rows, history, images, [(label, node id)] links, ord links)."""
    rows, history, images, links, ords = [], [], [], [], []
    path = []
    pending = [None]

    def label():
        return "".join(f"({c})" for c in path if c and c != "•")

    def depth():
        return sum(1 for c in path if c)

    def text_of(n, at):
        out = []
        for k in n.kids:
            if isinstance(k, str):
                out.append(k)
            elif k.tag == "br":
                out.append(" ")
            elif k.tag == "img":
                out.append(image(k))
            elif k.tag in ("sup", "sub"):  # L<sub>1</sub> -> L1, 10<sup>2</sup> -> 10^2
                if out:
                    out[-1] = out[-1].rstrip()
                out.append(("^" if k.tag == "sup" else "") + squeeze(text_of(k, at)))
            else:
                if k.tag == "a":
                    link(k, at)
                out.append(text_of(k, at))
        return "".join(out)

    def image(k):
        src, alt = k.attrs.get("src", ""), squeeze(k.attrs.get("alt", ""))
        if src.startswith("http"):
            images.append(src)
            return f" [image{': ' + alt if alt else ''}: {src}] "
        return " [image not available online] "

    def link(a, at):
        href = a.attrs.get("href", "")
        node = a.attrs.get("data-chunk-id") or (href.split("nodeId=", 1)[1].split("&")[0] if "nodeId=" in href else "")
        if node:
            links.append((at, node))
        elif href.startswith("http") and "ordinance" in " ".join(a.cls()):
            ords.append((squeeze(text_of(a, at)), href))

    def emit(lab, d, text):
        text = squeeze(text)
        if text:
            rows.append((lab, d, text))

    def table(t):
        trs = [x for x in mco.iter_nodes(t) if x.tag == "tr"]
        head = None
        for n, tr in enumerate(trs):
            cells = [squeeze(text_of(c, label())) for c in tr.kids if not isinstance(c, str) and c.tag in ("td", "th")]
            if not any(cells):
                continue
            line = " | ".join(cells)
            if head is None and (tr.parent.tag == "thead" or all(not isinstance(c, str) and c.tag == "th" for c in tr.kids if not isinstance(c, str))):
                head = line
            elif head and n % 20 == 0:
                emit(label(), depth() + 1, f"(columns: {head})")
            emit(label(), depth() + 1, line)

    def walk(n):
        for k in n.kids:
            if isinstance(k, str):
                if k.strip():
                    emit(label(), depth(), k)
                continue
            if k.tag in mco.SKIP or k.tag in ("button",):
                continue
            if k.tag == "table":
                if pending[0]:
                    emit(label(), depth(), pending[0])
                    pending[0] = None
                table(k)
                continue
            if k.tag == "img":
                emit(label(), depth() + 1, image(k))
                continue
            m = next((CLASS.match(c) for c in k.cls() if CLASS.match(c)), None)
            if k.tag == "p" or m:
                kind, lvl = (m.group(1), int(m.group(2))) if m else ("p", None)
                text = text_of(k, label())
                if kind == "incr":
                    if pending[0]:
                        emit(label(), depth(), pending[0])
                    del path[lvl:]
                    path.extend([None] * (lvl - len(path)))
                    path.append(squeeze(text).strip("().") or None)
                    pending[0] = squeeze(text)
                elif kind == "historynote" and HISTORY.match(squeeze(text)):
                    history.append(squeeze(text))
                else:
                    if kind in ("b", "bc"):
                        if pending[0]:
                            emit(label(), depth(), pending[0])
                            pending[0] = None
                        del path[lvl:]
                    lead = pending[0]
                    pending[0] = None
                    emit(label(), depth(), f"{lead} {text}" if lead else text)
                continue
            walk(k)

    walk(mco.tree(html_text))
    if pending[0]:
        emit(label(), depth(), pending[0])
    while rows and HISTORY.match(rows[-1][2]):  # the closing note is the section's history
        history.insert(0, rows.pop()[2])
    return rows, history, images, links, ords


# ---------------------------------------------------------------- the whole code

SEC = re.compile(r"^(\d+-\d+[A-Z]?-\d+(?:-\d+)?[A-Z]?):\s*(.*)$")


def records(code, data):
    """data: {"export": bytes, "fill": bytes, "pdf": bytes}. Returns section dicts in reading order."""
    table = [r for r in sheet(data["export"]) if r.get("NodeId")]
    fill = {}
    if data.get("fill"):
        for it in json.loads(data["fill"]):
            fill[it["nodeId"]] = it
    layout = Layout(data["pdf"]) if data.get("pdf") else None
    ids = {r["NodeId"] for r in table}

    def parent_of(n):
        p = n
        while "_" in p:
            p = p.rsplit("_", 1)[0]
            if p in ids:
                return p
        return None

    nodes, kids = {}, collections.defaultdict(list)
    for pos, r in enumerate(table):
        n = r["NodeId"]
        title, sub = squeeze(r.get("Title")), squeeze(r.get("Subtitle"))
        if not title and not sub:
            continue
        nd = dict(id=n, pos=pos, url=r.get("Url") or "", title=title, sub=sub, content=r.get("Content") or "", parent=parent_of(n))
        m = SEC.match(title)
        if m:
            nd.update(kind="section", num=m.group(1), name=(sub or m.group(2)).rstrip(":").strip())
        elif re.match(r"^TITLE\s+\d+\w*$", title, re.I):
            nd.update(kind="title", num=title.split()[1], name=sub)
        elif re.match(r"^CHAPTER\s+\d+\w*$", title, re.I):
            nd.update(kind="chapter", num=title.split()[1], name=sub)
        elif re.match(r"^ARTICLE\s+[A-Z0-9]+\.?$", title, re.I):
            nd.update(kind="article", num=title.split()[1].rstrip("."), name=sub)
        elif re.match(r"^APPENDIX\s+[A-Z0-9]+$", title, re.I):
            nd.update(kind="appendix", num=title.split()[1], name=sub)
        else:
            nd.update(kind="", num="", name=" ".join(x for x in (title, sub) if x))
        nodes[n] = nd
        if nd["parent"]:
            kids[nd["parent"]].append(n)
    # The root row ("Code") holds nothing: its children are the top level.
    for n, nd in nodes.items():
        if nd["parent"] and nd["parent"] not in nodes:
            nd["parent"] = None

    def first_section(n, seen=0):
        for k in kids.get(n, []):
            nd = nodes.get(k)
            if nd and nd["kind"] == "section":
                return nd["num"]
            got = first_section(k, seen + 1) if seen < 8 else None
            if got:
                return got
        return None

    def numbered_ancestor(n):
        p = nodes[n]["parent"]
        while p:
            if nodes[p].get("cite") and nodes[p]["kind"] in ("title", "chapter", "article"):
                return nodes[p]["cite"]
            p = nodes[p]["parent"]
        return ""

    used = collections.Counter()
    order = [nd for nd in sorted(nodes.values(), key=lambda x: x["pos"])
             if nd["kind"] or squeeze(nd["content"]) or kids.get(nd["id"])]  # not the empty root row
    for nd in order:
        k, num = nd["kind"], nd["num"]
        leaf = first_section(nd["id"]) or ""
        up = numbered_ancestor(nd["id"])
        if k == "section":
            cite = num
        elif k == "title":
            cite = num
        elif k == "chapter":
            cite = f"{up}-{num}" if up and leaf.startswith(f"{up}-{num}-") else num
        elif k == "article":
            cite = f"{up}{num}" if up and leaf.startswith(f"{up}{num}-") else f"{up} Article {num}".strip()
        elif k == "appendix":
            cite = f"{up} Appendix {num}".strip()
        else:
            cite = f"{up} {nd['name'].title()}".strip() if up else nd["name"]
        used[cite] += 1
        nd["cite"] = cite if used[cite] == 1 else f"{cite} [{used[cite]}]"

    out = []
    for nd in order:
        chain, p = [], nd["parent"]
        while p:
            chain.insert(0, nodes[p])
            p = nodes[p]["parent"]
        path = [[x["kind"], x["cite"] if x["kind"] else "", x["name"]] for x in chain]
        links, ords, images = [], [], []
        content = nd["content"]
        if squeeze(content) == TOO_LARGE:
            it = fill.get(nd["id"])
            if it and it.get("html"):
                rows, history, images, links, ords = html_rows(it["html"])
            else:
                rows, history = [("", 0, "[The text of this section was too long for the saved copy: read it at the link.]")], []
        else:
            rows, history = export_rows(content, nd["num"] if nd["kind"] == "section" else None, layout,
                                        bool(re.search(r"DEFINITION|TERMS DEFINED", nd["name"], re.I)))
        body_rows = [(lab, "  " * d + t) for lab, d, t in rows]
        body = "\n".join(t for _, t in body_rows)
        hist = "; ".join(history)
        has_text = bool(body.strip()) and not body.startswith("[The text of this section was too long")
        heading = " ".join(x for x in (nd["title"], nd["sub"]) if x)
        rec = dict(code=code["id"], cite=nd["cite"], node_id=nd["id"], kind=nd["kind"] or "section", depth=len(chain),
                   parent=chain[-1]["cite"] if chain else None, path=path, catchline=nd["name"] or nd["cite"], heading=heading,
                   body=body, labels=[a for a, _ in body_rows], rows=body_rows, history=hist, ord_links=ords, images=images,
                   has_text=has_text, sort_pos=nd["pos"], url=nd["url"], links=links)
        rec["hash"] = sha(rec["heading"], body, hist, rec["kind"], json.dumps(path))
        out.append(rec)
    # Citations: the publisher's links, numbers of this code written in the text, and the Utah Code.
    cite_of = {nd["id"]: nd["cite"] for nd in order}
    known = {r["cite"] for r in out if r["cite"][:1].isdigit()}
    num = re.compile(r"(?<![\w.\-])(\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?){1,3})(?![\w])")
    for r in out:
        refs = [(lab, cite_of[t], "county") for lab, t in r.pop("links") if t in cite_of and cite_of[t] != r["cite"]]
        for lab, line in r["rows"]:
            for m in num.finditer(line):
                c = m.group(1)
                if c not in known and re.search(r"[A-Z]$", c) and c.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ") in known:
                    c = c.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")  # "subsection 10-4-18I"
                if c in known and c != r["cite"] and not line[max(0, m.start() - 12):m.start()].lower().rstrip().endswith(("ord.", "ordinance", "no.")):
                    refs.append((lab, c, "county"))
            refs += [(lab, c, "utah") for c in utah_refs(line)]
        r["xrefs"] = list(dict.fromkeys(refs))
    return out


def read(code, seed=None):
    """-> (sha256 of the saved files, a function that makes the records, the date of the copy)"""
    base = seed or MANUAL_DIR
    files = {k: os.path.join(base, v) for k, v in code["files"].items()}
    if not os.path.exists(files["export"]):
        raise FilesMissing(f"{files['export']} is not here (a code saved by hand: see the README)")
    data, h = {}, hashlib.sha256()
    for k in sorted(files):
        if os.path.exists(files[k]):
            data[k] = open(files[k], "rb").read()
            h.update(k.encode() + b"\0" + hashlib.sha256(data[k]).digest())
    return h.hexdigest(), (lambda: records(code, data)), code.get("as_of")


if __name__ == "__main__":
    import sys
    # municode.py CODE_ID [FOLDER] [CITE]   read the saved files with the settings in sources.json
    here = os.path.dirname(os.path.abspath(__file__))
    code = next(c for c in json.load(open(os.path.join(here, "sources.json"), encoding="utf-8"))["codes"] if c["id"] == sys.argv[1])
    _, make, _ = read(code, sys.argv[2] if len(sys.argv) > 2 else None)
    recs = make()
    want = sys.argv[3] if len(sys.argv) > 3 else None
    print(len(recs), "records,", sum(r["has_text"] for r in recs), "with text,", sum(r["kind"] == "section" for r in recs), "sections")
    for r in recs:
        if want and r["cite"] != want:
            continue
        print(f"\n## {r['cite']} [{r['kind']} d{r['depth']}] {r['catchline']}  <- {r['parent']}")
        print(r["body"][:3000] if want else r["body"][:160])
        if want:
            print("HISTORY:", r["history"], "\nXREFS:", r["xrefs"][:12], "\n", r["url"], "\nLABELS:", sorted(set(r["labels"]))[:30])
