# -*- coding: utf-8 -*-
"""项目组字表（`local:zibiao`，H1）：导入、未收字形、护栏。不联网，自造资料。"""
from __future__ import annotations

import json

from guji_hanzi import HanziDB
from guji_hanzi import importers as I
from guji_hanzi import schema as S
from guji_hanzi.build import ZIBIAO_FILE, build, pending_edges, publish, zibiao_condense
from guji_hanzi.diff import diff_versions
from guji_hanzi.families import SOURCE_FAMILY, confirmed, families, pair_evidence

from test_hanzi_db import FakeR2, _make_cfg, _make_src

PUA1, PUA2 = "\U000f1000", "\U000f1001"          # 未收字（私用区）：PUA1 = ⿰糹𤣥


def _docs():
    return [
        {"ch": "殺", "u": "U+6BBA", "diff": ["煞", PUA1, "殺"], "simp": ["杀"]},        # 自指要丢
        {"ch": PUA1, "u": "U+F1000", "ids": ["⿰糹𤣥"]},
        {"ch": PUA2, "u": "U+F1001", "ids": ["⿱乖一"], "diff": ["乖"]},                # 主字是 PUA：形记在编码字名下
        {"ch": "乾", "u": "U+4E7E", "diff": [PUA2, "干"]},
    ]


def test_rows_edges_and_forms():
    edges, forms, st = I.zibiao_rows(_docs())
    assert sorted(edges) == sorted([
        ("殺", "煞", "variant", 1, "local:zibiao", "", "", ""),
        ("殺", "杀", "simp", 1, "local:zibiao", "", "", ""),
        ("乾", "干", "variant", 1, "local:zibiao", "", "", "")])
    assert sorted(forms) == sorted([("⿰糹𤣥", "殺", "local:zibiao", "U+F1000"),
                                   ("⿱乖一", "乖", "local:zibiao", "U+F1001"),
                                   ("⿱乖一", "乾", "local:zibiao", "U+F1001")])
    assert all(not I.is_pua(c) for r in edges for c in r[:2])        # 未收字不进边表
    assert st["edges"] == 3 and st["forms"] == 3


def test_rows_pua_without_ids_is_skipped():
    edges, forms, st = I.zibiao_rows([{"ch": "乾", "diff": [PUA2]}, {"ch": PUA2, "ids": []}])
    assert not edges and not forms and st["diff_pua_unusable"] == 1


def test_condense_is_deterministic_and_keeps_only_what_the_build_needs(tmp_path):
    d = tmp_path / "j"
    d.mkdir()
    rows = [{"unicode": "U+6BBA", "ch": "殺", "ids": ["x"], "diff": [{"diff_id": "U+715E", "diff_ch": "煞"}],
             "simp": [{"simp_id": "U+6740", "simp_ch": "杀"}], "input_code": {"wubi": ["a"]}},
            {"unicode": "U+4E00", "ch": "一", "ids": ["一"]},                      # 无异体无简体、非 PUA：丢
            {"unicode": "U+F1000", "ch": PUA1, "ids": ["⿰糹𤣥"], "class": ["han"]}]
    (d / "dict_0002.jsonl").write_text(json.dumps(rows[0], ensure_ascii=False) + "\n", encoding="utf-8")
    (d / "dict_0001.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows[1:]) + "\n",
                                       encoding="utf-8")
    st = zibiao_condense(d, tmp_path / "a.jsonl")
    zibiao_condense(d, tmp_path / "b.jsonl")
    assert st == {"rows_in": 3, "rows_out": 2}
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()
    out = [json.loads(x) for x in (tmp_path / "a.jsonl").read_text(encoding="utf-8").splitlines()]
    assert out == [{"ch": "殺", "u": "U+6BBA", "diff": ["煞"], "simp": ["杀"]},
                   {"ch": PUA1, "u": "U+F1000", "ids": ["⿰糹𤣥"]}]


