# -*- coding: utf-8 -*-
"""命令行：`python -m guji_hanzi diff <旧版> <新版> [--chars 字表文件] [--json]`。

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
    args = ap.parse_args(argv)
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
