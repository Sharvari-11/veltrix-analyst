"""All numbers come from here, computed in Python from the fact table - never by the LLM.
Handles: draft/superseded exclusion, restated (like-for-like) figures, cross-document conflicts,
period-over-period change, contribution to change, rankings, and chart payloads."""
from __future__ import annotations
import re
from dataclasses import dataclass, field
import pandas as pd
from .config import Vocab
from .models import can_read
from .safety import sentences
from .store import Store

DEFAULT_METRIC_RE = re.compile(r"\b(grow\w*|grew|fastest|slowest|faster|slower)\b", re.I)   # strong growth words only
CHART_RE = re.compile(r"\b(chart|plot|graph|visuali[sz]e|visuali[sz]ation|bar chart|line chart)\b", re.I)
GROWTH_RE = re.compile(r"\b(grow\w*|grew|fastest|slowest|faster|slower|chang\w*|increas\w*|decreas\w*|rose|fell|drop\w*|improv\w*|declin\w*|worsen\w*|trend)\b", re.I)
_PERIOD_Q = re.compile(r"\bQ([1-4])(?:\s*FY\s?(\d{2}))?\b", re.I)
DOWN = {"eased", "fell", "declined", "reduced", "dropped", "decreased", "lower", "fewer", "dipped", "improved"}
UP = {"rose", "increased", "grew", "climbed", "higher", "worsened", "surged", "jumped"}


@dataclass
class QuerySpec:
    metrics: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    periods: list[str] = field(default_factory=list)
    wants_chart: bool = False
    growth: bool = False


