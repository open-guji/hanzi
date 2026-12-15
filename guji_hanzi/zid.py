# -*- coding: utf-8 -*-
"""zid（open-hanzi-id）：Unicode 未收字的本项目编号登记册（2026-12-13 Sheldon 定，取代「私用码即身份」）。

设计稿：Claude Doc「zid（open-hanzi-id）未收字编号：设计稿」。要点：

- zid 是从 1 起的整数，只增不回收，永不改派；人看写 `Z1`。编号不含语义。
- 状态是属性：草稿审定后 zid 不变，只改 `status`。
- 私用区码位只是字体的输出编码：`font/<字体>.tsv` 记 zid → PUA。basic 字体 `open-hanzi-basic`
  按 `U+F0000 + zid`，只收 draft／assigned。
- 外界字符集的编号每种一个文件 `xref/<scheme>.tsv`，只收大型、稳定、成熟的（IRG 工作集流水号、国标区位）
  和项目组字表的字 id（`han`）。
- 字和原文本的对应不进登记册。

目录 `config/zid/`：

    zid.tsv                    zid ids near status replaced_by glyph by at note
    xref/<scheme>.tsv          zid code src
    font/<字体>.tsv            zid pua

全是带表头的 tsv，UTF-8、LF，按 zid（再按 code）排序；同一输入逐字节同一输出。
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, fields, replace
from pathlib import Path

from . import hanzi_root
from .ids import ids_problem, split_alternatives

DIR = Path("config") / "zid"
STATUSES = ("draft", "assigned", "superseded", "merged", "withdrawn")
#: 文本里还能新写的状态；basic 字体只收这两种。
WRITABLE = frozenset({"draft", "assigned"})
GLYPHS = ("src", "auto", "hand", "none")
#: 外界字符集：scheme → code 的格式。
SCHEMES = {
    "irgws": re.compile(r"WS\d{4}-\d{5}"),
    "gb": re.compile(r"G\d-\d{4}"),
    "han": re.compile(r"han-\d{6}"),
    #: 项目组字表里这个字占的私用码（只当他们那一版的对照，我们不定义、不依赖）
    "zbpua": re.compile(r"U\+(?:E[0-9A-F]{3}|F[0-8][0-9A-F]{2}|F[0-9A-F]{4}|10[0-9A-F]{4})"),
    "cns": re.compile(r"\d{1,2}-[0-9A-F]{4}"),
}
BASIC_FONT = "open-hanzi-basic"
BASIC_BASE = 0xF0000        # 第 15 平面（私用区 A）起：码位 = U+F0000 + zid（zid 从 1 起，所以 U+F0000 本身空着）；到 U+FFFFD，容量 zid 1–65,533
BASIC_LAST = 0xFFFFD
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CODEPOINT = re.compile(r"U\+[0-9A-F]{4,6}")


@dataclass(frozen=True)
class Row:
    """主表一行。列序就是表的列序。"""
    zid: int
    ids: str = ""            # 规范化 IDS；草稿认不出结构写 ?
    near: str = ""           # 最接近（同义）的已收字
    status: str = "draft"
    replaced_by: str = ""    # superseded：U+XXXX；merged：Z<n>
    glyph: str = "none"      # 字体里字形的来历
    by: str = ""
    at: str = ""
    note: str = ""


COLS = tuple(f.name for f in fields(Row))
XREF_COLS = ("zid", "code", "src")
FONT_COLS = ("zid", "pua")


def today() -> str:
    """洛杉矶时间的今天。"""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


def zname(z: int) -> str:
    return f"Z{z}"


def basic_pua(z: int) -> str:
    return f"U+{BASIC_BASE + z:04X}"


def _root(root) -> Path:
    return Path(root) if root else hanzi_root() / DIR


def _read(p: Path, cols: tuple[str, ...]) -> list[list[str]]:
    lines = p.read_text(encoding="utf-8").splitlines()
    if not lines or tuple(lines[0].split("\t")) != cols:
        raise ValueError(f"{p}：表头应是 {' '.join(cols)}")
    return [ln.split("\t") for ln in lines[1:] if ln]


def _write(p: Path, cols: tuple[str, ...], rows: list[tuple]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    body = "".join("\t".join(str(v) for v in r) + "\n" for r in rows)
    p.write_text("\t".join(cols) + "\n" + body, encoding="utf-8", newline="\n")


@dataclass
class Registry:
    rows: list[Row]
    xref: dict[str, list[tuple[int, str, str]]]      # scheme → [(zid, code, src)]
    fonts: dict[str, list[tuple[int, str]]]          # 字体 → [(zid, pua)]

    def next_zid(self) -> int:
        return max((r.zid for r in self.rows), default=0) + 1


def load(root=None) -> Registry:
    d = _root(root)
    rows = []
    if (d / "zid.tsv").exists():
        for c in _read(d / "zid.tsv", COLS):
            if len(c) != len(COLS):
                raise ValueError(f"zid.tsv 一行应有 {len(COLS)} 列：{c}")
            rows.append(Row(int(c[0]), *c[1:]))
    xref = {p.stem: [(int(a), b, s) for a, b, s in _read(p, XREF_COLS)]
            for p in sorted((d / "xref").glob("*.tsv"))} if (d / "xref").exists() else {}
    fonts = {p.stem: [(int(a), b) for a, b in _read(p, FONT_COLS)]
             for p in sorted((d / "font").glob("*.tsv"))} if (d / "font").exists() else {}
    return Registry(rows, xref, fonts)


def dump(reg: Registry, root=None) -> Path:
    d = _root(root)
    _write(d / "zid.tsv", COLS, [tuple(getattr(r, c) for c in COLS) for r in sorted(reg.rows, key=lambda r: r.zid)])
    for scheme, rows in reg.xref.items():
        _write(d / "xref" / f"{scheme}.tsv", XREF_COLS, sorted(set(rows)))
    for font, rows in reg.fonts.items():
        _write(d / "font" / f"{font}.tsv", FONT_COLS, sorted(set(rows)))
    return d


def basic_font(rows: list[Row]) -> list[tuple[int, str]]:
    """basic 字体的映射：draft／assigned 的 zid，按公式落在第 15 平面（A 区）。"""
    return [(r.zid, basic_pua(r.zid)) for r in sorted(rows, key=lambda r: r.zid)
            if r.status in WRITABLE and BASIC_BASE + r.zid <= BASIC_LAST]


def validate(reg: Registry) -> list[str]:
    """登记册自身的规矩。没问题返回空列表。"""
    bad: list[str] = []
    zids = [r.zid for r in reg.rows]
    if zids != list(range(1, len(zids) + 1)):
        bad.append("zid 应从 1 起连续、不重复（按行序）")
    by = {r.zid: r for r in reg.rows}
    live_ids: dict[str, int] = {}
    for r in reg.rows:
        z = zname(r.zid)
        if r.status not in STATUSES:
            bad.append(f"{z} 状态 {r.status!r} 不认识")
        if r.glyph not in GLYPHS:
            bad.append(f"{z} glyph {r.glyph!r} 不认识")
        if not r.by or not _DATE.fullmatch(r.at):
            bad.append(f"{z} 缺登记人或日期")
        if not r.ids:
            bad.append(f"{z} 没有 IDS（认不出结构写 ?）")
        elif r.status == "assigned" and (p := ids_problem(r.ids)):
            bad.append(f"{z} 已审定，IDS 不合格：{p}")
        if r.near and len(r.near) != 1:
            bad.append(f"{z} near 应是一个字")
        if r.status == "superseded" and not _CODEPOINT.fullmatch(r.replaced_by):
            bad.append(f"{z} 已被 Unicode 收录，replaced_by 要写码位")
        elif r.status == "merged":
            m = re.fullmatch(r"Z(\d+)", r.replaced_by)
            if not m or int(m.group(1)) not in by or int(m.group(1)) == r.zid:
                bad.append(f"{z} 已并入，replaced_by 要写另一个存在的 zid")
        elif r.status not in ("superseded", "merged") and r.replaced_by:
            bad.append(f"{z} 状态 {r.status} 不该有 replaced_by")
        if r.status in WRITABLE and r.ids != "?":
            if r.ids in live_ids:
                bad.append(f"{z} 与 {zname(live_ids[r.ids])} IDS 相同：{r.ids}")
            live_ids.setdefault(r.ids, r.zid)
    for scheme, rows in reg.xref.items():
        pat = SCHEMES.get(scheme)
        if pat is None:
            bad.append(f"xref/{scheme}.tsv：不收这种字符集（只收 {', '.join(SCHEMES)}）")
            continue
        owner: dict[str, int] = {}
        for z, code, src in rows:
            if z not in by:
                bad.append(f"xref/{scheme}：{zname(z)} 不在主表")
            if not pat.fullmatch(code):
                bad.append(f"xref/{scheme}：{zname(z)} 编号 {code!r} 格式不对")
            if not src:
                bad.append(f"xref/{scheme}：{zname(z)} {code} 缺来源")
            if owner.setdefault(code, z) != z:
                bad.append(f"xref/{scheme}：{code} 同时对到 {zname(owner[code])} 和 {zname(z)}")
    for font, rows in reg.fonts.items():
        seen: dict[str, int] = {}
        for z, pua in rows:
            if z not in by:
                bad.append(f"font/{font}：{zname(z)} 不在主表")
            if not _CODEPOINT.fullmatch(pua) or not (0x10000 <= int(pua[2:], 16) <= 0x10FFFD
                                                     or 0xF0000 <= int(pua[2:], 16) <= 0xFFFFD
                                                     or 0xE000 <= int(pua[2:], 16) <= 0xF8FF):
                bad.append(f"font/{font}：{zname(z)} 码位 {pua} 不在私用区")
            if seen.setdefault(pua, z) != z:
                bad.append(f"font/{font}：{pua} 给了两个 zid")
    if BASIC_FONT in reg.fonts and sorted(reg.fonts[BASIC_FONT]) != basic_font(reg.rows):
        bad.append(f"font/{BASIC_FONT}.tsv 与公式（U+F0000＋zid，只收 draft／assigned）不符：跑 zid font 重出")
    return bad


# ── 从项目组字表发号 ─────────────────────────────────

def _first_ids(raw_list) -> list[str]:
    out = []
    for raw in raw_list or ():
        out += [s for s, _ in split_alternatives(raw) if s]
    return out


def _is_pua(c: str) -> bool:
    return len(c) == 1 and (0xE000 <= ord(c) <= 0xF8FF or ord(c) >= 0xF0000)


def import_zibiao(reg: Registry, docs: list[dict], *, src: str, by: str, at: str) -> dict:
    """项目组字表（`han_*.jsonl` 的行）里的私用区字 → 发 draft zid，按字表 id 顺序；原地改 `reg`。

    - **字表 id（`han-NNNNNN`）按行序编号，换一版字表就会重排**（12-15 版插了 3 个编码字，旧私用字有 5,259 个换了号），
      所以它只在发它的那一版字表里算数：重跑时先删掉旧的 `zibiao:*` 来源的 han／irgws／gb 行，按这一版重填；
      zid 靠 IDS 认老字，不靠字表 id，已发的 zid 不变；
    - 任一种 IDS 写法与字表里某个已编码字的写法相同的，算已有 Unicode 码，不发（列进返回值 `encoded`）；
    - 与登记册里还能用的 zid IDS 相同的，不另发，只补 xref（`same_as`）；
    - IDS 取第一种写法（去掉地区标记）；`near` 取字表异体关系里唯一的那个已编码字；
    - xref：`han` 字表 id、`irgws` 工作集流水号、`gb` 国标区位，来源都记 `src`。"""
    enc: dict[str, str] = {}
    near: dict[str, set[str]] = defaultdict(set)
    for d in docs:
        ch = d.get("ch", "")
        if not ch:
            continue
        if not _is_pua(ch):
            for s in _first_ids(d.get("ids")):
                enc.setdefault(s, ch)
        for x in d.get("diff") or ():
            b = x.get("ch", "") if isinstance(x, dict) else x
            if _is_pua(ch) and b and not _is_pua(b):
                near[ch].add(b)
            if b and _is_pua(b) and not _is_pua(ch):
                near[b].add(ch)
    prev_pua = {code: z for z, code, src_ in reg.xref.get("zbpua", []) if src_.startswith("zibiao:")}
    for scheme in ("han", "zbpua", "irgws", "gb"):                  # 旧版字表的外界编号作废，按这一版重填
        reg.xref[scheme] = [x for x in reg.xref.get(scheme, []) if not x[2].startswith("zibiao:")]
    live = {r.ids: r.zid for r in reg.rows if r.status in WRITABLE and r.ids != "?"}
    st = {"new": 0, "skipped": 0, "encoded": [], "same_as": [], "now_encoded": []}

    def add_x(scheme: str, z: int, code: str) -> None:
        if SCHEMES[scheme].fullmatch(code):
            reg.xref.setdefault(scheme, []).append((z, code, src))

    for d in sorted((d for d in docs if _is_pua(d.get("ch", ""))), key=lambda d: d.get("id", "")):
        hid = d.get("id", "")
        alts = _first_ids(d.get("ids"))
        hit = next((enc[s] for s in alts if s in enc), "")
        if hit:
            st["encoded"].append((hid, d.get("unicode", ""), alts[0], hit))
            continue
        ids = alts[0] if alts else "?"
        if ids == "?" and d.get("unicode", "") in prev_pua:       # 没有 IDS 的字只能靠上一版的私用码认
            z = prev_pua[d["unicode"]]
            st["same_as"].append((hid, zname(z)))
        elif ids in live:
            z = live[ids]
            st["same_as"].append((hid, zname(z)))
        else:
            z = reg.next_zid()
            nr = near.get(d["ch"], set())
            reg.rows.append(Row(z, ids=ids, near=next(iter(nr)) if len(nr) == 1 else "",
                                status="draft", glyph="none", by=by, at=at))
            live[ids] = z
            st["new"] += 1
        add_x("han", z, hid)
        add_x("zbpua", z, d.get("unicode", ""))
        for rnd, vals in sorted((d.get("IRG_code") or {}).items()):
            for v in ([vals] if isinstance(vals, str) else vals or ()):
                add_x("irgws", z, f"{rnd}-{str(v).strip()}")
        for p in ((d.get("book_source") or {}).get("ch") or {}).get("proposal") or ():
            if isinstance(p, dict):
                add_x("gb", z, f"{p.get('name', '')}-{p.get('se_num', '')}")
    # 已发的 zid 的 IDS 现在有了 Unicode 码（字表补了编码字）：只报，不自动改状态
    st["now_encoded"] = [(r.zid, r.ids, enc[r.ids]) for r in reg.rows if r.status in WRITABLE and r.ids in enc]
    reg.fonts[BASIC_FONT] = basic_font(reg.rows)
    return st


def read_zibiao(jsonl_dir) -> list[dict]:
    from .build import _zibiao_files
    docs = []
    for f in _zibiao_files(Path(jsonl_dir)):
        docs += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return docs


def add(reg: Registry, *, ids: str, by: str, at: str, near: str = "", note: str = "") -> Row:
    """手工发一个 draft zid。IDS 与还能用的 zid 相同就不发，报错。"""
    for r in reg.rows:
        if r.status in WRITABLE and r.ids == ids and ids != "?":
            raise ValueError(f"已有 {zname(r.zid)}：{ids}")
    row = Row(reg.next_zid(), ids=ids, near=near, status="draft", glyph="none", by=by, at=at, note=note)
    reg.rows.append(row)
    reg.fonts[BASIC_FONT] = basic_font(reg.rows)
    return row


def set_glyphs(reg: Registry, glyph: dict[int, str]) -> int:
    """批量改字形来历 `{zid: src|auto|hand|none}`，返回改了几行。"""
    n = 0
    for i, r in enumerate(reg.rows):
        g = glyph.get(r.zid)
        if g is not None and g != r.glyph:
            assert g in GLYPHS, g
            reg.rows[i] = replace(r, glyph=g)
            n += 1
    return n


def set_status(reg: Registry, z: int, status: str, replaced_by: str = "") -> Row:
    i = next(i for i, r in enumerate(reg.rows) if r.zid == z)
    reg.rows[i] = replace(reg.rows[i], status=status, replaced_by=replaced_by)
    reg.fonts[BASIC_FONT] = basic_font(reg.rows)
    return reg.rows[i]
