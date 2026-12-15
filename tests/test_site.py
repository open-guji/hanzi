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


def test_private_use(tmp_path):
    """私用码不当字头；外来私用码只进别名表 x/pua；未收字登记册整册进 z/all，最近字挂 zn。"""
    from guji_hanzi import HanziDB
    from guji_hanzi import zid as Z
    foreign = chr(0xF102E)
    core = {"edges": [("歷", "歴", "variant", 0, "unihan:kSemanticVariant", "", "", "")],
            "forms": [("⿰⿱上示欠", "款", "local:zibiao", "U+F102E")],
            "sources": [("hydzd", "漢語大字典", "u", "x", "unclear", "")], "near": []}
    parts = {"chars": [("款", ord("款"), "URO", "76.8", 12, "", "")], "ids": [], "comps": [],
             "charsrc": [(foreign, "wubi", "fsqw", "local:zibiao"), (chr(0xF0001), "wubi", "aaaa", "local:zibiao")]}
    root = tmp_path / "db"
    root.mkdir()
    db = HanziDB.from_tables(root, core, parts)
    zd = tmp_path / "zid"
    reg = Z.Registry([Z.Row(1, "⿰玉旦", "款", "draft", "", "none", "CV3", "2026-12-06", "全唐文"),
                      Z.Row(2, "⿰木孚", "款", "withdrawn", "", "none", "Claude", "2026-12-13", "")],
                     {"irgws": [(2, "WS2024-00001", "x")], "gb": [(1, "G2-1234", "x")],
                      "zbpua": [(1, "U+F0005", "zibiao:20261215")]}, {})
    Z.dump(reg, zd)
    idx = site.export(db, tmp_path / "o", zid_root=zd)
    out = tmp_path / "o"
    k = json.loads((out / idx["files"]["c:6b"]).read_text(encoding="utf-8"))["款"]
    assert k["zn"] == [1] and k["f"] == [["⿰⿱上示欠", "local:zibiao", "U+F102E"]]   # 撤销的不挂
    assert not any(key.startswith("c:f") or key.startswith("c:10") for key in idx["files"])  # 私用码不当字头
    assert "k:wb-f" not in idx["files"] and "k:wb-a" not in idx["files"]   # 也不进输入码倒排
    al = json.loads((out / idx["files"]["x:pua"]).read_text(encoding="utf-8"))
    assert al == {chr(0xF0001): [["local:zibiao", "", ""]], foreign: [["local:zibiao", "⿰⿱上示欠", "款"]],
                  chr(0xF0005): [["zibiao:20261215", "⿰玉旦", "款"]]}
    assert json.loads((out / idx["files"]["z:all"]).read_text(encoding="utf-8")) == [
        [1, "⿰玉旦", "款", "draft", "", "none", ["gb:G2-1234", "zbpua:U+F0005"], "CV3", "2026-12-06", "全唐文"],
        [2, "⿰木孚", "款", "withdrawn", "", "none", ["irgws:WS2024-00001"], "Claude", "2026-12-13", ""]]
    assert idx["zid"] == {"draft": 1, "withdrawn": 1}
    assert not any(k.startswith(("u:", "e/")) for k in idx["files"]) and "uchar" not in idx


def test_font_copied_by_content(tmp_path):
    """basic 字体的 woff2 拷成 f/<名>.<sha12>.woff2，索引 font 记路径；不给就没有这个键。"""
    import hashlib
    from guji_hanzi import HanziDB
    root = tmp_path / "db"
    root.mkdir()
    db = HanziDB.from_tables(root, {"edges": [], "forms": [], "sources": [], "near": []},
                             {"chars": [("款", ord("款"), "URO", "76.8", 12, "", "")], "ids": [], "comps": [], "charsrc": []})
    f = tmp_path / "x.woff2"
    f.write_bytes(b"wOF2-fake")
    idx = site.export(db, tmp_path / "o", font=f)
    name = f"f/open-hanzi-basic.{hashlib.sha256(b'wOF2-fake').hexdigest()[:12]}.woff2"
    assert idx["font"] == name and (tmp_path / "o" / name).read_bytes() == b"wOF2-fake"
    assert "font" not in site.export(db, tmp_path / "o2")


def test_basic_base_from_font_table(tmp_path):
    """basic 字体基址从 font 表推出：线性排法才给，进索引 basic.base；换了基址网站不用改。"""
    from guji_hanzi import HanziDB
    from guji_hanzi import zid as Z
    root = tmp_path / "db"
    root.mkdir()
    db = HanziDB.from_tables(root, {"edges": [], "forms": [], "sources": [], "near": []},
                             {"chars": [("款", ord("款"), "URO", "76.8", 12, "", "")], "ids": [], "comps": [], "charsrc": []})
    for base in (0x100000, 0xF0000):
        reg = Z.Registry([Z.Row(1, "⿰玉旦"), Z.Row(2, "⿰木孚")], {}, {Z.BASIC_FONT: [(1, f"U+{base:X}"), (2, f"U+{base + 1:X}")]})
        Z.dump(reg, tmp_path / f"z{base:x}")
        assert site.export(db, tmp_path / f"o{base:x}", zid_root=tmp_path / f"z{base:x}")["basic"] == {"base": base}
    reg = Z.Registry([Z.Row(1, "⿰玉旦"), Z.Row(2, "⿰木孚")], {}, {Z.BASIC_FONT: [(1, "U+100000"), (2, "U+100005")]})
    assert site.basic_base(reg) is None
