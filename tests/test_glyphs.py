# -*- coding: utf-8 -*-
"""来源字形图包与拆分树叶子表：无损、按字分片、指纹只看内容。不联网，自造小库。"""
from __future__ import annotations

import json
import zipfile

import pytest

from guji_hanzi import HanziDB, glyphs, site

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1000" viewBox="0 0 1000 1000">'
       '<g transform="translate(40.00,52.49) scale(0.92555,-0.92555) translate(-24,-848)">'
       '<path fill="#000" d="{d}"/></g></svg>')
D1 = "M24,598 L250,598 Q338,808 338,802 Q337,799 300,784 Z M72,492 L82,502 Z"
D2 = "M-5,10 L1018,-35 Q1001,-66 984,-79 Z"


def _db(root, extra=()):
    parts = {"chars": [("一", ord("一"), "URO", "1.0", 1, "", ""), ("歷", ord("歷"), "URO", "77.12", 16, "", ""),
                       ("𠀀", 0x20000, "B", "1.3", 4, "", "")],
             "ids": [("歷", "yibai:lv1", "⿸厤止", ""), ("厤", "yibai:lv1", "⿸厂秝", ""), ("秝", "yibai:lv1", "⿰禾禾", ""),
                     ("休", "yibai:lv1", "⿰亻木", ""), ("木", "yibai:lv1", "⿱十八", "")],
             "comps": [],
             "charsrc": [("一", "irg:G", "G0-523B", "unihan:irg"), ("歷", "irg:G", "G1-407A", "unihan:irg"),
                         ("歷", "irg:T", "T1-7125", "unihan:irg"), ("𠀀", "irg:UK", "UK-00001", "unihan:irg"), *extra]}
    root.mkdir(parents=True, exist_ok=True)
    return HanziDB.from_tables(root, {"edges": [], "forms": [], "sources": [], "near": []}, parts)


def test_codec_roundtrip_is_byte_exact():
    t = [("G0-1", SVG.format(d=D1)), ("G1-2", SVG.format(d=D2)), ("X-3", "<svg>not the template</svg>")]
    out = glyphs.decode_shard(glyphs.encode_shard(t))
    assert out == dict(t)
    assert glyphs.parse_svg(t[2][1]) is None                      # 不合模板的原样存


def test_parse_rejects_what_it_cannot_reproduce():
    assert glyphs.parse_svg(SVG.format(d="M1.5,2 Z")) is None      # 小数
    assert glyphs.parse_svg(SVG.format(d="M1,2 C1,2 3,4 5,6 Z")) is None  # 别的命令
    assert glyphs.parse_svg(SVG.format(d=D1).replace("-0.92555", "-0.92556")) is None   # x、y 缩放不一致


def test_deflate_is_browser_decodable_and_smaller():
    raw = glyphs.encode_shard([(f"G0-{i}", SVG.format(d=D1)) for i in range(50)])
    z = glyphs.deflate(raw)
    assert glyphs.inflate(z) == raw and len(z) < len(raw) / 3


