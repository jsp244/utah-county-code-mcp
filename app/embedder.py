"""Text embeddings through an Ollama-compatible /api/embed endpoint.

Each model family expects its own prompt format; using the wrong one quietly lowers search quality.
Settings (environment):
  COUNTYCODE_EMBED_URL    e.g. http://localhost:11434/api/embed ; empty = no embeddings (keyword search only)
  COUNTYCODE_EMBED_MODEL  e.g. embeddinggemma2, nomic-embed-text, qwen3-embedding:0.6b
  COUNTYCODE_EMBED_DIM    vector size the model returns (default 768)
"""
import json
import os
import urllib.request

URL = os.environ.get("COUNTYCODE_EMBED_URL", "http://localhost:11434/api/embed").strip()
MODEL = os.environ.get("COUNTYCODE_EMBED_MODEL", "nomic-embed-text").strip()
DIM = int(os.environ.get("COUNTYCODE_EMBED_DIM", "768"))

# (query prefix, document template). {head} = county, section number, heading and place in the code; {body} = the text.
PROFILES = {
    "embeddinggemma": ("task: search result | query: ", "title: {head} | text: {body}"),
    "nomic-embed": ("search_query: ", "search_document: {head}\n{body}"),
    "qwen3-embedding": ("Instruct: Given a question about Utah county law, find the county code sections that answer it\nQuery: ", "{head}\n{body}"),
    "": ("", "{head}\n{body}"),
}


def profile(model=None):
    m = (model or MODEL).lower()
    return next(v for k, v in PROFILES.items() if k in m)


def enabled():
    return bool(URL)


def document(cite, catchline, path, body, model=None):
    head = f"{cite} {catchline}" + (f" ({path})" if path else "")
    return profile(model)[1].format(head=head, body=body)


def query(text, model=None):
    return profile(model)[0] + text


def embed(texts, model=None, timeout=600):
    req = urllib.request.Request(URL, json.dumps({"model": model or MODEL, "input": texts, "truncate": True}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)["embeddings"]
    if out and len(out[0]) != DIM:
        raise RuntimeError(f"{model or MODEL} returned {len(out[0])} numbers per text, COUNTYCODE_EMBED_DIM is {DIM}")
    return out
