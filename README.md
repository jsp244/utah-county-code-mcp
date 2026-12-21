# utah-county-code-mcp

The county codes and ordinances of Utah counties, kept up to date every night from where each county publishes them,
and served to AI assistants as an [MCP](https://modelcontextprotocol.io) server. Claude Code, Codex, opencode,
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
| Tooele | Tooele County Code; Land Use Ordinance (one file per chapter) | PDF files on the county website |
| Wayne | Zoning Ordinance; Subdivision Ordinance; Land Use Administrative Manual | PDF files on the county website |

Not included: the other 19 counties. Most publish through Municode (Davis, Iron, Salt Lake, Summit, Uintah),
American Legal Publishing (Beaver, Daggett, Duchesne, Garfield, Kane, Millard, Morgan, San Juan, Sevier, Washington)
or General Code (Grand), whose sites turn away automated readers; this project does not try to get around that.
Box Elder's code host works only in a browser, and Carbon and Juab have no complete code online. The reason for each is in [app/sources.json](app/sources.json) and the `list_counties` tool.
City codes are not included.

Codes from Municipal Code Online come with exact text, list numbering and each section's adoption and amendment
history, with links to the ordinances. Codes that a county posts only as PDF files are read from those files: text
is extracted by pdftotext, and the scanned files are read by OCR (tesseract), which can make mistakes; those
sections say so. PDF codes have no subsection lookup, and some may be out of date (Wayne County's date from 2011):
the county's own office has the current text.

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

The full load makes about 170 requests, two seconds apart, reads about 60 PDF files (OCR takes a few minutes), and
embeds about 10,000 passages. Plan on 15 to 30 minutes, depending on your GPU. The nightly run skips anything whose
download has not changed.

## Connect an assistant

The server speaks MCP over streamable HTTP at `http://HOST:8096/mcp`. By default it listens on 127.0.0.1 only.
To reach it from other machines, either set `COUNTYCODE_HOST=0.0.0.0` and list the names clients use in
`COUNTYCODE_ALLOWED_HOSTS`, or put a reverse proxy in front ([example](deploy/nginx-countycode.conf.example)).
There is no login: keep it on a private network.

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

## Nightly update and alerts

`countycode-update.timer` runs at 04:20 local time. It downloads each code again (the Municipal Code Online books one
title per request, the PDF files and the pages that list them), skips anything unchanged, records the differences
(the old text is kept), and embeds new text. Set `COUNTYCODE_NOTIFY_URL` (for example an [ntfy](https://ntfy.sh)
topic) to get a message when sections change or a source fails, for example when a county renames a PDF file.
Log: `journalctl -u countycode-update`.

## Adding a county

Add an entry to [app/sources.json](app/sources.json):
- `kind: "mco"` with `site` (the `<site>.municipalcodeonline.com` name) and `book` (usually `ordinances`), or
- `kind: "pdf"` with fixed `files`, or an `index` page and a `match` pattern for its links; `heading` and `chapter`
  patterns if the default does not find the section headings (`python3 app/docs.py ID file.pdf` shows what it finds),
  and `split: "whole"` for short single ordinances.

After changing a pattern, `countycode update --reparse --codes ID` reads that code again even though the county's file
has not changed, replacing the stored reading without recording it as a change to the law.

## Search quality

[tests/rank_eval.py](tests/rank_eval.py) asks 35 plain-English questions with known answers, each of one county.
December 2026:

| Right section ranked (of 35) | 1st | top 3 | top 5 | top 10 |
|---|---|---|---|---|
| EmbeddingGemma 2, tuned weights | 29 | 33 | 34 | 34 |
| keywords only (no embedding service) | 16 | 25 | 32 | 35 |

On the first 32 questions, `nomic-embed-text` put the right section first for 22 (EmbeddingGemma 2: 27).

Weights are at the top of [app/server.py](app/server.py) (`RRF, W_MEANING, W_ALL, W_ANY`, and the keyword-only pair
used when the embedding service does not answer); `--grid` tries others and `--keywords` scores keyword search alone.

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

## How it works

- **Municipal Code Online:** the viewer's own JSON endpoints give the table of contents and, per title, the HTML of
  every chapter and section in it. Headings become sections; the publisher's links and the numbers written in the
  text become citations. List numbers (A., 1., a.) are drawn by the site's stylesheet, not written in the text, so
  they are rebuilt from the same rules, including each book's default list style. On the December 2026 codes no
  heading is lost and 30 of 30 random sections match the publisher's own section pages word for word.
- **PDF codes:** pdftotext (and tesseract for scans), running headers, footers and contents pages removed, lines
  rejoined into paragraphs, and sections found by their headings with a pattern per document.
- **Storage:** PostgreSQL. One row per version of every heading; long sections are split at line breaks into
  passages of at most 330 words for embedding (pgvector, HNSW index) and full-text search.
- **Search:** meaning (embeddings), all-words and any-word (weighted by how rare each word is) rankings merged by
  reciprocal rank fusion.

## License

MIT for the code. The county codes themselves are public law; this repository contains no copy of them.
