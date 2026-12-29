# utah-county-code-mcp

The county codes and ordinances of Utah counties, kept up to date every night from where each county publishes them
(one, Summit County's, is a copy saved by hand; see below), and served to AI assistants as an [MCP](https://modelcontextprotocol.io) server. Claude Code, Codex, opencode,
LibreChat or any other MCP client can then look up, search and quote county law instead of answering from memory.

A companion to [utah-code-mcp](https://github.com/jsp244/utah-code-mcp) (state law): a county section that cites the
Utah Code can be followed there.

> Not legal advice, and not an official publication. Each county's own published code governs; every answer links to it.

## Which counties

| County | What is loaded | Source |
|---|---|---|
| Cache | Cache County Code | Municipal Code Online (CivicPlus) |
| Utah | Utah County Code; Utah County Land Use Ordinance | Municipal Code Online |
| Wasatch | Wasatch County Code | Municipal Code Online |
| Weber | Weber County Code (with the Land Use Code) | Municipal Code Online |
| Emery | Zoning Ordinance; separate ordinances | PDF files on the county website |
| Piute | Zoning Ordinance; Subdivision Ordinance; separate ordinances | PDF files on the county website |
| Rich | Development Code; separate ordinances | PDF files on the county website |
| Sanpete | Land Use Ordinance; Subdivision Ordinance; Administrative Code Enforcement | PDF files on the county website |
| Summit | Summit County Code (with the Snyderville Basin and Eastern Summit County development codes) | Municode: a copy saved by hand, version of December 4, 2026, not updated nightly |
| Tooele | Tooele County Code; Land Use Ordinance (one file per chapter) | PDF files on the county website |
| Wayne | Zoning Ordinance; Subdivision Ordinance; Land Use Administrative Manual | PDF files on the county website |

Not included: the other 18 counties. Most publish through Municode (Davis, Iron, Salt Lake, Uintah),
American Legal Publishing (Beaver, Daggett, Duchesne, Garfield, Kane, Millard, Morgan, San Juan, Sevier, Washington)
or General Code (Grand), whose sites turn away automated readers; this project does not try to get around that.
Box Elder's code host works only in a browser, and Carbon and Juab have no complete code online. The reason for each is in [app/sources.json](app/sources.json) and the `list_counties` tool.
City codes are not included.

Codes from Municipal Code Online come with exact text, list numbering and each section's adoption and amendment
history, with links to the ordinances. Codes that a county posts only as PDF files are read from those files: text
is extracted by pdftotext, and the scanned files are read by OCR (tesseract), which can make mistakes; those
sections say so. PDF codes have no subsection lookup, and some may be out of date (Wayne County's date from 2011):
the county's own office has the current text.

Summit County's code is read from files saved by hand from Municode (see [Codes saved by hand](#codes-saved-by-hand)):
the version Municode had online on December 4, 2026 (Code Supplement 2 Update 1), with list numbering, tables and
each section's history. It changes only when new files are saved, and every answer from it says so. Municode lists
ordinances adopted since then but not yet in the code (among them Ord. 1019 to 1025 of 2026, amending Titles 10 and
11); they are not in this copy.

## What you get

Six read-only tools:

| Tool | What it does |
|---|---|
| `list_counties` | Which counties and codes are here, how many sections, when they were last checked, and what is missing and why |
| `search_county_code` | Search in plain English (meaning + keywords), or `mode="exact"` to list **every** section containing a phrase, with a true count; limit to one county |
| `get_county_section` | Full text of a section or one subsection (`Wasatch County Code 16.01.07(B)(2)`), its history and link; a title or chapter gives its table of contents |
| `county_cited_by` | Sections that cite a given county section, or (`of="utah"`) every county section that cites a given Utah Code section |
| `county_section_history` | The history the county publishes, the ordinances it links, and the changes this install has seen |
| `county_recent_changes` | Sections the nightly update saw added, changed or removed |

The server tells the assistant to name the county it quotes (section numbers repeat from county to county), to read
the whole section before saying what it requires, and that an online code can lag behind newly adopted ordinances.

## Requirements

- Debian 12/13 or Ubuntu 24.04+ (a small VM or container: 2+ cores, 2 GB RAM, 4 GB disk).
- For meaning-based search, an embedding model served by [Ollama](https://ollama.com), on this machine or another.
  Without one, search uses keywords only.
- Internet access to the county sites.

## Install

```sh
git clone https://github.com/jsp244/utah-county-code-mcp.git
cd utah-county-code-mcp
sudo ./install.sh
```

The installer sets up PostgreSQL with pgvector, poppler-utils and tesseract (for PDF codes), a Python virtual
environment in `/opt/countycode`, a read-only database user for the server, the `countycode-mcp` service, a nightly
`countycode-update.timer`, and the `countycode` command. Settings live in `/etc/countycode.env`
(see [countycode.env.example](countycode.env.example)).

### Embedding model

The recommended model is Google's **EmbeddingGemma 2** (Apache 2.0), which needs a recent Ollama:

```sh
ollama pull hf.co/ggml-org/embeddinggemma-2-GGUF:Q8_0
```

Then set `COUNTYCODE_EMBED_URL` and `COUNTYCODE_EMBED_MODEL` in `/etc/countycode.env`. `nomic-embed-text` also works
with any Ollama version. Other models: set `COUNTYCODE_EMBED_DIM` to their vector size; the prompt formats for
EmbeddingGemma, nomic and Qwen3-Embedding are in [app/embedder.py](app/embedder.py).

### First load

```sh
sudo countycode update --codes wasatch-code   # optional: one county first, about two minutes
sudo countycode update                         # everything
```

The full load makes about 170 requests, two seconds apart on each site (more where the site asks for it), reads about 60 PDF files (OCR takes a few minutes), and
embeds about 10,000 passages (Summit County's copy, if its files are present, adds about 2,000 more and no requests). Plan on 15 to 30 minutes, depending on your GPU. The nightly run skips anything whose
download has not changed.

## Connect an assistant

The server speaks MCP over streamable HTTP at `http://HOST:8096/mcp`. By default it listens on 127.0.0.1 only.
To reach it from other machines, either set `COUNTYCODE_HOST=0.0.0.0` and list the names clients use in
`COUNTYCODE_ALLOWED_HOSTS`, or put a reverse proxy in front ([example](deploy/nginx-countycode.conf.example)).
There is no login on your own network: keep it private, and use the outside entrance below to share it.

```sh
# Claude Code
claude mcp add --scope user --transport http countycode http://HOST:8096/mcp
# Codex
codex mcp add countycode --url http://HOST:8096/mcp
```

opencode (`~/.config/opencode/opencode.json`):
```json
"mcp": { "countycode": { "type": "remote", "url": "http://HOST:8096/mcp" } }
```

LibreChat (`librechat.yaml`):
```yaml
mcpServers:
  countycode:
    type: streamable-http
    url: http://HOST:8096/mcp
    title: Utah County Codes
    timeout: 60000
    serverInstructions: true
mcpSettings:
  allowedAddresses:
    - HOST:8096        # LibreChat blocks private addresses unless listed
```

## Sharing it with people outside your network

The server has no login of its own: on your network anyone can use it. To let a few people in from outside,
use the second entrance in [deploy/nginx-countycode.conf.example](deploy/nginx-countycode.conf.example) behind a
tunnel or reverse proxy that gives you a public https address:

- Every outside request needs a current **token**. Give each person their own:
  `sudo countycode-token add jane --days 90` prints the token (and, with `COUNTYCODE_PUBLIC_URL` set, the full
  address `https://YOUR.NAME/mcp/TOKEN`). Only a hash is stored. `countycode-token list | extend NAME | revoke NAME`.
  When a token runs out, the assistant shows `COUNTYCODE_RENEW_MESSAGE`.
- The token can be part of the address, so it works in every MCP client, including chat apps that only take a URL;
  clients that can send headers may use `Authorization: Bearer TOKEN` with `https://YOUR.NAME/mcp` instead.
- nginx limits each token to 30 requests a minute (short bursts allowed) and everyone together to 120, at most 4
  connections per token, and logs only the first characters of a token.
- Firewall the machine so only the tunnel can reach port 8080, and so the server cannot reach the rest of your
  network: then a flaw in the server software stops at this machine.

What a token gives is read access to public ordinances, so a leaked one mostly costs you computing time; revoke it.

## Nightly update and alerts

`countycode-update.timer` runs at 04:20 local time. It downloads each code again (the Municipal Code Online books one
title per request, the PDF files and the pages that list them), skips anything unchanged, records the differences
(the old text is kept), and embeds new text. Set `COUNTYCODE_NOTIFY_URL` (for example an [ntfy](https://ntfy.sh)
topic) to get a message when sections change or a source fails, for example when a county renames a PDF file.
Log: `journalctl -u countycode-update`.

Before it asks a site for anything, the update reads the site's `robots.txt` ([RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html)). It never asks for
an address that is closed to programs, and it waits as long between two requests as the site wants, at least two seconds. When a county's address leads
on to another site, the rules there count as well. A site that answers "not there" or "refused" (any 4xx but 429) has no rules. If the file cannot be
read, the rules of the night before count; without them the site is left alone that night, and the code is reported as failed.

When a county puts a file under a new address, the sections get that address. That is not recorded as a change of the law. An old text keeps the
address where it stood.

## Adding a county

Add an entry to [app/sources.json](app/sources.json):
- `kind: "mco"` with `site` (the `<site>.municipalcodeonline.com` name) and `book` (usually `ordinances`), or
- `kind: "pdf"` with fixed `files`, or an `index` page and a `match` pattern for its links (`strip` takes a version stamp such as
  `?t=202404081048090` off them); `heading` and `chapter` patterns if the default does not find the section headings (`python3 app/docs.py ID file.pdf` shows what it finds),
  and `split: "whole"` for short single ordinances.

After changing a pattern, `countycode update --reparse --codes ID` reads that code again even though the county's file
has not changed, replacing the stored reading without recording it as a change to the law.

## Codes saved by hand

Municode does not allow automated reading, so a code published there can only be loaded from files saved in a
browser. `kind: "municode"` entries in [app/sources.json](app/sources.json) name them, as paths inside
`COUNTYCODE_MANUAL_DIR` (default `/var/lib/countycode/manual`, readable by the `countycode` user):

- `export`: the spreadsheet made by the code's **Export** button on Municode (one row per heading: Url, NodeId, Title,
  Subtitle, Content).
- `fill` (optional): a JSON list of `{"nodeId": ..., "html": ...}` with the HTML of each section whose spreadsheet cell
  reads only "Content is too large for cell." (the section's text as its page shows it).
- `pdf` (optional): the code's publication PDF. Tables, which the spreadsheet flattens into one cell per line, are
  put back into rows using its layout, but only where it holds exactly the spreadsheet's text.

`as_of`, `version` and `lag` in the entry describe the copy, and the server repeats them in its answers. The nightly
update reads these files and never contacts Municode; a code whose files are not there is skipped without an alert.
To bring one up to date, save new files, change the file names and `as_of`, and run `countycode update --codes ID`:
the differences are recorded like any other change. This repository contains no copy of any code.

## Search quality

[tests/rank_eval.py](tests/rank_eval.py) asks 38 plain-English questions with known answers, each of one county.
December 2026:

| Right section ranked (of 38) | 1st | top 3 | top 5 | top 10 |
|---|---|---|---|---|
| EmbeddingGemma 2, tuned weights | 31 | 36 | 37 | 37 |
| keywords only (no embedding service) | 18 | 28 | 35 | 38 |

On the first 32 questions, `nomic-embed-text` put the right section first for 22 (EmbeddingGemma 2: 27).

Weights are at the top of [app/server.py](app/server.py) (`RRF, W_MEANING, W_ALL, W_ANY`, and the keyword-only pair
used when the embedding service does not answer); `--grid` tries others and `--keywords` scores keyword search alone.

## Where the data comes from

[SOURCES.md](SOURCES.md) lists every source with its address, what it fills, how often it is read, and how a single
record leads back to it. The same list as a spreadsheet: [data/sources.csv](data/sources.csv).

## Tests

The installer copies the tests to `/opt/countycode/tests`. As root:

```sh
set -a; . /etc/countycode.env; set +a
runuser -u countycode -- /opt/countycode/venv/bin/python /opt/countycode/tests/web_check.py 30     # stored text vs the live pages
runuser -u countycode_ro -- /opt/countycode/venv/bin/python /opt/countycode/tests/rank_eval.py     # search quality
/opt/countycode/venv/bin/python /opt/countycode/tests/ask.py get_county_section cite="Wasatch 16.01.07"
```

[tests/change_test.py](tests/change_test.py) loads a code into a scratch database, edits it, and checks that changed,
added, removed and renamed sections are recorded (instructions at the top of the file).
[tests/update_test.py](tests/update_test.py) lets a pretend web answer and checks that `robots.txt` is obeyed and that a file that
moves is no change of the law; [tests/robots_test.py](tests/robots_test.py) checks how a `robots.txt` is understood.

## How it works

- **Municipal Code Online:** the viewer's own JSON endpoints give the table of contents and, per title, the HTML of
  every chapter and section in it. Headings become sections; the publisher's links and the numbers written in the
  text become citations. List numbers (A., 1., a.) are drawn by the site's stylesheet, not written in the text, so
  they are rebuilt from the same rules, including each book's default list style. On the December 2026 codes no
  heading is lost and 30 of 30 random sections match the publisher's own section pages word for word.
- **PDF codes:** pdftotext (and tesseract for scans), running headers, footers and contents pages removed, lines
  rejoined into paragraphs, and sections found by their headings with a pattern per document.
- **Codes saved by hand (Municode):** the export's node ids give the tree of titles, chapters, articles and sections.
  List labels (A., 1., a., (1)) stand on lines of their own, so their depth is worked out from the order they come in;
  on the 15 sections also saved as HTML, where the depth is marked, all 1,229 labels land at the right depth.
- **Storage:** PostgreSQL. One row per version of every heading; long sections are split at line breaks into
  passages of at most 330 words for embedding (pgvector, HNSW index) and full-text search.
- **Search:** meaning (embeddings), all-words and any-word (weighted by how rare each word is) rankings merged by
  reciprocal rank fusion.

## License

MIT for the code. The county codes themselves are public law; this repository contains no copy of them.
