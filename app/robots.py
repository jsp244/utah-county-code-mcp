"""What a site's robots.txt asks of programs, read the way RFC 9309 says: of all rules that fit an address the longest counts, * stands for
anything and $ for the end. (Python's own urllib.robotparser takes the first rule that fits and does not know * and $.)"""
import re
from urllib.parse import unquote, urlsplit


class Rules:
    """The rules for every program (User-agent: *). An empty text has none: then everything is open."""

    def __init__(self, text=""):
        self.rules, self.pause = [], 0  # (length, allowed, pattern) of each rule; seconds between two requests
        ours = names = False  # is this group for us; are we still among the names at its top
        for line in text.lstrip("\ufeff").splitlines():
            key, _, value = (x.strip() for x in line.split("#")[0].partition(":"))
            key = key.lower()
            if key == "user-agent":
                ours, names = value == "*" or (ours and names), True
            elif key in ("allow", "disallow", "crawl-delay"):
                names = False
                if ours and key == "crawl-delay":
                    self.pause = max(self.pause, float(value) if re.fullmatch(r"\d+(\.\d+)?", value) else 0)
                elif ours and value:
                    self.rules.append((len(value), key == "allow", pattern(value)))

    def allows(self, url):
        u = urlsplit(url)
        path = unquote(u.path or "/") + ("?" + unquote(u.query) if u.query else "")
        return max(((n, ok) for n, ok, p in self.rules if p.match(path)), default=(0, True))[1]


def pattern(rule):
    """/*.pdf$ -> an expression that fits every address ending in .pdf"""
    end = rule.endswith("$")
    return re.compile(".*".join(re.escape(unquote(x)) for x in (rule[:-1] if end else rule).split("*")) + (r"\Z" if end else ""), re.S)
