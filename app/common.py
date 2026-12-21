"""Shared pieces: text lines with subsection labels, search pieces, citation patterns."""
import hashlib
import re


def squeeze(s):
    return " ".join((s or "").replace("\xa0", " ").split())


def sha(*parts):
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


class Lines:
    """Collects text as rows of (label, depth, text). label is the subsection path, e.g. (A)(1)(a)."""

    def __init__(self):
        self.out, self.buf, self.label, self.depth, self.lead = [], [], "", 0, ""

    def add(self, s):
        if s:
            self.buf.append(s.replace("\xa0", " ").replace("\r", " ").replace("\n", " ").replace("\t", " "))

    def flush(self):
        t = re.sub(r" {2,}", " ", "".join(self.buf)).strip()
        self.buf = []
        if t or self.lead:
            self.out.append((self.label, self.depth, (self.lead + " " + t).strip() if self.lead else t))
            self.lead = ""

    def rows(self):
        """[(label, indented text)]"""
        self.flush()
        return [(lab, "  " * max(0, d) + t) for lab, d, t in self.out]


def chunks(rows, limit=330):
    """Split at line starts so no piece is longer than about `limit` words (a longer single line stands alone,
    cut at sentence ends)."""
    pieces, cur, words, first = [], [], 0, ""

    def close():
        nonlocal cur, words, first
        if cur:
            pieces.append((first, "\n".join(cur)))
        cur, words, first = [], 0, ""

    for label, line in rows:
        parts = [line]
        if len(line.split()) > limit:
            parts, acc, n = [], [], 0
            for s in re.split(r"(?<=[.;:])\s+", line):
                w = s.split()
                while len(w) > limit:
                    if acc:
                        parts.append(" ".join(acc))
                        acc, n = [], 0
                    parts.append(" ".join(w[:limit]))
                    w = w[limit:]
                if n + len(w) > limit and acc:
                    parts.append(" ".join(acc))
                    acc, n = [], 0
                acc.append(" ".join(w))
                n += len(w)
            if acc:
                parts.append(" ".join(acc))
        for p in parts:
            n = len(p.split())
            if words + n > limit:
                close()
            if not cur:
                first = label
            cur.append(p)
            words += n
    close()
    return pieces or [("", "")]


# A heading: optional kind word, a number, a separator, the name.
KINDS = r"title|chapter|article|part|division|subchapter|subtitle|appendix|exhibit|schedule|section|sec\.?|§"
HEAD = re.compile(rf"^\s*(?:({KINDS})\s+)?((?:[0-9]+[A-Za-z]?(?:[.\-][0-9A-Za-z]+)*)|(?<=\s)[IVXLC]+)\s*(?:[:.\-–—]\s*|\s+|$)(.*)$", re.I)


def heading(text):
    """'Chapter 16.27: Zoning' -> ('chapter', '16.27', 'Zoning'); 'Preface' -> ('', '', 'Preface')"""
    t = squeeze(text)
    m = HEAD.match(t)
    if not m or not m.group(2):
        return "", "", t
    kind = (m.group(1) or "").lower().rstrip(".")
    kind = {"sec": "section", "§": "section"}.get(kind, kind)
    return kind, m.group(2).rstrip(".-"), squeeze(m.group(3)) or t


# Utah Code citations inside county text, e.g. "Utah Code Ann. § 17-27a-301" or "Section 17-79-503, Utah Code".
UTAH_CITE = re.compile(r"\b(\d{1,2}[A-Z]?-\d{1,3}[a-z]{0,2}(?:\.\d+)?-\d{1,4}(?:\.\d+)?)\b")
UTAH_NEAR = re.compile(r"utah\s+code|u\.\s?c\.\s?a\.|\bUCA\b|utah\s+code\s+ann", re.I)


def utah_refs(text):
    """Utah Code section numbers named in the text (only where 'Utah Code' / UCA is written nearby)."""
    out = []
    for m in UTAH_CITE.finditer(text):
        a, b = max(0, m.start() - 80), m.end() + 60
        if UTAH_NEAR.search(text[a:b]):
            out.append(m.group(1))
    return out
