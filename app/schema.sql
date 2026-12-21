-- countycode database. Safe to run again. load.py init puts the embedding size in place of 768.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- One published code (a county's code, its land use ordinance, ...), as listed in sources.json.
CREATE TABLE IF NOT EXISTS code (
  id            text PRIMARY KEY,            -- wasatch-code
  county        text NOT NULL,               -- Wasatch
  name          text NOT NULL,               -- Wasatch County Code
  kind          text NOT NULL,               -- mco | pdf | docx
  url           text NOT NULL,               -- where people read it
  last_modified text,
  sha256        text,
  sections      int,
  checked_at    timestamptz,
  loaded_at     timestamptz,
  note          text NOT NULL DEFAULT ''
);

-- One row per version of every heading in a code: titles and chapters too (for tables of contents);
-- has_text says whether it holds words of its own.
CREATE TABLE IF NOT EXISTS section (
  id          bigserial PRIMARY KEY,
  code        text NOT NULL,
  county      text NOT NULL,
  cite        text NOT NULL,                -- 16.27.010, 104-22-6.120, Preface
  node_id     text NOT NULL DEFAULT '',     -- the publisher's id for it
  kind        text NOT NULL DEFAULT 'section',  -- title | chapter | article | part | section ...
  depth       int NOT NULL DEFAULT 0,
  parent      text,                         -- cite of the heading above
  path        jsonb NOT NULL DEFAULT '[]',  -- [[kind, number, name], ...] from the top
  path_text   text NOT NULL DEFAULT '',
  catchline   text NOT NULL,
  heading     text NOT NULL DEFAULT '',     -- as printed
  body        text NOT NULL,
  labels      text[] NOT NULL DEFAULT '{}', -- subsection label of each line in body
  history     text NOT NULL DEFAULT '',     -- adoption / amendment notes as published
  ord_links   jsonb NOT NULL DEFAULT '[]',  -- [[ordinance, url], ...] linked in the history
  has_text    boolean NOT NULL DEFAULT true,
  sort_pos    int NOT NULL,
  hash        text NOT NULL,
  url         text NOT NULL,
  page        int,                          -- for codes read from PDF files: the page it starts on
  is_current  boolean NOT NULL DEFAULT true,
  first_seen  timestamptz NOT NULL DEFAULT now(),
  removed_at  timestamptz,
  tsv         tsvector GENERATED ALWAYS AS (
                setweight(to_tsvector('english', catchline), 'A') ||
                setweight(to_tsvector('english', path_text), 'C') ||
                setweight(to_tsvector('english', body), 'D')) STORED
);
CREATE INDEX IF NOT EXISTS section_cite ON section (lower(cite));
CREATE INDEX IF NOT EXISTS section_cur  ON section (code, sort_pos) WHERE is_current;
CREATE INDEX IF NOT EXISTS section_tsv  ON section USING gin (tsv);
CREATE INDEX IF NOT EXISTS section_trgm ON section USING gin ((catchline || E'\n' || body) gin_trgm_ops);

-- Search pieces. Long sections are split at subsection breaks, never mid-sentence.
CREATE TABLE IF NOT EXISTS chunk (
  id         bigserial PRIMARY KEY,
  section_id bigint NOT NULL REFERENCES section(id) ON DELETE CASCADE,
  seq        int NOT NULL,
  label      text NOT NULL DEFAULT '',
  body       text NOT NULL,
  embedding  vector(768)
);
CREATE INDEX IF NOT EXISTS chunk_section ON chunk (section_id);
CREATE INDEX IF NOT EXISTS chunk_todo    ON chunk (id) WHERE embedding IS NULL;
CREATE INDEX IF NOT EXISTS chunk_vec     ON chunk USING hnsw (embedding vector_cosine_ops);

-- Citations found in the text: to a section of the same code (kind county) or to the Utah Code (kind utah).
CREATE TABLE IF NOT EXISTS xref (
  section_id bigint NOT NULL REFERENCES section(id) ON DELETE CASCADE,
  from_label text NOT NULL,
  to_cite    text NOT NULL,
  kind       text NOT NULL
);
CREATE INDEX IF NOT EXISTS xref_to   ON xref (kind, to_cite);
CREATE INDEX IF NOT EXISTS xref_from ON xref (section_id);

-- What the nightly update saw change.
CREATE TABLE IF NOT EXISTS change (
  id         bigserial PRIMARY KEY,
  seen_at    timestamptz NOT NULL DEFAULT now(),
  code       text NOT NULL,
  county     text NOT NULL,
  cite       text NOT NULL,
  kind       text NOT NULL,               -- added | text changed | heading changed | removed
  catchline  text NOT NULL DEFAULT '',
  old_id     bigint,
  new_id     bigint
);
CREATE INDEX IF NOT EXISTS change_seen ON change (seen_at);
CREATE INDEX IF NOT EXISTS change_cite ON change (lower(cite));

-- How many current sections hold each word, so that rare words count for more in keyword search.
CREATE TABLE IF NOT EXISTS lex (word text PRIMARY KEY, ndoc int NOT NULL);

-- Settings the data depends on, e.g. which model made the embeddings.
CREATE TABLE IF NOT EXISTS meta (key text PRIMARY KEY, value text NOT NULL);
