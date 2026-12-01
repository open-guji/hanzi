# -*- coding: utf-8 -*-
"""仓里的数据自洽：清单、核心包、形近对表、小表快照对得上。不联网、不读原始资料。

「从原始资料重建逐字节相同」要下载原始资料，不在这里，由 `scripts/build_hanzi_db.py --verify`（CI 的 rebuild 任务）核。"""
from __future__ import annotations

import hashlib
import json

from guji_hanzi import hanzi_root
from guji_hanzi import schema as S
from guji_hanzi.build import CFG_INPUTS, HANZI_CFG, content_sha, frozen_inputs, pending_edges
from guji_hanzi.families import SOURCE_FAMILY, confirmed, families, pair_evidence
from guji_hanzi.pack import read_manifest

ROOT = hanzi_root()
HZ = ROOT / HANZI_CFG


def _lf_sha(p) -> str:
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_manifest_matches_files_in_repo():
    m = read_manifest()
    assert m["version"] == f"hanzi-{m['content_sha']}" == f"hanzi-{content_sha(m['files'])}"
    assert json.loads((HZ / "versions" / f"{m['version']}.json").read_text(encoding="utf-8")) == m
    for key, f in m["files"].items():
        if f["pack"] == "core":
            p = ROOT / f["path"] if "path" in f else HZ / key
            assert _lf_sha(p) == f["sha256"], f"{key} 与清单的 sha 对不上：改了核心包或形近对表要重新构建出新版"
    assert sorted(p.name for p in (HZ / "core").iterdir()) == ["edges.tsv", "forms.tsv", "sources.tsv"]


def test_every_version_has_a_manifest_and_current_has_frozen_inputs():
    for p in (HZ / "versions").glob("*.json"):
        assert json.loads(p.read_text(encoding="utf-8"))["version"] == p.stem
    cur = read_manifest()["version"]
    frozen = frozen_inputs(cur, ROOT)
    assert frozen is not None, f"当前版 {cur} 没有小表快照（config/hanzi/inputs/{cur}/），以后没法逐字节重建"
    assert all((frozen / rel).exists() for rel in CFG_INPUTS)


def test_core_edges_only_use_registered_sources_and_rels():
    srcs = {line.split("\t", 1)[0] for line in (HZ / "core" / "sources.tsv").read_text(encoding="utf-8").splitlines()}
    assert srcs <= set(S.SOURCES)
    bad = set()
    with open(HZ / "core" / "edges.tsv", encoding="utf-8") as f:
        for line in f:
            col = line.rstrip("\n").split("\t")
            assert len(col) == len(S.TABLES["edges"])
            if col[2] not in S.RELS:
                bad.add(col[2])
            if col[4] not in srcs and not col[4].startswith(tuple(s + ":" for s in srcs)):
                bad.add(col[4])
    assert not bad


def test_pending_edges_only_adds():
    """小表可以比库新（等下一版带上），但库里不该有小表已经删掉的边。"""
    d = pending_edges(ROOT)
    assert d["drop"] == []
    assert all(r[4].startswith("local:") for r in d["add"])


def test_human_rows_carry_a_reason():
    """改动层的人定小表，每一行都要写清为什么（谁定的、哪天、依据写在这句话里）。"""
    v = ROOT / "config" / "variants"
    edges = json.loads((v / "local_edges.json").read_text(encoding="utf-8"))["edges"]
    assert all(e.get("why", "").strip() and e.get("tags") for e in edges)
    never = json.loads((v / "never_group.json").read_text(encoding="utf-8"))
    ev = never["_evidence"]
    assert all(len(p) == 2 and ("/".join(p) in ev or "/".join(p[::-1]) in ev) for p in never["pairs"])
    for line in (ROOT / "config" / "dicts" / "variants.pairkind.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            col = line.split("\t")
            assert len(col) >= 4 and col[2] in ("V", "C") and col[3].strip(), line


def test_families():
    assert set(SOURCE_FAMILY) <= set(S.SOURCES)
    assert families(["unihan:kSemanticVariant", "unihan:kZVariant"]) == ("unihan",)
    assert not confirmed(["unihan"]) and confirmed(["unihan", "moe"]) and confirmed(["keben"])
    ev = pair_evidence([("歷", "歴"), ("注", "註"), ("一", "二")])
    assert len(ev[frozenset("歷歴")].fams) >= 2
    assert ev[frozenset("注註")].distinct
    assert frozenset("一二") not in ev
