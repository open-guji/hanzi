# -*- coding: utf-8 -*-
"""两版之间的改动报告（`guji_hanzi.diff`）。不联网：两版都用自造资料构建，旧版从假 R2 取。"""
from __future__ import annotations

import json
from pathlib import Path

from guji_hanzi import hanzi_root
from guji_hanzi.build import build, publish
from guji_hanzi.diff import check_against_manifests, diff_versions, family_map, load, render
from guji_hanzi.pack import read_manifest

from test_hanzi_db import _release


def _two_versions(tmp_path):
    """v1：自造资料；v2：撤掉刻本实证边 㫖/旨，新增负边 己/已、实证边 互/牙。"""
    m1, repo, r2, opener = _release(tmp_path)
    v = repo / "config" / "variants"
    (v / "local_edges.json").write_text(json.dumps({"edges": [
        {"a": "互", "b": "牙", "tags": ["local:keben"], "why": "测试"}]}, ensure_ascii=False), encoding="utf-8")
    doc = json.loads((v / "never_group.json").read_text(encoding="utf-8"))
    doc["pairs"].append(["歷", "歴"])
    (v / "never_group.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    m2 = build(tmp_path / "src", repo / "config", tmp_path / "out", release="2026.12.1", prev=m1["version"])
    publish(tmp_path / "out", repo, blob_dir=r2.root)
    return m1, m2, repo, r2, opener


def test_diff_counts_match_manifests_and_lists_human_changes(tmp_path):
    m1, m2, repo, r2, _ = _two_versions(tmp_path)
    d = diff_versions(m1["version"], m2["version"], repo=repo, fetch=r2)
    assert (d["old"], d["new"]) == (m1["version"], m2["version"])
    assert check_against_manifests(d, m1, m2) == []
    assert [(r[0], r[1], r[2]) for r in d["human"]["added"]] == [("互", "牙", "variant"), ("歴", "歷", "distinct")]
    assert [(r[0], r[1], r[2]) for r in d["human"]["removed"]] == [("旨", "㫖", "variant")]
    assert d["edges"]["added"] == 2 and d["edges"]["removed"] == 1
    # 族：歷 因新负边失去 歴；㫖／旨 因撤边互相失去；互—牙 原来就有字统网的边，族不变
    fam = d["family"]["sample"]
    assert fam["歷"] == {"gained": [], "lost": ["歴"]} and fam["旨"] == {"gained": [], "lost": ["㫖"]}
    assert "互" not in fam
    bad = check_against_manifests(d, m1, {**m2, "edges_by_src_rel": {**m2["edges_by_src_rel"], "twedu|variant": 99}})
    assert bad and "twedu|variant" in bad[0]


def test_diff_with_char_list_only_reports_listed_chars(tmp_path):
    m1, m2, repo, r2, _ = _two_versions(tmp_path)
    d = diff_versions(m1["version"], m2["version"], chars="歷旨", repo=repo, fetch=r2)
    ch = d["chars"]["changed"]
    assert set(ch) == {"歷", "旨"}
    assert ch["歷"]["lost"] == [{"c": "歴", "in_list": False}]       # 对方不在字表：只是少了一个候选
    d2 = diff_versions(m1["version"], m2["version"], chars="歷歴", repo=repo, fetch=r2)
    assert d2["chars"]["changed"]["歷"]["lost"] == [{"c": "歴", "in_list": True}]   # 两形并存
    text = render(d2)
    assert "〔都在〕" in text and "人定结论：新增（2 条）" in text


def test_diff_is_deterministic_and_pending_previews_small_tables(tmp_path):
    m1, m2, repo, r2, _ = _two_versions(tmp_path)
    a = render(diff_versions(m1["version"], m2["version"], repo=repo, fetch=r2))
    assert a == render(diff_versions(m1["version"], m2["version"], repo=repo, fetch=r2))
    assert diff_versions("", "pending", repo=repo, fetch=r2)["edges"]["added"] == 0     # 小表都已进库
    doc = {"edges": []}
    (repo / "config" / "variants" / "local_edges.json").write_text(json.dumps(doc), encoding="utf-8")
    d = diff_versions("", "pending", repo=repo, fetch=r2)
    assert d["new"] == f"{m2['version']}+pending"
    assert [(r[0], r[1]) for r in d["human"]["removed"]] == [("互", "牙")]


def test_family_map_matches_reader(tmp_path):
    """改动报告算族的口径必须和读口 `HanziDB.family()` 一样。"""
    _, _, repo, r2, opener = _two_versions(tmp_path)
    db = opener(parts=False)
    edges = load("", repo, r2)["edges"]
    fam = family_map(edges)
    chars = {c for r in edges for c in r[:2]}
    for c in chars:
        assert fam.get(c, set()) == set(db.family(c)), c


def test_family_map_matches_cv_reader_on_real_data():
    """真数据上再对一遍：标准答案是 cv 读口出的（`tests/golden/reader.json`）。"""
    want = json.loads((Path(__file__).parent / "golden" / "reader.json").read_text(encoding="utf-8"))
    assert read_manifest()["version"] == want["version"]
    edges = load("", hanzi_root(), fetch=lambda url: (_ for _ in ()).throw(AssertionError(url)))["edges"]
    fam = family_map(edges, want["chars"])
    for c, v in want["chars"].items():
        assert sorted(fam.get(c, set())) == sorted(v["family"]), c
