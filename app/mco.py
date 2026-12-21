"""Codes published with CivicPlus "Municipal Code Online" (<site>.municipalcodeonline.com).

The viewer reads JSON from two endpoints, which answer only with the headers the viewer itself sends:
  /book/expand?type=<book>[&id=<node>]   the table of contents, one level at a time
  /book/content?type=<book>&name=<node>  the HTML of a node and everything under it
A title's content holds every chapter and section in it, so a whole code is one request per title.
"""
import html
import json
import re
import urllib.parse
from html.parser import HTMLParser

from common import Lines, chunks, heading, sha, squeeze, utah_refs

HEADERS = {"x-csrf": "1", "X-Requested-With": "XMLHttpRequest"}
VOID = {"br", "img", "hr", "input", "meta", "link", "col", "wbr", "area", "source"}
SKIP = {"head", "style", "script", "title", "meta", "link", "noscript", "o:p"}
BLOCK = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "center", "section", "article", "dl", "dt", "dd", "address"}

# How the site's stylesheet (mco-listtypes) numbers each level of an ordered list, by list class.
LISTTYPES = {
    "one": ["{decimal}.", "{lower-alpha}.", "{lower-roman}.", "({decimal})", "({upper-alpha})", "({lower-alpha})", "{decimal}."],
    "two": ["{upper-alpha}.", "{decimal}.", "{lower-alpha}.", "({decimal})", "({upper-alpha})", "({lower-alpha})", "{upper-alpha}."],
    "three": ["{lower-alpha}.", "{lower-roman}.", "{decimal}.", "({lower-alpha})", "({lower-roman})", "({decimal})", "{lower-alpha}."],
    "four": ["{lower-roman}.", "{lower-alpha}.", "{decimal}.", "({lower-roman})", "({lower-alpha})", "({decimal})", "{lower-roman}."],
    "five": ["({lower-alpha})", "({decimal})", "{lower-alpha}.", "{decimal}.", "{lower-roman}.", "({lower-alpha})"],
    "six": ["({lower-alpha})", "({decimal})", "({upper-alpha})", "({lower-roman})", "({decimal})", "({lower-alpha})"],
    "seven": ["({lower-alpha})", "({decimal})", "{upper-alpha}.", "{lower-roman}.", "{decimal}.", "({lower-alpha})"],
    "eight": ["({decimal})", "({lower-alpha})", "({lower-roman})", "{upper-alpha}.", "{decimal}.", "({decimal})"],
    "nine": ["({decimal})", "{lower-alpha}.", "{decimal}.", "{lower-roman}.", "({upper-alpha})", "({decimal})"],
    "ten": ["{decimal}.", "{lower-alpha}.", "({decimal})", "({upper-alpha})", "({lower-alpha})", "{decimal}."],
    "eleven": ["{decimal}.", "{upper-alpha}.", "{decimal}.", "{lower-alpha}.", "({decimal})", "({lower-alpha})", "{decimal}."],
}
TYPE_ATTR = {"1": "decimal", "a": "lower-alpha", "A": "upper-alpha", "i": "lower-roman", "I": "upper-roman"}


def roman(n):
    out = ""
    for v, r in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= v:
            out, n = out + r, n - v
    return out


def counter(n, style):
    if style.endswith("alpha") or style.endswith("latin"):
        s = ""
        while n > 0:
            n, r = divmod(n - 1, 26)
            s = chr(97 + r) + s
        return s.upper() if style.startswith("upper") else s
    if style.endswith("roman"):
        return roman(n).upper() if style.startswith("upper") else roman(n)
    return str(n)


# ---------------------------------------------------------------- a small, forgiving HTML tree

class Node:
    __slots__ = ("tag", "attrs", "kids", "parent")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.kids, self.parent = tag, dict(attrs), [], parent

    def cls(self):
        return (self.attrs.get("class") or "").split()


