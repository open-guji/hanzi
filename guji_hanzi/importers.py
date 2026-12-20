# -*- coding: utf-8 -*-
"""各来源 → 行。每个函数只吃文本／已解析的对象，吐 `(rows, stats)`，不碰文件系统，便于自造数据测试。

边的行是 `schema.TABLES["edges"]` 的列序：`(a, b, rel, directed, src, sense, ref, note)`。
- `directed=1`：a 是正字（繁体、本字），b 是异体（简体、借字）；
- `directed=0`：无向，`a`、`b` 先按原样给，构建时再按码位排成 a<b。

现役来源（Unihan 变体、cjkvi、yitizi、local_edges）的跳行规矩与 `scripts/build_variants.py` 逐条相同，
这样 `export_variants_json()` 能重放现役 `variants.json`（总设计 A1）。
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter

from . import schema as S
from .ids import IDC as _IDC
from .ids import split_alternatives

Edge = tuple[str, str, str, int, str, str, str, str]

_CP_RE = re.compile(r"U\+([0-9A-Fa-f]+)")


def is_han(c: str) -> bool:
    """单个汉字（含扩展区），不要私用区、部首、兼容区重复字。与 `variant_sources.is_han` 同口径。"""
    if len(c) != 1:
        return False
    o = ord(c)
    if 0xE000 <= o <= 0xF8FF or o >= 0xF0000:
        return False
    if unicodedata.normalize("NFC", c) != c:
        return False
    return unicodedata.category(c) == "Lo" and o >= 0x3400


# ── Unihan ───────────────────────────────────────────────

_UNIHAN_REL = {
    "kSemanticVariant": (S.VARIANT, 0),
    "kSpecializedSemanticVariant": (S.VARIANT_PARTIAL, 0),
    "kZVariant": (S.Z, 0),
    "kSimplifiedVariant": (S.SIMP, 1),
    "kTraditionalVariant": (S.SIMP, 1),
    "kSpoofingVariant": (S.SPOOF, 0),
}


def unihan_variants(text: str) -> tuple[list[Edge], dict]:
    """Unihan_Variants.txt → 边。值里 `<kMatthews,…` 是字典出处，记进 ref。

    kTraditionalVariant 的键是简体、值是繁体：掉头成 (繁, 简)。"""
    rows: list[Edge] = []
    st = Counter()
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue
        cp_s, prop, val = parts
        if prop not in _UNIHAN_REL:
            continue
        rel, directed = _UNIHAN_REL[prop]
        a = chr(int(cp_s[2:], 16))
        for tok in val.split():
            m = _CP_RE.match(tok)
            if not m:
                st["token_bad"] += 1
                continue
            b = chr(int(m.group(1), 16))
            if a == b:
                st["self_loop"] += 1
                continue
            ref = tok[m.end():].lstrip("<")
            x, y = (b, a) if prop == "kTraditionalVariant" else (a, b)
            rows.append((x, y, rel, directed, f"unihan:{prop}", "", ref, ""))
            st[prop] += 1
    st["edges"] = len(rows)
    return rows, dict(st)


#: Unicode 16 起 kIRGKangXi 并进 kKangXi（在 Unihan_DictionaryIndices.txt）；两个名字都认。
_UNIHAN_CHAR_FIELDS = {"kRSUnicode": "rs", "kTotalStrokes": "strokes", "kKangXi": "kangxi",
                       "kIRGKangXi": "kangxi", "kDefinition": "def"}


def unihan_chars(texts: list[str]) -> tuple[list[tuple], dict]:
    """Unihan 各文件 → chars 行。只收统一汉字（兼容区折掉，见需求 §3.1）。"""
    acc: dict[str, dict[str, str]] = {}
    for text in texts:
        for line in text.splitlines():
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t", 2)
            if len(parts) < 3 or not parts[0].startswith("U+"):
                continue
            ch = chr(int(parts[0][2:], 16))
            if unicodedata.normalize("NFC", ch) != ch:
                continue
            d = acc.setdefault(ch, {})
            col = _UNIHAN_CHAR_FIELDS.get(parts[1])
            if col:
                d[col] = parts[2]
    rows = []
    for ch, d in acc.items():
        strokes = d.get("strokes", "").split(" ")[0]
        rows.append((ch, ord(ch), S.block_of(ch), d.get("rs", ""),
                     int(strokes) if strokes.isdigit() else 0,
                     d.get("kangxi", ""), d.get("def", "")))
    return rows, {"chars": len(rows), "by_block": dict(Counter(r[2] for r in rows))}


#: `kIRG_KPSource` → `KP`、`kIRG_UKSource` → `UK`：字段名里 `kIRG_` 与 `Source` 之间就是地区。
IRG_TAG = "unihan:irg"


def unihan_irg(text: str) -> tuple[list[tuple], dict]:
    """`Unihan_IRGSources.txt` → charsrc 行 `(字, irg:<地区>, 源编号, unihan:irg)`。

    只收统一汉字（同 `unihan_chars`，兼容区折掉）。源编号原样留（`GKX-0142.38`、`T6-466D`），
    前缀（`GKX`、`T6`）是哪部字书、哪个字面，给人看时按前缀查名字。"""
    rows: list[tuple] = []
    st = Counter()
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t", 2)
        if len(parts) < 3 or not parts[0].startswith("U+"):
            continue
        f = parts[1]
        if not (f.startswith("kIRG_") and f.endswith("Source")):
            continue
        ch = chr(int(parts[0][2:], 16))
        if unicodedata.normalize("NFC", ch) != ch:
            continue
        region = f[len("kIRG_"):-len("Source")]
        for v in parts[2].split():
            rows.append((ch, f"irg:{region}", v, IRG_TAG))
            st[region] += 1
    st_out = dict(sorted(st.items()))
    st_out["rows"] = len(rows)
    return rows, st_out


AGE_TAG = "unicode:DerivedAge"


def derived_age(text: str, chars) -> tuple[list[tuple], dict]:
    """`DerivedAge.txt` → charsrc 行 `(字, age, Unicode 版本, unicode:DerivedAge)`，只给 `chars`（库里的统一汉字）里的字。
    版本写 `1.1`、`3.0`、`17.0`，Unicode 官方的「首次收入的版本」。"""
    want = set(chars)
    rows: list[tuple] = []
    st = Counter()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or ";" not in line:
            continue
        rng, ver = (x.strip() for x in line.split(";", 1))
        lo, _, hi = rng.partition("..")
        lo_i, hi_i = int(lo, 16), int(hi or lo, 16)
        if hi_i < 0x3400 or (0x4DC0 <= lo_i and hi_i <= 0x4DFF):
            continue
        for cp in range(lo_i, hi_i + 1):
            ch = chr(cp)
            if ch in want:
                rows.append((ch, "age", ver, AGE_TAG))
                st[ver] += 1
    st_out = dict(sorted(st.items(), key=lambda kv: tuple(int(x) for x in kv[0].split("."))))
    st_out["rows"] = len(rows)
    return rows, st_out


#: 字表输入码（`zibiao-codes.tsv`，由 `build.zibiao_codes` 从字表 jsonl 抽出）：`字\t码表\t码`。
CODE_KINDS = ("wubi", "cangjie")
#: 同一张表里的编号（2026-12-12 版字表起）：IRG 工作集流水号、国标 G0–G9 区位。原样存，不改大小写。
#: `prop`（2026-12-20 版字表起，清单格式 7）：台湾提案本 T1–T24 的编号，写法同 Unihan 的 T 源（`T1-7125`，十六进制）；
#: 其中 Unihan 已有的 `irg:T` 构建时去掉（见 `build.collect`），只留 Unihan 没有的。
NUM_RE = {"irgws": re.compile(r"WS\d{4}-\d{5}"), "gb": re.compile(r"G\d-\d{4}"),
          "prop": re.compile(r"T\d{1,2}-[0-9A-F]{4,5}")}


def proposals(d: dict, area: str) -> list[dict]:
    """字表一行的提案本编号：`area` 是 `ma`（大陆，G 系）或 `tw`（台湾，T 系）。
    12-20 版字表的键是 `book_source.ch_ma`／`ch_tw`；12-15 版及以前大陆的键叫 `ch`（没有台湾）。"""
    bs = d.get("book_source") or {}
    keys = ("ch_ma", "ch") if area == "ma" else ("ch_tw",)
    return [p for k in keys for p in (bs.get(k) or {}).get("proposal") or () if isinstance(p, dict)]


def zibiao_codes(text: str, drop_pua: bool = False) -> tuple[list[tuple], dict]:
    """`zibiao-codes.tsv` → charsrc 行 `(字, 码表, 码, local:zibiao)`。码表 `wubi`／`cangjie` 的码统一小写；
    `irgws`／`gb` 的编号要合 `NUM_RE` 的格式；空码、格式不对的、别的码表丢（记 `bad`）。"""
    rows: list[tuple] = []
    st = Counter()
    for line in text.splitlines():
        p = line.split("\t")
        if drop_pua and len(p) == 3 and len(p[0]) == 1 and is_pua(p[0]):
            st["pua_skip"] += 1                   # 未收字的编号在 zid 的 xref 里，不以私用码为键进 charsrc
            continue
        ok = len(p) == 3 and len(p[0]) == 1 and p[2].strip() and (
            p[1] in CODE_KINDS or (p[1] in NUM_RE and NUM_RE[p[1]].fullmatch(p[2])))
        if not ok:
            st["bad"] += 1
            continue
        rows.append((p[0], p[1], p[2].strip().lower() if p[1] in CODE_KINDS else p[2], ZIBIAO_TAG))
        st[p[1]] += 1
    st["rows"] = len(rows)
    return rows, dict(sorted(st.items()))


# ── cjkvi-variants ───────────────────────────────────────

#: cjkvi 关系标签 → (rel, directed)。没列的按 variant 有向。
_CJKVI_REL = {
    "hydzd/simplified": (S.SIMP, 1),
    "cjkvi/simplified": (S.SIMP, 1),
    "cjkvi/traditional": (S.SIMP, 1),
    "cjkvi/variant-simplified": (S.SIMP, 1),
    "cjkvi/pseudo-simplified": (S.SIMP, 1),
    "hydcd/borrowed": (S.BORROW, 0),
}


def cjkvi_variants(text: str, tag: str) -> tuple[list[Edge], list[tuple], dict]:
    """`字,关系,字[,注]` → (边, 未编码形, stats)。

    第三列是 IDS 串（含 ⿰ 等描述符）的行不丢：进 `forms`，归属正字记第一列。
    其余跳行规矩同 `build_variants.parse_cjkvi_variants`。"""
    rows: list[Edge] = []
    forms: list[tuple] = []
    st = Counter()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(",")
        if len(parts) < 3:
            st["line_short"] += 1
            continue
        a, rel, b = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if "/" in a or a.startswith("<"):
            st["line_meta"] += 1
            continue
        if not S.is_legacy_cjk(a):
            st["col1_bad"] += 1
            continue
        if not S.is_legacy_cjk(b):
            st["col3_bad"] += 1
            if len(b) > 1 and any(c in _IDC for c in b):
                forms.append((b, a, tag, rel))
                st["forms"] += 1
            continue
        if a == b:
            st["self_loop"] += 1
            continue
        if rel == "cjkvi/traditional":
            a, b = b, a
        r, directed = _CJKVI_REL.get(rel, (S.VARIANT, 1))
        ref = parts[3].strip() if len(parts) > 3 else ""
        rows.append((a, b, r, directed, tag, "", ref, ""))
    st["edges"] = len(rows)
    return rows, forms, dict(st)


# ── 项目组字表（local:zibiao） ──────────────────────────────

ZIBIAO_TAG = "local:zibiao"


def is_pua(c: str) -> bool:
    cp = ord(c)
    return 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0xFFFFD or 0x100000 <= cp <= 0x10FFFD


def _ids_key(ids) -> str:
    """字表里一个 PUA 字的 IDS（列表，每项可含多写法）→ 第一种写法；没有返回空。"""
    for raw in ids or ():
        alts = split_alternatives(raw)
        if alts:
            return alts[0][0]
    return ""


def zibiao_ids(docs: list[dict]) -> tuple[list[tuple], dict]:
    """字表私用区字（外来私用码）的 IDS → ids 行 `(字, local:zibiao, 写法, 地区)`，一字多写法各一行。
    编码字的 IDS 不收（主套是 yi-bai）。"""
    out: set[tuple] = set()
    for d in docs:
        ch = d.get("ch", "")
        if len(ch) != 1 or not is_pua(ch):
            continue
        for raw in d.get("ids") or ():
            for seq, regs in split_alternatives(raw):
                if seq:
                    out.add((ch, ZIBIAO_TAG, seq, ",".join(sorted(regs))))
    return sorted(out), {"rows": len(out), "chars": len({r[0] for r in out})}


def zibiao_rows(docs: list[dict], zid_of: dict[str, int] | None = None) -> tuple[list[Edge], list[tuple], dict]:
    """字表 jsonl 行（见 `build.zibiao_condense`）→ (边, 未编码形, stats)。

    - `diff`：字头的异体，记 (字头, 异体, variant, 有向, local:zibiao)；
    - `simp`：字头的简体，记 (字头, 简体, simp, 有向, local:zibiao)；
    - `tong`：字头的通假字，记 (字头, 通假字, borrow, 无向, local:zibiao)。字表没说谁本字谁借字，所以不分方向；
      `borrow` 不在族读取缺省走的关系里，永不当异体；
    - 任一端是私用区（未收字）的对**不进边表**：进 `forms`，key＝私用区那个字的 IDS，regular＝另一端编码字，
      ref＝私用区码位；给了 `zid_of`（字表私用码 `U+F0000` → zid，来自 `xref/zbpua`，清单格式 6 起）就写 `Z<n>`，
      没有 zid 的（已有 Unicode 码的）留空——我们不定义私用码，库里不再以字表私用码为键。两端都是私用区的暂不收（stats `both_pua`）。
    只收单个编码汉字之间的边（同 `schema.is_legacy_cjk` 口径）。"""
    ids = {d["ch"]: _ids_key(d.get("ids")) for d in docs if d.get("ch") and is_pua(d["ch"])}
    rows: list[Edge] = []
    forms: list[tuple] = []
    st: Counter = Counter()
    for d in docs:
        a = d.get("ch", "")
        if len(a) != 1:
            continue
        for field, rel in (("diff", S.VARIANT), ("simp", S.SIMP), ("tong", S.BORROW)):
            for b in d.get(field) or ():
                if len(b) != 1 or a == b:
                    st[f"{field}_skip"] += 1
                    continue
                pa, pb = is_pua(a), is_pua(b)
                if (pa or pb) and rel == S.BORROW:
                    st[f"{field}_pua_skip"] += 1      # 通假是词的关系，不是字形：未收字的形不靠它认
                elif pa and pb:
                    st[f"{field}_both_pua"] += 1
                elif pa or pb:
                    pua, reg = (a, b) if pa else (b, a)
                    key = ids.get(pua, "")
                    if not key or not S.is_legacy_cjk(reg):
                        st[f"{field}_pua_unusable"] += 1
                        continue
                    code = f"U+{ord(pua):04X}"
                    forms.append((key, reg, ZIBIAO_TAG, code if zid_of is None else
                                  (f"Z{zid_of[code]}" if code in zid_of else "")))
                    st[f"{field}_forms"] += 1
                elif S.is_legacy_cjk(a) and S.is_legacy_cjk(b):
                    rows.append((a, b, rel, 0 if rel == S.BORROW else 1, ZIBIAO_TAG, "", "", ""))
                    st[f"{field}_edges"] += 1
                else:
                    st[f"{field}_not_cjk"] += 1
    st["edges"] = len(rows)
    st["forms"] = len(forms)
    return rows, forms, dict(st)


# ── yitizi ───────────────────────────────────────────────

_YITIZI_RE = re.compile(r"yitiziData\s*:\s*(\{.*?\n\})", re.DOTALL)


def yitizi(js_text: str) -> tuple[list[Edge], dict]:
    m = _YITIZI_RE.search(js_text)
    if not m:
        raise ValueError("yitizi index.js 里找不到 yitiziData——上游格式变了")
    data = json.loads(m.group(1))
    rows: list[Edge] = []
    st = Counter()
    for a, vs in data.items():
        if not S.is_legacy_cjk(a):
            st["key_bad"] += 1
            continue
        for b in vs:
            if not S.is_legacy_cjk(b):
                st["value_bad"] += 1
                continue
            if a == b:
                st["self_loop"] += 1
                continue
            rows.append((a, b, S.VARIANT, 0, "yitizi", "", "", ""))
    st["edges"] = len(rows)
    return rows, dict(st)


# ── 部件檢索 ─────────────────────────────────────────────

def charcomp_rt(dt_lines: list[str], rt_lines: list[str]) -> tuple[list[Edge], dict]:
    """dt 每行的首字是字头，rt 同行：`~` 之后是异体（variant），之前是部件對應字（related）。无向。"""
    rows: list[Edge] = []
    st = Counter()
    for d, r in zip(dt_lines, rt_lines):
        head = json.loads(d)[:1]
        val = json.loads(r)
        if not is_han(head):
            continue
        pre, _, post = val.partition("~")
        for part, rel in ((pre, S.RELATED), (post, S.VARIANT)):
            for c in part:
                if c.isspace() or c == head or not is_han(c):
                    continue
                rows.append((head, c, rel, 0, "charcomp:rt", "", "", ""))
                st[rel] += 1
    st["edges"] = len(rows)
    return rows, dict(st)


# ── 本项目 ───────────────────────────────────────────────

def local_edges(doc: dict) -> tuple[list[Edge], dict]:
    """config/variants/local_edges.json → 边。带 `directed` 的存成 (正字, 异体) 有向行。"""
    rows: list[Edge] = []
    for e in doc.get("edges", []):
        tags = list(e.get("tags") or ["local:keben"])
        d = e.get("directed")
        why = " ".join(str(e.get("why", "")).split())
        for t in tags:
            if d:
                rows.append((d["regular"], d["variant"], S.VARIANT, 1, t, "", "", why))
            else:
                rows.append((e["a"], e["b"], S.VARIANT, 0, t, "", "", why))
    return rows, {"edges": len(rows)}


def never_group(doc: dict) -> tuple[list[Edge], dict]:
    ev = doc.get("_evidence") or {}
    rows: list[Edge] = []
    for a, b in doc.get("pairs", []):
        note = " ".join(str(ev.get(f"{a}/{b}") or ev.get(f"{b}/{a}") or "").split())
        rows.append((a, b, S.DISTINCT, 0, "local:never", "", "", note))
    return rows, {"edges": len(rows)}


def near_pairs(text: str, src: str) -> tuple[list[tuple], dict]:
    """形近对表（`a\\tb\\tkind\\tscore\\tdetail`）→ near 行，记原文件行号以复现同分时的次序。"""
    rows = []
    for ln, line in enumerate(text.splitlines()):
        if not line or line.startswith(("#", "a\t")):
            continue
        a, b, kind, score, detail = (line.split("\t") + [""] * 5)[:5]
        rows.append((a, b, src, kind, float(score), detail, ln))
    return rows, {"pairs": len(rows)}


def zi_cache(docs: list[dict]) -> tuple[list[Edge], list[tuple], dict]:
    """字统网缓存 → (边, 未编码形, stats)。只收派生的关系事实（`variant_sources.zi_facts`），不收释义原文。

    - 新格式（`v`≥2）：每条判断 `[前缀, 节点, 字形, 正字]` → 有向边 (正字, 字形)，来源 `zi:<前缀>`、
      义项＝节点 id；字形是 IDS 串的进 `forms`。连线 `[节点A, 字A, 节点B, 字B]` → 无向边，来源 `zi:link`。
    - 旧格式只有一跳族 `fam` → 无向边 (q, 成员)，来源 `zi`。"""
    rows: list[Edge] = []
    forms: list[tuple] = []
    st = Counter()
    for d in docs:
        q = d.get("q", "")
        if not is_han(q):
            continue
        if d.get("claims") is None and d.get("links") is None:
            st["old_format"] += 1
            for c in d.get("fam") or ():
                if is_han(c) and c != q:
                    rows.append((q, c, S.VARIANT, 0, "zi", "", "", ""))
            continue
        for prefix, node, g, r in d.get("claims") or ():
            if is_han(g):
                rows.append((r, g, S.VARIANT, 1, f"zi:{prefix}", node, "", ""))
                st["claims"] += 1
            elif len(g) > 1:
                forms.append((g, r, f"zi:{prefix}", node))
                st["forms"] += 1
        for na, ga, nb, gb in d.get("links") or ():
            rows.append((ga, gb, S.VARIANT, 0, "zi:link", "", f"{na}>{nb}", ""))
            st["links"] += 1
    st["queried"] = len(docs)
    st["edges"] = len(rows)
    return rows, forms, dict(st)


# ── IDS ──────────────────────────────────────────────────

def ids_yibai(text: str, src: str) -> list[tuple]:
    """yi-bai/ids：`字\\t写法(地区);写法…[\\t写法…]`。"""
    out = []
    for ln in text.splitlines():
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split("\t")
        if len(parts) < 2:
            continue
        for col in parts[1:]:
            for seq, regs in split_alternatives(col):
                if seq:
                    out.append((parts[0], src, seq, ",".join(sorted(regs))))
    return out
