# -*- coding: utf-8 -*-
"""清单格式 7（2026-12-20）：字表 `book_source.ch_ma`／`ch_tw` 的 G 区位与 T 提案编号、Unicode 版本 `age`。不联网。"""
from __future__ import annotations

import json

from guji_hanzi import importers as I
from guji_hanzi.build import AGE_FILE, ZIBIAO_CODES_FILE, ZIBIAO_FILE, build, zibiao_codes, zibiao_condense

from test_hanzi_db import _make_cfg, _make_src

PUA = "\U000f0592"

AGE = """# DerivedAge-18.0.0.txt
0000..001F    ; 1.1 # Cc  [32] <control-0000>..<control-001F>
3400..4DBF    ; 3.0 # Lo [6592] CJK UNIFIED IDEOGRAPH-3400..4DBF
4DC0..4DFF    ; 4.0 # So  [64] HEXAGRAM FOR THE CREATIVE HEAVEN..
4E00          ; 1.1 # Lo       CJK UNIFIED IDEOGRAPH-4E00
4E01..4E02    ; 1.1 # Lo   [2] CJK UNIFIED IDEOGRAPH-4E01..4E02
6B77          ; 1.1 # Lo       CJK UNIFIED IDEOGRAPH-6B77
"""


def _rows():
    return [
        {"id": "han-000001", "unicode": "U+4E00", "ch": "一",
         "book_source": {"ch_ma": {"proposal": [{"name": "G0", "se_num": "5027", "num": 1}]},
                         "ch_tw": {"proposal": [{"name": "T1", "se_num": "4421", "num": 2},
                                                {"name": "T9", "se_num": "772a", "num": 3},
                                                {"name": "T9", "se_num": "zz", "num": 4}]}}},
        {"id": "han-000002", "unicode": "U+4E01", "ch": "丁",
         "book_source": {"ch": {"proposal": [{"name": "G1", "se_num": "3290", "num": 1}]}}},   # 旧版的键
        {"id": "han-000003", "unicode": "U+F0592", "ch": PUA, "ids": ["⿰亻汇"],
         "book_source": {"ch_tw": {"proposal": [{"name": "T2", "se_num": "1234", "num": 1}]}}},
    ]


def _write(d):
    d.mkdir()
    (d / "han_0001.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in _rows()) + "\n",
                                      encoding="utf-8")


def test_proposals_accept_old_and_new_keys():
    a, b, c = _rows()
    assert [p["name"] for p in I.proposals(a, "ma")] == ["G0"]
    assert [p["name"] for p in I.proposals(a, "tw")] == ["T1", "T9", "T9"]
    assert [p["name"] for p in I.proposals(b, "ma")] == ["G1"] and I.proposals(b, "tw") == []


def test_codes_tsv_has_gb_and_prop(tmp_path):
    _write(tmp_path / "j")
    zibiao_codes(tmp_path / "j", tmp_path / "c.tsv")
    lines = (tmp_path / "c.tsv").read_text(encoding="utf-8").splitlines()
    assert "一\tgb\tG0-5027" in lines and "丁\tgb\tG1-3290" in lines
    assert "一\tprop\tT1-4421" in lines and "一\tprop\tT9-772A" in lines          # 十六进制统一大写
    assert not any("zz" in x.lower() and "prop" in x for x in lines)             # 格式不对的丢


def test_derived_age_only_for_wanted_chars():
    rows, st = I.derived_age(AGE, ["一", "丁", "㐀", "a"])
    assert sorted(rows) == sorted([("一", "age", "1.1", "unicode:DerivedAge"), ("丁", "age", "1.1", "unicode:DerivedAge"),
                                   ("㐀", "age", "3.0", "unicode:DerivedAge")])
    assert st["rows"] == 3 and st["1.1"] == 2 and st["3.0"] == 1


def test_builder7_adds_prop_without_unihan_dup_and_age(tmp_path):
    src = _make_src(tmp_path)
    cfg = _make_cfg(tmp_path)
    _write(tmp_path / "j")
    zibiao_condense(tmp_path / "j", src / ZIBIAO_FILE)
    zibiao_codes(tmp_path / "j", src / ZIBIAO_CODES_FILE)
    (src / AGE_FILE).write_text(AGE, encoding="utf-8")
    m7 = build(src, cfg, tmp_path / "o7")
    assert m7["builder"] == 7 and AGE_FILE in m7["raw"]
    rows = (tmp_path / "o7" / "parts" / "charsrc.tsv").read_text(encoding="utf-8").splitlines()
    assert "一\tprop\tT1-4421\tlocal:zibiao" in rows and "一\tprop\tT9-772A\tlocal:zibiao" in rows
    assert not any(PUA in r for r in rows)
    assert "歷\tage\t1.1\tunicode:DerivedAge" in rows            # 夹具里有的字才记版本
    # 旧格式重建不带 prop、age，原始资料里也不记 DerivedAge
    m6 = build(src, cfg, tmp_path / "o6", builder=6)
    rows6 = (tmp_path / "o6" / "parts" / "charsrc.tsv").read_text(encoding="utf-8")
    assert "\tprop\t" not in rows6 and "\tage\t" not in rows6 and AGE_FILE not in m6["raw"]
