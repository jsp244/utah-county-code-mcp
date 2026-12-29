"""Codes published only as PDF files on a county's website.

A code in sources.json with kind "pdf" lists its files, or a page whose links to them match a pattern:
  "files": [{"url": ..., "title": ...}]           fixed files
  "index": {"url": page, "match": regex, "exclude": regex, "strip": regex}   every link on the page that matches, without what
                                                  "strip" finds in it (a version stamp such as ?t=202404081048090)
  "split": "sections" (default) | "whole"           cut at section headings, or one record per file
  "heading": regex with groups num and (optional) title: a section heading line
  "chapter": regex with groups num and title: a chapter heading line (gives the table of contents)
  "cite": "{chapter}-{num}" when section numbers start again in every chapter
Text comes from pdftotext (poppler-utils). Scanned files with no text layer are read with tesseract when it is
installed, and their records say so.
"""
import collections
import hashlib
import html
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse

from common import chunks, sha, squeeze, utah_refs

HEADING = r"^\s*(?:SECTION|Section|SEC\.?|Sec\.?|§)?\s*(?P<num>\d{1,3}[A-Z]?(?:[.\-]\d{1,4}[A-Za-z]?){1,3})\.?\s*(?:[-–—:.]\s*)?(?P<title>[A-Z][^\n]{1,160})?$"
CHAPTER = r"^\s*(?:CHAPTER|Chapter|ARTICLE|Article)\s+(?P<num>[0-9IVXLC]+[A-Za-z]?(?:[.\-]\d+)?)\s*[.:\-–—]?\s*(?P<title>[^a-z]{0,90})$"
ZW = re.compile("[​‌‍⁠﻿­]")
LEADER = re.compile(r"\.{5,}|(?:\. ){4,}|\s\d{1,3}\s*$")
PAGENO = re.compile(r"^\s*(?:page\s*)?\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?\s*$", re.I)
MARK = re.compile(r"^\s*(?:\(?\d{1,3}\)|\(?[a-zA-Z]{1,2}\)|\d{1,3}\.(?!\d)|[A-Za-z]\.(?=\s)|[ivxIVX]{1,4}\.(?=\s)|[•●▪\-–*])\s")
OCR_NOTE = "This file is a scan; its text was read by OCR and may contain errors. Check the original."


def links(get, index):
    st, b, _ = get(index["url"])
    if st != 200:
        raise RuntimeError(f"index page {index['url']}: HTTP {st}")
    page = b.decode("utf-8", "replace")
    out = []
    for m in re.finditer(r"<a\b[^>]*?\shref=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", page, re.S | re.I):
        url = urllib.parse.urljoin(index["url"], html.unescape(m.group(1)))
        if not url.startswith("http") or not re.search(index["match"], url, re.I):
            continue
        if index.get("exclude") and re.search(index["exclude"], url, re.I):
            continue
        url = re.sub(index["strip"], "", url) if index.get("strip") else url
        title = squeeze(html.unescape(re.sub(r"<[^>]+>", " ", m.group(2))))
        if url not in [u for u, _ in out]:
            out.append((url, title))
    if not out:
        raise RuntimeError(f"no matching files on {index['url']}")
    return [{"url": u, "title": t or file_title(u)} for u, t in out]


def file_title(url):
    n = urllib.parse.unquote(url.rstrip("/").rsplit("/", 1)[-1])
    n = re.sub(r"\.pdf$", "", n, flags=re.I)
    return squeeze(re.sub(r"[-_]+", " ", n))


def pdf_pages(data):
    """[(page number, text)]; scanned files go through OCR when tesseract is installed."""
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "f.pdf")
        open(f, "wb").write(data)
        txt = subprocess.run(["pdftotext", "-enc", "UTF-8", f, "-"], capture_output=True, timeout=600).stdout.decode("utf-8", "replace")
        pages = txt.split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        if sum(len(p.strip()) for p in pages) >= 100 * max(1, len(pages)) or not shutil.which("tesseract"):
            return [(i + 1, p) for i, p in enumerate(pages)], False
        subprocess.run(["pdftoppm", "-r", "300", "-gray", "-png", f, os.path.join(d, "p")], capture_output=True, timeout=1800)
        out = []
        for i, png in enumerate(sorted(x for x in os.listdir(d) if x.endswith(".png"))):
            r = subprocess.run(["tesseract", os.path.join(d, png), "-", "--psm", "6"], capture_output=True, timeout=600)
            out.append((i + 1, r.stdout.decode("utf-8", "replace")))
        return out, True


