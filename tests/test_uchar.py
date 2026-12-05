# -*- coding: utf-8 -*-
"""未收字登记册（`guji_hanzi.uchar`）。不联网：折叠表、已收字索引都用自造的小表。"""
from __future__ import annotations

import pytest

from guji_hanzi import hanzi_root, uchar as U
from guji_hanzi.__main__ import main

SHA = "ab" * 32
FOLD = {"⻌": "辵", "⺡": "氵"}
INDEX = {"⿰木目": ["相"], "⿺辵回": ["迴"]}


def _add(rows, zone="draft", ids="⿰木孚", **kw):
    kw = {"first_seen": "sk:j001:12", "exemplar": SHA, "by": "测试", "at": "2026-11-30", "fold": FOLD, **kw}
    if zone == "formal":
        kw.setdefault("index", INDEX)
    return U.add(rows, zone, ids=ids, **kw)


def test_committed_registry_is_valid():
    rows = U.load()
    assert U.validate(rows) == []
    assert (hanzi_root() / U.REGISTRY).read_text(encoding="utf-8").splitlines()[0].split("\t") == list(U.COLS)


def test_zones_and_private_use():
    assert U.ZONES == {"formal": (0x100000, 0x10BFFF), "draft": (0x10C000, 0x10FFFD)}
    assert U.zone_of(0x100000) == "formal" and U.zone_of(0x10BFFF) == "formal"
    assert U.zone_of(0x10C000) == "draft" and U.zone_of(0x10FFFD) == "draft"
    assert U.zone_of(0xF0000) is None and U.zone_of(0x10FFFE) is None
    assert U.is_private("") and U.is_private("\U000F1234") and U.is_private("\U00100000")
    assert not U.is_ours("") and not U.is_ours("\U000F1234") and U.is_ours("\U0010C000")
    assert not U.is_private("字") and U.code(0x10C000) == "U+10C000" and U.code(0x5B57) == "U+5B57"


def test_ids_well_formed_and_normalized():
    assert U.ids_problem("⿰木孚") == "" and U.ids_problem("⿱艹⿰木孚") == "" and U.ids_problem("⿲彳木亍") == ""
    assert U.ids_problem("⿰木\U00100000") == ""                  # 部件可以是本标准的码
    assert "操作数不够" in U.ids_problem("⿰木")
    assert "多余" in U.ids_problem("⿰木孚子")
    assert "外来私用码" in U.ids_problem("⿰木")
    assert U.ids_problem("木") and U.ids_problem("") and U.ids_problem("⿰木 a")
    assert U.normalize(" ⿺⻌回 ", FOLD) == "⿺辵回"
    assert U.normalize("⿰木孚") == "⿰木孚"


def test_add_assigns_sequential_codes_per_zone_and_roundtrips(tmp_path):
    rows: list[U.Row] = []
    a = _add(rows)
    b = _add(rows, ids="?", note="上艹下不清")
    c = _add(rows, "formal", ids="⿰氵⿱艹木", near="渫")
    assert (a.pua, a.status) == ("U+10C000", "draft")
    assert (b.pua, b.ids) == ("U+10C001", "?")
    assert (c.pua, c.status, c.near) == ("U+100000", "assigned", "渫")
    assert U.validate(rows, FOLD) == []
    p = U.dump(rows, tmp_path / "uchar.tsv")
    assert [r.pua for r in U.load(p)] == ["U+100000", "U+10C000", "U+10C001"]     # 按码位排
    assert U.load(p) == sorted(rows, key=lambda r: r.cp)
    assert p.read_bytes().count(b"\r") == 0