class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.cur)
        self.cur.kids.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.kids.append(Node(tag, attrs, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:  # an end tag with no open element is ignored
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.kids.append(data)


def tree(text):
    t = Tree()
    t.feed(text)
    t.close()
    return t.root


def text_of(n):
    if isinstance(n, str):
        return n
    if n.tag in SKIP:
        return ""
    return "".join(text_of(k) for k in n.kids) + (" " if n.tag in ("br", "td", "th", "li", "p", "div") else "")


# ---------------------------------------------------------------- one book

class Book:
    """Walks the HTML of one or more content responses and cuts it into nodes at the phx-name headings."""

    def __init__(self, site, book, default=None):
        self.site, self.book, self.default = site, book, default
        self.nodes = []          # dict per heading, in document order
        self.by_id = {}
        self.cur = None
        self.L = None

    def start(self, node_id, head):
        if self.cur is not None:
            self.close()
        kind, num, name = heading(head)
        self.cur = dict(id=node_id, head=squeeze(head), kind=kind, num=num, name=name, children=[], history=[], ord_links=[],
                        links=[], images=[])
        self.L = Lines()

    def close(self):
        rows = self.L.rows()
        self.cur["rows"] = rows
        if self.cur["id"] in self.by_id:  # the same node seen twice (should not happen): keep the fuller copy
            old = self.by_id[self.cur["id"]]
            if len(rows) <= len(old["rows"]):
                self.cur = None
                return
            self.nodes.remove(old)
        self.by_id[self.cur["id"]] = self.cur
        self.nodes.append(self.cur)
        self.cur = None

    def feed(self, html_text):
        self.walk(tree(html_text), None)
        if self.cur is not None:
            self.close()

    # -- walking
    def walk(self, n, ol):
        if isinstance(n, str):
            if self.L is not None:
                self.L.add(n)
            return
        t, cls = n.tag, n.cls()
        if t in SKIP:
            return
        if "phx-name" in cls:
            a = next((k for k in iter_nodes(n) if k.tag == "a"), None)
            href = a.attrs.get("href", "") if a else ""
            node_id = urllib.parse.unquote(href.split("#name=", 1)[1]) if "#name=" in href else squeeze(text_of(n))
            self.start(node_id, text_of(n))
            return
        if self.cur is None:   # before the first heading: look inside for it, keep no text
            for k in n.kids:
                if not isinstance(k, str):
                    self.walk(k, ol)
            return
        if "toc" in cls and t == "div":
            # The list of children. The site leaves this div open, so the rest of the title follows inside it.
            self.toc(n, ol)
            return
        if "phx-docs" in cls:
            self.history(n)
            return
        L = self.L
        if t == "br":
            L.flush()
        elif t == "img":
            src = n.attrs.get("src", "")
            alt = squeeze(n.attrs.get("alt", ""))
            if src.startswith("http"):
                self.cur["images"].append(src)
                L.add(f" [image{': ' + alt if alt else ''}: {src}] ")
            else:
                L.add(" [image not available online] ")
        elif t == "hr":
            L.flush()
        elif t == "table":
            L.flush()
            for row in [x for x in iter_nodes(n) if x.tag == "tr"]:
                cells = [squeeze(text_of(c)) for c in row.kids if not isinstance(c, str) and c.tag in ("td", "th")]
                if any(cells):
                    L.add(" | ".join(cells))
                    L.flush()
            for a in iter_nodes(n):
                self.link(a)
        elif t in ("ol", "ul"):
            L.flush()
            self.list(n, ol)
            L.flush()
        elif t == "li":  # a list item outside a list
            L.flush()
            for k in n.kids:
                self.walk(k, ol)
            L.flush()
        else:
            if t in BLOCK:
                L.flush()
            if t == "a":
                self.link(n)
            if t in ("sup",):
                L.add("^")
            for k in n.kids:
                self.walk(k, ol)
            if t in BLOCK:
                L.flush()
            elif t in ("td", "th"):
                L.add(" ")

    def toc(self, n, ol):
        """Links in the list become the current node's children; anything else (the rest of the title, inside an
        element the site never closed) is read as usual."""
        for k in n.kids:
            if isinstance(k, str):
                if k.strip() and self.L is not None:
                    self.L.add(k)
            elif k.tag == "a" and "#name=" in k.attrs.get("href", ""):
                self.cur["children"].append(urllib.parse.unquote(k.attrs["href"].split("#name=", 1)[1]))
            elif k.tag in ("span", "br", "b", "strong", "em", "i", "u", "font") and "phx-name" not in k.cls():
                self.toc(k, ol)
            else:
                self.walk(k, ol)

    def list(self, n, outer):
        """outer = (pattern, level, set by a list class) of the enclosing ordered list. As in the site's stylesheet, the
        outermost list with a class sets the numbering of everything inside it; lists with no class follow the book's
        default (a class the page puts on <body>), counting every enclosing list."""
        if n.tag == "ul":
            fmt = None
        else:
            mine = next((c[len("mco-listtype-"):] for c in n.cls() if c.startswith("mco-listtype-")), None)
            if outer is not None and outer[2]:
                state = (outer[0], outer[1] + 1, True)
            elif mine in LISTTYPES:
                state = (LISTTYPES[mine], 0, True)
            else:
                state = (LISTTYPES.get(self.default), outer[1] + 1 if outer else 0, False)
            pat, lvl = state[0], state[1]
            style = TYPE_ATTR.get(n.attrs.get("type", ""), "")
            m = re.search(r"list-style-type:\s*([a-z-]+)", n.attrs.get("style", ""))
            if m:
                style = m.group(1)
            if style:
                fmt = "{" + style + "}."
            elif pat:
                fmt = pat[min(lvl, len(pat) - 1)]
            else:
                fmt = "{decimal}."
        L = self.L
        try:
            num = int(n.attrs.get("start", "1"))
        except ValueError:
            num = 1
        for k in n.kids:
            if isinstance(k, str):
                if k.strip():
                    L.add(k)
                continue
            if k.tag != "li":
                self.walk(k, outer if n.tag == "ul" else state)
                continue
            if "value" in k.attrs:
                try:
                    num = int(k.attrs["value"])
                except ValueError:
                    pass
            L.flush()
            saved = (L.label, L.depth)
            if fmt:
                style = re.search(r"\{([a-z-]+)\}", fmt).group(1)
                core = counter(num, style)
                L.label, L.lead = saved[0] + f"({core})", fmt.replace("{" + style + "}", core)
            else:
                L.lead = "•"
            L.depth = saved[1] + 1
            for kk in k.kids:
                self.walk(kk, state if n.tag == "ol" else outer)
            L.flush()
            L.label, L.depth = saved
            L.lead = ""
            num += 1

    def link(self, a):
        href = a.attrs.get("href", "")
        if "#name=" in href and (href.startswith("#") or "type=" + self.book + "#" in href or "type=" + self.book + "&" in href):
            self.cur["links"].append((self.L.label if self.L else "", urllib.parse.unquote(href.split("#name=", 1)[1])))

    def history(self, n):
        lines, cur = [], []
        for k in iter_all(n):
            if isinstance(k, str):
                cur.append(k)
            elif k.tag == "br":
                lines.append(squeeze("".join(cur)))
                cur = []
            elif k.tag == "a" and k.attrs.get("href", "").startswith("http"):
                self.cur["ord_links"].append((squeeze(text_of(k)), k.attrs["href"]))
        lines.append(squeeze("".join(cur)))
        lines = [x for x in lines if x and x.upper() != "HISTORY"]
        self.cur["history"] += lines


def iter_nodes(n):
    for k in n.kids:
        if not isinstance(k, str):
            yield k
            yield from iter_nodes(k)


def iter_all(n):
    for k in n.kids:
        yield k
        if not isinstance(k, str):
            yield from iter_all(k)


# ---------------------------------------------------------------- from the nodes to section records

def records(code, top, contents):
    """code: dict(id, site, book, ...); top: the root node list from /book/expand; contents: [html per root node].
    Returns section dicts in reading order. Every heading becomes a record (containers too, so tables of contents
    work); `has_text` says whether it holds words of its own."""
    b = Book(code["site"], code["book"], code.get("listtype"))
    for c in contents:
        b.feed(c)
    parent = {}
    for nd in b.nodes:
        for ch in nd["children"]:
            parent.setdefault(ch, nd["id"])
    depth = {}

    def dep(i, seen=()):
        if i in depth:
            return depth[i]
        p = parent.get(i)
        depth[i] = 0 if p is None or p in seen or p not in b.by_id else dep(p, seen + (i,)) + 1
        return depth[i]

    def first_leaf_num(i, seen=0):
        nd = b.by_id.get(i)
        if nd is None or seen > 12:
            return ""
        if not nd["children"]:
            return nd["num"]
        for ch in nd["children"]:
            n = first_leaf_num(ch, seen + 1)
            if n:
                return n
        return ""

    def full_num(nd):
        """Some codes number chapters inside each title from 1 ('Chapter 1' of Title 3 holds Sec 3-1-1): the number a
        container's sections carry is its real citation."""
        num = nd["num"]
        if not num or not nd["children"]:
            return num
        leaf = first_leaf_num(nd["id"])
        pres = [leaf[:i] for i, ch in enumerate(leaf) if ch in ".-" and i]
        if num in pres or not pres:
            return num
        fits = [p for p in pres if p.endswith(("." + num, "-" + num))]
        return fits[0] if fits else num

    out, used, cite_of = [], {}, {}
    for pos, nd in enumerate(b.nodes):
        d = dep(nd["id"])
        leaf = not nd["children"]
        kind = nd["kind"] or ("title" if d == 0 and not leaf else "section" if leaf else "chapter" if d == 1 else "part")
        if kind == "section" and not leaf:
            kind = "chapter"
        nd["num"] = full_num(nd)
        cite = nd["num"] or nd["head"] or nd["id"]
        if cite in used:  # the same number twice in one code: keep both, apart
            used[cite] += 1
            cite = f"{cite} [{used[cite]}]"
        else:
            used[cite] = 1
        cite_of[nd["id"]] = cite
        chain, p = [], parent.get(nd["id"])
        while p is not None and p in b.by_id and len(chain) < 12:
            chain.insert(0, b.by_id[p])
            p = parent.get(p)
        path = [[x["kind"] or "", x["num"], x["name"]] for x in chain]
        rows = nd["rows"]
        body = "\n".join(r[1] for r in rows)
        hist = "; ".join(nd["history"])
        rec = dict(code=code["id"], cite=cite, node_id=nd["id"], kind=kind, depth=d, parent=cite_of.get(chain[-1]["id"]) if chain else None,
                   path=path, catchline=nd["name"] if nd["num"] else nd["head"], heading=nd["head"], body=body,
                   labels=[r[0] for r in rows], rows=rows, history=hist, ord_links=nd["ord_links"], images=nd["images"],
                   has_text=bool(body.strip()), sort_pos=pos,
                   url=f"https://{code['site']}.municipalcodeonline.com/book?type={code['book']}#name={urllib.parse.quote(nd['id'], safe=':,._-')}",
                   links=nd["links"])
        rec["hash"] = sha(rec["heading"], body, hist, rec["kind"], json.dumps(path))
        out.append(rec)
    # Citations: internal links (as the publisher tagged them) and numbers of this code written in the text.
    cites = {r["node_id"]: r["cite"] for r in out}
    known = {r["cite"] for r in out if r["cite"][:1].isdigit()}
    num = re.compile(r"(?<![\w.\-])(\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?){1,3})(?![\w])")
    for r in out:
        refs = []
        for lab, target in r["links"]:
            if target in cites and cites[target] != r["cite"]:
                refs.append((lab, cites[target], "county"))
        for lab, line in r["rows"]:
            for m in num.finditer(line):
                c = m.group(1)
                if c in known and c != r["cite"] and not line[max(0, m.start() - 12):m.start()].lower().rstrip().endswith(("ord.", "ordinance", "no.")):
                    refs.append((lab, c, "county"))
            for c in utah_refs(line):
                refs.append((lab, c, "utah"))
        r["xrefs"] = list(dict.fromkeys(refs))
    return out


def fetch(get, code):
    """Download one book. get(url, headers) -> (status, bytes, headers). Returns (top, [html], raw bytes for hashing).
    Sets code["listtype"], the book's default list numbering, which its page applies with a script."""
    base = f"https://{code['site']}.municipalcodeonline.com"
    st, b, _ = get(f"{base}/book?type={code['book']}", {})
    m = re.search(rb"classList\.add\('mco-listtype-([a-z]+)'\)", b)
    code["listtype"] = m.group(1).decode() if m else None
    st, b, _ = get(f"{base}/book/expand?type={code['book']}", HEADERS)
    if st != 200:
        raise RuntimeError(f"table of contents: HTTP {st}")
    top = json.loads(b)
    raw, contents = [b], []
    for n in top:
        q = urllib.parse.urlencode({"type": code["book"], "name": n["id"], "highlightTerm": "", "editing": "false",
                                    "printing": "false", "bookDataId": ""})
        st, b, _ = get(f"{base}/book/content?{q}", HEADERS)
        if st != 200:
            raise RuntimeError(f"{n['id']}: HTTP {st}")
        d = json.loads(b)
        contents.append(d.get("Text") or "")
        raw.append(b)
    return top, contents, raw


def section_html(get, code, node_id):
    """The HTML of one node, as the site serves it on its own (used by the tests to check the stored text)."""
    base = f"https://{code['site']}.municipalcodeonline.com"
    q = urllib.parse.urlencode({"type": code["book"], "name": node_id, "highlightTerm": "", "editing": "false", "printing": "false", "bookDataId": ""})
    st, b, _ = get(f"{base}/book/content?{q}", HEADERS)
    return json.loads(b).get("Text") or "" if st == 200 else None


def plain(html_text):
    """All words of an HTML fragment, for comparisons (lists' numbers are drawn by the stylesheet, so they are absent)."""
    return html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style|head)\b.*?</\1>", " ", html_text)))


if __name__ == "__main__":
    import glob
    import sys
    folder, site, book = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "ordinances"
    want = sys.argv[4] if len(sys.argv) > 4 else None
    listtype = sys.argv[5] if len(sys.argv) > 5 else "two"
    top = json.load(open(f"{folder}/_top.json", encoding="utf-8"))
    contents = [json.load(open(f, encoding="utf-8"))["Text"] for f in sorted(glob.glob(f"{folder}/[0-9]*.json"))]
    recs = records(dict(id=site, site=site, book=book, listtype=listtype), top, contents)
    print(len(recs), "records,", sum(r["has_text"] for r in recs), "with text,", sum(len(r["xrefs"]) for r in recs), "citations")
    for r in recs:
        if want and r["cite"] != want:
            continue
        print(f"\n## {r['cite']} [{r['kind']} d{r['depth']}] {r['catchline']}  <- {r['parent']}")
        print(r["body"][:1500] if want else r["body"][:160])
        if want:
            print("HISTORY:", r["history"], r["ord_links"][:3], "\nXREFS:", r["xrefs"][:10], "\n", r["url"], "\nLABELS:", r["labels"][:20])
            print([(a, len(b.split())) for a, b in chunks(r["rows"])])
