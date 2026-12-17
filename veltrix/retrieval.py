"""Hybrid retrieval (BM25 + optional dense) merged with reciprocal-rank fusion.
ACCESS CONTROL: one index per access tier. The 'staff' index is built ONLY from staff-readable chunks, so a Staff
query never scores, ranks, or even computes term statistics over restricted text. Leakage is impossible by construction."""
from __future__ import annotations
import re
from dataclasses import dataclass
import numpy as np
from rank_bm25 import BM25Okapi
from .config import Config, Vocab
from .models import LEADERSHIP, STAFF, can_read
from .store import Store

STOP = set("a an the of in on for to and or is are was were be been what which who whom how why when where do does did "
           "our we us you your my me it its this that these those there their they them with from by at as about any "
           "anything something tell show give can could would should will has have had i if than then so not no yes".split())
GENERIC = set("region regions quarter company business please question answer information data number numbers".split())
# Question-form verbs / filler that carry no topic. They must never count as "missing from the documents".
_QWORDS = ("improve change changing changed drive drove driven happen increase decrease grow grew rise fall differ compare "
           "choose chose decide look get make need want know say plan status update trend overall current latest recent new "
           "old good bad best worst main key big happening affect impact result mean list explain summarise summarize "
           "describe versus vs between across against chart plot graph visualise visualize show display diagram table report summary").split()


def stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


QSTEMS = set()


def tokens(text: str) -> list[str]:
    return [stem(t) for t in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower()) if t not in STOP]


QSTEMS.update(stem(w) for w in _QWORDS)
QSTEMS.update(_QWORDS)


@dataclass
class Hit:
    chunk: dict
    score: float
    rank: int


class TierIndex:
    def __init__(self, chunks: list[dict], docs: dict[str, dict], vocab: Vocab, use_dense: bool):
        self.chunks = chunks
        self.docs = docs
        self.vocab = vocab
        self.toks = [tokens(c["index_text"]) for c in chunks]
        self.bm25 = BM25Okapi(self.toks) if chunks else None
        self.vocab_terms = {t for ts in self.toks for t in ts}
        self.mat = None
        if use_dense and chunks and all(c.get("embedding") for c in chunks):
            self.mat = np.vstack([np.frombuffer(c["embedding"], dtype=np.float32) for c in chunks])

    def penalty(self, c: dict, draft_penalty: float) -> float:
        d = self.docs[c["doc_id"]]
        return draft_penalty if (d["status"] == "draft" or d["superseded_by"]) else 1.0


class Retriever:
    def __init__(self, cfg: Config, vocab: Vocab, store: Store, embedder=None):
        self.cfg, self.vocab, self.store, self.embedder = cfg, vocab, store, embedder
        self.refresh()

    def refresh(self):
        docs = {d["doc_id"]: d for d in self.store.docs()}
        allc = self.store.chunks()
        use_dense = bool(self.embedder and self.embedder.available)
        self.docs = docs
        self.tiers = {}
        for role in (STAFF, LEADERSHIP):
            chunks = [c for c in allc if can_read(role, docs[c["doc_id"]]["access"])]   # <- the access filter
            self.tiers[role] = TierIndex(chunks, docs, self.vocab, use_dense)
        self.version = self.store.version()

    # ---- query expansion (BM25 only)
    def expand(self, query: str) -> list[str]:
        toks = tokens(query)
        extra = []
        for w in re.findall(r"[a-z]+", query.lower()):
            for s in self.vocab.synonyms.get(w, []):
                extra += tokens(s)
        return toks + extra

    def missing_terms(self, query: str, role: str) -> tuple[list[str], list[str]]:
        """Content words of the query that appear nowhere in the documents THIS role may read."""
        t = self.tiers[role]
        ents = {a for a in self.vocab.region_alias}
        content = [w for w in dict.fromkeys(tokens(query)) if w not in GENERIC and w not in QSTEMS and w not in {stem(e) for e in ents}]
        return [w for w in content if w not in t.vocab_terms], content

    def search(self, query: str, role: str, k: int | None = None) -> list[Hit]:
        rc = self.cfg["retrieval"]
        k = k or rc["top_k"]
        t = self.tiers[role]
        if not t.chunks:
            return []
        pool = rc["candidate_pool"]
        q = self.expand(query)
        bm = t.bm25.get_scores(q) if q else np.zeros(len(t.chunks))
        order_bm = [i for i in np.argsort(-bm)[:pool] if bm[i] > 0]
        rankings = [order_bm]
        if t.mat is not None:
            qv = self.embedder.encode([query], is_query=True)[0]
            sims = t.mat @ qv
            rankings.append(list(np.argsort(-sims)[:pool]))
        fused: dict[int, float] = {}
        for ranking in rankings:
            for r, i in enumerate(ranking):
                fused[i] = fused.get(i, 0.0) + 1.0 / (rc["rrf_k"] + r + 1)
        for i in fused:
            fused[i] *= t.penalty(t.chunks[i], rc["draft_penalty"])
        top = sorted(fused, key=fused.get, reverse=True)[:k]
        return [Hit(t.chunks[i], fused[i], n + 1) for n, i in enumerate(top)]

    def should_say_not_found(self, query: str, role: str) -> tuple[bool, list[str]]:
        rc = self.cfg["retrieval"]
        missing, content = self.missing_terms(query, role)
        if not content:
            return False, missing
        ratio = len(missing) / len(content)
        return (len(missing) >= rc["not_found_min_missing_terms"] and ratio >= rc["not_found_min_missing_ratio"]), missing