def test_pack_groups_by_owner_and_names_by_raw_content(tmp_path):
    db = _db(tmp_path / "db")
    z = tmp_path / "svg.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("hanzi2/part_0001/G0-523B.svg", SVG.format(d=D1))
        f.writestr("hanzi2/part_0001/G1-407A.svg", SVG.format(d=D2))
        f.writestr("hanzi2/part_0002/T1-7125.svg", SVG.format(d=D1))
        f.writestr("hanzi2/part_0002/ORPHAN-1.svg", SVG.format(d=D1))          # 库里没有主人
        f.writestr("__MACOSX/hanzi2/._G0-523B.svg", "junk")
    st = glyphs.pack(z, db, tmp_path / "o", verify=True)
    assert st["svg"] == 4 and st["no_owner"] == 1 and st["raw"] == 0
    idx = json.loads((tmp_path / "o" / st["index"]).read_text(encoding="utf-8"))
    # 一 (U+4E00>>6=0x138)、歷 (U+6B77>>6=0x1ad) 各一片
    assert sorted(idx["files"]) == ["138", "1ad"] and idx["glyphs"] == 3
    shard = glyphs.decode_shard(glyphs.inflate((tmp_path / "o" / idx["files"]["1ad"]).read_bytes()))
    assert sorted(shard) == ["G1-407A", "T1-7125"]
    # 文件名指纹是解压后内容的 sha256 前 12 位
    import hashlib
    raw = glyphs.inflate((tmp_path / "o" / idx["files"]["1ad"]).read_bytes())
    assert idx["files"]["1ad"] == f"g/1ad.{hashlib.sha256(raw).hexdigest()[:12]}.bin"
    # 同样的输入再来一遍，清单逐字节相同
    st2 = glyphs.pack(z, db, tmp_path / "o2")
    assert st2["index"] == st["index"]


def test_pack_refuses_code_with_two_owners(tmp_path):
    db = _db(tmp_path / "db", [("一", "irg:G", "G1-407A", "x")])
    with pytest.raises(ValueError, match="两个字"):
        glyphs.owners(db)


def test_leaf_rows_keep_counts_stop_at_atoms_and_add_second_level(tmp_path):
    db = _db(tmp_path / "db")
    rows = dict(r.split("\t", 1) for r in site.leaf_rows(db, None, frozenset("厂止亻木禾")))
    assert rows["歷"] == "厂禾禾止"                                  # 厤→厂秝→厂禾禾，按个数留
    assert rows["厤"] == "厂禾禾"
    assert "木" not in rows or rows["木"].startswith("\t")
    assert rows["休"] == "\t亻木" or rows["休"] == "亻木"           # 休 本身不是粒度表的字，拆到 亻木
    rows2 = dict(r.split("\t", 1) for r in site.leaf_rows(db, None, frozenset("厂止亻木禾休")))
    assert rows2["休"] == "\t亻木"                                  # 粒度表里的字：第二列空，第三列写一层部件


def test_export_has_glyph_pointer_leaf_file_and_agey(tmp_path):
    db = _db(tmp_path / "db")
    idx = site.export(db, tmp_path / "o", glyph_index="g/index.abc123def456.json", repo_root=tmp_path / "noroot")
    assert idx["glyph"] == "g/index.abc123def456.json" and idx["agey"]["1.1"] == 1993
    assert idx["files"]["d:leaf"].startswith("d/leaf.")
    assert "srcnames" not in idx                                     # 没有名称表就不写


def test_bundle_is_deterministic(tmp_path):
    from guji_hanzi.bundle import bundle
    (tmp_path / "d" / "c").mkdir(parents=True)
    (tmp_path / "d" / "c" / "a.json").write_text("{}", encoding="utf-8")
    (tmp_path / "d" / "pointer.json").write_text("[]", encoding="utf-8")
    a = bundle(tmp_path / "d", tmp_path / "1.tar.gz")
    import os
    os.utime(tmp_path / "d" / "pointer.json", (1, 1))
    b = bundle(tmp_path / "d", tmp_path / "2.tar.gz")
    assert a == b and (tmp_path / "1.tar.gz").read_bytes() == (tmp_path / "2.tar.gz").read_bytes()


def test_book_lists_by_proposal_and_round():
    rec = {"一": {"gb": ["G0-5027", "G1-5027"], "src": {"T": ["T1-4421"]}, "ws": ["WS2015-00013"]},
           "丁": {"pr": ["T9-772A"], "gb": ["G1-3290"]}, "乙": {"src": {"G": ["G0-1"]}}}
    out = site.book_lists(rec, {"G0": [], "G1": [], "T1": [], "T9": []})
    assert out == {"G0": "一", "G1": "一丁", "T1": "一", "T9": "丁", "WS2015": "一"}