def test_dedup_blocks_existing_unicode_and_registry_forms():
    rows: list[U.Row] = []
    _add(rows)
    with pytest.raises(U.Duplicate, match="登记册里已有：U\\+10C000"):
        _add(rows)                                              # 草稿区也查登记册里同形的
    with pytest.raises(U.Duplicate, match="已有码位：迴"):
        _add(rows, "formal", ids="⿺⻌回")                       # 折叠后与已收字同形
    with pytest.raises(ValueError, match="必须查已收字"):
        U.add(rows, "formal", ids="⿰木某", first_seen="a:b:1", exemplar=SHA, by="x")
    _add(rows, ids="⿺⻌回")                                     # 草稿区不强求查已收字
    assert len(rows) == 2
    hit = U.find("⿰木目", rows, INDEX, FOLD)
    assert hit["unicode"] == ["相"] and hit["registry"] == []
    assert U.find("⿰木孚", rows)["unicode"] is None            # 没给索引＝没查，不是没有


def test_promote_issues_formal_code_and_keeps_draft_trace():
    rows: list[U.Row] = []
    d = _add(rows, ids="?", note="左木右不清", xref="dzg:F0123")
    with pytest.raises(ValueError, match="先把 IDS 定下来"):
        U.promote(rows, d.pua, by="审定人", index=INDEX, fold=FOLD)
    new = U.promote(rows, d.pua, by="审定人", index=INDEX, fold=FOLD, ids="⿰木孚", near="桴", at="2026-12-01")
    old = next(r for r in rows if r.pua == d.pua)
    assert (old.status, old.replaced_by) == ("promoted", "U+100000")
    assert (new.pua, new.status, new.ids, new.near, new.xref) == ("U+100000", "assigned", "⿰木孚", "桴", "dzg:F0123")
    assert new.first_seen == d.first_seen and "U+10C000" in new.note
    assert U.validate(rows, FOLD) == []
    with pytest.raises(ValueError, match="只有草稿能转正"):
        U.promote(rows, d.pua, by="审定人", index=INDEX, fold=FOLD)
    d2 = _add(rows, ids="⿰木目")
    with pytest.raises(U.Duplicate, match="应把 U\\+10C001 标成已取代"):
        U.promote(rows, d2.pua, by="审定人", index=INDEX, fold=FOLD)
    assert next(r for r in rows if r.pua == d2.pua).status == "draft"          # 没成的转正不留痕
    assert U.next_code(rows, "draft") == "U+10C002"             # 转正、取代都不腾码位


def test_validate_catches_broken_registries():
    ok = U.Row("U+100000", "⿰木孚", "桴", "assigned", "", "sk:j1:1", SHA, "", "auto", "人", "2026-11-30", "")

    def bad(*rows):
        return "\n".join(U.validate(list(rows), FOLD))

    assert bad(ok) == ""
    r = lambda **kw: U.Row(**{**U.asdict(ok), **kw})            # noqa: E731
    assert "不连续" in bad(r(pua="U+100001"))
    assert "重复" in bad(ok, ok)
    assert "不在本标准的两个区里" in bad(ok, r(pua="U+F0000"))
    assert "formal 区不能用状态 draft" in bad(r(status="draft"))
    assert "draft 区不能用状态 assigned" in bad(r(pua="U+10C000"))
    assert "没规范化" in bad(r(ids="⿺⻌回"))
    assert "操作数不够" in bad(r(ids="⿰木"))
    assert "最近字" in bad(r(near="")) and "最近字" in bad(r(near="两字"))
    assert "首见出处" in bad(r(first_seen="sk")) and "sha256" in bad(r(exemplar="x"))
    assert "glyph" in bad(r(glyph="font")) and "登记人" in bad(r(by="")) and "YYYY-MM-DD" in bad(r(at="11-30"))
    assert "xref" in bad(r(xref="没有冒号"))
    assert "不该有去向" in bad(r(replaced_by="U+6874"))
    assert "去向要写成" in bad(r(status="superseded", replaced_by="桴"))
    assert "不是私用码" in bad(r(status="superseded", replaced_by="U+E000"))
    assert bad(r(status="superseded", replaced_by="U+31C00")) == ""
    assert "不在登记册里" in bad(r(status="merged", replaced_by="U+100005"))
    two = r(pua="U+100001", ids="⿰木孚")
    assert "是同一个字" in bad(ok, two)
    assert "成环" in bad(r(status="merged", replaced_by="U+100001"), r(pua="U+100001", ids="⿰木某", status="merged",
                                                                     replaced_by="U+100000"))
    draft = r(pua="U+10C000", status="promoted", replaced_by="U+10C001")
    assert "应是正式区的码位" in bad(draft, r(pua="U+10C001", status="draft", ids="⿰木某"))
    assert "要在 note 里描述" in bad(r(pua="U+10C000", status="draft", ids="?"))


