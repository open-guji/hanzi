# -*- coding: utf-8 -*-
"""命令行。

    python -m guji_hanzi diff <旧版> <新版> [--chars 字表文件] [--json]
    python -m guji_hanzi uchar check                      # 登记册自身的规矩
    python -m guji_hanzi uchar find <IDS>                 # 查重：已收字、登记册里同形的
    python -m guji_hanzi uchar add --zone draft --ids ⿰木孚 --first-seen 书:章:格 --exemplar <sha256> --by 某人
    python -m guji_hanzi uchar promote U+10C000 --by 某人  # 草稿转正
    python -m guji_hanzi uchar reserve U+1007CA --source daizhige   # 登记保留码位（避让表 config/uchar/reserved.tsv）
    python -m guji_hanzi uchar scan-corpus <目录>…        # 语料里两区内的码，没登记保留的列出来
    python -m guji_hanzi uchar scan <文本文件>…            # 文本里的私用码逐个归类
    python -m guji_hanzi uchar rewrite <文本文件>…         # 把已转正、已取代、已合并的码换成去向（原地改）
    python -m guji_hanzi zid check                        # zid 登记册（config/zid/）自身的规矩
    python -m guji_hanzi zid import-zibiao <han 目录> --by 某人   # 项目组字表的私用区字发 draft zid（可重跑）
    python -m guji_hanzi zid add --ids ⿰木孚 --by 某人      # 手工发一个 draft zid
    python -m guji_hanzi zid status 12 superseded --to U+31350    # 改状态（merged 用 --to Z7）
    python -m guji_hanzi site <输出目录> [--version V] [--old 上次导出目录]   # 字典网站静态分片


版本写清单里的版本号（`hanzi-6793f7864c8f`），`current` 指当前版，`pending` 指「当前版＋仓里小表现在的样子」。
字表文件：纯文本，里面出现的每个非空白字符算一个字（一行一字、连着写、带词频的 tsv 第一列都行）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .diff import PENDING, check_against_manifests, diff_versions, render
from .pack import read_manifest


def read_chars(p: Path) -> set[str]:
    out: set[str] = set()
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("#"):
            continue
        head = line.split("\t", 1)[0]
        out.update(c for c in head if not c.isspace())
    return out


def _uchar(args) -> int:
    from . import uchar as U
    rows = U.load(args.registry)
    act = args.action
    if act == "check":
        bad = U.validate(rows, U.load_fold() if args.fold else None)
        n = {z: sum(1 for r in rows if r.zone == z) for z in U.ZONES}
        if bad:
            print("登记册有问题：\n  " + "\n  ".join(bad), file=sys.stderr)
            return 1
        print(f"登记册没问题：正式区 {n['formal']} 个码，草稿区 {n['draft']} 个码")
        return 0
    if act in ("scan", "rewrite"):
        rc = 0
        for f in args.files:
            text = f.read_text(encoding="utf-8")
            if act == "scan":
                res = U.scan(text, rows)
                rc |= bool(res["foreign"] or res["unknown"] or res["withdrawn"])
                print(json.dumps({"file": str(f), **res}, ensure_ascii=False))
            else:
                new, n = U.rewrite(text, rows)
                if n:
                    f.write_text(new, encoding="utf-8", newline="")
                print(json.dumps({"file": str(f), "rewritten": n}, ensure_ascii=False))
        return int(rc)
    if act == "reserve":
        r = U.reserve(args.code_from, args.code_to, source=args.source, note=args.note)
        print(f"保留 {U.code(r.start)}–{U.code(r.end)}\t{r.source}")
        return 0
    if act == "scan-corpus":
        used = U.scan_corpus(args.paths)
        res = U.load_reserved()
        new = {k: n for k, n in used.items() if not U.is_reserved(int(k[2:], 16), res)}
        if args.reserve:
            # 登记册还没发码时，语料里两区内的码一定都是外来码；已发码的不能这样登
            issued = {r.pua for r in U.load(args.registry)}
            for k in new:
                if k in issued:
                    print(f"{k} 是我们发过的码，不登记保留", file=sys.stderr)
                    continue
                U.reserve(k, source=args.reserve, note=f"语料里已出现 {new[k]} 次（scan-corpus --reserve {U.today()}）")
            new = {k: n for k, n in new.items() if k in issued}
        print(json.dumps({"in_zones": used, "not_reserved": new}, ensure_ascii=False))
        return int(bool(new))
    # 下面三个要查已收字：要部件包（第一次用时按 sha 取）和部件折叠表
    from .db import HanziDB
    fold = U.load_fold()
    used = None
    if act in ("add", "promote"):
        if not args.corpus:
            print("发码前必须扫语料：用 --corpus <目录或文件> 指到各书文本和各整理本（可多个）", file=sys.stderr)
            return 2
        used = U.scan_corpus(args.corpus)
    need_index = act != "add" or args.zone == "formal" or args.check_unicode
    index = U.unicode_index(HanziDB.open(parts=True), fold) if need_index else None
    try:
        if act == "find":
            hit = U.find(args.ids, rows, index, fold)
            print(json.dumps({"ids": hit["ids"], "unicode": hit["unicode"],
                              "registry": [r.pua for r in hit["registry"]]}, ensure_ascii=False))
            return 0
        if act == "add":
            row = U.add(rows, args.zone, ids=args.ids, first_seen=args.first_seen, exemplar=args.exemplar,
                        by=args.by, near=args.near, xref=args.xref, glyph=args.glyph, note=args.note,
                        at=args.at, index=index, fold=fold, used=used)
        else:
            row = U.promote(rows, args.pua, by=args.by, index=index, at=args.at, ids=args.ids, near=args.near,
                            glyph=args.glyph, note=args.note, fold=fold, used=used)
    except U.UsedInCorpus as e:
        print(f"护栏拒发：{e}", file=sys.stderr)
        return 3
    except U.Duplicate as e:
        print(f"查重命中，没有发码：{e}", file=sys.stderr)
        return 2
    U.dump(rows, args.registry)
    print(f"{row.pua}\t{row.status}\t{row.ids}")
    return 0


def _zid(args) -> int:
    from . import zid as Z
    from .uchar import today
    reg = Z.load(args.root)
    at = getattr(args, "at", "") or today()
    if args.action == "check":
        bad = Z.validate(reg)
        if bad:
            print("zid 登记册有问题：\n  " + "\n  ".join(bad), file=sys.stderr)
            return 1
        n = {s: sum(1 for r in reg.rows if r.status == s) for s in Z.STATUSES}
        print(f"zid 登记册没问题：{len(reg.rows)} 个（" + "，".join(f"{k} {v}" for k, v in n.items() if v) + "）")
        return 0
    if args.action == "import-zibiao":
        st = Z.import_zibiao(reg, Z.read_zibiao(args.dir), src=args.src, by=args.by, at=at)
        if args.report:
            args.report.write_text("han_id\tunicode\tids\tencoded_as\n" + "".join(
                "\t".join(x) + "\n" for x in st["encoded"]), encoding="utf-8")
        print(f"新发 {st['new']}，已有跳过 {st['skipped']}，已有 Unicode 码不发 {len(st['encoded'])}，"
              f"与已有 zid 同形 {len(st['same_as'])}")
    elif args.action == "add":
        row = Z.add(reg, ids=args.ids, by=args.by, at=at, near=args.near, note=args.note)
        print(f"{Z.zname(row.zid)}\t{row.ids}")
    else:
        row = Z.set_status(reg, args.zid, args.status, args.to)
        print(f"{Z.zname(row.zid)}\t{row.status}\t{row.replaced_by}")
    bad = Z.validate(reg)
    if bad:
        print("改完不合规矩，没有写回：\n  " + "\n  ".join(bad), file=sys.stderr)
        return 1
    Z.dump(reg, args.root)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m guji_hanzi", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diff", help="两版关系库差在哪、影响哪些字")
    d.add_argument("old")
    d.add_argument("new")
    d.add_argument("--chars", type=Path, default=None, help="只报这份字表里的字（某部书的用字表）")
    d.add_argument("--json", action="store_true", help="出 json，不出 Markdown")
    d.add_argument("-o", "--out", type=Path, default=None, help="写到文件（缺省打到屏幕）")
    d.add_argument("--check", action="store_true", help="核对增减数与两份清单的统计对得上，对不上退出码 1")
    u = sub.add_parser("uchar", help="未收字登记册：校验、查重、发码、转正、扫文本")
    u.add_argument("--registry", type=Path, default=None, help="登记册文件（缺省 config/uchar/uchar.tsv）")
    us = u.add_subparsers(dest="action", required=True)
    c = us.add_parser("check")
    c.add_argument("--fold", action="store_true", help="同时核 IDS 已按部件折叠表规范化（要取折叠表）")
    us.add_parser("find").add_argument("ids")
    a = us.add_parser("add")
    a.add_argument("--zone", choices=["draft", "formal"], required=True)
    a.add_argument("--ids", required=True, help="IDS；草稿码认不出结构写 ? 并用 --note 描述")
    a.add_argument("--first-seen", required=True, help="首见出处 书:章:字格永久编号")
    a.add_argument("--exemplar", required=True, help="代表刻例图的 sha256")
    a.add_argument("--check-unicode", action="store_true", help="发草稿码时也查已收字（发正式码一定查）")
    pm = us.add_parser("promote")
    pm.add_argument("pua", help="要转正的草稿码，U+10Cxxx")
    for x in (a, pm):
        x.add_argument("--corpus", type=Path, action="append", default=[],
                       help="发码护栏：要扫的语料（书文本、各整理本的目录或文件，可多次给）；新码已在其中出现就拒发")
        x.add_argument("--by", required=True, help="登记人")
        x.add_argument("--near", default="", help="最近字")
        x.add_argument("--glyph", default="", choices=["", "auto", "hand", "none"])
        x.add_argument("--note", default="")
        x.add_argument("--at", default="", help="登记日期（缺省洛杉矶时间今天）")
    a.add_argument("--xref", default="", help="别家的编号 来源:编号，多个用分号隔开")
    pm.add_argument("--ids", default="", help="转正时改用的 IDS（草稿行写 ? 的必须给）")
    rv = us.add_parser("reserve", help="登记保留码位（外来码占着的），发码器会跳过")
    rv.add_argument("code_from", help="U+XXXX")
    rv.add_argument("code_to", nargs="?", default="", help="区间终点 U+XXXX（缺省只一个码）")
    rv.add_argument("--source", required=True, help="谁占着：daizhige、quanzike、wiki …")
    rv.add_argument("--note", default="")
    sc = us.add_parser("scan-corpus", help="扫语料里落在两区内的码；有没登记保留的就退出码 1")
    sc.add_argument("paths", nargs="+", type=Path)
    sc.add_argument("--reserve", default="", metavar="SOURCE",
                    help="把没登记的码全部登记为保留，source 写这个（如 quanzike、corpus）；发过的码除外")
    for name in ("scan", "rewrite"):
        us.add_parser(name).add_argument("files", nargs="+", type=Path)
    z = sub.add_parser("zid", help="zid（open-hanzi-id）未收字登记册：校验、从字表发号、手工发号、改状态")
    z.add_argument("--root", type=Path, default=None, help="登记册目录（缺省 config/zid/）")
    zs = z.add_subparsers(dest="action", required=True)
    zs.add_parser("check")
    zi = zs.add_parser("import-zibiao")
    zi.add_argument("dir", type=Path, help="字表 jsonl 目录（han_*.jsonl／dict_*.jsonl）")
    zi.add_argument("--src", default="zibiao:20261212", help="xref 的来源标签")
    zi.add_argument("--report", type=Path, default=None, help="已有 Unicode 码、没发号的字列到这个 tsv")
    za = zs.add_parser("add")
    za.add_argument("--ids", required=True)
    za.add_argument("--near", default="")
    za.add_argument("--note", default="")
    for x in (zi, za):
        x.add_argument("--by", required=True)
        x.add_argument("--at", default="", help="登记日期（缺省洛杉矶时间今天）")
    zt = zs.add_parser("status")
    zt.add_argument("zid", type=int)
    zt.add_argument("status")
    zt.add_argument("--to", default="", help="去向：superseded 写 U+XXXX，merged 写 Z<n>")
    st = sub.add_parser("site", help="导出字典网站的静态分片（按内容命名，见 guji_hanzi/site.py）")
    st.add_argument("out", type=Path)
    st.add_argument("--version", default="", help="库版本，缺省当前版")
    st.add_argument("--old", type=Path, default=None, help="上次导出的目录：列出这次要上传的文件")
    args = ap.parse_args(argv)
    if args.cmd == "site":
        from . import site
        from .db import HanziDB
        db = HanziDB.open(version=args.version or None, parts=True)
        m = read_manifest(args.version or None)
        from .uchar import REGISTRY, hanzi_root
        root = hanzi_root()
        res = site.export(db, args.out, release=m.get("release", ""), registry=root / REGISTRY,
                          exemplars=root / REGISTRY.parent / "exemplar")
        print(f"{res['version']}：{res['chars']} 字、{res['files_n']} 个文件、{res['bytes']:,} 字节 → {args.out}"
              f"（入口 {res['index']}）", file=sys.stderr)
        if args.old:
            ch = site.changed_files(args.old, args.out)
            print("\n".join(ch))
            print(f"要上传 {len(ch)} 个文件", file=sys.stderr)
        return 0
    if args.cmd == "zid":
        return _zid(args)
    if args.cmd == "uchar":
        if args.action == "add" and not args.glyph:
            args.glyph = "none"
        return _uchar(args)
    ver = lambda v: "" if v == "current" else v       # noqa: E731
    res = diff_versions(ver(args.old), ver(args.new), chars=read_chars(args.chars) if args.chars else None)
    if args.check:
        if PENDING in (args.old, args.new):
            raise SystemExit("pending 没有清单，不能 --check")
        bad = check_against_manifests(res, read_manifest(ver(args.old) or None), read_manifest(ver(args.new) or None))
        if bad:
            print("改动报告与清单对不上：\n  " + "\n  ".join(bad), file=sys.stderr)
            return 1
        print(f"{res['old']} → {res['new']}：增减数与两份清单的统计对得上", file=sys.stderr)
    text = (json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True) + "\n") if args.json else render(res)
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
