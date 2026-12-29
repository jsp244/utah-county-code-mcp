# Where everything comes from

Every source of this database: its address, what it fills, how often it is read, and how a single record leads back to it.
This page is for anyone who wants to check the data, or who has to build it again years from now.

The same list as a spreadsheet, with more detail: [data/sources.csv](data/sources.csv). The program itself reads its addresses from
[app/sources.json](app/sources.json), and both lists use the same short names. [tests/sources_test.py](tests/sources_test.py) checks that the
three agree. Counties that are not here, and why: `not_included` in `app/sources.json`.

## The sources

There is one line for each code. The codes come in three ways.

- **Municipal Code Online**, a site for codes. Its pages read two data addresses, and so does the program. `SITE` and `BOOK` are the names in
  the table, `NODE` is the publisher's own id of a title:
  `https://SITE.municipalcodeonline.com/book/expand?type=BOOK` (table of contents) and
  `https://SITE.municipalcodeonline.com/book/content?type=BOOK&name=NODE&highlightTerm=&editing=false&printing=false&bookDataId=` (the text).
- **PDF files** on the counties' own sites. The program opens the page that links them, takes the links that fit the pattern in
  `app/sources.json` (`index`, `match`), and reads each file. For Sanpete County the addresses of the files are fixed there (`files`). The files
  of the last check are listed [below](#the-files-behind-the-codes).
- **Files saved by hand** from Municode, which turns programs away.

Every code fills the tables `code`, `section` and `xref`. All of them are read automatically every night, except Summit County's.

| Code | Published at | Good to know |
|---|---|---|
| **Wasatch County Code** (`wasatch-code`) | <https://wasatch.municipalcodeonline.com/book?type=ordinances> |  |
| **Cache County Code** (`cache-code`) | <https://cachecounty.municipalcodeonline.com/book?type=ordinances> |  |
| **Utah County Code** (`utah-county-code`) | <https://utahcounty.municipalcodeonline.com/book?type=ordinances> |  |
| **Utah County Land Use Ordinance** (`utah-county-land-use`) | <https://utahcounty.municipalcodeonline.com/book?type=landordinances> |  |
| **Weber County Code** (`weber-code`) | <https://weber.municipalcodeonline.com/book?type=ordinances> |  |
| **Emery County Zoning Ordinance** (`emery-zoning`) | <https://emery.utah.gov/home/department-directory/bz/> | 1 PDF file |
| **Emery County ordinances (separate files)** (`emery-ordinances`) | <https://emery.utah.gov/home/department-directory/bz/> | 1 PDF file; the file is a scan, read by OCR |
| **Piute County Zoning Ordinance** (`piute-zoning`) | <https://piute.gov/your-government/county-departments/planning-and-zoning/> | 1 PDF file |
| **Piute County Subdivision Ordinance** (`piute-subdivision`) | <https://piute.gov/your-government/county-departments/planning-and-zoning/> | 1 PDF file |
| **Piute County ordinances (separate files)** (`piute-ordinances`) | <https://piute.gov/your-government/county-departments/planning-and-zoning/> | 3 PDF files; the ordinance on short-term rentals is a scan, read by OCR |
| **Rich County Development Code** (`rich-development-code`) | <https://www.richcounty.gov/code/> | 1 PDF file; the file lies on the site of the Bear Lake Regional Commission, not on the county's |
| **Rich County ordinances (separate files)** (`rich-ordinances`) | <https://www.richcounty.gov/code/> | 5 PDF files |
| **Sanpete County Land Use Ordinance** (`sanpete-land-use`) | <https://www.sanpetecountyutah.gov/174/Planning-Zoning> | 1 PDF file; 10 seconds between requests |
| **Sanpete County Subdivision Ordinance** (`sanpete-subdivision`) | <https://www.sanpetecountyutah.gov/174/Planning-Zoning> | 1 PDF file; 10 seconds between requests |
| **Sanpete County Administrative Code Enforcement** (`sanpete-code-enforcement`) | <https://www.sanpetecountyutah.gov/174/Planning-Zoning> | 1 PDF file; 10 seconds between requests |
| **Wayne County Zoning Ordinance** (`wayne-zoning`) | <https://waynecountyutah.gov/pages/planning-and-zoning> | 1 PDF file; the site allows no AI training with its content (Content-Signal ai-train=no) |
| **Wayne County Subdivision Ordinance** (`wayne-subdivision`) | <https://waynecountyutah.gov/pages/planning-and-zoning> | 1 PDF file; the site allows no AI training with its content (Content-Signal ai-train=no) |
| **Wayne County Land Use Administrative Manual** (`wayne-administrative-manual`) | <https://waynecountyutah.gov/pages/planning-and-zoning> | 1 PDF file; the site allows no AI training with its content (Content-Signal ai-train=no) |
| **Tooele County Code** (`tooele-code`) | <https://tooeleco.gov/departments/development/land_use_ordinance.php> | 1 PDF file; served by the host cms3.revize.com |
| **Tooele County Land Use Ordinance (one file per chapter)** (`tooele-land-use`) | <https://tooeleco.gov/departments/development/land_use_ordinance.php> | 34 PDF files; served by the host cms3.revize.com; the links to the chapters end in ?t=NUMBER, which the program takes off, because an address with it is closed to programs; chapter 19 is a scan, read by OCR |
| **Summit County Code** (`summit-code`) | <https://library.municode.com/ut/summit_county/codes/code> | Municode turns programs away (HTTP 403 with a check page, seen 2026-12-24); a copy of the version of 2026-12-04; Ordinances 1019 to 1025 of 2026 are not in it |

The nightly run is `countycode-update.timer`, 04:20 local time, or `countycode update` by hand (`--codes wasatch-code` for one code).

**The originals.** The program keeps no copy of what it downloads. It keeps one checksum for each code (`code.sha256`), and it keeps every
text that was ever in the database: when a section changes, the old text stays in table `section` with `is_current = false`. The exception is
Summit County: its three files are the source, and they are kept.

**The rules of the sites.** Every run first reads the `robots.txt` of each site, also of a site that a county's address leads on to. The program never asks
for an address that is closed to programs, and it waits two seconds between two requests to a site, or longer where the site asks for it. An answer 4xx
(but 429) means that a site has no rules ([RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.3.1.3)). When the file cannot be read, the rules of the
night before count; without them the site is left alone that night. The rules as of December 26, 2026:

| Site | What its robots.txt says to programs |
|---|---|
| `wasatch`, `cachecounty`, `utahcounty`, `weber` `.municipalcodeonline.com` | there is none |
| <https://emery.utah.gov/robots.txt>, <https://piute.gov/robots.txt> | only `/wp-admin/` is closed |
| <https://www.richcounty.gov/robots.txt> | nothing is closed |
| <https://www.bearlakeregionalcommission.org/robots.txt> (the file of `rich-development-code`) | only `/ajax/` and `/apps/` are closed |
| <https://waynecountyutah.gov/robots.txt> | open, but no AI training with its content |
| <https://tooeleco.gov/robots.txt> | there is none. The files come from another host, and <https://cms3.revize.com/robots.txt> opens only addresses that end in `.pdf` |
| <https://www.sanpetecountyutah.gov/robots.txt> | the three files are open, 10 seconds between requests |
| <https://library.municode.com/robots.txt> | open, but no AI training; the site itself answers programs with a check page (HTTP 403) |

Until December 26, 2026 the program read the three Sanpete files from `ut-sanpetecounty.civicplus.com`, a host that is closed to programs. Now it reads
them from the county's own site. They are the same files, byte for byte.

## From a record back to its source

| Table | One record is | The way back |
|---|---|---|
| `section` | one version of a heading with its text | `url`. For Municipal Code Online it opens the section in the published code. For a PDF it is the file with the page (`#page=12`; the number is also in `page`). For Summit County it is the section's page on Municode. `node_id` is the publisher's own id, `code` the line in table `code`. |
| `section`, column `ord_links` | the ordinances that a section names in its history | the address of each ordinance, as the publisher links it, for example <https://s3-us-west-2.amazonaws.com/municipalcodeonline.com-new/cachecounty/ordinances/documents/1691083013_Ordinance%202023-23.pdf>. The program does not open them. |
| `code` | one code | `url` is the page for people, `sha256` the checksum of the last download, `checked_at` the last look, `loaded_at` the last change. |
| `xref` | one citation found in the text | `section_id` is the section that holds it. `kind` says whether it points to the same code or to the Utah Code. |
| `change` | one difference that a nightly run noticed | `seen_at` is the night. `old_id` and `new_id` are the two texts in `section`. |

Made here from the others, so without a source of their own: `chunk` (pieces of the sections with their embeddings), `lex` (how many sections
hold a word) and `meta` (the name of the embedding model).

Three things to know:

- The addresses of Tooele County's files are stored with spaces in them. Put `%20` in place of each space, or the link breaks off.
- When a county puts its file under a new address, the sections get that address, and it is not recorded as a change. An old text
  (`is_current = false`) keeps the address where it stood. `code.url` always leads to the page that links the file of today.
- Text of a scanned file was read by a program (OCR) and can have mistakes. Such a section says so in its first line.

**Is this the right file?** `code.sha256` covers all files of a code. It is the SHA-256 of a chain: for each file in the order of the page, its
address, a zero byte, and the 32 bytes of the file's own SHA-256 (`read` in `app/docs.py`). The checksum of each single file is in the list
[below](#the-files-behind-the-codes). So a copy from somewhere else, an archive for example, can be proven to be the file that was read.

## If this has to be rebuilt from nothing

1. Install with `./install.sh` on Debian or Ubuntu (see [README](README.md#install)). It makes the database, its users, the settings file and
   the nightly timer, and installs the readers for PDF files (poppler, tesseract).
2. Put the embedding service into `/etc/countycode.env`. The stored embeddings were made with `hf.co/ggml-org/embeddinggemma-2-GGUF:Q8_0`
   (<https://huggingface.co/ggml-org/embeddinggemma-2-GGUF>), 768 numbers each. Without the service everything works except the search by
   meaning; `countycode embed` makes up for it later.
3. Put the three files of Summit County back into `COUNTYCODE_MANUAL_DIR` (normally `/var/lib/countycode/manual`), folder `summit`, readable
   by the user `countycode`. Compare their checksums with the list below. Without them the code is left out, and no alert says so.
4. Run `countycode update`: about 170 requests, 15 to 30 minutes.
5. Compare `countycode stats` with the numbers under [Last check](#last-check). Then run `tests/web_check.py 30` (sections against the
   publisher's own pages) and `tests/rank_eval.py` (38 questions with known answers).

If an address has moved: change it in `app/sources.json`. Only the addresses of Municipal Code Online are put together in the code, from `site`
and `book` (`fetch` and `records` in `app/mco.py`, `code_url` in `app/load.py`). After a change of a pattern run
`countycode update --reparse --codes ID`.

### What cannot be fetched again

- **Summit County's code as of December 4, 2026.** The three files were saved by hand and are in the folder named above. Municode
  answers only a person with a browser, and its text moves on with every supplement. Keep a second copy of the files.
- **PDF files that a county has replaced.** A county can take the old file away at any time. The file is kept nowhere here; its text is
  in table `section`, with `is_current = false`.
- **Earlier texts of the four codes on Municipal Code Online**, once they were replaced. They too are only in table `section`.
- **The log of changes** (table `change`) and the dates on which this database first saw a text (`section.first_seen`).

Everything but the files of Summit County is only in the database, and the program makes no second copy. Before an overhaul, save both: the
folder, and the database with `pg_dump -Fc countycode > countycode.dump`.

## Last check

**December 24, 2026.** One record has no way back to its source: an empty heading in the Utah County Code, without number, name or text.

| Table | Records | Without a way back |
|---|---:|---:|
| `code` | 21 | 0 |
| `section` | 9,049 | 1 |
| `xref` | 5,557 | 0 |
| `change` | 1 | 0 |

- **Files:** all 54 PDF files were asked for once. Every one is still the file that is in the database (same checksum). The three Sanpete files
  were asked for on the county's own site, where the program reads them since December 26, 2026.
- **Municipal Code Online:** the page, the table of contents and one title of each of the five books answered. The full codes are compared by
  the nightly run.
- **Municode** answered with a check page for people (HTTP 403), as expected. Nothing was tried to get around it.
- **Originals:** the three files of Summit County are in their folder, and their checksums give the one in `code.sha256`. No other original is kept.
- **History:** one change so far, the fee schedule of Cache County (December 23, 2026). Its old text is kept.

The same check again (`runuser -u postgres -- psql -d countycode`):

```sql
SELECT 'code' AS "table", count(*) AS records, count(*) FILTER (WHERE url = '' OR sha256 IS NULL) AS without FROM code
UNION ALL SELECT 'section', count(*), count(*) FILTER (WHERE url = '' OR url LIKE '%#name=') FROM section
UNION ALL SELECT 'xref', count(*), count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM section s WHERE s.id = x.section_id AND s.url <> '')) FROM xref x
UNION ALL SELECT 'change', count(*), count(*) FILTER (WHERE old_id IS NULL AND new_id IS NULL) FROM change;
```

## The files behind the codes

Saved by hand, in `COUNTYCODE_MANUAL_DIR`, folder `summit`:

| Code | File | SHA-256 |
|---|---|---|
| `summit-code` | `SummitCountyUTCodeEXPORT20261204.xlsx`, the spreadsheet that the Export button on Municode makes | `75091976fdff416a77f851c2912aacb9a219b5a0cf12bc6bc665a81c83da7c1b` |
| `summit-code` | `summit_big_sections.json`, the 15 sections that are too long for a cell of the spreadsheet, as HTML | `00161496352dd99d999d3944259b6cc0c0bfbb5ef46a7926da26fa6066b073f5` |
| `summit-code` | `Summit County UT Code 2026-12-04.pdf`, the publication PDF, used to put tables into rows | `486e752be108529e11e7284f66f54bbbd70b8a9f2c788c1130514f9fae091829` |

Posted by the counties, as of December 24, 2026:

| Code | File | SHA-256 |
|---|---|---|
| `emery-zoning` | <https://emery.utah.gov/wp-content/uploads/2026/08/2026-Zoning-Ordinance.pdf> | `9f491c8be6858b50a380366f828b5e3cfe1586b30e89b953cfe49c6475d6c7a8` |
| `emery-ordinances` | <https://emery.utah.gov/wp-content/uploads/2026/11/COPY-of-Solar-Ordinance-Emery-County.pdf> | `456c451f0e4d1ae48b08fd28b2982afb1c651b82fc6165a071bd7c73f4686122` |
| `piute-zoning` | <https://piute.gov/wp-content/uploads/2025/03/Piute-County-Zoning-Ordinance.pdf> | `4729fcda88be1705d8729a3d18fca5cf412eb5fad83dee82fb1be632aeffca25` |
| `piute-subdivision` | <https://piute.gov/wp-content/uploads/2025/03/Subdivision-Ordinance.pdf> | `fa4fd05300447f018e67385f6365dfebd7f34dcf45d276c78f422ca814ca96a4` |
| `piute-ordinances` | <https://piute.gov/wp-content/uploads/2025/03/Piute-County-MHRV-Ordinance.pdf> | `c87d8eb5542fd6c466f71039dd3ddfaaabcaefb73f8a13339c670ca20bdf94d7` |
| `piute-ordinances` | <https://piute.gov/wp-content/uploads/2025/03/Piute-County-Sign-Ordinance.pdf> | `b3d764ecc8b71b809d1051b705202bb8be90c38a160bd3279ac555180314948d` |
| `piute-ordinances` | <https://piute.gov/wp-content/uploads/2025/03/Short-Term-Rentals-Ordinance-2022021302.pdf> | `e1d1ac49bf21f3dd90848d37c297a0282fc690df980b88ea70e2696161559422` |
| `rich-development-code` | <https://www.bearlakeregionalcommission.org/uploads/2/2/4/6/22469184/rich-county-developmentcode-2025.pdf> | `982dc02e53670579338120db80360a6c64bc857553a4b535cce2d08a06f43bc8` |
| `rich-ordinances` | <https://www.richcounty.gov/wp-content/uploads/2025-9-Ordinance-Control-Dogs-Other-Pets.pdf> | `ecc3bb7780ceebce6f80a08eb7fcf145143c14754a29cc5fe22b3e8768b18414` |
| `rich-ordinances` | <https://www.richcounty.gov/wp-content/uploads/2025-Sanitation-and-Refuse-Removal.pdf> | `df856d7f6d8d0187028d9d28fec9a4537b834622ffd4c63a0b41972d13ee8520` |
| `rich-ordinances` | <https://www.richcounty.gov/wp-content/uploads/2026-ordinance-short-term-rentals.pdf> | `786f3319e84161d4b11b3fc936be81e8b24133c080fe91fa2b66f43d185618d4` |
| `rich-ordinances` | <https://www.richcounty.gov/wp-content/uploads/2024-subdivision-applications-single-family-townhomes-etc.pdf> | `d65d7a592120575ccf475d358c3462f64558cd91baa5e9dca969f16ecf48f576` |
| `rich-ordinances` | <https://www.richcounty.gov/wp-content/uploads/2025-Transient-Room-Tax-Ordinance.pdf> | `edaa9f05375b0cacfc5dcf6852bba5845ce95d2bee25745de2c51a45430859bd` |
| `sanpete-land-use` | <https://www.sanpetecountyutah.gov/DocumentCenter/View/362/Land-Use-Ordinance-PDF> | `b299d4e3aa4d5df43852caac4230616cfaa51af0116b0a05b73018e9c18c2a9e` |
| `sanpete-subdivision` | <https://www.sanpetecountyutah.gov/DocumentCenter/View/363/Subdivision-Ordinance-PDF> | `94b17385b25be2eace7b155ed025f92cf02af79aaef015a6fb36a079f83bdc50` |
| `sanpete-code-enforcement` | <https://www.sanpetecountyutah.gov/DocumentCenter/View/357/Administrative-Code-Enforcement-PDF> | `0e31570a6b859b41110c3577ae211d8738869fdf745df48db0187dc4e3b7dd42` |
| `wayne-zoning` | <https://waynecountyutah.gov/uploads/wayne-county-zoning-ordinance-final-as-adopted-1-1-2011.pdf> | `bb5a53118071c3e1a9d653e936d8ff75cc039c7e7ecd6141690961b1fd5a6577` |
| `wayne-subdivision` | <https://waynecountyutah.gov/uploads/wayne-county-subdivision-ordinance-final-as-adopted-1-1-2011.pdf> | `5b349f889592f624449e45d6f8a92fdc4225a3d317e7945fec335695ce8494dd` |
| `wayne-administrative-manual` | <https://waynecountyutah.gov/uploads/wayne-county-administrative-manual-final-as-adopted-1-1-20111.pdf> | `3fbb7b500ead787131c8e43136368e89f921d28f3ae69b2eb853b7ced5062454` |
| `tooele-code` | <https://tooeleco.gov/Document%20Center/Council/County%20Code%20-%20November%202026%20-%20Effective%2012-2-26.pdf> | `dce3c77ec82c6e3a0fe309f9c739b14b7cdfe057c59fb7466e0065af6032c4ad` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter-1-general-provisions.pdf> | `fd0d54381005363ff597f07fb12cf2657068675194b6bf84520c312d6f49bf00` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%202%20-%20Definitions%20-%20Effective%2012-16-26.pdf> | `be420bae53013e64f9121352ae7f834242b66fb69dba5f627b1d603d2fe76c06` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter3.pdf> | `486c62c170bcb07865099b0f56e9dc40bea00c3700ba90de974d47da26dce3bc` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/land-use-ordinance-chapter4.pdf> | `3a27b17621e1f586eff09205c4c8507f784eab1b86a680a332994a0255a1bd14` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter5.pdf> | `fc19f78cc9278c8a7b0061ea7ddea819b91f9e309a4c45be19d268af69765993` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter6.pdf> | `fa5e363abf6ea206fdeac8fca62d81c17f7a97ee05e5acab38040f379b443508` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter7.pdf> | `92c7e9b489b74626be8de78db269abeedc4bd663073292859d42f2209d064b8e` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/land-use-ordinance-chapter-8.pdf> | `fd689cc30a23fc5443e6f46f174b955d4964671980d9660e03a1d18dd259368f` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter10.pdf> | `c0ed05f2d6e5202e5da0225fbb840ba613e06713e55df51beb5461860c454a25` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/land-use-ordinance-chapter-11.pdf> | `f5c2d68f00156fb2261d160d659ffe4752ff7793fe75d85725eed080c267b7af` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter12.pdf> | `fa331b662de8a38a8ae7a915f623d5e3aa970eb6bc59f7c08aa41ae89dcf7cf5` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter13.pdf> | `d5d803a723a97b6d782efc61e2d26d4e24954544b7579f1a692d73497ecac91e` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter14.pdf> | `48e9b6b8202d7342858ba388a491aabaa33dc434ab27120724f91d09da3a0796` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%2015%20-%20Multiple%20Use_%20Agricultural_%20and%20Rural%20Residential%20Districts%20-%20Effective%2012-16-26.pdf> | `368791ac47836c7942b38c47cca27a42dd19b85e272d1f6504fe1b4814712a59` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%2016%20-%20Residential%20and%20Multiple%20Residential%20Districts%20-%20Effective%2012-16-26.pdf> | `fb0a1ab4811eb885e42986aef211055f9cba5f10bcc70ea01e8e53db884be41d` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%2017%20-%20Commercial_%20Industrial_%20and%20Hazardous%20Industries%20Zoning%20Districts%20-%20Effective%2012-16-26.pdf> | `260f647e82bfbceb491d5277d27f36f0d2dfa701e7d61f120e68a42303769b3c` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%2017A%20-%20Commercial%20Tourism%20-%20Effective%2012-16-26.pdf> | `df9c9c10cead463f4cf6274269be889ab12cec7ae903c7418c31371c4fd3eebb` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter18.pdf> | `dd875e60a837e183f8542ff47f12c65a733829a3f8e5fa36cf5357a916da49b1` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter19.pdf> | `96c5c9d8d2ca5d5cbd3e7d916fbdedd222e7367acaf31cb04702f517c824ec9f` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter20.pdf> | `bd2d18a1aa84f50d950c427feec460f538caa2418414d981bfc48da02e6b49e5` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/land-use-ordinance-chapter21.pdf> | `7d2e261954ffec89a9785e92a0f6ead33d180d49244d69390a7a296f25ec695f` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/land-use-ordinance-chapter22.pdf> | `a2e1cc0517ca3e02fba8b8dab2350a5d8f66e15b8a32128b902378bc4c960dcc` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter23.pdf> | `663cf0bbad039429192a617fb2338814793fb98ec14b1f7e80e3d221874f10e2` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%2024%20-%20Sign%20Regulations%20-%20Effective%207-15-26.pdf> | `4060781e3dc789dd967daf0c461e6f7d792e3359a793d5cab2d82ef6e58409df` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter25.pdf> | `31d19648e289d2f8d48552c70f166adc4fb66ae962da09bb73b0a2d135770471` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter26.pdf> | `339670381cd3abedf835dcb8a02e7c31ca3fbc50469cffc6cf9efe549622ab7c` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%2027%20-%20Mining_%20Quarry_%20Sand_%20and%20Gravel%20Excavation%20Zone%20MG-EX%20-%20Effective%209-3-25.pdf> | `649db8b5dd3cb9f5288c0f53fea568df0299f29cc1f6cf99070c1986fd83e2c2` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter28.pdf> | `f350fbf6dcb3cf65f66c17889ab5fbbf6d7c4bb260650c412aba907a4f5a50aa` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter29.pdf> | `336faa9ad6ebbf18c6443cd5c96dae3ac202774baf6c2999227decd46b67a693` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter30.pdf> | `abc91db593f4f8432bd0e302357d442ba89d4df80afbd33de333ec5b840cc2a3` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter31.pdf> | `90ee9c0c3607d28620bcc6e7717c4839984c80f9adf0cb5353659e2135bf15f1` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/chapter-33-numbering-streets.pdf> | `b2f699068102ab71974fb492574ac3d600854f79d4411440db6432a75345f04e` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/Chapter%2035%20-%20Subdivisions%20-%20Effective%209-3-25.pdf> | `a4284bec896320d1eea8c171d33c97e2ff819a7dd52fe9193e62cbaa55094f60` |
| `tooele-land-use` | <https://tooeleco.gov/Document%20Center/Department/Development/Land%20Use%20Ordinance/land-use-ordinance-chapter-37.pdf> | `86b34da0b80e49eafd9e934bdd367c9de84aff674a3991393d1a90b6ecd1b56f` |