def test_text_scan_rewrite_and_plain():
    rows: list[U.Row] = []
    d1 = _add(rows, ids="?", note="某形")
    d2 = _add(rows, ids="⿰木某")
    f = U.promote(rows, d1.pua, by="人", index=INDEX, fold=FOLD, ids="⿰木孚", near="桴")
    i = next(k for k, r in enumerate(rows) if r.pua == d2.pua)
    rows[i] = U.replace(rows[i], status="superseded", replaced_by="U+6874")     # 发现已有码位 桴
    d3 = _add(rows, ids="⿱艹某")
    text = f"甲{d1.char}乙{d2.char}丙{f.char}丁{d3.char}戊己\U0010C0FF"
    s = U.scan(text, rows)
    assert s["foreign"] == {"U+E000": 1} and s["unknown"] == {"U+10C0FF": 1}
    assert s["stale"] == {"U+10C000": 1, "U+10C001": 1}
    assert s["draft"] == {d3.pua: 1} and s["ok"] == {"U+100000": 1}
    new, n = U.rewrite(text, rows)
    assert n == {"U+10C000": 1, "U+10C001": 1}
    assert new == f"甲{f.char}乙桴丙{f.char}丁{d3.char}戊己\U0010C0FF"       # 草稿码、外来码不动
    assert U.rewrite(new, rows) == (new, {})                                       # 改过一遍就稳定
    assert U.plain(f"甲{f.char}乙{d3.char}丙", rows) == "甲桴乙⿱艹某丙"            # 通用版：最近字，没有就 IDS


def test_rewrite_follows_chain_to_the_end():
    rows: list[U.Row] = []
    d = _add(rows, ids="⿰木孚")
    f = U.promote(rows, d.pua, by="人", index=INDEX, fold=FOLD)
    i = next(k for k, r in enumerate(rows) if r.pua == f.pua)
    rows[i] = U.replace(rows[i], status="superseded", replaced_by="U+6874")
    assert U.validate(rows, FOLD) == []
    assert U.rewrite_map(rows) == {d.char: "桴", f.char: "桴"}                      # 草稿→正式→已收字，一步到位


def test_cli_check_scan_rewrite(tmp_path, capsys):
    reg = tmp_path / "uchar.tsv"
    rows: list[U.Row] = []
    d = _add(rows, ids="?", note="某形")
    f = U.promote(rows, d.pua, by="人", index=INDEX, fold=FOLD, ids="⿰木孚")
    U.dump(rows, reg)
    assert main(["uchar", "--registry", str(reg), "check"]) == 0
    assert "正式区 1 个码，草稿区 1 个码" in capsys.readouterr().out
    t = tmp_path / "a.txt"
    t.write_text(f"甲{d.char}乙", encoding="utf-8")
    assert main(["uchar", "--registry", str(reg), "scan", str(t)]) == 0
    assert '"stale": {"U+10C000": 1}' in capsys.readouterr().out
    assert main(["uchar", "--registry", str(reg), "rewrite", str(t)]) == 0
    assert t.read_text(encoding="utf-8") == f"甲{f.char}乙"
    t.write_text("甲乙", encoding="utf-8")
    assert main(["uchar", "--registry", str(reg), "scan", str(t)]) == 1           # 外来私用码：退出码 1
    reg.write_text(reg.read_text(encoding="utf-8").replace("U+10C000", "U+10C005"), encoding="utf-8")
    assert main(["uchar", "--registry", str(reg), "check"]) == 1


# ── 保留避让表与语料护栏（2026-12-05） ─────────────