def test_zibiao_is_evidence_only_and_never_counts_toward_confirmation():
    assert "local:zibiao" not in SOURCE_FAMILY
    assert families(["hydzd", "local:zibiao"]) == ("hydzd",)
    assert not confirmed(families(["hydzd", "local:zibiao"]))              # 一家加字表，仍是一家
    assert not confirmed(families(["yitizi", "local:zibiao"]))
    assert confirmed(families(["hydzd", "twedu", "local:zibiao"]))         # 原来就两家的不受影响
    assert S.SOURCES["local:zibiao"]["tier"] == "own" and "local:zibiao" in S.LOCAL_DATA


def test_pair_evidence_records_zibiao_as_non_family_variant(tmp_path):
    p = tmp_path / "edges.tsv"
    p.write_text("歷\t歴\tvariant\t1\tlocal:zibiao\t\t\t\n歷\t歴\tvariant\t1\thydzd\t\t\t\n"
                 "说\t說\tvariant\t1\tlocal:zibiao\t\t\t\n", encoding="utf-8")
    ev = pair_evidence([("歷", "歴"), ("说", "說")], p)
    assert ev[frozenset("歷歴")].fams == ("hydzd",) and "variant?" in ev[frozenset("歷歴")].other
    assert ev[frozenset("说說")].fams == () and "variant?" in ev[frozenset("说說")].other


def _built(tmp_path):
    src, cfg = _make_src(tmp_path), _make_cfg(tmp_path)
    (src / ZIBIAO_FILE).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [
        {"ch": "歷", "u": "U+6B77", "diff": ["歴", PUA1]},
        {"ch": PUA1, "u": "U+F1000", "ids": ["⿰糹𤣥"]},
        {"ch": "说", "u": "U+8BF4", "diff": ["說"]}]), encoding="utf-8")
    repo = cfg.parent
    m = build(src, cfg, tmp_path / "out", builder=5)       # 5 以前字表私用码还当键
    r2 = FakeR2(tmp_path / "r2")
    publish(tmp_path / "out", repo, blob_dir=r2.root)
    return m, repo, HanziDB.open(repo=repo, root=tmp_path / "data", fetch=r2)


def test_build_registers_source_raw_and_rows(tmp_path):
    m, repo, db = _built(tmp_path)
    assert ZIBIAO_FILE in m["raw"] and m["stats"]["local:zibiao"]["edges"] == 2
    assert m["edges_by_src_rel"]["local:zibiao|variant"] == 2
    assert any(r[0] == "local:zibiao" for r in db.con.execute("SELECT * FROM sources").fetchall())
    assert db.con.execute("SELECT regular, ref FROM forms WHERE src='local:zibiao'").fetchall() == [("歷", "U+F1000")]


def test_guardrails_not_in_variants_json_not_human_not_pending(tmp_path):
    m, repo, db = _built(tmp_path)
    ex = db.export_variants_json()
    flat = {t for hi in ex["pairs"].values() for tags in hi.values() for t in tags}
    assert "local:zibiao" not in flat and "local:keben" in flat       # 人定的小表照旧导出
    assert not any("local:zibiao" in v for r in ex["directed"].values() for v in r.values())
    assert all(r[4] != "local:zibiao" for r in pending_edges(repo)["drop"])        # 库里有、小表没有≠「小表已删」
    assert all("local:zibiao" not in tags for _, tags in db.variants_of("歷"))   # 现役口径 variants_of 不读它
    assert all("local:zibiao" not in tags for _, tags in db.variants_of("说"))


def test_diff_does_not_count_zibiao_as_human(tmp_path):
    m1, repo, db = _built(tmp_path)
    (tmp_path / "src" / ZIBIAO_FILE).write_text(
        json.dumps({"ch": "说", "u": "U+8BF4", "diff": ["說", "兌"]}, ensure_ascii=False) + "\n", encoding="utf-8")
    m2 = build(tmp_path / "src", repo / "config", tmp_path / "out2", prev=m1["version"])
    r2 = FakeR2(tmp_path / "r2")
    publish(tmp_path / "out2", repo, blob_dir=r2.root)
    d = diff_versions(m1["version"], m2["version"], repo=repo, fetch=FakeR2(tmp_path / "r2"))
    assert d["human"] == {"added": [], "removed": []}
    assert d["edges"]["by_src_rel"]["local:zibiao|variant"]["added"] == 1


