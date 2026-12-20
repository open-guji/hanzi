# -*- coding: utf-8 -*-
"""命令行。

    python -m guji_hanzi diff <旧版> <新版> [--chars 字表文件] [--json]
    python -m guji_hanzi zid check                        # zid 登记册（config/zid/）自身的规矩
    python -m guji_hanzi zid import-zibiao <han 目录> --by 某人   # 项目组字表的私用区字发 draft zid（可重跑）
    python -m guji_hanzi zid add --ids ⿰木孚 --by 某人      # 手工发一个 draft zid
    python -m guji_hanzi zid status 12 superseded --to U+31350    # 改状态（merged 用 --to Z7）
    python -m guji_hanzi site <输出目录> [--version V] [--old 上次导出目录] [--glyph-index g/index.<sha>.json]   # 字典网站静态分片
    python -m guji_hanzi glyphs <svg 的 zip 或目录> <输出目录> [--version V] [--verify]   # 来源字形图包（g/），独立于库版本
    python -m guji_hanzi bundle <目录> <输出.tar.gz>        # 确定性打包，打印 sha256（传 R2 用）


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


def _zid(args) -> int:
    from . import zid as Z
    reg = Z.load(args.root)
    at = getattr(args, "at", "") or Z.today()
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
        for z, i, c in st["now_encoded"]:
            print(f"  注意：{Z.zname(z)} {i} 现在有 Unicode 码 {c}，状态没动，请定")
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
    z = sub.add_parser("zid", help="zid（open-hanzi-id）未收字登记册：校验、从字表发号、手工发号、改状态")
    z.add_argument("--root", type=Path, default=None, help="登记册目录（缺省 config/zid/）")
    zs = z.add_subparsers(dest="action", required=True)
    zs.add_parser("check")
    zi = zs.add_parser("import-zibiao")
    zi.add_argument("dir", type=Path, help="字表 jsonl 目录（han_*.jsonl／dict_*.jsonl）")
    zi.add_argument("--src", default="zibiao:20261215", help="xref 的来源标签")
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
    st.add_argument("--font", type=Path, default=None, help="basic 字体的 woff2（拷进 f/，索引 font 键）")
    st.add_argument("--old", type=Path, default=None, help="上次导出的目录：列出这次要上传的文件")
    st.add_argument("--glyph-index", default="", help="字形包的清单文件名（glyphs 命令的输出），索引 glyph 键记它")
    g = sub.add_parser("glyphs", help="来源字形图包：SVG → 按字分片的 deflate 文件（见 guji_hanzi/glyphs.py）")
    g.add_argument("src", type=Path)
    g.add_argument("out", type=Path)
    g.add_argument("--version", default="", help="取字形主人的库版本，缺省当前版")
    g.add_argument("--verify", action="store_true", help="每片编完解回去与原文件逐字节核对")
    b = sub.add_parser("bundle", help="把导出目录打成确定性 tar.gz")
    b.add_argument("src", type=Path)
    b.add_argument("dest", type=Path)
    args = ap.parse_args(argv)
    if args.cmd == "bundle":
        from .bundle import bundle
        print(bundle(args.src, args.dest))
        return 0
    if args.cmd == "glyphs":
        from . import glyphs
        from .db import HanziDB
        res = glyphs.pack(args.src, HanziDB.open(version=args.version or None, parts=True), args.out, verify=args.verify)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "site":
        from . import site
        from .db import HanziDB
        db = HanziDB.open(version=args.version or None, parts=True)
        m = read_manifest(args.version or None)
        from . import hanzi_root
        from .zid import DIR as ZID_DIR
        res = site.export(db, args.out, release=m.get("release", ""), zid_root=hanzi_root() / ZID_DIR, font=args.font,
                          glyph_index=args.glyph_index)
        print(f"{res['version']}：{res['chars']} 字、{res['files_n']} 个文件、{res['bytes']:,} 字节 → {args.out}"
              f"（入口 {res['index']}）", file=sys.stderr)
        if args.old:
            ch = site.changed_files(args.old, args.out)
            print("\n".join(ch))
            print(f"要上传 {len(ch)} 个文件", file=sys.stderr)
        return 0
    if args.cmd == "zid":
        return _zid(args)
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