def test_committed_reserved_table_has_known_foreign_codes():
    res = U.load_reserved()
    for c in ("1007CA", "102FC6", "10ADA1", "10ADB6", "10F9FE", "10FDE4", "10FEAC", "10FFEE", "10FFFD"):
        assert U.is_reserved(int(c, 16), res), c


def test_next_code_skips_reserved_and_validate_accepts_gap():
    res = [U.Reserved(0x100001, 0x100002, "x"), U.Reserved(0x10C002, 0x10C002, "x")]
    rows: list[U.Row] = []
    got = [_add(rows, "formal", ids=i, index=INDEX, reserved=res).pua
           for i in ("⿰氵⿱艹木", "⿰木孚", "⿰木甲")]
    assert got == ["U+100000", "U+100003", "U+100004"]
    d = [_add(rows, ids=i, reserved=res).pua for i in ("⿰木乙", "⿰木丙", "⿰木丁")]
    assert d == ["U+10C000", "U+10C001", "U+10C003"]
    assert U.validate(rows, FOLD, res) == []
    # 一旦保留的码已经发出去，或者多留了空，都要报
    assert any("保留码位" in p for p in U.validate(rows, FOLD, [U.Reserved(0x100003, 0x100003, "x")]))
    rows2 = [r for r in rows if r.pua != "U+100003"]
    assert any("不连续" in p for p in U.validate(rows2, FOLD, res))


def test_corpus_guard_refuses_code_already_in_texts(tmp_path):
    (tmp_path / "a.md").write_text("甲" + chr(0x10C000) * 3 + "乙" + chr(0xE001), encoding="utf-8")
    (tmp_path / "b.bin").write_bytes(b"\xff\xfe")
    used = U.scan_corpus([tmp_path])
    assert used == {"U+10C000": 3}
    rows: list[U.Row] = []
    with pytest.raises(U.UsedInCorpus):
        _add(rows, reserved=[], used=used)
    assert rows == []
    U.reserve("U+10C000", source="wiki", path=tmp_path / "r.tsv")
    res = U.load_reserved(tmp_path / "r.tsv")
    assert _add(rows, reserved=res, used=used).pua == "U+10C001"


def test_cli_add_requires_corpus_and_reserve_scan(tmp_path, capsys):
    reg = tmp_path / "u.tsv"
    reg.write_text("\t".join(U.COLS) + "\n", encoding="utf-8")
    args = ["uchar", "--registry", str(reg), "add", "--zone", "draft", "--ids", "?", "--note", "x",
            "--first-seen", "sk:j1:1", "--exemplar", SHA, "--by", "t", "--at", "2026-12-05"]
    assert main(args) == 2                                   # 没给 --corpus 不发
    corpus = tmp_path / "c"
    corpus.mkdir()
    (corpus / "t.txt").write_text(chr(0x10C000), encoding="utf-8")
    assert main(args + ["--corpus", str(corpus)]) == 3       # 语料里已有，拒发
    assert U.load(reg) == []
    assert main(["uchar", "scan-corpus", str(corpus)]) == 1  # 没登记保留的，列出


def test_cli_scan_corpus_reserve(tmp_path, monkeypatch):
    reg = tmp_path / "u.tsv"
    reg.write_text("\t".join(U.COLS) + "\n", encoding="utf-8")
    res = tmp_path / "reserved.tsv"
    monkeypatch.setattr(U, "load_reserved", lambda p=None, _o=U.load_reserved: _o(res))
    monkeypatch.setattr(U, "reserve", lambda *a, _o=U.reserve, **k: _o(*a, path=res, **k))
    corpus = tmp_path / "c"
    corpus.mkdir()
    (corpus / "t.txt").write_text(chr(0x100005) + chr(0x10C000) * 2, encoding="utf-8")
    assert main(["uchar", "--registry", str(reg), "scan-corpus", str(corpus), "--reserve", "quanzike"]) == 0
    assert [(r.start, r.source) for r in U.load_reserved(res)] == [(0x100005, "quanzike"), (0x10C000, "quanzike")]
