# -*- coding: utf-8 -*-
"""生成 basic 字体 open-hanzi-basic：zid → 第 16 平面码位（U+100000 + zid − 1）的字形。

    python scripts/build_basic_font.py --han-dir <han_*.jsonl 目录> --source JusongMinchoExt1-Regular.otf --out open-hanzi-basic.otf

- 字形来源：沮诵明朝擴1（SIL OFL 1.1），它的私用区字形按项目组字表的第 15 平面码（U+F0000 起）排；
  这里用 `xref/zbpua.tsv`（zid → 字表私用码）找到字形，改挂到该 zid 的 basic 码位。
  登记册还没有 zbpua 的旧版本退回 `xref/han.tsv`（zid → 字表 id）＋ `--han-dir` 里字表的 `ch`。
- 码位以 `config/zid/font/open-hanzi-basic.tsv` 为准，不在脚本里写死基址（只收 draft／assigned），没有字形的 zid 不进字体，页面显示虚线框。
- 同一个 zid 对应多个字表 id 时取第一个有字形的。
- 脚本跑完逐个核对：新码位的 cmap、字宽、字形轮廓（按绘制指令）与来源完全一致，且码位 ↔ zid 与登记册一致；有一处不一致就退出码 1。
- 字体名「Open Hanzi Basic」，不用来源字体的名字；许可跟随来源（OFL 1.1），版权行保留。
- `--mark`：把登记册里的 `glyph` 同步成 src／none，网站据此知道哪些 zid 有字形可显示。
- 需要 fontTools（`pip install fonttools`），不属于 guji_hanzi 包，只在做字体时用。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guji_hanzi import zid as Z  # noqa: E402


def han_codes(han_dir: Path) -> dict[str, int]:
    """字表 id → 它的私用码位。"""
    out: dict[str, int] = {}
    for p in sorted(han_dir.glob("han_*.jsonl")):
        for ln in p.read_text(encoding="utf-8").splitlines():
            d = json.loads(ln)
            ch = d.get("ch", "")
            if len(ch) == 1 and 0xF0000 <= ord(ch) <= 0xFFFFD and d.get("id"):
                out[d["id"]] = ord(ch)
    return out


def plan(reg: Z.Registry, han: dict[str, int], src_cmap: dict[int, str]) -> dict[int, int]:
    """basic 码位 → 来源码位（只含来源字体有字形、且登记册里该 zid 进 basic 字体的）。

    来源字体的码位是项目组字表的私用码：优先用 `xref/zbpua`（zid → 字表私用码，只对登记它的那版字表有效），
    登记册里没有 zbpua 时（旧登记册）退回 `xref/han` ＋ `--han-dir` 里的字表。"""
    basic = {z: int(pua[2:], 16) for z, pua in reg.fonts[Z.BASIC_FONT]}
    first: dict[int, int] = {}
    for z, code, _src in sorted(reg.xref.get("zbpua", [])):
        cp = int(code[2:], 16)
        if z in basic and cp in src_cmap and z not in first:
            first[z] = cp
    for z, code, _src in sorted(reg.xref.get("han", [])):
        cp = han.get(code)
        if z in basic and z not in first and cp in src_cmap and "zbpua" not in reg.xref:
            first[z] = cp
    return {basic[z]: cp for z, cp in sorted(first.items())}


def outline(font: TTFont, glyph: str):
    pen = DecomposingRecordingPen(font.getGlyphSet())
    font.getGlyphSet()[glyph].draw(pen)
    return pen.value


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--han-dir", type=Path, default=None, help="字表 jsonl 目录；登记册有 xref/zbpua 时不需要")
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--version", default="0.1", help="字体版本号")
    ap.add_argument("--woff2", type=Path, default=None, help="另存一份 woff2（网站用，要装 brotli）")
    ap.add_argument("--mark", action="store_true",
                    help="核对通过后，把登记册里有字形的 zid 的 glyph 写成 src、没有的写成 none（原地改 config/zid/zid.tsv）")
    args = ap.parse_args()

    reg = Z.load()
    problems = Z.validate(reg)
    if problems:
        print("登记册有问题，先跑 zid check：\n  " + "\n  ".join(problems[:5]), file=sys.stderr)
        return 1
    if args.han_dir is None and "zbpua" not in reg.xref:
        print("登记册没有 xref/zbpua，要给 --han-dir", file=sys.stderr)
        return 1
    han = han_codes(args.han_dir) if args.han_dir else {}
    src = TTFont(args.source)
    src_cmap = src.getBestCmap()
    mapping = plan(reg, han, src_cmap)

    # 改 cmap：只留一个 format 12 子表（Windows UCS-4），新码位 → 来源字形
    new_map = {new: src_cmap[old] for new, old in mapping.items()}
    sub = CmapSubtable.newSubtable(12)
    sub.platformID, sub.platEncID, sub.language = 3, 10, 0
    sub.cmap = dict(new_map)
    src["cmap"].tables = [sub]
    opt = Options()
    opt.glyph_names = True
    opt.notdef_outline = True
    opt.name_IDs = ["*"]
    opt.layout_features = []
    opt.drop_tables += ["vhea", "vmtx"]
    s = Subsetter(opt)
    s.populate(unicodes=list(new_map))
    s.subset(src)

    nm = src["name"]
    for rec in list(nm.names):
        if rec.nameID in (1, 3, 4, 6, 16, 17, 7):
            nm.removeNames(nameID=rec.nameID)
    for pid, eid, lid in ((3, 1, 0x409), (1, 0, 0)):
        nm.setName("Open Hanzi Basic", 1, pid, eid, lid)
        nm.setName("Regular", 2, pid, eid, lid)
        nm.setName(f"{args.version};OHZ;OpenHanziBasic-Regular", 3, pid, eid, lid)
        nm.setName("Open Hanzi Basic", 4, pid, eid, lid)
        nm.setName("OpenHanziBasic-Regular", 6, pid, eid, lid)
    src["head"].fontRevision = float(args.version)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    src.save(args.out)

    # 逐个核对
    orig = TTFont(args.source)
    out = TTFont(args.out)
    ocm, ncm = orig.getBestCmap(), out.getBestCmap()
    by_pua = {int(p[2:], 16): z for z, p in reg.fonts[Z.BASIC_FONT]}
    bad = []
    for new, old in mapping.items():
        z = by_pua.get(new)
        if z is None:
            bad.append(f"U+{new:X} 与登记册不符")
            continue
        g0, g1 = ocm[old], ncm.get(new)
        if g1 is None:
            bad.append(f"U+{new:X}（Z{z}）不在新字体里")
        elif orig["hmtx"][g0][0] != out["hmtx"][g1][0] or outline(orig, g0) != outline(out, g1):
            bad.append(f"Z{z} U+{new:X} 字形与来源 U+{old:X} 不一致")
    extra = set(ncm) - set(mapping)
    if extra:
        bad.append(f"新字体里多出码位：{sorted(hex(c) for c in extra)[:5]}")
    n_all = sum(1 for r in reg.rows if r.status in Z.WRITABLE)
    print(f"{args.out}：{len(mapping)} 个字形（登记册可用 zid {n_all} 个，没有字形 {n_all - len(mapping)} 个）")
    if bad:
        print("核对不一致：\n  " + "\n  ".join(bad[:10]), file=sys.stderr)
        return 1
    print("核对通过：码位、字宽、轮廓与来源逐个一致，码位 ↔ zid 与登记册一致")
    if args.woff2:
        out.flavor = "woff2"
        out.save(args.woff2)
        print(f"woff2：{args.woff2}（{args.woff2.stat().st_size:,} 字节）")
    if args.mark:
        have = {by_pua[new] for new in mapping}
        n = Z.set_glyphs(reg, {r.zid: ("src" if r.zid in have else "none") for r in reg.rows if r.glyph in ("none", "src")})
        Z.dump(reg)
        print(f"登记册 glyph 已更新 {n} 行（有字形 {len(have)} 个写 src）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
