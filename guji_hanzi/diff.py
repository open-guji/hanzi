# -*- coding: utf-8 -*-
"""两版关系库差在哪、影响哪些字（分块设计 V3）。

    from guji_hanzi.diff import diff_versions, render
    d = diff_versions("hanzi-f40f1f5dcdf5", "hanzi-6793f7864c8f")
    d = diff_versions("hanzi-6793f7864c8f", "pending", chars=某书的字表)   # 小表里还没进库的边会带来什么

- 只比核心包（边、未收形）；直接读规范 tsv，不灌 sqlite。旧版的 tsv 仓里没有就按清单的 sha 取（公开域名）。
- 版本写 `pending` 指「当前版的库＋仓里小表现在的样子」，不用真构建就能预看。
- 一条边的身份是 (a, b, 关系, 有向, 来源, 义项)；出处与备注变了算「改」，不算增删。
- **族的变化**按读口 `HanziDB.family()` 的缺省口径算：以一个字为中心走一跳（异体、部分义项、字形微差、部件类推，
  不限来源），再剔掉人审定「不是同一个字」的。管线第三步按图候选、第四步上下文排序用的就是这个口径。
- 给了字表就只报字表里的字：它的族多了谁、少了谁，对方在不在字表里（都在＝这部书里两形并存，要看；
  对方不在＝只是多了一个书里没出现过的候选）。
- 同样的输入，输出逐字节相同（一切按码位排序，不带时间）。
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path

from . import schema as S
from .build import HANZI_CFG, pending_edges
from .pack import Pack
from .root import hanzi_root

PENDING = "pending"
_KEY = 6            # 边的身份：前 6 列


def _rows(text: str) -> set[tuple[str, ...]]:
    return {tuple(line.split("\t")) for line in text.splitlines() if line}


def load(version: str, repo: Path | None = None,
         fetch: Callable[[str], bytes] | None = None) -> dict[str, set[tuple[str, ...]]]:
    """某一版核心包的边与未收形（行＝字符串元组）。`pending`＝当前版＋仓里小表现在的样子。"""
    repo = Path(repo) if repo else hanzi_root()
    if version == PENDING:
        cur = load("", repo, fetch)
        d = pending_edges(repo)
        drop = {r[:_KEY] for r in d["drop"]}
        cur["edges"] = {r for r in cur["edges"] if r[:_KEY] not in drop} | set(d["add"])
        cur["version"] = f"{cur['version']}+pending"
        return cur
    pk = Pack(version or None, repo=repo, fetch=fetch)
    out: dict = {"version": pk.version}
    for t in ("edges", "forms"):
        key = f"core/{t}.tsv"
        out[t] = _rows(pk._file(key, pk.manifest["files"][key]).read_text(encoding="utf-8"))
    return out


def family_map(edges: Iterable[tuple[str, ...]], chars: Iterable[str] | None = None) -> dict[str, set[str]]:
    """`{字: 族成员}`，口径同 `HanziDB.family(字)` 的缺省参数。给了 `chars` 只算这些字。"""
    want = set(chars) if chars is not None else None
    fam: dict[str, set[str]] = {}
    distinct: set[tuple[str, str]] = set()
    for a, b, rel, *_ in edges:
        if a == b:
            continue
        if rel == S.DISTINCT:
            distinct.add((a, b))
            distinct.add((b, a))
        elif rel in S.FAMILY_RELS:
            if want is None or a in want:
                fam.setdefault(a, set()).add(b)
            if want is None or b in want:
                fam.setdefault(b, set()).add(a)
    for a, b in distinct:
        if a in fam:
            fam[a].discard(b)
    return {c: m for c, m in fam.items() if m}


def diff_versions(old: str, new: str, chars: Iterable[str] | None = None, repo: Path | None = None,
                  fetch: Callable[[str], bytes] | None = None) -> dict:
    """两版的差。返回只含字符串、数、列表、字典的结构（可直接 json）。"""
    A, B = load(old, repo, fetch), load(new, repo, fetch)
    ka = {r[:_KEY]: r for r in A["edges"]}
    kb = {r[:_KEY]: r for r in B["edges"]}
    added = sorted(kb[k] for k in kb.keys() - ka.keys())
    removed = sorted(ka[k] for k in ka.keys() - kb.keys())
    changed = sorted(k for k in ka.keys() & kb.keys() if ka[k] != kb[k])
    by: dict[str, list[int]] = {}
    for sign, rows in ((0, added), (1, removed)):
        for (tag, n) in Counter(f"{r[4]}|{r[2]}" for r in rows).items():
            by.setdefault(tag, [0, 0])[sign] = n
    pairs_a = {frozenset(r[:2]) for r in A["edges"]}
    pairs_b = {frozenset(r[:2]) for r in B["edges"]}
    out: dict = {
        "old": A["version"], "new": B["version"],
        "edges": {"old": len(ka), "new": len(kb), "added": len(added), "removed": len(removed),
                  "changed_ref_or_note": len(changed),
                  "by_src_rel": {k: {"added": v[0], "removed": v[1]} for k, v in sorted(by.items())}},
        "pairs": {"new": len(pairs_b - pairs_a), "gone": len(pairs_a - pairs_b)},
        "forms": {"old": len(A["forms"]), "new": len(B["forms"]),
                  "added": len(B["forms"] - A["forms"]), "removed": len(A["forms"] - B["forms"])},
        # 人定结论（本仓小表出的来源）的增删逐条列出
        "human": {"added": [list(r) for r in added if r[4].startswith("local:") and r[4] not in S.LOCAL_DATA],
                  "removed": [list(r) for r in removed if r[4].startswith("local:") and r[4] not in S.LOCAL_DATA]},
    }
    touched = {c for r in (*added, *removed) for c in r[:2]}
    scope = touched if chars is None else touched & set(chars)
    fa, fb = family_map(A["edges"], scope), family_map(B["edges"], scope)
    fam = {}
    for c in sorted(scope):
        gained, lost = sorted(fb.get(c, set()) - fa.get(c, set())), sorted(fa.get(c, set()) - fb.get(c, set()))
        if gained or lost:
            fam[c] = {"gained": gained, "lost": lost}
    out["family"] = {"chars_changed": len(fam), "gained": sum(len(v["gained"]) for v in fam.values()),
                     "lost": sum(len(v["lost"]) for v in fam.values())}
    if chars is not None:
        have = set(chars)
        out["chars"] = {
            "listed": len(have),
            "changed": {c: {"gained": [{"c": m, "in_list": m in have} for m in v["gained"]],
                            "lost": [{"c": m, "in_list": m in have} for m in v["lost"]]}
                        for c, v in fam.items()},
        }
    else:
        out["family"]["sample"] = dict(list(fam.items())[:50])
    return out


def check_against_manifests(d: dict, old_manifest: dict, new_manifest: dict) -> list[str]:
    """改动报告的增减与两份清单里的统计对不对得上；返回对不上的条目（空＝都对）。"""
    bad: list[str] = []
    a, b = old_manifest["edges_by_src_rel"], new_manifest["edges_by_src_rel"]
    by = d["edges"]["by_src_rel"]
    for k in sorted(set(a) | set(b) | set(by)):
        want = b.get(k, 0) - a.get(k, 0)
        got = by.get(k, {}).get("added", 0) - by.get(k, {}).get("removed", 0)
        if want != got:
            bad.append(f"{k}：清单差 {want:+d}，报告差 {got:+d}")
    for t in ("edges", "forms"):
        for side, m in (("old", old_manifest), ("new", new_manifest)):
            if d[t][side] != m["files"][f"core/{t}.tsv"]["rows"]:
                bad.append(f"{t} {side} 行数 {d[t][side]} ≠ 清单 {m['files'][f'core/{t}.tsv']['rows']}")
    return bad


def _u(c: str) -> str:
    return f"{c}(U+{ord(c):04X})" if len(c) == 1 else c


def render(d: dict) -> str:
    """改动报告（Markdown）。"""
    e = d["edges"]
    L = [f"# 关系库改动：{d['old']} → {d['new']}", "",
         f"- 边：{e['old']:,} → {e['new']:,}（多 {e['added']:,}，少 {e['removed']:,}，只改出处或备注 {e['changed_ref_or_note']:,}）",
         f"- 字对：新出现 {d['pairs']['new']:,} 对，消失 {d['pairs']['gone']:,} 对",
         f"- 未收形：{d['forms']['old']:,} → {d['forms']['new']:,}（多 {d['forms']['added']:,}，少 {d['forms']['removed']:,}）",
         f"- 族有变化的字：{d['family']['chars_changed']:,} 个（族里多了 {d['family']['gained']:,} 个成员，少了 {d['family']['lost']:,} 个）",
         "", "## 按来源和关系", "", "| 来源 | 关系 | 多 | 少 |", "|---|---|---:|---:|"]
    for k, v in e["by_src_rel"].items():
        src, rel = k.rsplit("|", 1)
        L.append(f"| {src} | {rel} | {v['added']:,} | {v['removed']:,} |")
    for title, rows in (("人定结论：新增", d["human"]["added"]), ("人定结论：撤掉", d["human"]["removed"])):
        if rows:
            L += ["", f"## {title}（{len(rows)} 条）", "", "| 字 | 字 | 关系 | 来源 | 说明 |", "|---|---|---|---|---|"]
            L += [f"| {_u(r[0])} | {_u(r[1])} | {r[2]}{'（有向）' if r[3] == '1' else ''} | {r[4]} | {r[7]} |" for r in rows]
    if "chars" in d:
        ch = d["chars"]["changed"]
        L += ["", f"## 对这份字表的影响（字表 {d['chars']['listed']:,} 字，其中 {len(ch)} 个字的族变了）", ""]
        if ch:
            L += ["「都在」＝对方也在字表里，这部书里两形并存；「候选」＝对方不在字表里，只是多（少）了一个候选。", "",
                  "| 字 | 族里多了 | 族里少了 |", "|---|---|---|"]

            def cell(items: list[dict]) -> str:
                return "、".join(f"{_u(x['c'])}{'〔都在〕' if x['in_list'] else '〔候选〕'}" for x in items) or "—"
            L += [f"| {_u(c)} | {cell(v['gained'])} | {cell(v['lost'])} |" for c, v in ch.items()]
    return "\n".join(L) + "\n"
