"""How high does search put the right section? Plain-English questions with known answers, each asked of one county.

On the server, with the settings loaded:   set -a; . /etc/countycode.env; set +a
  runuser -u countycode_ro -- /opt/countycode/venv/bin/python /opt/countycode/tests/rank_eval.py [-v] [--grid]
"""
import argparse
import itertools
import os
import re
import sys

sys.path.insert(0, os.environ.get("COUNTYCODE_APP", "/opt/countycode"))
import server as S  # noqa: E402

# (question, county, code, section). The code says which of the county's codes holds the answer.
QA = [("do I need a license to rent out my house for a few nights at a time", "Wasatch", "wasatch-code", "11.08.04"),
      ("noise and occupancy limits for vacation rentals", "Wasatch", "wasatch-code", "11.08.08"),
      ("does my dog need a license", "Wasatch", "wasatch-code", "8.08.01"),
      ("curfew hours for minors", "Wasatch", "wasatch-code", "7.07.01"),
      ("reckless skiing or snowboarding", "Wasatch", "wasatch-code", "7.07.03"),
      ("must a new development show it has enough water rights", "Wasatch", "wasatch-code", "10.01.01"),
      ("building permit rules for agricultural buildings", "Wasatch", "wasatch-code", "16.01.07"),
      ("when can I burn without a permit", "Cache", "cache-code", "8.12.040"),
      ("what counts as a lawful fence", "Cache", "cache-code", "15.24.010"),
      ("where is it illegal to shoot a gun", "Cache", "cache-code", "9.12.020"),
      ("vicious dog rules", "Cache", "cache-code", "6.08.080"),
      ("how do I appeal a land use decision", "Cache", "cache-code", "17.02.060"),
      ("is a business license required", "Cache", "cache-code", "5.04.020"),
      ("camping on county land without permission", "Utah", "utah-county-code", "7.07.020"),
      ("how do I ask the county for government records", "Utah", "utah-county-code", "2.03.060"),
      ("hunting at night", "Utah", "utah-county-code", "7.02.040"),
      ("rabies shots for dogs", "Utah", "utah-county-code", "5.03.030"),
      ("rules for a basement apartment or accessory dwelling unit", "Utah", "utah-county-land-use", "8.116"),
      ("running a business from home", "Utah", "utah-county-land-use", "8.20"),
      ("junk cars stored in a yard", "Utah", "utah-county-land-use", "4.12"),
      ("winter parking on county roads", "Weber", "weber-code", "42-4-2-1"),
      ("setting off fireworks without permission", "Weber", "weber-code", "30-1-3"),
      ("which dogs do not need a license", "Weber", "weber-code", "6-3-6"),
      ("deadline to file an appeal of a land use decision", "Weber", "weber-code", "102-3-6"),
      ("home occupation rules", "Weber", "weber-code", "108-13-2"),
      ("temporary signs", "Weber", "weber-code", "110-2-11"),
      ("minimum roof slope for a gable roof in the mountain architecture standards", "Weber", "weber-code", "104-22-6.120"),
      # Codes read from PDF files
      ("how tall can a fence be near the road", "Piute", "piute-zoning", "7-2.2"),
      ("building on an old lot that is smaller than the zone now allows", "Sanpete", "sanpete-land-use", "14.60.050"),
      ("what findings are needed to grant a variance", "Wayne", "wayne-zoning", "1004"),
      ("running a business out of my home", "Rich", "rich-development-code", "6-16"),
      ("appealing a decision on a rezoning petition", "Emery", "emery-zoning", "5-7-4"),
      ("can fireworks be banned when fire danger is high", "Tooele", "tooele-code", "6-22-8"),
      ("do dogs have to be licensed", "Tooele", "tooele-code", "8-3-1"),
      ("permit needed to open a gravel pit", "Tooele", "tooele-land-use", "30-3"),
      # A code saved by hand from Municode
      ("front setback in the Rural Residential zone of the Snyderville Basin", "Summit", "summit-code", "10-2-4"),
      ("can a steel shipping container be used as an accessory building in the Snyderville Basin", "Summit", "summit-code", "10-2-10"),
      ("noise and occupancy rules for nightly rentals", "Summit", "summit-code", "3-1D-5")]

ap = argparse.ArgumentParser()
ap.add_argument("-v", action="store_true", help="show each question's answer section")
ap.add_argument("--grid", action="store_true", help="try a range of ranking weights")
ap.add_argument("--keywords", action="store_true", help="score keyword search alone, as when the embedding service is down")
a = ap.parse_args()

if a.keywords:
    S.embedder.URL = ""
S.pool.open()
with S.pool.connection() as c, c.cursor() as cur:
    for q, county, code, ans in QA:
        cur.execute("SELECT catchline FROM section WHERE is_current AND code=%s AND cite=%s", (code, ans))
        r = cur.fetchone()
        if r is None:
            print("ANSWER NOT IN THE DATABASE:", code, ans)
        elif a.v:
            print(county, ans, "|", q, "|", r["catchline"][:70])


def run():
    ranks = []
    for q, county, code, ans in QA:
        text = S.search_county_code(q, county=county, limit=20, offset=0)
        names = sorted((v["name"] for v in S.CODES.values()), key=len, reverse=True)
        got = [g for g in re.findall(r"^(" + "|".join(map(re.escape, names)) + r") (\S+)", text, re.M) if g[1] != ">"]
        ranks.append(next((i for i, (n, ci) in enumerate(got, 1) if ci == ans and n == S.CODES[code]["name"]), 99))
    return ranks


def show(r):
    return (f"top1 {sum(x == 1 for x in r)}  top3 {sum(x <= 3 for x in r)}  top5 {sum(x <= 5 for x in r)}  "
            f"top10 {sum(x <= 10 for x in r)}  of {len(r)}  mrr {sum(1 / x for x in r) / len(r):.3f}")


if a.grid:
    res = []
    for rrf, w_all, w_any in itertools.product((5, 10, 20, 60), (0, .15, .3, .5), (0, .15, .3) + ((.5, .7, 1.0) if a.keywords else ())):
        S.RRF, S.W_ALL, S.W_ANY, S.W_ALL_ALONE, S.W_ANY_ALONE = rrf, w_all, w_any, w_all, w_any
        r = run()
        res.append((round(sum(1 / x for x in r) / len(r), 3), rrf, w_all, w_any, show(r)))
    for x in sorted(res, reverse=True)[:12]:
        print(x)
else:
    r = run()
    print(show(r))
    print("missed or below 3rd:", [(q, county, x) for (q, county, _, _), x in zip(QA, r) if x > 3])
sys.stdout.flush()
os._exit(0)  # the connection pool's threads would otherwise hold the exit