def parse_query(q: str, vocab: Vocab) -> QuerySpec:
    low = q.lower()
    spec = QuerySpec()
    for alias in sorted(vocab.metric_alias, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", low) and vocab.metric_alias[alias] not in spec.metrics:
            spec.metrics.append(vocab.metric_alias[alias])
    for alias, canon in vocab.region_alias.items():
        if re.search(rf"\b{re.escape(alias)}\b", low) and canon not in spec.entities:
            spec.entities.append(canon)
    for m in _PERIOD_Q.finditer(q):
        spec.periods.append(f"Q{m.group(1)}" + (f" FY{m.group(2)}" if m.group(2) else ""))
    spec.wants_chart = bool(CHART_RE.search(q))
    spec.growth = bool(GROWTH_RE.search(q))
    if not spec.metrics and (DEFAULT_METRIC_RE.search(q) or spec.wants_chart) and vocab.growth_default_metric:
        spec.metrics = [vocab.growth_default_metric]
    return spec


def period_key(p: str) -> tuple:
    m = re.match(r"Q([1-4])(?: FY(\d{2}))?", p or "")
    return (int(m.group(2) or 0), int(m.group(1))) if m else (0, 0)


def fmt_num(v: float, decimals: int) -> str:
    return f"{v:,.{decimals}f}"


def _decimals(raw: str) -> int:
    return len(raw.split(".")[1]) if "." in raw else 0


@dataclass
class Src:
    doc: str
    section: str
    page: int | None
    chunk_id: int

    def label(self) -> str:
        return f"{self.doc} > {self.section}" + (f" (p.{self.page})" if self.page else "")


@dataclass
class ComputedItem:
    label: str
    text: str
    sources: list[Src]


class FactIndex:
    def __init__(self, store: Store, vocab: Vocab):
        self.vocab = vocab
        docs = {d["doc_id"]: d for d in store.docs()}
        rows = store.facts()
        df = pd.DataFrame(rows)
        if df.empty:
            self.df = df
            self.docs = docs
            return
        meta = pd.DataFrame([{"doc_id": k, "doc_name": d["name"], "doc_date": d["doc_date"], "status": d["status"],
                              "superseded": bool(d["status"] == "draft" or d["superseded_by"]), "access": d["access"],
                              "superseded_by": d["superseded_by"], "basis_notes": d["basis_notes"]} for k, d in docs.items()])
        self.df = df.merge(meta, on="doc_id")
        self.docs = docs

    def view(self, role: str) -> pd.DataFrame:
        if self.df.empty:
            return self.df
        return self.df[self.df["access"].map(lambda a: can_read(role, a))]

    # ------------------------------------------------------------------ resolution
    def dims_for(self, metric: str, role: str) -> list[str]:
        v = self.view(role)
        if v.empty:
            return []
        d = v[(v.metric == metric) & v.dimension.notna() & (v.entity != "Total")]
        return list(dict.fromkeys(d.dimension))

    def periods_for(self, metric: str, role: str) -> list[str]:
        v = self.view(role)
        if v.empty:
            return []
        return sorted({p for p in v[v.metric == metric].period.dropna()}, key=period_key)

    def resolve(self, metric: str, dimension: str | None, role: str):
        """-> (chosen DataFrame, conflicts list, excluded-version notes). One value per (entity, period)."""
        v = self.view(role)
        if v.empty:
            return pd.DataFrame(), [], []
        v = v[v.metric == metric]
        rows = v[(v.entity == "Total") | ((v.dimension == dimension) if dimension else False)]
        active, excluded = rows[~rows.superseded], rows[rows.superseded]
        chosen, conflicts, ex_notes = [], [], []
        for (ent, per), g in active.groupby(["entity", "period"], sort=False):
            g = g.sort_values(["restated", "doc_date"], ascending=[False, False])
            pick = g.iloc[0]
            chosen.append(pick)
            if g.value.round(6).nunique() > 1:
                kind = "restated" if pick.restated else "unresolved"
                conflicts.append({"entity": ent, "period": per, "kind": kind, "chosen": pick.doc_name,
                                  "values": [(r.doc_name, r.value, r.raw, bool(r.restated), r.section, r.page, r.chunk_id) for r in g.itertuples()]})
            for r in excluded[(excluded.entity == ent) & (excluded.period == per)].itertuples():
                if abs(r.value - pick.value) > 1e-6:
                    ex_notes.append({"entity": ent, "period": per, "doc": r.doc_name, "value": r.raw, "status": r.status,
                                     "superseded_by": self.docs[r.doc_id]["superseded_by"], "chosen": pick.doc_name})
        return pd.DataFrame(chosen), conflicts, ex_notes

    # ------------------------------------------------------------------ comparison
    def pick_periods(self, metric: str, role: str, wanted: list[str]) -> tuple[str, str] | None:
        avail = self.periods_for(metric, role)
        if len(avail) < 2:
            return None
        def match(w):
            return next((a for a in avail if a == w or a.startswith(w + " ")), None)
        hits = [match(w) for w in wanted if match(w)]
        if len(hits) >= 2:
            hits = sorted(set(hits), key=period_key)
            return hits[0], hits[-1]
        if len(hits) == 1:
            i = avail.index(hits[0])
            return (avail[i - 1], avail[i]) if i > 0 else (avail[i], avail[i + 1])
        return avail[0], avail[-1]

    def compare(self, metric: str, dimension: str | None, role: str, p0: str, p1: str) -> dict | None:
        chosen, conflicts, ex = self.resolve(metric, dimension, role)
        if chosen.empty:
            return None
        piv = chosen.pivot_table(index="entity", columns="period", values="value", aggfunc="first", sort=False)
        if p0 not in piv.columns or p1 not in piv.columns:
            return None
        raws = {(r.entity, r.period): r.raw for r in chosen.itertuples()}
        unit = next((u for u in chosen.unit if isinstance(u, str) and u), None)
        rows = []
        for ent, r in piv.iterrows():
            if pd.isna(r[p0]) or pd.isna(r[p1]):
                continue
            a, b = float(r[p0]), float(r[p1])
            d = max(_decimals(raws.get((ent, p0), "")), _decimals(raws.get((ent, p1), "")))
            rows.append({"entity": ent, "v0": a, "v1": b, "raw0": raws.get((ent, p0), str(a)), "raw1": raws.get((ent, p1), str(b)),
                         "change": b - a, "pct": None if unit == "%" or a == 0 else (b - a) / abs(a) * 100, "decimals": d})
        if not rows:
            return None
        total = next((r for r in rows if r["entity"] == "Total"), None)
        parts = [r for r in rows if r["entity"] != "Total"]
        if total and total["change"] != 0:
            for r in parts:
                r["share"] = r["change"] / total["change"] * 100
        used = chosen[chosen.period.isin([p0, p1])]
        srcs = {(r.doc_name, r.section, int(r.page) if pd.notna(r.page) else None, int(r.chunk_id)) for r in used.itertuples()}
        # documents that disagree with the chosen figure are also sources the reader may need to trace
        conf = [c for c in conflicts if c["period"] in (p0, p1)]
        for c in conf:
            for (dname, _, _, _, sec, pg, cid) in c["values"]:
                srcs.add((dname, sec, int(pg) if pg is not None and pd.notna(pg) else None, int(cid)))
        return {"metric": metric, "dimension": dimension, "p0": p0, "p1": p1, "unit": unit, "rows": rows, "total": total,
                "parts": parts, "conflicts": [c for c in conflicts if c["period"] in (p0, p1)],
                "excluded": [e for e in ex if e["period"] in (p0, p1)], "sources": sorted(srcs, key=str)}

    # ------------------------------------------------------------------ rendering for the LLM
    def render(self, cmp: dict, label: str) -> ComputedItem:
        m, unit, p0, p1 = cmp["metric"], cmp["unit"], cmp["p0"], cmp["p1"]
        name = self.vocab.metric_display.get(m, m.replace("_", " ").title())
        scope = f"by {cmp['dimension']}" if cmp["dimension"] else "overall"
        lines = [f"{name} {scope} ({unit or 'units as stated'}), {p0} -> {p1}, computed in Python:"]
        pp = unit == "%"
        def line(r):
            d = r["decimals"]
            chg = f"{r['change']:+,.{d}f}" + (" pp" if pp else "")
            pct = "" if r["pct"] is None else f", {r['pct']:+.1f}%"
            share = f", {r['share']:.0f}% of the total change" if r.get("share") is not None and not pp else ""
            return f"  - {r['entity']}: {r['raw0']} -> {r['raw1']} (change {chg}{pct}{share})"
        if cmp["total"]:
            lines.append(line(cmp["total"]).replace("  - Total", "  - TOTAL"))
        lines += [line(r) for r in cmp["parts"]]
        movers = [r for r in cmp["parts"] if r["pct"] is not None]
        if len(movers) >= 2:
            hi, lo = max(movers, key=lambda r: r["pct"]), min(movers, key=lambda r: r["pct"])
            lines.append(f"  Fastest growth: {hi['entity']} ({hi['pct']:+.1f}%). Slowest/most negative: {lo['entity']} ({lo['pct']:+.1f}%).")
        groups: dict = {}
        for c in cmp["conflicts"]:
            key = (c["period"], c["kind"], tuple(sorted(v[0] for v in c["values"])))
            groups.setdefault(key, []).append(c)
        for (period, kind, _), cs in groups.items():
            docs_ = sorted({(v[0], v[3]) for c in cs for v in c["values"]}, key=lambda x: x[1])
            desc = " vs ".join(f"{d} ({'restated, like-for-like with the later period' if rs else 'as originally reported'})" for d, rs in docs_)
            pairs = "; ".join(f"{c['entity']}: " + " vs ".join(v[2] for v in sorted(c["values"], key=lambda v: v[3])) for c in cs)
            if kind == "restated":
                lines.append(f"  NOTE - {period} figures differ between documents because of a change in basis: {desc}. Values (as reported vs restated): {pairs}. Restated figures are used above so both periods are like-for-like; do NOT compare the as-reported {period} figures with later periods.")
            else:
                lines.append(f"  WARNING - UNRESOLVED CONFLICT for {period}: {desc}. Values: {pairs}. The most recent document is used above; this needs human verification.")
        for e in cmp["excluded"]:
            lines.append(f"  NOTE - {e['doc']} ({e['status']}, superseded by {e['superseded_by']}) shows {e['entity']} {e['period']} = {e['value']}; ignored in favour of {e['chosen']}.")
        for d in {s[0] for s in cmp["sources"]}:
            doc = next((x for x in self.docs.values() if x["name"] == d), None)
            als = [a for a, c in self.vocab.metric_alias.items() if c == m]
            for n in (doc or {}).get("basis_notes", []):
                if any(re.search(rf"\b{re.escape(a)}\b", n.lower()) for a in als):
                    lines.append(f"  BASIS NOTE ({d}): {n}")
        return ComputedItem(label, "\n".join(lines), [Src(*s) for s in cmp["sources"]])

    def build_computed(self, spec: QuerySpec, role: str, max_items: int = 4) -> tuple[list[ComputedItem], list[dict]]:
        items, comps = [], []
        for metric in spec.metrics[:2]:
            pp = self.pick_periods(metric, role, spec.periods)
            if not pp:
                continue
            dims = self.dims_for(metric, role) or [None]
            for dim in dims:
                cmp = self.compare(metric, dim, role, *pp)
                if cmp:
                    comps.append(cmp)
                    items.append(self.render(cmp, f"C{len(items) + 1}"))
                if len(items) >= max_items:
                    return items, comps
        return items, comps

    # ------------------------------------------------------------------ narrative vs data
    def narrative_conflicts(self, texts: list[tuple[str, str]], comps: list[dict]) -> list[str]:
        warns = []
        for cmp in comps:
            tot = cmp["total"]
            if not tot or tot["pct"] is None or abs(tot["pct"]) < 1:
                continue
            aliases = [a for a, c in self.vocab.metric_alias.items() if c == cmp["metric"]]
            for doc, text in texts:
                for s in sentences(re.sub(r"\s+", " ", text)):
                    low = s.lower()
                    if not any(re.search(rf"\b{re.escape(a)}\b", low) for a in aliases):
                        continue
                    words = set(re.findall(r"[a-z]+", low))
                    said_down, said_up = bool(words & DOWN), bool(words & UP)
                    if said_down and tot["change"] > 0 or said_up and tot["change"] < 0:
                        warns.append(f"{doc} says: \"{s}\" - but the table data shows {cmp['metric'].replace('_', ' ')} moved {tot['pct']:+.1f}% ({tot['raw0']} -> {tot['raw1']}) between {cmp['p0']} and {cmp['p1']}. Trust the numbers; the narrative appears wrong.")
        return list(dict.fromkeys(warns))

    # ------------------------------------------------------------------ charts / dashboard
    def chart_payload(self, cmp: dict, highlight: list[str] | None = None) -> dict:
        parts = cmp["parts"] or cmp["rows"]
        return {"title": f"{self.vocab.metric_display.get(cmp['metric'], cmp['metric'])} by {cmp['dimension'] or 'total'}: {cmp['p0']} vs {cmp['p1']}",
                "unit": cmp["unit"], "categories": [r["entity"] for r in parts],
                "series": {cmp["p0"]: [r["v0"] for r in parts], cmp["p1"]: [r["v1"] for r in parts]},
                "pct": [r["pct"] for r in parts], "highlight": highlight or [], "sources": cmp["sources"],
                "notes": [f"{c['entity']} {c['period']} restated" for c in cmp["conflicts"] if c["kind"] == "restated"][:1]}

    def available_comparisons(self, role: str) -> list[dict]:
        out = []
        v = self.view(role)
        if v.empty:
            return out
        for metric in dict.fromkeys(v.metric):
            pp = self.pick_periods(metric, role, [])
            if not pp:
                continue
            for dim in self.dims_for(metric, role):
                cmp = self.compare(metric, dim, role, *pp)
                if cmp and cmp["parts"]:
                    out.append(cmp)
        return out
