"""Config + vocabulary loading. One place, no globals scattered around."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


@dataclass
class Config:
    raw: dict
    root: Path

    def __getitem__(self, k):
        return self.raw[k]

    def path(self, key: str) -> Path:
        p = Path(self.raw["paths"][key])
        return p if p.is_absolute() else self.root / p


def load_config(path: str | Path | None = None) -> Config:
    p = Path(path) if path else ROOT / "config.yaml"
    return Config(_load_yaml(p), p.parent)


@dataclass
class Vocab:
    raw: dict

    def __post_init__(self):
        self.region_alias = {a.lower(): canon for canon, al in self.raw.get("regions", {}).items() for a in al}
        self.metric_alias = {}
        self.metric_display = {}
        for canon, d in self.raw.get("metrics", {}).items():
            self.metric_display[canon] = d.get("display", canon)
            for a in d.get("aliases", []) + [canon.replace("_", " ")]:
                self.metric_alias[a.lower()] = canon
        self.lower_is_better = {c for c, d in self.raw.get("metrics", {}).items() if d.get("lower_is_better")}
        self.metric_row_headers = {h.lower() for h in self.raw.get("metric_row_headers", [])}
        self.synonyms = {k.lower(): v for k, v in self.raw.get("synonyms", {}).items()}
        self.growth_default_metric = self.raw.get("growth_default_metric")

    @property
    def regions(self) -> list[str]:
        return list(self.raw.get("regions", {}).keys())


def load_vocab(cfg: Config) -> Vocab:
    return Vocab(_load_yaml(cfg.path("vocab")))
