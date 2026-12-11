# -*- coding: utf-8 -*-
"""字典网站静态分片：内容命名、可复现、只传变了的文件。不联网，自造小库。"""
from __future__ import annotations

import json

from guji_hanzi import HanziDB
from guji_hanzi import site


def _db(root, extra_edge=None):
    edges = [("歷", "歴", "variant", 0, "unihan:kSemanticVariant", "", "", ""),
             ("壢", "歷", "variant", 1, "hydzd", "", "", ""),
             ("曆", "历", "simp", 1, "cjkvi-simplified", "", "", ""),
             ("注", "註", "distinct", 0, "local:never", "", "", "注解 vs 註冊")]
    if extra_edge:
        edges.append(extra_edge)
    core = {"edges": edges, "forms": [("⿸厂⿱秝止", "歷", "zi:TVAR", "TVAR-A1")],
            "sources": [("hydzd", "漢語大字典", "u", "x", "unclear", "")],
            "near": [("己", "已", "near:v1", "slot", 0.947, "", 1)]}
    parts = {"chars": [("歷", ord("歷"), "URO", "77.12", 16, "0581.010", ""),
                       ("𠀀", 0x20000, "B", "1.3", 4, "", "")],
             "ids": [("歷", "yibai:lv1", "⿸厤止", "")], "comps": [("歷", "厤", 1, 0), ("歷", "止", 1, 0)],
             "charsrc": [("歷", "irg:G", "G0-4016", "unihan:irg"), ("歷", "wubi", "dlkh", "local:zibiao")]}
    root.mkdir(parents=True, exist_ok=True)
    return HanziDB.from_tables(root, core, parts)


def test_records_shape(tmp_path):
    rec = site.records(_db(tmp_path / "a"))
    r = rec["歷"]
    assert r["b"] == "URO" and r["rs"] == "77.12" and r["s"] == 16
    assert r["src"] == {"G": ["G0-4016"]} and r["wb"] == ["dlkh"]
    assert r["r"]["壢"] == [["variant", "<", ["hydzd"]]]          # 壢 是正字
    assert r["r"]["歴"] == [["variant", "", ["unihan:kSemanticVariant"]]]
    assert rec["壢"]["r"]["歷"] == [["variant", ">", ["hydzd"]]]
    assert r["f"] == [["⿸厂⿱秝止", "zi:TVAR", "TVAR-A1"]]
    assert rec["己"]["n"][0][0] == "已" and rec["已"]["n"][0][0] == "己"


def test_export_is_content_named_and_reproducible(tmp_path):
    db = _db(tmp_path / "a")
    a = site.export(db, tmp_path / "o1", release="2026.12.2")
    b = site.export(db, tmp_path / "o2", release="2026.12.2")
    assert a == b
    files = sorted(p.relative_to(tmp_path / "o1").as_posix() for p in (tmp_path / "o1").rglob("*.json"))
    assert files == sorted(p.relative_to(tmp_path / "o2").as_posix() for p in (tmp_path / "o2").rglob("*.json"))
    ptr = json.loads((tmp_path / "o1" / "pointer.json").read_text(encoding="utf-8"))
    idx = json.loads((tmp_path / "o1" / ptr["index"]).read_text(encoding="utf-8"))
    assert idx["files"]["c:6b"].startswith("c/6b.") and "c:200" in idx["files"]
    assert idx["files"]["k:wb-d"].startswith("k/wb-d.")
    shard = json.loads((tmp_path / "o1" / idx["files"]["c:6b"]).read_text(encoding="utf-8"))
    assert "歷" in shard and "𠀀" not in shard
    assert idx["blocks"] == {"B": 1, "URO": 1}


def test_changed_files_only_touched_shards(tmp_path):
    site.export(_db(tmp_path / "a"), tmp_path / "o1")
    site.export(_db(tmp_path / "b", ("𠀀", "𠀁", "variant", 0, "yitizi", "", "", "")), tmp_path / "o2")
    ch = site.changed_files(tmp_path / "o1", tmp_path / "o2")
    assert any(c.startswith("c/200.") for c in ch)               # 改了的片
    assert not any(c.startswith("c/6b.") for c in ch)            # 没改的片不传
    assert "pointer.json" in ch and any(c.startswith("index.") for c in ch)
