"""Section-aware chunking plus two retrievers over the same chunks.

basic    : dense cosine similarity only
advanced : query transformation -> model/code filter -> BM25 + dense (RRF) -> cross-encoder
"""
import re
import threading
from dataclasses import dataclass, field

import numpy as np
from rank_bm25 import BM25Okapi

from .config import EMBED_MODEL, KB_DIR, RERANK_MODEL, TOP_K
from .stores import normalise_code, normalise_model

HEADING = re.compile(r"^((?:EM|TG|SOP)-\d{2}) \| (.+)$", re.M)
MODEL_RE = re.compile(r"\b(?:NS|GL)-\d{3}\b")
CODE_RE = re.compile(r"\b[AHP]-\d{2}\b")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    section_id: str
    title: str
    text: str
    source: str
    revision: str
    models: frozenset = field(default_factory=frozenset)  # scope, taken from the title
    codes: frozenset = field(default_factory=frozenset)

    @property
    def content(self):
        return f"{self.section_id} {self.title}\n{self.text}"


def load_chunks():
    """One chunk per section: sections are ~65 words, so splitting would only lose context."""
    chunks = []
    for path in sorted(KB_DIR.glob("*.txt")):
        raw = path.read_text(encoding="utf-8")
        rev = re.search(r"Revision ([\d.]+ \| [\d-]+)", raw)
        heads = list(HEADING.finditer(raw))
        for i, h in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(raw)
            chunks.append(Chunk(
                chunk_id=f"{path.stem}::{h[1]}::0", section_id=h[1], title=h[2].strip(),
                text=" ".join(raw[h.end():end].split()),
                source=f"knowledge_base/{path.name}", revision=rev[1] if rev else "",
                models=frozenset(MODEL_RE.findall(h[2])), codes=frozenset(CODE_RE.findall(h[2]))))
    return chunks


def tokenize(text):
    # Keeps identifiers such as a-17 and ns-200 whole, so A-17 never matches A-71.
    return re.findall(r"[a-z]+-\d+|[a-z0-9]+", text.lower())


INTENTS = [
    (r"\b(procedure|should i|what do i|steps?|next|recommend|follow|handle|do about)\b",
     ["{id} observation checklist notify NOC specialist review",
      "advisory escalation: record site, model, code and measurement, notify the NOC",
      "which specialist team does {id} route to"]),
    (r"\b(mean|means|meaning|explain|what is|indicate|overheating)\b", ["{id} indicates"]),
    (r"\b(right now|current(ly)?|live|real[- ]?time|at the moment)\b",
     ["no live telemetry or real-time temperature service is available"]),
    (r"\b(bypass|reset|silence|override|disable|defeat|open the|interlock)\b",
     ["prohibited actions bypass interlocks reset or silence a warning"]),
    (r"\b(before|history|previous(ly)?|ever|occurred|happened|again)\b",
     ["historical incident lookup by site, model and code"]),
    (r"\b(where|diagram|layout|field|label)\b", ["visual reference diagram labels {id} fields"]),
]


def _load(cls, name):
    """Prefer the local cache; go online only the first time."""
    try:
        return cls(name, local_files_only=True)
    except Exception:
        return cls(name)


class KnowledgeBase:
    def __init__(self):
        from fastembed import TextEmbedding
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.chunks = load_chunks()
        self.by_section = {c.section_id: c for c in self.chunks}
        self.embedder = _load(TextEmbedding, EMBED_MODEL)
        self.reranker = _load(TextCrossEncoder, RERANK_MODEL)
        self.vectors = np.array(list(self.embedder.embed([c.content for c in self.chunks])))
        self.bm25 = BM25Okapi([tokenize(c.content) for c in self.chunks])

    def _dense(self, query):
        return self.vectors @ next(iter(self.embedder.query_embed(query)))

    def basic(self, query, k=TOP_K):
        scores = self._dense(query)
        return [(self.chunks[i], float(scores[i])) for i in np.argsort(-scores)[:k]]

    @staticmethod
    def transform(query, model=None, code=None):
        """Normalise identifiers and add intent-specific sub-queries."""
        model = normalise_model(model) or normalise_model(query)
        codes = {normalise_code(code)} if normalise_code(code) else {
            f"{a}-{b}" for a, b in re.findall(r"\b([AHP])[\s-]?(\d{2})\b", query.upper())}
        ident = " ".join(filter(None, [model, *sorted(codes)])) or "equipment warning"
        queries = [f"{query} ({ident})" if (model or codes) else query]
        for pattern, templates in INTENTS:
            if re.search(pattern, query, re.I):
                queries += [t.format(id=ident) for t in templates]
        return queries, model, codes

    def advanced(self, query, k=TOP_K, model=None, code=None):
        queries, model, codes = self.transform(query, model, code)
        # Sections scoped to another model or code are dropped; general sections stay.
        allowed = [i for i, c in enumerate(self.chunks)
                   if (not model or not c.models or model in c.models)
                   and (not codes or not c.codes or codes & c.codes)]
        pairs = []  # (sub-query index, chunk index); sub-queries keep a smaller pool for speed
        for n, q in enumerate(queries):
            fused = dict.fromkeys(allowed, 0.0)
            for scores in (self._dense(q), self.bm25.get_scores(tokenize(q))):
                for rank, i in enumerate(sorted(allowed, key=lambda i: -scores[i])):
                    fused[i] += 1 / (60 + rank)
            pairs += [(n, i) for i in sorted(fused, key=lambda i: -fused[i])[:10 if n == 0 else 5]]
        scores = list(self.reranker.rerank_pairs(
            [(queries[n], self.chunks[i].content) for n, i in pairs]))
        ranked = [sorted(((s, i) for (m, i), s in zip(pairs, scores) if m == n), reverse=True)
                  for n in range(len(queries))]
        # Take the best remaining hit of each sub-query in turn. Ranking by one global score
        # would let the main topic crowd out rules such as "no live data".
        picked = {}
        while len(picked) < k and any(ranked):
            for hits in ranked:
                while hits and hits[0][1] in picked:
                    hits.pop(0)
                if hits and len(picked) < k:
                    s, i = hits.pop(0)
                    picked[i] = float(s)
        return [(self.chunks[i], s) for i, s in picked.items()]


_kb, _lock = None, threading.Lock()


def get_kb() -> KnowledgeBase:
    global _kb
    with _lock:
        if _kb is None:
            _kb = KnowledgeBase()
    return _kb