def clean(pages):
    """Drop running headers and footers (lines on many pages) and page numbers. -> [(page, line)]"""
    pages = [(p, ZW.sub("", t)) for p, t in pages]
    seen = collections.Counter()
    for _, t in pages:
        seen.update({re.sub(r"\d+", "#", squeeze(x)) for x in t.split("\n") if squeeze(x)})
    many = max(3, int(0.3 * len(pages)))
    out = []
    for p, t in pages:
        rows = t.split("\n")
        last = max((k for k, x in enumerate(rows) if squeeze(x)), default=-1)
        for k, x in enumerate(rows):
            s = squeeze(x)
            if s and (PAGENO.match(s) or (seen[re.sub(r"\d+", "#", s)] >= many and len(s) < 120 and re.search(r"[A-Za-z]{3}", s))):
                continue
            # A page number in chapter-page form ("2-14") as the last line of page 14.
            if k == last and re.fullmatch(r"\d+[A-Z]?\s?-\s?" + str(p), s):
                continue
            out.append((p, x.rstrip()))
    return out


def in_chapter(num, chapter):
    """Does section 2-4-1 belong to chapter 2-4 (or 1-3-1 to chapter I)? A chapter heading the reader missed must
    not lend its name to the sections of the next one."""
    if re.fullmatch(r"[IVXLC]+", chapter):
        v = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
        chapter = str(sum(-v[a] if v.get(b, 0) > v[a] else v[a] for a, b in zip(chapter, chapter[1:] + " ")))
    return num.startswith((chapter + "-", chapter + "."))


def split_title(t):
    """'Notice of Issued Permit. Upon the approval ...' -> ('Notice of Issued Permit', 'Upon the approval ...');
    a title with nothing after it -> (title, None)."""
    m = re.match(r"^(.{3,70}?)\.\s+(\S.{10,})$", t)
    if not m or re.search(r"\b(?:[A-Z]|No|Nos|Sec|St|Ave|Co|Inc|Ord|U\.S)$", m.group(1)):  # an abbreviation, not the end
        return t, None
    return m.group(1), m.group(2)


def reflow(lines):
    """Join the lines of a paragraph that the PDF broke at its margin. -> [text]"""
    out = []
    for x in lines:
        s = squeeze(x)
        if not s:
            if out and out[-1] != "":
                out.append("")
            continue
        if out and out[-1] and not MARK.match(x) and (not re.search(r"[.:;!?)]$", out[-1]) or s[:1].islower()):
            out[-1] = out[-1][:-1] + s if re.search(r"[a-z]-$", out[-1]) and s[:1].islower() else out[-1] + " " + s
        else:
            out.append(s)
    while out and out[-1] == "":
        out.pop()
    return [x for x in out if x]


