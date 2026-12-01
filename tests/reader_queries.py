# -*- coding: utf-8 -*-
"""两份读口共用的一批查询（本仓 `guji_hanzi` 与 open-guji-cv 的 `open_guji_cv.hanzi`）。

只用核心包（不联网）。`sample_chars` 从核心包边表里按固定步长取字，`run` 对每个字跑一遍各个查询口，
结果整理成只含字符串和列表的结构，可以直接 json 比较。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

#: 点名要有的字：有负边的、有刻本实证的、扩展区的、常见的。
FIXED = "注註歷互己已撫橅㫖旨說说却卻𠫊廳"
STEP = 400


def sample_chars(edges_tsv: Path) -> list[str]:
    seen: dict[str, None] = {}
    with open(edges_tsv, encoding="utf-8") as f:
        for line in f:
            seen.setdefault(line.split("\t", 1)[0])
    chars = sorted(seen)
    return sorted(set(chars[::STEP]) | set(FIXED))


def run(db, chars: list[str]) -> dict:
    out: dict = {"version": db.version, "chars": {}}
    for c in chars:
        fam = db.family(c)
        out["chars"][c] = {
            "family": {m: sorted(f"{e.rel}|{e.src}|{e.directed}" for e in es) for m, es in sorted(fam.items())},
            "family_all": sorted(db.family(c, drop_distinct=False)),
            "family_d2": sorted(db.family(c, depth=2)),
            "variants_of": [[b, list(t)] for b, t in db.variants_of(c)],
            "regulars_of": [[r, list(t)] for r, t in db.regulars_of(c)],
            "near": [[b, k, s, d] for b, k, s, d in db.near(c, 5)],
            "near_ids": [[b, k, s, d] for b, k, s, d in db.near(c, 3, src="near:ids-v1")],
            "pool": {k: v for k, v in sorted(db.pool([c]).items())},
        }
    doc = db.export_variants_json()
    out["export_variants_sha256"] = hashlib.sha256(
        json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return out