def test_condense_reads_both_key_styles_and_tongjia(tmp_path):
    """2026-12-06 版字表：条目是 {unicode, ch}，另有 tongjia；11-29 版是 {diff_id, diff_ch}。两种都认。"""
    d = tmp_path / "j"
    d.mkdir()
    rows = [{"unicode": "U+6BBA", "ch": "殺", "diff": [{"unicode": "U+715E", "ch": "煞"}],
             "simp": [{"unicode": "U+6740", "ch": "杀"}], "tongjia": [{"unicode": "U+7594", "ch": "疔"}]},
            {"unicode": "U+4E01", "ch": "丁", "diff": [{"diff_id": "U+201A4", "diff_ch": "𠆤"}]},
            {"unicode": "U+3D000", "ch": "\U0003d000", "class": ["Small Seal"]}]       # 小篆：无异体无简体，丢
    (d / "dict_0001.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                                       encoding="utf-8")
    zibiao_condense(d, tmp_path / "a.jsonl")
    out = [json.loads(x) for x in (tmp_path / "a.jsonl").read_text(encoding="utf-8").splitlines()]
    assert out == [{"ch": "丁", "u": "U+4E01", "diff": ["𠆤"]},
                   {"ch": "殺", "u": "U+6BBA", "diff": ["煞"], "simp": ["杀"], "tong": ["疔"]}]


def test_tongjia_becomes_undirected_borrow_edges_never_a_family_link():
    edges, forms, st = I.zibiao_rows([
        {"ch": "上", "tong": ["尚", "常", PUA1]}, {"ch": "尚", "tong": ["上"]},
        {"ch": PUA1, "ids": ["⿰糹𤣥"], "tong": ["上"]}])
    assert sorted(edges) == sorted([("上", "尚", "borrow", 0, "local:zibiao", "", "", ""),
                                    ("上", "常", "borrow", 0, "local:zibiao", "", "", ""),
                                    ("尚", "上", "borrow", 0, "local:zibiao", "", "", "")])
    assert not forms and st["tong_pua_skip"] == 2
    assert S.BORROW not in S.FAMILY_RELS


def test_tongjia_goes_through_build_and_stays_out_of_family(tmp_path):
    src, cfg = _make_src(tmp_path), _make_cfg(tmp_path)
    (src / ZIBIAO_FILE).write_text(json.dumps({"ch": "说", "u": "U+8BF4", "diff": ["說"], "tong": ["悦"]},
                                              ensure_ascii=False) + "\n", encoding="utf-8")
    m = build(src, cfg, tmp_path / "out")
    assert m["edges_by_src_rel"]["local:zibiao|borrow"] == 1
    publish(tmp_path / "out", cfg.parent, blob_dir=FakeR2(tmp_path / "r2").root)
    db = HanziDB.open(repo=cfg.parent, root=tmp_path / "data", fetch=FakeR2(tmp_path / "r2"))
    fam = db.family("说")
    assert "說" in fam and "悦" not in fam
    assert any(e.rel == "borrow" for e in db.edges("说", "悦"))


def test_forms_ref_is_zid_when_map_given():
    _, forms, _ = I.zibiao_rows([{"ch": "歷", "diff": [PUA1]}, {"ch": PUA1, "ids": ["⿰糹𤣥"]}], {"U+F1000": 7})
    assert forms == [("⿰糹𤣥", "歷", "local:zibiao", "Z7")]
    _, forms, _ = I.zibiao_rows([{"ch": "歷", "diff": [PUA1]}, {"ch": PUA1, "ids": ["⿰糹𤣥"]}], {})
    assert forms[0][3] == ""
