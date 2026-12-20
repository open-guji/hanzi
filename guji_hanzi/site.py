# -*- coding: utf-8 -*-
"""字典网站的静态分片：从某一版库导出，网站只读这些文件（设计见 `doc/字典网站-数据存放-2026-12-11.md`）。

    from guji_hanzi.site import export
    st = export(db, out_dir, release="2026.12.2")
    # out_dir/index.<sha>.json  out_dir/c/<高位>.<sha>.json  out_dir/p/…  out_dir/k/…  out_dir/pointer.json

- **按内容命名**：每个文件名带自己内容的 sha256 前 12 位。两版之间没变的分片，文件名不变，CDN 一直命中；
  发新版只传变了的文件。网站只要知道当前 `index` 的文件名（`pointer.json`，短缓存）。
- 字记录分片：码位 `cp >> 8` 一片（256 码位），只收库里有的字。未编码形（`forms`）挂在它的正字名下。
- 倒排：部件 → 直接含它的字（`p/`，按部件码位高位分片）；输入码首字母 → `{码: [字…]}`（`k/`）。
- 同一库、同一参数 ⇒ 逐字节相同的输出（键排序、紧凑写法、无时间戳）。
- 只用标准库；`db` 要带部件库（`HanziDB.open(parts=True)`）。旧版没有 `charsrc` 表时，字记录里就没有编号与输入码。
- 未收字（zid，登记册 `config/zid/`）：整册一个文件 `z/all`（七千多条，gzip 后一两百 KB，网站浏览、查询都用它）；
  最近字的记录里 `zn` 列出 `near` 是本字、现在能用的 zid。私用码一律不当字头（不进 `c/` 与输入码倒排），
  外来私用码（字表带来的第 15 平面码等）只进别名表 `x/pua`。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3

from collections import defaultdict
from pathlib import Path

#: 分片文件格式的代号；网站按它认读法，改了字段要加一。12-20 加的 `ag`、`pr`、`d/`、`glyph`、`srcnames`、`agey`
#: 都是只增不改，老网站读新数据照常，所以没有加一。
FORMAT = 1

#: Unicode 各版本发布的年份（字详情的「某年加入」用）。来源：团队成员的字典前端 dict3 的 `age_year`，核过 Unicode 官方发布年份。
UNICODE_YEAR = {"1.1": 1993, "2.0": 1996, "2.1": 1998, "3.0": 1999, "3.1": 2001, "3.2": 2002, "4.0": 2003, "4.1": 2005,
                "5.0": 2006, "5.1": 2008, "5.2": 2009, "6.0": 2010, "6.1": 2012, "6.2": 2012, "6.3": 2013, "7.0": 2014,
                "8.0": 2015, "9.0": 2016, "10.0": 2017, "11.0": 2018, "12.0": 2019, "12.1": 2019, "13.0": 2020,
                "14.0": 2021, "15.0": 2022, "15.1": 2023, "16.0": 2024, "17.0": 2025, "18.0": 2026}
#: 来源前缀名称表（人定小表，每行写谁定、哪天、为什么）。
IRGSRC_NAMES = Path("config") / "dicts" / "irgsrc.names.tsv"
#: 部件粒度表：拆到这些字就停（见文件头的出处说明）。
LEAFATOMS = Path("config") / "dicts" / "leafatoms.txt"
#: 笔画：拆到全是这些的字当部件原子，不再往下拆（同团队成员字典前端 dict.js 的 STROKES）。
STROKES = frozenset("一丨丿丶乀乛𠃍𠃌㇇乙㇈𠄎亅㇁乚𠃊㇄𠄌𠃑㇉𠃋𡿨㇂") | {chr(c) for c in range(0x31C0, 0x31F0)}


def _dump(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _put(out: Path, sub: str, stem: str, obj) -> tuple[str, int]:
    data = _dump(obj)
    name = f"{sub}/{stem}.{hashlib.sha256(data).hexdigest()[:12]}.json" if sub else \
        f"{stem}.{hashlib.sha256(data).hexdigest()[:12]}.json"
    p = out / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return name, len(data)


def _rows(con: sqlite3.Connection, sql: str) -> list[tuple]:
    try:
        return con.execute(sql).fetchall()
    except sqlite3.OperationalError:            # 旧版部件库没有这张表
        return []


def _foreign(ch: str) -> bool:
    """私用区码位（基本平面、第 15、16 平面）：不当字头。"""
    o = ord(ch)
    return 0xE000 <= o <= 0xF8FF or 0xF0000 <= o <= 0xFFFFD or 0x100000 <= o <= 0x10FFFD


def _zid(root):
    """zid 登记册；`root` 是登记册目录（仓里的 `config/zid/`），`None` 或没有登记册时为 `None`。"""
    if root is None or not (Path(root) / "zid.tsv").exists():
        return None
    from . import zid as Z
    return Z.load(root)


def basic_base(reg) -> int | None:
    """basic 字体的码位基址：`font/open-hanzi-basic.tsv` 里 zid → 码位是 `基址 + zid − 1` 的线性排法才给，否则 None。"""
    from . import zid as Z
    rows = reg.fonts.get(Z.BASIC_FONT) or []
    bases = {int(pua[2:], 16) - z + 1 for z, pua in rows}
    return bases.pop() if len(bases) == 1 else None


def zid_rows(reg) -> list[list]:
    """登记册 → `[[zid, ids, near, 状态, 去向, 字形, ["scheme:code"…], by, at, note], …]`，按 zid 排。"""
    xr: dict[int, list[str]] = defaultdict(list)
    for scheme in sorted(reg.xref):
        for z, code, _src in reg.xref[scheme]:
            xr[z].append(f"{scheme}:{code}")
    return [[r.zid, r.ids, r.near, r.status, r.replaced_by, r.glyph, xr.get(r.zid, []), r.by, r.at, r.note]
            for r in sorted(reg.rows, key=lambda r: r.zid)]


def records(db, zid_root=None) -> dict[str, dict]:
    """全库 → `{字: 记录}`。记录字段（短名，省流量）：

    `b` 区、`rs` 部首部外（kRSUnicode）、`s` 总笔画、`kx` 康熙位置、`ids` `[[IDS, 地区], …]`、
    `src` `{地区: [源编号…]}`、`wb`／`cj` 五笔／仓颉、`ws` IRG 工作集流水号（`WS2024-02701`）、`gb` 国标区位（`G0-5027`）、
    `r` `{对方: [[关系, 方向, [来源…]], …]}`（方向 `>`＝本字是正字、`<`＝对方是正字、空＝无向）、
    `f` `[[IDS 键, 来源, 出处], …]`（归到本字名下的未编码形）、`n` `[[对方, 来源, 类, 分], …]`（形近）、
    `zn` `[zid…]`（未收字登记册里 `near` 是本字、状态还能用的）、
    `pr` 台湾提案本编号（Unihan 没有的那些，`T9-772A`）、`ag` Unicode 版本（`3.1`）。

    `zid_root`：登记册目录（`config/zid/`）；`None` 时不出 `zn`。私用码不出记录。"""
    db._parts()
    con = db.con
    rec: dict[str, dict] = defaultdict(dict)
    for ch, _cp, block, rs, strokes, kangxi, _d in _rows(con, "SELECT * FROM parts.chars"):
        r = rec[ch]
        r["b"] = block
        if rs:
            r["rs"] = rs
        if strokes:
            r["s"] = strokes
        if kangxi:
            r["kx"] = kangxi
    for ch, _src, seq, regions in _rows(con, "SELECT * FROM parts.ids ORDER BY ch, seq"):
        rec[ch].setdefault("ids", []).append([seq, regions] if regions else [seq])
    for ch, kind, val, _src in _rows(con, "SELECT * FROM parts.charsrc ORDER BY ch, kind, val"):
        if kind.startswith("irg:"):
            rec[ch].setdefault("src", {}).setdefault(kind[4:], []).append(val)
        elif kind in ("wubi", "cangjie"):
            rec[ch].setdefault("wb" if kind == "wubi" else "cj", []).append(val)
        elif kind in ("irgws", "gb"):
            rec[ch].setdefault("ws" if kind == "irgws" else "gb", []).append(val)
        elif kind == "prop":
            rec[ch].setdefault("pr", []).append(val)
        elif kind == "age":
            rec[ch]["ag"] = val
    rel: dict[str, dict[str, dict[tuple[str, str], set[str]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    for a, b, r, directed, src, *_ in con.execute("SELECT a, b, rel, directed, src FROM edges"):
        if a == b:
            continue
        rel[a][b][(r, ">" if directed else "")].add(src)
        rel[b][a][(r, "<" if directed else "")].add(src)
    for ch, others in rel.items():
        rec[ch]["r"] = {o: [[r, d, sorted(s)] for (r, d), s in sorted(v.items())] for o, v in sorted(others.items())}
    for key, regular, src, ref in con.execute("SELECT key, regular, src, ref FROM forms WHERE regular != ''"
                                              " ORDER BY regular, key, src"):
        rec[regular].setdefault("f", []).append([key, src, ref])
    for a, b, src, kind, score, *_ in con.execute("SELECT a, b, src, kind, score FROM near ORDER BY a, b, src"):
        rec[a].setdefault("n", []).append([b, src, kind, round(score or 0, 4)])
        rec[b].setdefault("n", []).append([a, src, kind, round(score or 0, 4)])
    reg = _zid(zid_root)
    for row in sorted(reg.rows, key=lambda r: r.zid) if reg else ():
        if row.near and row.status in ("draft", "assigned") and row.near in rec:
            rec[row.near].setdefault("zn", []).append(row.zid)
    return {c: r for c, r in rec.items() if len(c) == 1 and not _foreign(c)}


def aliases(db, reg=None) -> dict[str, list]:
    """外来私用码 → `[[来源, IDS, 正字], …]`。字形来自未收字形（`forms`，有正字）和字表私用字自带的 IDS
    （`ids` 里这个码的行，正字给空串）；两样都没有、只在 `charsrc` 里出现的码给 `[[来源, "", ""]]`。"""
    db._parts()
    out: dict[str, list] = defaultdict(list)
    for key, regular, src, ref in db.con.execute("SELECT key, regular, src, ref FROM forms ORDER BY key, regular, src"):
        for one in (ref or "").split(";"):
            if one.startswith("U+"):
                try:
                    ch = chr(int(one[2:], 16))
                except ValueError:
                    continue
                if _foreign(ch):
                    out[ch].append([src, key, regular])
    for ch, src, seq, _regions in _rows(db.con, "SELECT * FROM parts.ids ORDER BY ch, seq"):
        if len(ch) == 1 and _foreign(ch) and not any(x[0] == src and x[1] == seq for x in out[ch]):
            out[ch].append([src, seq, ""])         # 已作未收字形挂在正字下的同一写法不再重复
    for ch, _kind, _val, src in _rows(db.con, "SELECT * FROM parts.charsrc ORDER BY ch, kind, val"):
        if len(ch) == 1 and _foreign(ch) and ch not in out:
            out[ch].append([src, "", ""])
    if reg is not None:                            # 字表私用码 → zid：来源写字表版本，字形用登记册的 IDS，正字用最近字
        by = {r.zid: r for r in reg.rows}
        for z, code, src in reg.xref.get("zbpua", []):
            r = by.get(z)
            if r is None or not code.startswith("U+"):
                continue
            out[chr(int(code[2:], 16))].append([src, r.ids, r.near])
    return {c: sorted(map(list, {tuple(x) for x in v})) for c, v in sorted(out.items())}


def irgsrc_names(root=None) -> dict[str, list[str]]:
    """`config/dicts/irgsrc.names.tsv` → `{前缀: [名称, 地区, 类别]}`；没有这张表时给空。"""
    from . import hanzi_root
    p = Path(root or hanzi_root()) / IRGSRC_NAMES
    if not p.exists():
        return {}
    out: dict[str, list[str]] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        c = line.split("\t")
        out[c[0]] = [c[1], c[2], c[3]]
    return out


def book_lists(rec: dict[str, dict], names) -> dict[str, str]:
    """按「提案本」与 IRG 工作集轮次列字：`{G0: "一丁七…", T1: …, WS2024: …}`，每个值是按码位排好的字连成的串。
    提案本取 `names`（来源名称表）里有的前缀：G 系看 `gb`，T 系看 Unihan 的 T 源 `src.T` 与字表的 `pr`；轮次看 `ws`。"""
    acc: dict[str, set[str]] = defaultdict(set)
    for ch, r in rec.items():
        for code in r.get("gb", ()):
            acc[code.split("-")[0]].add(ch)
        for code in (r.get("src") or {}).get("T", ()):
            acc[code.split("-")[0]].add(ch)
        for code in r.get("pr", ()):
            acc[code.split("-")[0]].add(ch)
        for code in r.get("ws", ()):
            acc[code.split("-")[0]].add(ch)
    keep = set(names) | {k for k in acc if k.startswith("WS")}
    return {k: "".join(sorted(v, key=ord)) for k, v in sorted(acc.items()) if k in keep}


def leaf_atoms(root=None) -> frozenset[str]:
    """`config/dicts/leafatoms.txt`：不带 `#` 的行里每个字符是一个粒度停点。没有这张表时是空集（只在笔画与无 IDS 处停）。"""
    from . import hanzi_root
    p = Path(root or hanzi_root()) / LEAFATOMS
    if not p.exists():
        return frozenset()
    return frozenset(c for line in p.read_text(encoding="utf-8").splitlines() if not line.startswith("#")
                     for c in line.strip())


def leaf_rows(db, reg=None, atoms_set=frozenset()) -> list[str]:
    """拆分树检索用的叶子表：`["字\t原子…", …]`，只列有结构的字；没有结构的字、拆到底仍是笔画的字，原子就是它自己，不列。
    粒度表里的字本身就是一个原子，但有结构的另写一行 `字\t\t一层部件`（第二列空＝原子是它自己），这样「亻木」也能找到「休」。

    原子＝没有 IDS 的字、IDS 里全是笔画的字、粒度表（`config/dicts/leafatoms.txt`）里的字；复合部件一路拆到原子，
    **按个数保留**（⿱白⿰氺白 → 白氺白）。
    一字多种写法取第一种（无地区标记的优先）。未收字（zid）也列，键写 `Z<zid>`，用登记册里的 IDS。
    同一库、同一登记册 ⇒ 逐字节相同。"""
    from .ids import leaves_all
    seqs: dict[str, str] = {}
    for ch, seq, regions in _rows(db.con, "SELECT ch, seq, regions FROM parts.ids WHERE src = 'yibai:lv1' ORDER BY ch, seq"):
        if len(ch) == 1 and (ch not in seqs or (regions == "" and seqs[ch][1] != "")):
            seqs[ch] = (seq, regions)
    memo: dict[str, tuple[str, ...]] = {}

    def atoms(c: str, depth: int = 0) -> tuple[str, ...]:
        if c in memo:
            return memo[c]
        got = seqs.get(c)
        if got is None or depth > 12 or c in atoms_set:
            return (c,)
        parts = leaves_all(got[0])
        if not parts or all(p in STROKES for p in parts) or parts == [c]:
            res: tuple[str, ...] = (c,)
        else:
            res = tuple(a for p in parts for a in atoms(p, depth + 1))
        memo[c] = res
        return res

    rows = []
    for ch in sorted(seqs):
        if _foreign(ch):
            continue
        a = atoms(ch)
        if a != (ch,):
            rows.append(f"{ch}\t{''.join(a)}")
        elif ch in atoms_set:                       # 粒度表里的字本身是一个部件，但也能按它的一层部件查到（休＝亻木）
            parts = leaves_all(seqs[ch][0])
            if parts and parts != [ch] and not all(p in STROKES for p in parts):
                rows.append(f"{ch}\t\t{''.join(a2 for p in parts for a2 in atoms(p, 1))}")
    if reg is not None:
        for r in sorted(reg.rows, key=lambda r: r.zid):
            if r.status in ("draft", "assigned") and r.ids and r.ids != "?":
                parts = leaves_all(r.ids)
                if parts:
                    rows.append(f"Z{r.zid}\t{''.join(a for p in parts for a in atoms(p))}")
    return rows


def export(db, out: Path, *, release: str = "", clean: bool = True, zid_root=None, font=None,
           glyph_index: str = "", repo_root=None) -> dict:
    """导出到 `out/`，返回索引（也写成 `index.<sha>.json`，`pointer.json` 指向它）。

    `zid_root` 登记册目录（`config/zid/`）；缺省不出未收字（测试与旧版用）。
    `font` basic 字体的 woff2 文件，拷成 `f/open-hanzi-basic.<sha12>.woff2`，索引里 `font` 记路径。
    `glyph_index` 字形包的清单文件名（`g/index.<sha>.json`，由 `glyphs.pack` 另外导出、另外上传），索引里 `glyph` 记它。"""
    out = Path(out)
    if clean and out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    reg = _zid(zid_root)
    rec = records(db, zid_root)

    shards: dict[int, dict[str, dict]] = defaultdict(dict)
    for ch, r in rec.items():
        shards[ord(ch) >> 8][ch] = r
    files: dict[str, str] = {}
    sizes: dict[str, int] = {}
    for hi in sorted(shards):
        name, n = _put(out, "c", f"{hi:x}", shards[hi])
        files[f"c:{hi:x}"], sizes[name] = name, n

    parts: dict[int, dict[str, list[str]]] = defaultdict(dict)
    for ch, part in _rows(db.con, "SELECT DISTINCT ch, part FROM parts.comps ORDER BY part, ch"):
        if part and len(part) == 1:
            parts[ord(part) >> 8].setdefault(part, []).append(ch)
    for hi in sorted(parts):
        name, n = _put(out, "p", f"{hi:x}", parts[hi])
        files[f"p:{hi:x}"], sizes[name] = name, n

    codes: dict[tuple[str, str], dict[str, list[str]]] = defaultdict(dict)
    for ch, r in sorted(rec.items()):
        for kind in ("wb", "cj"):
            for code in r.get(kind, ()):
                codes[(kind, code[0])].setdefault(code, []).append(ch)
    for (kind, first) in sorted(codes):
        name, n = _put(out, "k", f"{kind}-{first}", codes[(kind, first)])
        files[f"k:{kind}-{first}"], sizes[name] = name, n

    al = aliases(db, reg)
    if al:
        name, n = _put(out, "x", "pua", al)
        files["x:pua"], sizes[name] = name, n
    if reg and reg.rows:
        name, n = _put(out, "z", "all", zid_rows(reg))
        files["z:all"], sizes[name] = name, n

    font_name = ""
    if font and Path(font).is_file():
        data = Path(font).read_bytes()
        font_name = f"f/open-hanzi-basic.{hashlib.sha256(data).hexdigest()[:12]}.woff2"
        (out / "f").mkdir(exist_ok=True)
        (out / font_name).write_bytes(data)
        sizes[font_name] = len(data)

    lr = leaf_rows(db, reg, leaf_atoms(repo_root))
    if lr:
        name, n = _put(out, "d", "leaf", lr)
        files["d:leaf"], sizes[name] = name, n

    names = irgsrc_names(repo_root)
    lists = book_lists(rec, names)
    for k, v in lists.items():
        name, n = _put(out, "s", k, v)
        files[f"s:{k}"], sizes[name] = name, n

    blocks: dict[str, int] = defaultdict(int)
    for ch, r in rec.items():
        if r.get("b"):
            blocks[r["b"]] += 1
    srcs = [list(r) for r in db.con.execute("SELECT src, name, url, license, tier FROM sources ORDER BY src")]
    index = {"format": FORMAT, "version": db.version, "release": release, "files": files,
             "blocks": dict(sorted(blocks.items())), "sources": srcs,
             "chars": len(rec), "bytes": sum(sizes.values())}
    if font_name:
        index["font"] = font_name
    if glyph_index:
        index["glyph"] = glyph_index
    if names:
        index["srcnames"] = names
    if lists:
        index["books"] = {k: len(v) for k, v in lists.items()}
    index["agey"] = UNICODE_YEAR
    if reg and (base := basic_base(reg)) is not None:
        index["basic"] = {"base": base}
    if reg and reg.rows:
        zs: dict[str, int] = defaultdict(int)
        for r in reg.rows:
            zs[r.status] += 1
        index["zid"] = dict(sorted(zs.items()))
    name, _ = _put(out, "", "index", index)
    (out / "pointer.json").write_bytes(_dump({"format": FORMAT, "index": name, "version": db.version,
                                              "release": release}))
    return {**index, "index": name, "files_n": len(files) + 1}


def changed_files(old: Path, new: Path) -> list[str]:
    """两次导出之间要上传的文件（新的里有、旧的里没有的；按内容命名，所以同名即同内容）。"""
    have = {p.relative_to(old).as_posix() for p in Path(old).rglob("*") if p.is_file()} if Path(old).exists() else set()
    return sorted(p.relative_to(new).as_posix() for p in Path(new).rglob("*")
                  if p.is_file() and (p.relative_to(new).as_posix() not in have or p.name == "pointer.json"))


__all__ = ["FORMAT", "records", "aliases", "zid_rows", "basic_base", "export", "changed_files", "irgsrc_names",
           "leaf_rows", "leaf_atoms", "book_lists", "UNICODE_YEAR"]