def records(code, files):
    """files: [(url, title, pages, ocr)] -> section dicts"""
    head = re.compile(code.get("heading") or HEADING)
    chap = re.compile(code.get("chapter") or CHAPTER)
    whole = code.get("split") == "whole"
    out, used = [], collections.Counter()

    def add(rec):
        c = rec["cite"]
        used[c] += 1
        if used[c] > 1:
            rec["cite"] = f"{c} [{used[c]}]"
        rec["sort_pos"] = len(out)
        out.append(rec)

    for url, title, pages, ocr in files:
        lines = clean(pages)
        if whole:
            body = reflow([x for _, x in lines])
            add(make(code, title, title, "section", [], body, url, pages[0][0] if pages else 1, ocr, None))
            continue
        # Find headings. Pages of a table of contents (three or more dot leaders) hold none.
        # A mark is (line, kind, number, title, page, first body line).
        toc = collections.Counter(p for p, x in lines if re.search(r"\.{5,}|(?:\. ){4,}", x))
        toc = {p for p, n in toc.items() if n >= 3}
        marks = []
        chapter = None
        for i, (p, x) in enumerate(lines):
            s = squeeze(x)
            if not s or p in toc or LEADER.search(s):
                continue
            m = chap.match(s)
            if m:
                marks.append((i, "chapter", m.group("num"), squeeze(m.groupdict().get("title") or ""), p, i + 1))
                chapter = m.group("num")
                continue
            m = head.match(s)
            if m:
                num = re.sub(r"\s+", "", m.group("num")).rstrip(".")
                if code.get("cite"):
                    num = code["cite"].format(chapter=chapter or "0", num=num)
                t = squeeze(m.groupdict().get("title") or "")
                rest = m.groupdict().get("rest") or ""
                if squeeze(rest):  # the section's text starts on the heading's own line
                    lines[i] = (p, rest)
                    marks.append((i, "section", num, t, p, i))
                else:
                    first, after = split_title(t)
                    if after:  # "General. Off-street parking shall ...": the title, then the text
                        lines[i] = (p, after)
                        marks.append((i, "section", num, first, p, i))
                    else:
                        marks.append((i, "section", num, t, p, i + 1))
        # Keep only numbers shaped like most of the document's (1-2-3, 14.20.010 ...): a table row such as
        # "3.5 Side" is not a heading.
        shape = lambda n: re.sub(r"[^.\-]", "", n)
        shapes = collections.Counter(shape(m[2]) for m in marks if m[1] == "section" and not code.get("cite"))
        total = sum(shapes.values())
        if total >= 10:
            ok = {k for k, v in shapes.items() if v >= 0.1 * total}
            marks = [m for m in marks if m[1] != "section" or code.get("cite") or shape(m[2]) in ok]
        ends = [marks[k + 1][0] for k in range(len(marks) - 1)] + [len(lines)]
        # A number seen twice: keep the copy with the most text under it (the other is a contents list).
        size = [sum(len(squeeze(x)) for _, x in lines[mk[5]:e]) for mk, e in zip(marks, ends)]
        best = {}
        for k, mk in enumerate(marks):
            key = (mk[1], mk[2])
            if key not in best or size[k] > size[best[key]]:
                best[key] = k
        keep = [marks[k] for k in sorted(best.values())]
        # No usable headings: one record per page. (A single file needs three headings to be trusted; one file of
        # several, such as one chapter, may hold only one or two sections.)
        if len([m for m in keep if m[1] == "section"]) < (1 if len(files) > 1 else 3):
            for p, t in pages:
                body = reflow([x for q, x in lines if q == p])
                if body:
                    add(make(code, f"p. {p}" if len(files) == 1 else f"{title}, p. {p}", f"{title}, page {p}", "section",
                             [["", "", title]], body, url, p, ocr, None))
            continue
        front = reflow([x for q, x in lines[:keep[0][0]] if q not in toc and not LEADER.search(squeeze(x))])
        if front:
            add(make(code, f"{title} (front matter)" if len(files) > 1 else "Front matter", "Front matter", "section", [], front, url, 1, ocr, None))
        # A chapter's citation is the number its sections carry: "Chapter 4" of Title 2 holds 2-4-1, so it is 2-4.
        chap_cite = {}
        for k, mk in enumerate(keep):
            if mk[1] != "chapter":
                continue
            nxt = next((m for m in keep[k + 1:] if m[1] in ("section", "chapter")), None)
            cite = mk[2]
            if nxt and nxt[1] == "section":
                pres = [nxt[2][:j] for j, ch in enumerate(nxt[2]) if ch in ".-" and j]
                fits = [x for x in pres if x == mk[2] or x.endswith(("-" + mk[2], "." + mk[2]))]
                cite = fits[-1] if fits else cite  # the longest: 1-1 (Title 1, Chapter 1), not 1
            chap_cite[k] = cite
        cur_ch = None
        for k, (i, kind, num, t, p, start) in enumerate(keep):
            end = keep[k + 1][0] if k + 1 < len(keep) else len(lines)
            body_lines = [x for _, x in lines[start:end]]
            if kind == "section" and not t and start > i:  # number alone on its line: the title is the next line
                while body_lines and not squeeze(body_lines[0]):
                    body_lines.pop(0)
                if body_lines and len(squeeze(body_lines[0])) < 120:
                    t, after = split_title(squeeze(body_lines.pop(0)))
                    if after:
                        body_lines.insert(0, after)
                    t = t.rstrip(".:")
            body = reflow(body_lines)
            if kind == "chapter":
                cur_ch = [["chapter", chap_cite[k], t]]
                add(make(code, f"Chapter {chap_cite[k]}", t, "chapter", [], body, url, p, ocr, None))
            else:
                ch = cur_ch if cur_ch and (code.get("cite") or in_chapter(num, cur_ch[0][1])) else None
                add(make(code, num, t, "section", ch or [], body, url, p, ocr, f"Chapter {ch[0][1]}" if ch else None))
    # Citations: numbers of this code, and the Utah Code, written in the text.
    known = {r["cite"] for r in out if r["cite"][:1].isdigit()}
    num = re.compile(r"(?<![\w.\-])(\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?){1,3})(?![\w])")
    for r in out:
        refs = []
        for lab, line in r["rows"]:
            refs += [(lab, m.group(1), "county") for m in num.finditer(line) if m.group(1) in known and m.group(1) != r["cite"]]
            refs += [(lab, c, "utah") for c in utah_refs(line)]
        r["xrefs"] = list(dict.fromkeys(refs))
    return out


