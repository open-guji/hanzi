# -*- coding: utf-8 -*-
"""字的编号与编码（`charsrc`，清单格式 4）：IRG 源编号、字表输入码；旧格式重建不受影响。不联网，自造资料。"""
from __future__ import annotations

import json

from guji_hanzi import HanziDB
from guji_hanzi import importers as I
from guji_hanzi import schema as S
from guji_hanzi.build import ZIBIAO_CODES_FILE, build, zibiao_codes

from test_hanzi_db import FakeR2, _make_cfg, _make_src, _u  # noqa: F401


def _irg_text():
    return "\n".join([
        "# Unihan_IRGSources.txt",
        f"{_u('歷')}\tkIRG_GSource\tG0-4016",
        f"{_u('歷')}\tkIRG_TSource\tT1-5B2B",
        f"{_u('歷')}\tkIRG_KPSource\tKP0-E0F4",
        f"{_u('歷')}\tkIRG_UKSource\tUK-01234",
        f"{_u('歷')}\tkRSUnicode\t77.12",                 # 不是源编号：不收
        "U+F9FF\tkIRG_KSource\tK0-1234",                  # 兼容区：折掉
    ]) + "\n"


def test_unihan_irg_rows():
    rows, st = I.unihan_irg(_irg_text())
    assert rows == [("歷", "irg:G", "G0-4016", "unihan:irg"), ("歷", "irg:T", "T1-5B2B", "unihan:irg"),
                    ("歷", "irg:KP", "KP0-E0F4", "unihan:irg"), ("歷", "irg:UK", "UK-01234", "unihan:irg")]
    assert st["rows"] == 4 and st["KP"] == 1


def test_zibiao_codes_extract_and_import(tmp_path):
    d = tmp_path / "j"
    d.mkdir()
    rows = [{"ch": "一", "input_code": {"wubi": ["g", "GGLL", "g"], "cangjie": ["m"], "zhengma": ["x"]}},
            {"ch": "歷", "input_code": {"wubi": ["dlkh"]}},
            {"ch": "XY", "input_code": {"wubi": ["a"]}}]                       # 不是一个字：丢
    (d / "dict_0001.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                                       encoding="utf-8")
    st = zibiao_codes(d, tmp_path / "a.tsv")
    zibiao_codes(d, tmp_path / "b.tsv")
    assert (tmp_path / "a.tsv").read_bytes() == (tmp_path / "b.tsv").read_bytes()
    assert st == {"rows": 4, "chars": 2}
    out, st2 = I.zibiao_codes((tmp_path / "a.tsv").read_text(encoding="utf-8") + "一\tzhengma\tx\n")
    assert sorted(out) == sorted([("一", "cangjie", "m", "local:zibiao"), ("一", "wubi", "g", "local:zibiao"),
                                  ("一", "wubi", "ggll", "local:zibiao"), ("歷", "wubi", "dlkh", "local:zibiao")])
    assert st2["bad"] == 1


def _src_with_charsrc(tmp_path):
    src = _make_src(tmp_path)
    p = src / "unihan-Unihan_IRGSources.txt"
    p.write_text(p.read_text(encoding="utf-8") + _irg_text().split("\n", 1)[1], encoding="utf-8")
    (src / ZIBIAO_CODES_FILE).write_text("歷\twubi\tdlkh\n歷\tcangjie\tmhmm\n", encoding="utf-8")
    return src


def test_builder4_has_charsrc_and_builder3_rebuild_is_unchanged(tmp_path):
    src = _src_with_charsrc(tmp_path)
    cfg = _make_cfg(tmp_path)
    m4 = build(src, cfg, tmp_path / "o4", builder=4)
    assert m4["builder"] == 4 and "parts/charsrc.tsv" in m4["files"]
    assert m4["files"]["parts/charsrc.tsv"]["rows"] == 6
    assert ZIBIAO_CODES_FILE in m4["raw"] and "unihan:irg" in m4["stats"]

    # 旧格式：没有这张表、没有这份原始资料、没有它的统计、来源表里也没有 unihan:irg —— 和加表前逐字节一样
    m3 = build(src, cfg, tmp_path / "o3", builder=3)
    assert "parts/charsrc.tsv" not in m3["files"]
    assert ZIBIAO_CODES_FILE not in m3["raw"]
    assert not {"unihan:irg", "zibiao-codes"} & set(m3["stats"])
    assert "unihan:irg" not in (tmp_path / "o3" / "core" / "sources.tsv").read_text(encoding="utf-8")
    (tmp_path / "plain").mkdir()
    m3b = build(_make_src(tmp_path / "plain"), _make_cfg(tmp_path / "plain"), tmp_path / "o3b", builder=3)
    assert m3["content_sha"] == m3b["content_sha"]


def test_db_codes_and_by_code(tmp_path):
    db = HanziDB.from_tables(tmp_path, {t: [] for t in S.PACKS["core"] if t != "near"} | {"near": []},
                             {"chars": [("歷", ord("歷"), "URO", "77.12", 16, "", "")], "ids": [], "comps": [],
                              "charsrc": [("歷", "irg:G", "GKX-0581.10", "unihan:irg"),
                                          ("歷", "irg:G", "G0-4016", "unihan:irg"),
                                          ("歷", "wubi", "dlkh", "local:zibiao"),
                                          ("厤", "wubi", "dssi", "local:zibiao")]})
    assert db.codes("歷") == {"irg:G": ["G0-4016", "GKX-0581.10"], "wubi": ["dlkh"]}
    assert db.info("歷")["codes"]["wubi"] == ["dlkh"]
    assert db.by_code("wubi", "d") == ["歷", "厤"]
    assert db.by_code("wubi", "dl") == ["歷"]


def test_db_codes_on_old_parts_is_empty(tmp_path):
    db = HanziDB.from_tables(tmp_path, {"edges": [], "forms": [], "sources": [], "near": []},
                             {"chars": [], "ids": [], "comps": []})
    assert db.codes("歷") == {} and db.by_code("wubi", "d") == []
