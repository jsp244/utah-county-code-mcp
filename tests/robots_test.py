"""Does app/robots.py read a robots.txt the way RFC 9309 says?   python tests/robots_test.py   (needs no database, no network and no packages)"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "app"), os.path.join(HERE, "..")]  # in the repository, and as installed
from robots import Rules  # noqa: E402

bad = 0


def check(what, text, pause=0, open_=(), closed=()):
    """Every address in open_ is open to programs, every one in closed is not."""
    global bad
    r = Rules(text)
    wrong = [f"closed: {u}" for u in open_ if not r.allows(u)] + [f"open: {u}" for u in closed if r.allows(u)] + ([f"pause {r.pause}"] if r.pause != pause else [])
    bad += bool(wrong)
    print("FAIL" if wrong else "PASS", what, *wrong)


# The files of December 26, 2026, shortened. What they say to other programs is changed, so that a mix-up shows.
LE = "https://le.utah.gov"
check("le.utah.gov", """# Curated on pubngx for Google organic indexing (2026-11-23).
User-agent: Slurp
Crawl-delay: 20
Disallow: /

User-agent: *
Crawl-delay: 10
Disallow: /templates/
Disallow: /lfa/cobi/t3$t/
Disallow: /DynaBill/svotes.jsp
Disallow: /av/floorArchive.jsp

Sitemap: https://le.utah.gov/sitemap.xml
""", 10, [LE + x for x in ("", "/", "/data/2027GS/HB0015.json", "/bills/billSearch.jsp?sess=2027GS&disp=all&sen=all", "/mtgvotes.jsp?voteid=42410", "/Session/2027/bills/introduced/HB0015.xml",
                           "/interim/2026/html/00003918.htm", "/lfa/cobi/")],
      [LE + x for x in ("/DynaBill/svotes.jsp?sessionid=2027GS&voteid=1&house=H", "/av/floorArchive.jsp", "/lfa/cobi/t3$t/x", "/templates/")])
FILE = "https://cms3.revize.com/revize/tooelecountyut/Document%20Center/Land%20Use%20Ordinance/chapter5"
check("cms3.revize.com: only what ends in .pdf", "User-Agent: W3C-checklink\nDisallow:\n\nUser-agent: *\nAllow: /*.pdf$\nAllow: /*.DOC$\nDisallow: /",
      0, [FILE + ".pdf", FILE.replace("%20", " ") + ".pdf"], [FILE + ".pdf?t=202404081048090", FILE + ".php", FILE + ".PDF", "https://cms3.revize.com/"])
S = "https://www.sanpetecountyutah.gov"
check("www.sanpetecountyutah.gov: a Sitemap line does not end the group, another group does", """user-agent: Baiduspider
Disallow: /
User-agent: *
Disallow: /admin
Disallow: /Search
Sitemap: /sitemap.xml
Disallow: /RSS.aspx
# added 2026-10-20 by Add-RobotsRules
Disallow: /common/modules/icalendar/
Crawl-delay: 10
User-agent: Siteimprove
Crawl-delay: 20
User-agent: GPTBot
User-agent: ClaudeBot
Disallow: /DocumentCenter
""", 10, [S + "/DocumentCenter/View/362/Land-Use-Ordinance-PDF", S + "/174/Planning-Zoning", S + "/rss.aspx"], [S + "/RSS.aspx", S + "/admin/x", S + "/common/modules/icalendar/a"])
check("ut-sanpetecounty.civicplus.com: closed", "User-agent: Screaming Frog SEO Spider bde2423e\nAllow: /\nUser-agent: Twitterbot\nAllow: /m/newsflash/\nUser-agent: *\nDisallow: /",
      closed=["https://ut-sanpetecounty.civicplus.com/DocumentCenter/View/363"])

# The rules of the RFC one by one.
X = "https://x.org"
check("no text, no rules", "", open_=[X, X + "/a?b=c"])
check("a page for people is no list of rules", "<!DOCTYPE html><html><body>Not found: /robots.txt</body></html>", open_=[X + "/a"])
check("an empty Disallow closes nothing", "User-agent: *\nDisallow:\n", open_=[X + "/a"])
check("rules for others are not ours", "User-agent: GPTBot\nDisallow: /\n", open_=[X + "/a"])
check("one group for several names", "User-agent: GPTBot\nUser-agent: *\nUser-agent: CCBot\nDisallow: /a\n", closed=[X + "/a"])
check("several groups for all are one", "User-agent: *\nDisallow: /a\n\nUser-agent: GPTBot\nDisallow: /b\n\nUser-agent: *\nDisallow: /c\n", 0, [X + "/b"], [X + "/a", X + "/c"])
check("the longest rule counts, not the first", "User-agent: *\nDisallow: /wp-admin/\nAllow: /wp-admin/admin-ajax.php\n", 0, [X + "/wp-admin/admin-ajax.php"], [X + "/wp-admin/x"])
check("of two that are as long, Allow", "User-agent: *\nDisallow: /a/b\nAllow: /a/*\n", open_=[X + "/a/b"])
check("* in the middle, and in the part after ?", "User-agent: *\nDisallow: /a/*/print\nDisallow: /*?*sort=\n", 0, [X + "/a/print", X + "/b?x=1"], [X + "/a/b/c/print.html", X + "/b?x=1&sort=up"])
check("large and small letters differ in an address, not in the words", "USER-AGENT: *\nDISALLOW: /Map\n", 0, [X + "/map"], [X + "/Map.asp"])
check("%20 is a space, %2A a real star", "User-agent: *\nDisallow: /My%20Files/\nDisallow: /b/%2A\n", 0, [X + "/b/c"], [X + "/My Files/a", X + "/My%20Files/a", X + "/b/*"])
check("comments, Windows line ends and a byte order mark", "\ufeffUser-agent: * # all\r\nDisallow: /a # not this\r\nCrawl-delay: 2.5\r\nCrawl-delay: soon\r\n", 2.5, [X + "/b"], [X + "/a"])

print("ALL PASS" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