def make(code, cite, catch, kind, path, body, url, page, ocr, parent):
    rows = [("", x) for x in body]
    if ocr and body:
        rows.insert(0, ("", f"[{OCR_NOTE}]"))
    text = "\n".join(x for _, x in rows)
    rec = dict(code=code["id"], cite=cite, node_id=f"{url}#{cite}", kind=kind, depth=1 if parent else 0, parent=parent, path=path,
               catchline=catch or cite, heading=f"{cite} {catch}".strip(), body=text, labels=[r[0] for r in rows], rows=rows,
               history="", ord_links=[], images=[], has_text=bool(text.strip()), url=f"{url}#page={page}", page=page)
    rec["hash"] = sha(rec["heading"], text, kind, str(path))
    return rec


def read(get, code, seed=None):
    """-> (sha256 of the downloaded files, a function that makes the records, newest Last-Modified)"""
    files = list(code.get("files") or [])
    if code.get("index"):
        files += links(get, code["index"])
    got, h, lms = [], hashlib.sha256(), []
    for f in files:
        if seed:
            data = open(os.path.join(seed, code["id"], hashlib.sha256(f["url"].encode()).hexdigest()[:16] + ".pdf"), "rb").read()
            lm = None
        else:
            st, data, hd = get(f["url"])
            if st != 200 or not data.startswith(b"%PDF"):
                raise RuntimeError(f"{f['url']}: HTTP {st}" + ("" if st != 200 else ", not a PDF"))
            lm = hd.get("Last-Modified")
        h.update(f["url"].encode() + b"\0" + hashlib.sha256(data).digest())
        got.append((f, data))
        if lm:
            lms.append(lm)

    def make_all():
        parsed = []
        for f, data in got:
            pages, ocr = pdf_pages(data)
            parsed.append((f["url"], f.get("title") or file_title(f["url"]), pages, ocr))
        return records(code, parsed)

    code["files_seen"] = files
    return h.hexdigest(), make_all, (max(lms) if lms else None)


if __name__ == "__main__":
    import json
    import sys
    # docs.py CODE_ID FILE.pdf [FILE.pdf ...]   parse local files with the settings in sources.json
    here = os.path.dirname(os.path.abspath(__file__))
    code = next(c for c in json.load(open(os.path.join(here, "sources.json")))["codes"] if c["id"] == sys.argv[1])
    files = []
    for p in sys.argv[2:]:
        pages, ocr = pdf_pages(open(p, "rb").read())
        files.append((p, file_title(p), pages, ocr))
    recs = records(code, files)
    print(len(recs), "records", sum(r["kind"] == "section" for r in recs), "sections", sum(r["kind"] == "chapter" for r in recs), "chapters")
    for r in recs:
        print(f"{r['cite']:>14} p{r['page']:<4} {r['catchline'][:70]!r:72} {len(r['body'])}")
