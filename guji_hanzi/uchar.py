# -*- coding: utf-8 -*-
"""未收字登记册与本标准私用区码位（规范：guji-format `spec/10-guji-uchar.md`，草案 0.3）。

    from guji_hanzi import uchar
    rows = uchar.load()                                   # config/uchar/uchar.tsv
    uchar.validate(rows)                                  # 登记册自身的规矩，返回问题清单
    uchar.find("⿰木孚", rows, index)                      # 查重：已收字、登记册里同形的
    row = uchar.add(rows, "draft", ids="⿰木孚", ...)      # 发一个草稿码
    new = uchar.promote(rows, row.pua, by="某人")          # 草稿转正：另发正式码，草稿码留痕
    uchar.rewrite("…文本…", rows)                         # 把已转正、已取代、已合并的码统一换成去向
    uchar.scan("…文本…", rows)                            # 文本里的私用码逐个归类

几条定死的规矩（Sheldon 2026-11-30 定）：
- **码位就是未收字的身份**，登记册以码位为主键，不另设编号；
- 第 16 平面分两个区：正式区 U+100000–U+10BFFF、草稿区 U+10C000–U+10FFFD，各区从头顺序发、永不复用；
- 草稿字审定后**另发正式码**，草稿码标「已转正」并指过去；文本里的草稿码转正时统一更新；
- 登记册只收汉字。篆隶等古文字形和符号跟着册走，不进这张表。

登记册只增不删：行不删、`pua` 不改。只用标准库。
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from .ids import IDC
from .root import hanzi_root

#: 两个区（闭区间）。
FORMAL = (0x100000, 0x10BFFF)
DRAFT = (0x10C000, 0x10FFFD)
ZONES = {"formal": FORMAL, "draft": DRAFT}

#: 状态 → 能用在哪个区。
STATUSES: dict[str, tuple[str, ...]] = {
    "draft": ("draft",),                 # 草稿：还不确定
    "promoted": ("draft",),              # 已转正：另发了正式码
    "assigned": ("formal",),             # 已分配：查重通过、审定是未收字
    "superseded": ("formal", "draft"),   # 已取代：Unicode 收了，或发现本来就有码位
    "merged": ("formal", "draft"),       # 已合并：和登记册里另一个码位是同一个字
    "withdrawn": ("formal", "draft"),    # 已撤销：审定有误
}
#: 文本里还能新写的状态。
WRITABLE = frozenset({"draft", "assigned"})
#: 这些状态必须写去向。
NEED_TARGET = frozenset({"promoted", "superseded", "merged"})
GLYPHS = ("auto", "hand", "none")

REGISTRY = Path("config") / "uchar" / "uchar.tsv"
RESERVED = Path("config") / "uchar" / "reserved.tsv"
#: 发码前扫语料时认的文本后缀。
CORPUS_EXTS = (".md", ".json", ".jsonl", ".txt", ".tsv", ".csv", ".yaml", ".yml")

_CODE = re.compile(r"^U\+[0-9A-F]{4,6}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_XREF = re.compile(r"^[A-Za-z0-9_.-]+:[^;\s]+$")

# 表意文字描述字符各要几个操作数
_ARITY = {**{chr(c): 2 for c in range(0x2FF0, 0x3000)}, "⿲": 3, "⿳": 3, "⿾": 1, "⿿": 1,
          "㇯": 2}
assert set(_ARITY) == set(IDC)


@dataclass(frozen=True)
class Row:
    """登记册的一行。列序就是表的列序。"""
    pua: str                 # U+10xxxx，主键
    ids: str = ""            # 规范化的 IDS；草稿码认不出结构的写 ?
    near: str = ""           # 最近字（一个已收字）
    status: str = "draft"
    replaced_by: str = ""    # 去向：一个码位
    first_seen: str = ""     # <书 id>:<章>:<字格永久编号 u>
    exemplar: str = ""       # 代表刻例图的 sha256
    xref: str = ""           # 别家的编号，分号分隔的 来源:编号
    glyph: str = "none"
    by: str = ""
    at: str = ""
    note: str = ""

    @property
    def cp(self) -> int:
        return int(self.pua[2:], 16)

    @property
    def char(self) -> str:
        return chr(self.cp)

    @property
    def zone(self) -> str | None:
        return zone_of(self.cp)


COLS = tuple(f.name for f in fields(Row))


# ── 码位 ─────────────────────────────────────────

def code(cp: int) -> str:
    return f"U+{cp:06X}" if cp > 0xFFFF else f"U+{cp:04X}"


def zone_of(cp: int) -> str | None:
    for name, (lo, hi) in ZONES.items():
        if lo <= cp <= hi:
            return name
    return None


def is_private(c: str) -> bool:
    """任何私用区码位：基本平面 U+E000–F8FF、第 15 平面、第 16 平面。"""
    o = ord(c)
    return 0xE000 <= o <= 0xF8FF or 0xF0000 <= o <= 0xFFFFD or 0x100000 <= o <= 0x10FFFD


def is_ours(c: str) -> bool:
    """落在本标准两个区里的码位（不管登没登记）。"""
    return zone_of(ord(c)) is not None


# ── IDS ──────────────────────────────────────────

def ids_problem(ids: str) -> str:
    """IDS 写得对不对：前缀式、每个描述字符的操作数够数、没有多余的尾巴。对＝空串。

    操作数可以是任何单个字符（汉字、部首、笔画、本标准私用码），但不许空白、ASCII、外来私用码。"""
    if not ids:
        return "空"

    def walk(i: int) -> int:
        if i >= len(ids):
            raise ValueError("操作数不够")
        c = ids[i]
        if c in _ARITY:
            i += 1
            for _ in range(_ARITY[c]):
                i = walk(i)
            return i
        if c.isspace() or c.isascii():
            raise ValueError(f"第 {i + 1} 个字符 {c!r} 不能当部件")
        if is_private(c) and not is_ours(c):
            raise ValueError(f"第 {i + 1} 个字符是外来私用码 {code(ord(c))}")
        return i + 1

    try:
        end = walk(0)
    except ValueError as e:
        return str(e)
    if end != len(ids):
        return f"第 {end + 1} 个字符起是多余的"
    if len(ids) == 1:
        return "只有一个字符，不是组字式"
    return ""


def normalize(ids: str, fold: dict[str, str] | None = None) -> str:
    """规范化：去空白，部件按折叠表写成代表形。**不做 Unicode 正规化**（那会把兼容表意字换掉）。"""
    fold = fold or {}
    return "".join(fold.get(c, c) for c in ids if not c.isspace())


def load_fold(repo: Path | None = None, fetch: Callable[[str], bytes] | None = None) -> dict[str, str]:
    """部件折叠表（部件檢索 vt，853 条）：当前版清单的原始资料之一，按 sha 取（公开域名），本机缓存。"""
    from .pack import get_blob, read_manifest
    m = read_manifest(repo=Path(repo) if repo else hanzi_root())
    f = m["raw"]["charcomp-vt.json"]
    data = json.loads(get_blob(f["sha256"], fetch=fetch, label="charcomp-vt.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if v and v != k}


def unicode_index(db, fold: dict[str, str] | None = None) -> dict[str, list[str]]:
    """`{规范化 IDS: [已收字…]}`，从部件包的 IDS 表建（要部件包）。查「这个字形是不是已经有码位」用。"""
    db._parts()
    out: dict[str, set[str]] = {}
    for ch, seq in db.con.execute("SELECT ch, seq FROM parts.ids"):
        out.setdefault(normalize(seq, fold), set()).add(ch)
    return {k: sorted(v) for k, v in out.items()}


# ── 保留码位（避让表）与语料护栏 ─────────────────
# Sheldon 12-05 经总管定：不改段。已知被外来码占用的码位登记成「保留」，发码器遇到就跳过；
# 发码前再扫一遍语料，新码已出现在任何文本里就拒发（见 `scan_corpus`、`UsedInCorpus`）。

@dataclass(frozen=True)
class Reserved:
    """避让表的一行：闭区间 [start, end] 都不发。"""
    start: int
    end: int
    source: str              # 谁占着，如 daizhige、quanzike（全字库）、wiki
    note: str = ""

    def __contains__(self, cp: int) -> bool:
        return self.start <= cp <= self.end


def load_reserved(path: str | Path | None = None) -> list[Reserved]:
    """读 `config/uchar/reserved.tsv`（列：start end source note，码位写 U+XXXX，end 空＝只一个码）。"""
    p = Path(path) if path else hanzi_root() / RESERVED
    if not p.exists():
        return []
    out = []
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if n == 1 or not line.strip() or line.startswith("#"):
            continue
        col = (line.split("\t") + ["", "", "", ""])[:4]
        if not _CODE.match(col[0]) or (col[1] and not _CODE.match(col[1])):
            raise ValueError(f"{p} 第 {n} 行码位写法不对：{line!r}")
        lo = int(col[0][2:], 16)
        hi = int(col[1][2:], 16) if col[1] else lo
        if hi < lo or not col[2]:
            raise ValueError(f"{p} 第 {n} 行：区间反了或没写 source")
        out.append(Reserved(lo, hi, col[2], col[3]))
    return out


def is_reserved(cp: int, reserved: Iterable[Reserved]) -> Reserved | None:
    return next((r for r in reserved if cp in r), None)


def reserve(code_from: str, code_to: str = "", *, source: str, note: str = "",
            path: str | Path | None = None) -> Reserved:
    """往避让表追加一行（只增不删）。要是已有行覆盖了就不重复加。"""
    if not _CODE.match(code_from) or (code_to and not _CODE.match(code_to)):
        raise ValueError("码位要写成 U+XXXX")
    lo = int(code_from[2:], 16)
    hi = int(code_to[2:], 16) if code_to else lo
    if hi < lo or not source:
        raise ValueError("区间反了或没写 source")
    p = Path(path) if path else hanzi_root() / RESERVED
    cur = load_reserved(p)
    if any(r.start <= lo and hi <= r.end for r in cur):
        return next(r for r in cur if r.start <= lo and hi <= r.end)
    new = Reserved(lo, hi, source, note)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("start\tend\tsource\tnote\n", encoding="utf-8", newline="\n")
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"{code(lo)}\t{code(hi) if hi != lo else ''}\t{source}\t{note}\n")
    return new


def scan_corpus(paths: Iterable[str | Path], exts: tuple[str, ...] = CORPUS_EXTS) -> dict[str, int]:
    """扫语料（文件或目录，目录递归）里落在本标准两个区内的码位：`{U+XXXXXX: 出现次数}`。

    发码护栏用：这些码位在文本里已经有人用了，就是别家的码，不能再发。只读。"""
    out: dict[str, int] = {}
    for root in paths:
        root = Path(root)
        files = [root] if root.is_file() else sorted(f for f in root.rglob("*") if f.is_file() and f.suffix in exts)
        for f in files:
            try:
                t = f.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for c in t:
                if ord(c) >= 0x100000 and is_ours(c):
                    k = code(ord(c))
                    out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


class UsedInCorpus(ValueError):
    """下一个码已经出现在语料里：别家在用，拒发。要先 `reserve` 登记，发码器才会跳过它。"""

    def __init__(self, pua: str, n: int):
        super().__init__(f"{pua} 在语料里已出现 {n} 次，是别家的码，拒发；先 `uchar reserve` 登记再重发")
        self.pua, self.n = pua, n


# ── 读写 ─────────────────────────────────────────

def load(path: str | Path | None = None) -> list[Row]:
    p = Path(path) if path else hanzi_root() / REGISTRY
    lines = p.read_text(encoding="utf-8").splitlines()
    if not lines or tuple(lines[0].split("\t")) != COLS:
        raise ValueError(f"{p} 的表头不对，应为 {' '.join(COLS)}")
    rows = []
    for n, line in enumerate(lines[1:], 2):
        if not line:
            continue
        col = line.split("\t")
        if len(col) != len(COLS):
            raise ValueError(f"{p} 第 {n} 行有 {len(col)} 列，应为 {len(COLS)} 列")
        rows.append(Row(*col))
    return rows


def dump(rows: Iterable[Row], path: str | Path | None = None) -> Path:
    """按码位排序写回（LF、UTF-8、带表头）。"""
    p = Path(path) if path else hanzi_root() / REGISTRY
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(COLS) + "\n")
        for r in sorted(rows, key=lambda r: r.cp):
            f.write("\t".join(getattr(r, c) for c in COLS) + "\n")
    return p


# ── 校验登记册 ───────────────────────────────────

def _target_problem(r: Row, by_pua: dict[str, Row]) -> str:
    t = r.replaced_by
    if r.status not in NEED_TARGET:
        return "" if not t else "这个状态不该有去向"
    if not _CODE.match(t):
        return "去向要写成 U+XXXX"
    cp = int(t[2:], 16)
    if r.status == "superseded":
        if is_private(chr(cp)):
            return "已取代的去向应是 Unicode 已收的码位，不是私用码"
        return ""
    tr = by_pua.get(t)
    if tr is None:
        return f"去向 {t} 不在登记册里"
    if t == r.pua:
        return "去向是自己"
    if r.status == "promoted" and (tr.zone != "formal"):
        return "已转正的去向应是正式区的码位"
    return ""


def validate(rows: list[Row], fold: dict[str, str] | None = None,
             reserved: list[Reserved] | None = None) -> list[str]:
    """登记册自身的规矩（规范第十一节）。返回问题清单，空＝没问题。"""
    bad: list[str] = []
    if reserved is None:
        reserved = load_reserved()
    by_pua: dict[str, Row] = {}
    for r in rows:
        if not _CODE.match(r.pua):
            bad.append(f"{r.pua}：码位写法不对")
            continue
        if r.pua in by_pua:
            bad.append(f"{r.pua}：重复")
        by_pua[r.pua] = r
    good = [r for r in rows if _CODE.match(r.pua)]
    for zone, (lo, _hi) in ZONES.items():
        have = sorted(r.cp for r in good if r.zone == zone)
        for cp in have:
            if (hit := is_reserved(cp, reserved)):
                bad.append(f"{code(cp)}：落在保留码位里（{hit.source}），不该发")
        ok = [c for c in have if not is_reserved(c, reserved)]
        want, cp = [], lo
        while len(want) < len(ok):
            if not is_reserved(cp, reserved):
                want.append(cp)
            cp += 1
        if ok != want:
            miss = sorted(set(want) - set(have))[:3]
            bad.append(f"{zone} 区的码位不连续（应从 {code(lo)} 起顺序发，保留码位除外，不留空）"
                       + (f"：缺 {'、'.join(code(c) for c in miss)}" if miss else ""))
    for r in good:
        tag = r.pua
        zone = r.zone
        if zone is None:
            bad.append(f"{tag}：不在本标准的两个区里")
            continue
        if r.status not in STATUSES:
            bad.append(f"{tag}：没有 {r.status!r} 这个状态")
        elif zone not in STATUSES[r.status]:
            bad.append(f"{tag}：{zone} 区不能用状态 {r.status}")
        for c in COLS:
            if "\t" in getattr(r, c) or "\n" in getattr(r, c):
                bad.append(f"{tag}：{c} 里有制表符或换行")
        if zone == "draft" and r.ids == "?":
            if not r.note:
                bad.append(f"{tag}：IDS 写 ? 的草稿码要在 note 里描述字形")
        elif (p := ids_problem(r.ids)):
            bad.append(f"{tag}：IDS {r.ids!r} {p}")
        elif r.ids != normalize(r.ids, fold):
            bad.append(f"{tag}：IDS 没规范化，应写 {normalize(r.ids, fold)}")
        if r.near and (len(r.near) != 1 or is_private(r.near)):
            bad.append(f"{tag}：最近字要是一个已收字")
        if (p := _target_problem(r, by_pua)):
            bad.append(f"{tag}：{p}")
        if not r.first_seen or r.first_seen.count(":") < 2 or any(c.isspace() for c in r.first_seen):
            bad.append(f"{tag}：首见出处要写成 书:章:字格编号")
        if not _SHA.match(r.exemplar):
            bad.append(f"{tag}：代表刻例图要写 sha256（64 位小写十六进制）")
        if r.xref and not all(_XREF.match(x) for x in r.xref.split(";")):
            bad.append(f"{tag}：xref 要写成 来源:编号，多个用分号隔开")
        if r.glyph not in GLYPHS:
            bad.append(f"{tag}：glyph 只能是 {'／'.join(GLYPHS)}")
        if not r.by:
            bad.append(f"{tag}：没写登记人")
        if not _DATE.match(r.at):
            bad.append(f"{tag}：登记日期要写成 YYYY-MM-DD")
    # 去向不成环
    for r in good:
        seen, cur = {r.pua}, r
        while cur.status in ("promoted", "merged") and cur.replaced_by in by_pua:
            if cur.replaced_by in seen:
                bad.append(f"{r.pua}：去向成环")
                break
            seen.add(cur.replaced_by)
            cur = by_pua[cur.replaced_by]
    # 规范化 IDS 在「已分配」的行里唯一
    assigned: dict[str, str] = {}
    for r in good:
        if r.status == "assigned" and r.ids:
            k = normalize(r.ids, fold)
            if k in assigned:
                bad.append(f"{r.pua}：和 {assigned[k]} 的 IDS 相同（{k}），是同一个字")
            assigned.setdefault(k, r.pua)
    return bad


# ── 查重、发码、转正 ─────────────────────────────

def find(ids: str, rows: list[Row], index: dict[str, list[str]] | None = None,
         fold: dict[str, str] | None = None) -> dict:
    """查重（规范 3.4）：`{"unicode": [已收字…], "registry": [登记册里同形且还在用的行…]}`。

    `index` 是 `unicode_index()` 的结果；不给就不查已收字（发草稿码允许，发正式码不允许）。"""
    k = normalize(ids, fold)
    return {"ids": k,
            "unicode": list(index.get(k, [])) if index is not None else None,
            "registry": [r for r in rows if r.status in WRITABLE and r.ids != "?" and normalize(r.ids, fold) == k]}


def today() -> str:
    """洛杉矶时间的今天。"""
    from zoneinfo import ZoneInfo
    return _dt.datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


def next_code(rows: list[Row], zone: str, reserved: list[Reserved] | None = None) -> str:
    """区里下一个能发的码：已发的最大码之后第一个不在避让表里的。"""
    if reserved is None:
        reserved = load_reserved()
    lo, hi = ZONES[zone]
    cp = max((r.cp for r in rows if r.zone == zone), default=lo - 1) + 1
    while (r := is_reserved(cp, reserved)):
        cp = r.end + 1
    if cp > hi:
        raise ValueError(f"{zone} 区发完了")
    return code(cp)


def check_corpus(pua: str, used: dict[str, int] | None) -> None:
    """护栏：要发的码已在语料里出现就拒发。`used` 是 `scan_corpus` 的结果；None＝没扫，不查（只给测试用）。"""
    if used and used.get(pua):
        raise UsedInCorpus(pua, used[pua])


class Duplicate(ValueError):
    """查重命中：不发新码。`hit` 是 `find()` 的结果。"""

    def __init__(self, msg: str, hit: dict):
        super().__init__(msg)
        self.hit = hit


def add(rows: list[Row], zone: str, *, ids: str, first_seen: str, exemplar: str, by: str, near: str = "",
        xref: str = "", glyph: str = "none", note: str = "", at: str = "",
        index: dict[str, list[str]] | None = None, fold: dict[str, str] | None = None,
        reserved: list[Reserved] | None = None, used: dict[str, int] | None = None) -> Row:
    """发一个码并把新行加进 `rows`（不写盘，调用方 `dump`）。查重命中抛 `Duplicate`。

    正式区必须给 `index`（查已收字）；草稿区可以不给，但登记册里同形的一定查。"""
    if zone not in ZONES:
        raise ValueError(f"没有 {zone!r} 这个区")
    if zone == "formal" and index is None:
        raise ValueError("发正式码前必须查已收字：给 index（unicode_index）")
    if ids != "?":
        ids = normalize(ids, fold)
        hit = find(ids, rows, index, fold)
        if hit["unicode"]:
            raise Duplicate(f"{ids} 已有码位：{'、'.join(hit['unicode'])}，不发新码", hit)
        if hit["registry"]:
            raise Duplicate(f"{ids} 登记册里已有：{'、'.join(r.pua for r in hit['registry'])}，用已有的码", hit)
    if reserved is None:
        reserved = load_reserved()
    pua = next_code(rows, zone, reserved)
    check_corpus(pua, used)
    row = Row(pua=pua, ids=ids, near=near, status="assigned" if zone == "formal" else "draft",
              first_seen=first_seen, exemplar=exemplar, xref=xref, glyph=glyph, by=by, at=at or today(), note=note)
    problems = validate([*rows, row], fold, reserved)
    mine = [p for p in problems if p.startswith(row.pua)]
    if mine:
        raise ValueError("；".join(mine))
    rows.append(row)
    return row


def promote(rows: list[Row], pua: str, *, by: str, index: dict[str, list[str]], at: str = "",
            ids: str = "", near: str = "", glyph: str = "", note: str = "",
            fold: dict[str, str] | None = None,
            reserved: list[Reserved] | None = None, used: dict[str, int] | None = None) -> Row:
    """草稿转正：另发一个正式码（沿用草稿行的出处、刻例图、别家编号），草稿码标「已转正」并指过去。

    `ids`／`near`／`glyph` 给了就用新的（转正时常要把 `?` 补成正式的 IDS）。查重命中已收字抛 `Duplicate`，
    那种情形应把草稿码标「已取代」而不是转正。"""
    i = next((k for k, r in enumerate(rows) if r.pua == pua), None)
    if i is None:
        raise ValueError(f"{pua} 不在登记册里")
    d = rows[i]
    if d.status != "draft":
        raise ValueError(f"{pua} 的状态是 {d.status}，只有草稿能转正")
    final_ids = normalize(ids or d.ids, fold)
    if final_ids == "?":
        raise ValueError("转正要先把 IDS 定下来")
    others = [r for k, r in enumerate(rows) if k != i]
    hit = find(final_ids, others, index, fold)
    if hit["unicode"]:
        raise Duplicate(f"{final_ids} 已有码位：{'、'.join(hit['unicode'])}。应把 {pua} 标成已取代", hit)
    formal_hit = [r for r in hit["registry"] if r.zone == "formal"]
    if formal_hit:
        raise Duplicate(f"{final_ids} 已有正式码 {formal_hit[0].pua}。应把 {pua} 标成已合并", hit)
    if reserved is None:
        reserved = load_reserved()
    new_pua = next_code(rows, "formal", reserved)
    check_corpus(new_pua, used)
    new = Row(pua=new_pua, ids=final_ids, near=near or d.near, status="assigned",
              first_seen=d.first_seen, exemplar=d.exemplar, xref=d.xref, glyph=glyph or d.glyph,
              by=by, at=at or today(), note=note or f"由草稿码 {pua} 转正")
    trial = [*others, replace(d, status="promoted", replaced_by=new.pua), new]
    mine = [p for p in validate(trial, fold, reserved) if p.startswith((new.pua, pua))]
    if mine:
        raise ValueError("；".join(mine))
    rows[i] = replace(d, status="promoted", replaced_by=new.pua)
    rows.append(new)
    return new


# ── 文本 ─────────────────────────────────────────

def rewrite_map(rows: list[Row]) -> dict[str, str]:
    """`{旧码字符: 去向字符}`：已转正、已取代、已合并的码顺着去向走到头。转正时统一更新文本用。"""
    by_pua = {r.pua: r for r in rows}
    out: dict[str, str] = {}
    for r in rows:
        cur, seen = r, {r.pua}
        while cur.status in NEED_TARGET and cur.replaced_by:
            t = cur.replaced_by
            if t not in by_pua or t in seen:
                cur = None if t in seen else Row(pua=t, status="assigned")
                break
            seen.add(t)
            cur = by_pua[t]
        if cur is not None and cur.pua != r.pua:
            out[r.char] = cur.char
    return out


def rewrite(text: str, rows: list[Row]) -> tuple[str, dict[str, int]]:
    """把文本里已有去向的码换成去向。返回（新文本，`{旧码: 换了几处}`）。"""
    m = rewrite_map(rows)
    n: dict[str, int] = {}
    out = []
    for c in text:
        if c in m:
            n[code(ord(c))] = n.get(code(ord(c)), 0) + 1
            out.append(m[c])
        else:
            out.append(c)
    return "".join(out), dict(sorted(n.items()))


def scan(text: str, rows: list[Row]) -> dict[str, dict[str, int]]:
    """文本里的私用区字符逐个归类（规范第十一节）：

    - `foreign`：外来私用码（不在本标准两个区里）——错；
    - `unknown`：在两个区里但登记册没有——错；
    - `withdrawn`：已撤销——错，逐格重审；
    - `stale`：已转正、已取代、已合并——该按去向改写（`rewrite`）；
    - `draft`：草稿码——可以写，发布时列出来；
    - `ok`：已分配。
    每类是 `{码位: 出现次数}`。"""
    by_char = {r.char: r for r in rows}
    out: dict[str, dict[str, int]] = {k: {} for k in ("foreign", "unknown", "withdrawn", "stale", "draft", "ok")}
    for c in text:
        if not is_private(c):
            continue
        if not is_ours(c):
            kind = "foreign"
        elif c not in by_char:
            kind = "unknown"
        else:
            st = by_char[c].status
            kind = {"assigned": "ok", "draft": "draft", "withdrawn": "withdrawn"}.get(st, "stale")
        k = code(ord(c))
        out[kind][k] = out[kind].get(k, 0) + 1
    return {k: dict(sorted(v.items())) for k, v in out.items()}


def plain(text: str, rows: list[Row], fallback: Callable[[Row], str] | None = None) -> str:
    """通用版：每个本标准私用码换成最近字；没有最近字的换成 `fallback(行)`（缺省是它的 IDS）。
    登记册里没有的码原样留着（先 `scan` 查干净）。"""
    by_char = {r.char: r for r in rows}
    fb = fallback or (lambda r: r.ids)
    return "".join((by_char[c].near or fb(by_char[c])) if c in by_char else c for c in text)


def as_dicts(rows: Iterable[Row]) -> list[dict]:
    return [asdict(r) for r in rows]
