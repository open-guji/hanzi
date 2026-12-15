# -*- coding: utf-8 -*-
"""zid（open-hanzi-id）登记册：发号、校验、basic 字体映射、命令行；以及仓里 config/zid/ 自洽。不联网。"""
from __future__ import annotations

import json

import pytest

from guji_hanzi import hanzi_root
from guji_hanzi import zid as Z
from guji_hanzi.__main__ import main

P1, P2, P3, P4 = "\U000f0000", "\U000f0001", "\U000f0002", "\U000f0003"


def _docs():
    return [
        {"id": "han-000001", "unicode": "U+4E00", "ch": "一", "ids": ["⿱丷亚(.)"], "diff": [{"unicode": "U+F0002", "ch": P3}]},
        {"id": "han-000004", "unicode": "U+F0001", "ch": P2, "ids": ["⿱丷亚"]},                 # 与已编码字同形：不发
        {"id": "han-000003", "unicode": "U+F0000", "ch": P1, "ids": ["⿰亻汇(.,G);⿰亻匯"],
         "IRG_code": {"WS2015": "00013", "WS2024": ["00002"]},
         "book_source": {"ch": {"proposal": [{"name": "G4", "se_num": "4141", "num": 1},
                                             {"name": "G5", "se_num": "4141", "num": 1}]}}},
        {"id": "han-000005", "unicode": "U+F0002", "ch": P3, "ids": ["⿰木孚"]},
        {"id": "han-000006", "unicode": "U+F0003", "ch": P4, "ids": []},
    ]


def _reg():
    return Z.Registry([Z.Row(1, ids="⿰玉旦", by="CV3", at="2026-12-06")], {}, {})


def test_import_assigns_in_zibiao_id_order_and_is_rerunnable(tmp_path):
    reg = _reg()
    st = Z.import_zibiao(reg, _docs(), src="zibiao:x", by="t", at="2026-12-13")
    assert st["new"] == 3 and [e[0] for e in st["encoded"]] == ["han-000004"]
    assert [(r.zid, r.ids, r.near) for r in reg.rows] == [(1, "⿰玉旦", ""), (2, "⿰亻汇", ""), (3, "⿰木孚", "一"),
                                                          (4, "?", "")]
    assert sorted(reg.xref["han"]) == [(2, "han-000003", "zibiao:x"), (3, "han-000005", "zibiao:x"),
                                       (4, "han-000006", "zibiao:x")]
    assert sorted(reg.xref["irgws"]) == [(2, "WS2015-00013", "zibiao:x"), (2, "WS2024-00002", "zibiao:x")]
    assert sorted(reg.xref["gb"]) == [(2, "G4-4141", "zibiao:x"), (2, "G5-4141", "zibiao:x")]
    assert reg.fonts[Z.BASIC_FONT] == [(1, "U+100000"), (2, "U+100001"), (3, "U+100002"), (4, "U+100003")]
    assert Z.validate(reg) == []

    Z.dump(reg, tmp_path)
    again = Z.load(tmp_path)
    assert again.rows == reg.rows
    st2 = Z.import_zibiao(again, _docs(), src="zibiao:x", by="t", at="2026-12-14")
    assert st2["new"] == 0 and len(st2["same_as"]) == 3      # 重跑靠 IDS 认老字，字表 id 重新填
    Z.dump(again, tmp_path / "b")
    Z.dump(reg, tmp_path / "a")
    for name in ("zid.tsv", "xref/han.tsv", "xref/zbpua.tsv", "xref/irgws.tsv", "xref/gb.tsv", "font/open-hanzi-basic.tsv"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_status_changes_drop_from_basic_font_and_keep_the_number():
    reg = _reg()
    Z.add(reg, ids="⿰木孚", by="t", at="2026-12-13")
    with pytest.raises(ValueError):
        Z.add(reg, ids="⿰木孚", by="t", at="2026-12-13")                # 同形不另发
    Z.set_status(reg, 2, "superseded", "U+31350")
    assert reg.fonts[Z.BASIC_FONT] == [(1, "U+100000")]                  # 码位空着，不让给别的字
    assert Z.add(reg, ids="⿰木孚", by="t", at="2026-12-13").zid == 3     # 已被收录的不挡新发，编号也不回收
    assert Z.validate(reg) == []


def test_validate_catches_problems():
    reg = Z.Registry([Z.Row(1, ids="⿰玉旦", by="a", at="2026-12-06"),
                      Z.Row(3, ids="⿰玉旦", by="a", at="2026-12-06", status="merged", replaced_by="Z9"),
                      Z.Row(4, ids="玉", by="a", at="x", status="assigned")],
                     {"irgws": [(1, "WS24-1", "s")], "kanripo": [(1, "x", "s")]},
                     {Z.BASIC_FONT: [(1, "U+100005")]})
    bad = "\n".join(Z.validate(reg))
    for want in ("连续", "Z3 已并入", "Z4 缺登记人或日期", "Z4 已审定，IDS 不合格", "格式不对", "不收这种字符集",
                 "与公式"):
        assert want in bad, want


def test_cli_roundtrip(tmp_path, capsys):
    d = tmp_path / "han"
    d.mkdir()
    (d / "han_0001.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in _docs()) + "\n",
                                      encoding="utf-8")
    root = tmp_path / "zid"
    assert main(["zid", "--root", str(root), "import-zibiao", str(d), "--by", "t", "--at", "2026-12-13",
                 "--report", str(tmp_path / "enc.tsv")]) == 0
    assert "han-000004" in (tmp_path / "enc.tsv").read_text(encoding="utf-8")
    assert main(["zid", "--root", str(root), "add", "--ids", "⿱山水", "--by", "t", "--at", "2026-12-13"]) == 0
    assert main(["zid", "--root", str(root), "status", "1", "merged", "--to", "Z9"]) == 1     # 不合规矩不写回
    assert main(["zid", "--root", str(root), "check"]) == 0
    assert "Z4\t⿱山水" in capsys.readouterr().out


def test_repo_registry_is_valid():
    reg = Z.load(hanzi_root() / Z.DIR)
    assert Z.validate(reg) == []
    assert reg.rows[0].ids == "⿰玉旦"


def test_rerun_with_renumbered_han_ids_keeps_zid(tmp_path):
    """字表 id 按行序编号，换版会重排：重跑后 zid 不变，han 对照换成新版的号。"""
    reg = Z.Registry([], {}, {})
    Z.import_zibiao(reg, _docs(), src="zibiao:x", by="t", at="2026-12-14")
    before = {r.zid: r.ids for r in reg.rows}
    docs = _docs()
    for d in docs:
        d["id"] = "han-9" + d["id"][5:]
    st = Z.import_zibiao(reg, docs, src="zibiao:y", by="t", at="2026-12-15")
    assert st["new"] == 0 and {r.zid: r.ids for r in reg.rows} == before
    assert all(c.startswith("han-9") for _, c, _ in reg.xref["han"]) and {s for *_, s in reg.xref["han"]} == {"zibiao:y"}
