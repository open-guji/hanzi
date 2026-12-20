# -*- coding: utf-8 -*-
"""12-12 版字表（`han/han_*.jsonl`，清单格式 5）：IRG 工作集流水号、国标区位进 `charsrc`，私用字 IDS 进 `ids`。
不联网，自造资料。"""
from __future__ import annotations

import json

from guji_hanzi import HanziDB, site
from guji_hanzi import importers as I
from guji_hanzi.build import ZIBIAO_CODES_FILE, ZIBIAO_FILE, build, zibiao_codes, zibiao_condense

from test_hanzi_db import _make_cfg, _make_src

PUA = "\U000f0592"


def _han_rows():
    return [
        {"id": "han-000001", "unicode": "U+4E00", "ch": "一", "input_code": {"wubi": ["G"], "cangjie": ["m"]},
         "IRG_code": {"WS2015": "00013", "WS2024": ["00002", "00003"]},
         "book_source": {"ch": {"proposal": [{"name": "G0", "se_num": "5027", "num": 3223},
                                             {"name": "G1", "se_num": "5027", "num": 3223}]}}},
        {"id": "han-000002", "unicode": "U+F0592", "ch": PUA, "ids": ["⿰亻汇(.,G);⿰亻匯"],
         "IRG_code": {"WS2024": ["02701"]}, "class": ["han"]},
        {"id": "han-000003", "unicode": "U+4E01", "ch": "丁",
         "IRG_code": {"WS2017": "bad"}, "book_source": {"ch": {"proposal": [{"name": "GX", "se_num": "1"}]}}},
    ]


def _write_han(d):
    d.mkdir()
    (d / "han_0001.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in _han_rows()) + "\n",
                                      encoding="utf-8")


def test_codes_from_han_files_take_irg_serials_and_gb(tmp_path):
    _write_han(tmp_path / "j")
    st = zibiao_codes(tmp_path / "j", tmp_path / "c.tsv")
    lines = (tmp_path / "c.tsv").read_text(encoding="utf-8").splitlines()
    assert lines == ["一\tcangjie\tm", "一\tgb\tG0-5027", "一\tgb\tG1-5027", "一\tirgws\tWS2015-00013",
                     "一\tirgws\tWS2024-00002", "一\tirgws\tWS2024-00003", "一\twubi\tg",
                     f"{PUA}\tirgws\tWS2024-02701"]                      # 格式不对的流水号、区位丢
    assert st == {"rows": 8, "chars": 2}
    rows, st2 = I.zibiao_codes("\n".join(lines) + "\n一\tgb\tg0-5027\n一\tirgws\tWS24-1\n")
    assert ("一", "gb", "G0-5027", "local:zibiao") in rows and ("一", "wubi", "g", "local:zibiao") in rows
    assert st2["bad"] == 2 and st2["irgws"] == 4 and st2["gb"] == 2


def test_pua_ids_rows():
    rows, st = I.zibiao_ids([{"ch": PUA, "ids": ["⿰亻汇(.,G);⿰亻匯"]}, {"ch": "一", "ids": ["一"]},
                             {"ch": "\U000f0593", "ids": []}])
    assert rows == sorted([(PUA, "local:zibiao", "⿰亻汇", ".,G"), (PUA, "local:zibiao", "⿰亻匯", "")])
    assert st == {"rows": 2, "chars": 1}


def test_builder5_puts_pua_ids_in_parts_and_builder4_rebuild_is_unchanged(tmp_path):
    src = _make_src(tmp_path)
    cfg = _make_cfg(tmp_path)
    _write_han(tmp_path / "j")
    zibiao_condense(tmp_path / "j", src / ZIBIAO_FILE)
    zibiao_codes(tmp_path / "j", src / ZIBIAO_CODES_FILE)
    m5 = build(src, cfg, tmp_path / "o5", builder=5)
    assert m5["builder"] == 5 and m5["stats"]["local:zibiao"]["ids"] == {"rows": 2, "chars": 1}
    ids = (tmp_path / "o5" / "parts" / "ids.tsv").read_text(encoding="utf-8")
    assert f"{PUA}\tlocal:zibiao\t⿰亻汇\t.,G\n" in ids
    assert "local:zibiao\tWS2024-02701" not in ids
    src_rows = (tmp_path / "o5" / "parts" / "charsrc.tsv").read_text(encoding="utf-8")
    assert f"{PUA}\tirgws\tWS2024-02701\tlocal:zibiao\n" in src_rows and "一\tgb\tG0-5027\tlocal:zibiao\n" in src_rows
    comps = (tmp_path / "o5" / "parts" / "comps.tsv").read_text(encoding="utf-8")
    assert PUA not in comps                                              # 部件只从主套 IDS 派生

    m4 = build(src, cfg, tmp_path / "o4", builder=4)
    assert "ids" not in m4["stats"]["local:zibiao"]
    assert "local:zibiao" not in (tmp_path / "o4" / "parts" / "ids.tsv").read_text(encoding="utf-8")


def test_site_record_and_alias_carry_new_fields(tmp_path):
    core = {"edges": [], "sources": [], "near": [],
            "forms": [("⿰⿱上示欠", "款", "local:zibiao", "U+F102E")]}
    parts = {"chars": [("一", ord("一"), "URO", "1.0", 1, "", "")], "comps": [],
             "ids": [(PUA, "local:zibiao", "⿰亻汇", ".,G"), ("\U000f102e", "local:zibiao", "⿰⿱上示欠", "")],
             "charsrc": [("一", "irgws", "WS2015-00013", "local:zibiao"), ("一", "gb", "G0-5027", "local:zibiao"),
                         (PUA, "irgws", "WS2024-02701", "local:zibiao")]}
    (tmp_path / "db").mkdir()
    db = HanziDB.from_tables(tmp_path / "db", core, parts)
    idx = site.export(db, tmp_path / "o")
    rec = json.loads((tmp_path / "o" / idx["files"]["c:4e"]).read_text(encoding="utf-8"))["一"]
    assert rec["ws"] == ["WS2015-00013"] and rec["gb"] == ["G0-5027"]
    al = json.loads((tmp_path / "o" / idx["files"]["x:pua"]).read_text(encoding="utf-8"))
    assert al == {PUA: [["local:zibiao", "⿰亻汇", ""]],
                  "\U000f102e": [["local:zibiao", "⿰⿱上示欠", "款"]]}             # 同一写法不重复
    assert not any(k.startswith("c:f") for k in idx["files"])


def test_builder6_is_keyed_by_zid_not_by_zibiao_private_codes(tmp_path):
    """清单格式 6：字表私用字的 IDS、编号不进 ids／charsrc；forms.ref 写 zid（靠 xref/zbpua），没有 zid 的留空。"""
    src = _make_src(tmp_path)
    cfg = _make_cfg(tmp_path)
    _write_han(tmp_path / "j")
    zibiao_condense(tmp_path / "j", src / ZIBIAO_FILE)
    zibiao_codes(tmp_path / "j", src / ZIBIAO_CODES_FILE)
    m6 = build(src, cfg, tmp_path / "o6", builder=6)
    assert m6["builder"] == 6 and "ids" not in m6["stats"]["local:zibiao"]
    ids = (tmp_path / "o6" / "parts" / "ids.tsv").read_text(encoding="utf-8")
    assert "local:zibiao" not in ids
    rows = (tmp_path / "o6" / "parts" / "charsrc.tsv").read_text(encoding="utf-8")
    assert PUA not in rows and "一\tgb\tG0-5027\tlocal:zibiao\n" in rows
    assert m6["stats"]["zibiao-codes"]["pua_skip"] >= 1
