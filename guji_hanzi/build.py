# -*- coding: utf-8 -*-
"""构建：原始资料（`src/`）＋本仓 `config/` → 两个包的规范 tsv ＋ 清单（总设计 §6.1、B7）。

    from guji_hanzi.build import build, publish
    m = build(src_dir, cfg_dir, out_dir)     # out_dir/{core,parts}/*.tsv ＋ manifest.json
    publish(out_dir, repo_root)              # 核心包与清单写进 config/hanzi/，部件包放进本机 blob 缓存

- 构建不联网。原始资料两种取法：`fetch_raw(清单, src_dir)` 按某版清单记的 sha 从公开域名取回当时那一份
  （重建旧版、核对可复现用这个）；`fetch_sources(src_dir)` 从上游下载最新的（出新版用这个）。
  缺了哪个就跳过哪个来源，`stats.missing` 里记下。
- 清单里没有时间戳：同一份输入 ⇒ tsv 与清单逐字节相同（验收 A3），进 git 也不会无谓地变。
- sqlite 不在这里出，各机由 `pack.ensure()` 从 tsv 灌（几秒）。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

from . import importers as I
from . import schema as S
from .ids import leaves

#: 清单格式的代号。3（2026-11-30）起清单多三段：`inputs`（构建读的小表各自的 sha）、`release`（发布号）、
#: `prev`（上一版的版本号）。内容指纹只由 `files` 算，这三段不影响版本号。
#: 4（2026-12-11）起部件包多一张 `charsrc`（IRG 各地源编号、五笔、仓颉），给字典网站用。
#: 5（2026-12-13）起字表的私用区字（外来私用码）带的 IDS 进 `ids`（src `local:zibiao`）；
#: 字表的 IRG 工作集流水号、国标区位随 `zibiao-codes.tsv` 进 `charsrc`（新资料才有，旧资料重建不变）。
#: 6（2026-12-15）起库里不再以字表私用码为键：字表私用字的 IDS 不进 `ids`、私用字的编号不进 `charsrc`
#: （都归 zid 登记册），`forms.ref` 写 zid（`Z<n>`，靠 `config/zid/xref/zbpua.tsv`）。
#: 7（2026-12-20）起 `charsrc` 多两种编号：`prop`（字表带的台湾提案本 T1–T24 编号，Unihan 已有的去掉）和 `age`
#: （Unicode 版本，取官方 DerivedAge）；字表的 G 提案编号认 `book_source.ch_ma`（新字表的键，旧的叫 `ch`）。
BUILDER_VERSION = 7
#: 这一版起以 zid 为键。
ZID_KEYED_SINCE = 6
#: 这一版起 `charsrc` 有 `prop`、`age`。
PROP_AGE_SINCE = 7
#: 字表私用字的 IDS 从这一版清单格式起进 `ids`。
ZIBIAO_IDS_SINCE = 5
#: 字表 jsonl 的文件名：12-06 版 `dict_*.jsonl`，12-12 版 `han/han_*.jsonl`。
ZIBIAO_GLOBS = ("dict_*.jsonl", "han_*.jsonl")
#: 核心包与清单在仓里的位置。
HANZI_CFG = Path("config") / "hanzi"
#: 字统网派生族的原始资料文件（由 `zi_jsonl()` 从缓存目录汇总，不是上游下载的）。
ZI_FILE = "zi-families.jsonl"
#: 项目组字表（`local:zibiao`）的原始资料：由 `zibiao_condense()` 从整理团队给的 jsonl 压缩而来。
ZIBIAO_FILE = "zibiao.jsonl"
#: 项目组字表的输入码（五笔、仓颉）与编号（IRG 工作集流水号 `irgws`、国标区位 `gb`）：由 `zibiao_codes()`
#: 从同一份 jsonl 抽出，清单格式 4 起进 `charsrc`。
ZIBIAO_CODES_FILE = "zibiao-codes.tsv"
#: Unicode DerivedAge（每个字首次收入的版本），清单格式 7 起进 `charsrc`。
AGE_FILE = "unicode-DerivedAge.txt"
#: 构建读的本仓小表（相对 `config/`）。它们天天有人往里加行，不在清单的 `raw` 里；
#: 发布时各留一份快照在 `config/hanzi/inputs/<版本>/`，以后才能逐字节重建那一版（见 `frozen_inputs`）。
CFG_INPUTS = ("variants/local_edges.json", "variants/never_group.json", "zid/xref/zbpua.tsv")
INPUTS_DIR = "inputs"


def data_root() -> Path:
    home = Path(os.environ.get("GUJI_DATA_HOME") or Path.home() / ".guji-data")
    return home / "_shared" / "hanzi"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "open-guji hanzi"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def fetch_sources(src_dir: Path, force: bool = False) -> list[str]:
    """按 `schema.SRC_FILES` 下载缺的原始资料；Unihan.zip 只解出 `UNIHAN_PARTS` 几个文本文件。"""
    src_dir.mkdir(parents=True, exist_ok=True)
    got: list[str] = []
    unihan: zipfile.ZipFile | None = None
    for name, url in S.SRC_FILES.items():
        dest = src_dir / name
        if dest.exists() and not force:
            continue
        if name.startswith("unihan-"):
            if unihan is None:
                unihan = zipfile.ZipFile(io.BytesIO(_get(url)))
            data = unihan.read(name[len("unihan-"):])
        else:
            data = _get(url)
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        got.append(name)
    return got


def fetch_raw(manifest: dict, src_dir: Path, fetch=None) -> list[str]:
    """按清单 `raw` 段记的 sha 取回那一版用的原始资料（R2 公开域名，不要令牌），逐个核 sha。

    上游的文件会变（Unihan 换版、cjkvi 改表），`fetch_sources` 取到的不一定是当时那份；
    要逐字节重建某一版，只能用这个。已在 `src_dir` 且 sha 对的不再下载。返回这次新下载的文件名。"""
    from .pack import blob_url
    src_dir = Path(src_dir)
    src_dir.mkdir(parents=True, exist_ok=True)
    got: list[str] = []
    for name, f in sorted(manifest.get("raw", {}).items()):
        dest = src_dir / name
        if dest.exists() and sha256_file(dest) == f["sha256"]:
            continue
        data = (fetch or _get)(blob_url(f["sha256"]))
        if hashlib.sha256(data).hexdigest() != f["sha256"]:
            raise ValueError(f"原始资料 {name} 下载内容的 sha256 对不上清单")
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        got.append(name)
    return got


def _zi_chars(items, old_key: str) -> list[str]:
    """字表一栏（diff／simp／tongjia）→ 字列表。2026-12-06 版条目是 `{unicode, ch}`，
    11-29 版是 `{diff_id, diff_ch}`／`{simp_id, simp_ch}`；两种都认，同一栏里以新键为先。"""
    return [x.get("ch") or x.get(old_key) for x in items or () if x.get("ch") or x.get(old_key)]


def _zibiao_files(jsonl_dir: Path) -> list[Path]:
    d = Path(jsonl_dir)
    return sorted({f for g in ZIBIAO_GLOBS for f in d.glob(g)}, key=lambda f: f.name)


def zibiao_condense(jsonl_dir: Path, dest: Path) -> dict:
    """整理团队给的字表 jsonl（`dict_*.jsonl`／`han_*.jsonl`，一字一行）→ 一个压缩过、排好序的 `zibiao.jsonl`。

    只留构建要用的：有异体 `diff`／简体 `simp`／通假 `tong` 的字头，和全部私用区字（带 IDS，未收字的形靠它认）。
    每行 `{"ch","u","diff":[字…],"simp":[字…],"tong":[字…]}`，私用区行另有 `ids`。同一输入逐字节同一输出。"""
    out: list[dict] = []
    seen = 0
    for f in _zibiao_files(jsonl_dir):
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            seen += 1
            ch = d.get("ch", "")
            diff = _zi_chars(d.get("diff"), "diff_ch")
            simp = _zi_chars(d.get("simp"), "simp_ch")
            tong = _zi_chars(d.get("tongjia"), "tongjia_ch")
            pua = len(ch) == 1 and I.is_pua(ch)
            if not (diff or simp or tong or pua):
                continue
            row = {"ch": ch, "u": d.get("unicode", "")}
            if pua:
                row["ids"] = d.get("ids") or []
            if diff:
                row["diff"] = diff
            if simp:
                row["simp"] = simp
            if tong:
                row["tong"] = tong
            out.append(row)
    out.sort(key=lambda r: (r["u"], r["ch"]))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in out),
                    encoding="utf-8", newline="\n")
    return {"rows_in": seen, "rows_out": len(out)}


def zibiao_codes(jsonl_dir: Path, dest: Path) -> dict:
    """字表 jsonl（`dict_*.jsonl`／`han_*.jsonl`）→ `zibiao-codes.tsv`：每行 `字\t码表\t码`，按字、码表、码排序去重。
    同一输入逐字节同一输出。码表：

    - `wubi`、`cangjie`：`input_code` 里的输入码，一律小写；
    - `irgws`：`IRG_code` 的 IRG 工作集流水号，写成 `WS2024-02701`（键是轮次，值是字符串或数组，两种都认）；
    - `gb`：`book_source.ch_ma.proposal`（旧版叫 `ch`）的国标区位，写成 `G0-5027`（name 是 G 源字面，se_num 是四位区位；
      num 是由区位算出的序号，不收）；
    - `prop`：`book_source.ch_tw.proposal` 的台湾提案本编号，写成 `T1-7125`（12-20 版字表起才有）。"""
    rows: set[tuple[str, str, str]] = set()
    for f in _zibiao_files(jsonl_dir):
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            ch = d.get("ch", "")
            if len(ch) != 1:
                continue
            for kind in I.CODE_KINDS:
                for code in (d.get("input_code") or {}).get(kind) or ():
                    if isinstance(code, str) and code.strip() and "\t" not in code:
                        rows.add((ch, kind, code.strip().lower()))
            for rnd, vals in sorted((d.get("IRG_code") or {}).items()):
                for v in ([vals] if isinstance(vals, str) else vals or ()):
                    code = f"{rnd}-{str(v).strip()}"
                    if I.NUM_RE["irgws"].fullmatch(code):
                        rows.add((ch, "irgws", code))
            for p in I.proposals(d, "ma"):
                code = f"{p.get('name', '')}-{p.get('se_num', '')}"
                if I.NUM_RE["gb"].fullmatch(code):
                    rows.add((ch, "gb", code))
            for p in I.proposals(d, "tw"):
                code = f"{p.get('name', '')}-{str(p.get('se_num', '')).upper()}"
                if I.NUM_RE["prop"].fullmatch(code):
                    rows.add((ch, "prop", code))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("".join(f"{a}\t{b}\t{c}\n" for a, b, c in sorted(rows)), encoding="utf-8")
    return {"rows": len(rows), "chars": len({r[0] for r in rows})}


def zi_jsonl(zi_dir: Path, dest: Path) -> int:
    """字统网缓存目录（`U+XXXX.json`）→ 一个排好序的 jsonl：q、一跳族、逐节点判断与连线（不留取的时间）。

    放进原始资料，跟版本一起进 R2：查一次全队共享，不用每台机器重查。已有的 dest 会并进来。"""
    fams: dict[str, dict] = {}
    if dest.exists():
        for line in dest.read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            fams[d["q"]] = d
    for f in sorted(Path(zi_dir).glob("U+*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("q") and d.get("fam") is not None:
            d.pop("ts", None)
            d["fam"] = sorted(d["fam"])
            fams[d["q"]] = d
    dest.write_text("".join(json.dumps(fams[q], ensure_ascii=False, sort_keys=True) + "\n"
                            for q in sorted(fams)), encoding="utf-8")
    return len(fams)


def _cell(v) -> str:
    if isinstance(v, float):
        return repr(v)
    return str(v).replace("\t", " ").replace("\n", " ").replace("\r", " ")


def _norm_edge(r: tuple) -> tuple:
    """无向边按码位排成 a<b。"""
    a, b, rel, directed, *rest = r
    if not directed and (a > b):
        a, b = b, a
    return (a, b, rel, int(directed), *rest)


def _dedupe_edges(rows: list[tuple]) -> list[tuple]:
    """同 (a, b, rel, directed, src, sense) 只留一行，ref／note 合并去重。"""
    acc: dict[tuple, list[set[str]]] = {}
    for r in map(_norm_edge, rows):
        refs = acc.setdefault(r[:6], [set(), set()])
        if r[6]:
            refs[0].add(r[6])
        if r[7]:
            refs[1].add(r[7])
    return [(*k, ";".join(sorted(v[0])), " | ".join(sorted(v[1]))) for k, v in acc.items()]


def _dedupe_forms(rows: list[tuple]) -> list[tuple]:
    acc: dict[tuple, set[str]] = {}
    for key, regular, src, ref in rows:
        acc.setdefault((key, regular, src), set()).add(ref)
    return [(*k, ";".join(sorted(v))) for k, v in acc.items()]


def _comps(ids_rows: list[tuple], vt: dict[str, str]) -> list[tuple]:
    """直接部件：主套 IDS（yibai:lv1，全部写法）的叶子，depth=1。多层部件查询时现算（`db.components`）。
    部件在 vt 里有折叠形的另记一行（folded=1），按折叠形也能查到。"""
    direct: dict[str, set[str]] = {}
    for ch, src, seq, _ in ids_rows:
        if src != "yibai:lv1":
            continue
        for p in leaves(seq):
            if p != ch:
                direct.setdefault(ch, set()).add(p)
    out: list[tuple] = []
    for ch, parts in direct.items():
        out += [(ch, p, 1, 0) for p in parts]
        out += [(ch, f, 1, 1) for f in {vt[p] for p in parts if p in vt} - parts]
    return out


def collect(src: Path, cfg: Path, builder: int = BUILDER_VERSION) -> tuple[dict[str, list[tuple]], dict]:
    """读原始资料与本仓表 → `{表: 行}`（形近对不在内，见 `schema.NEAR_FILES`）、统计。

    `builder` 小于某表的 `schema.SINCE_BUILDER` 时不读那张表的资料、不记它的统计，旧版才能逐字节重建。"""
    tables: dict[str, list[tuple]] = {t: [] for t in S.TABLES if t != "near"}
    stats: dict = {}
    missing: list[str] = []
    used_src: set[str] = set()

    def text(name: str) -> str | None:
        p = src / name
        if p.exists():
            return p.read_text(encoding="utf-8-sig")
        missing.append(name)
        return None

    edges = tables["edges"]
    zibiao_ids: list[tuple] = []

    if (t := text("unihan-Unihan_Variants.txt")) is not None:
        rows, stats["unihan_variants"] = I.unihan_variants(t)
        edges += rows
        stats["unihan_version"] = next((h.split("Version")[-1].strip() for h in t.splitlines()[:5]
                                        if "Unicode Version" in h), "")
        used_src.update(k for k in S.SOURCES if k.startswith("unihan:") and k != I.IRG_TAG)
    texts = [t for n in S.UNIHAN_PARTS[1:] if (t := text(f"unihan-{n}")) is not None]
    if texts:
        rows, stats["unihan_chars"] = I.unihan_chars(texts)
        tables["chars"] += rows
        used_src.add("unihan")
    want_charsrc = builder >= S.SINCE_BUILDER["charsrc"]
    if want_charsrc and (src / "unihan-Unihan_IRGSources.txt").exists():
        rows, stats["unihan:irg"] = I.unihan_irg(
            (src / "unihan-Unihan_IRGSources.txt").read_text(encoding="utf-8-sig"))
        tables["charsrc"] += rows
        used_src.add(I.IRG_TAG)
    if want_charsrc and (src / ZIBIAO_CODES_FILE).exists():
        rows, stats["zibiao-codes"] = I.zibiao_codes((src / ZIBIAO_CODES_FILE).read_text(encoding="utf-8"),
                                                  drop_pua=builder >= ZID_KEYED_SINCE)
        if builder >= PROP_AGE_SINCE:
            # Unihan 已有的 T 源编号不再重复记成 prop，只留 Unihan 没有的提案本编号
            have = {(r[0], r[2]) for r in tables["charsrc"] if r[1] == "irg:T"}
            dup = {r for r in rows if r[1] == "prop" and (r[0], r[2]) in have}
            rows = [r for r in rows if r not in dup]
            stats["zibiao-codes"]["prop_in_unihan"] = len(dup)
        else:
            rows = [r for r in rows if r[1] != "prop"]
        tables["charsrc"] += rows
        used_src.add(I.ZIBIAO_TAG)
    if builder >= PROP_AGE_SINCE and (src / AGE_FILE).exists():
        rows, stats["unicode:DerivedAge"] = I.derived_age((src / AGE_FILE).read_text(encoding="utf-8"),
                                                          [r[0] for r in tables["chars"]])
        tables["charsrc"] += rows
        used_src.add(I.AGE_TAG)

    for fname, tag in (("cjkvi-twedu-variants.txt", "twedu"), ("cjkvi-hydzd-variants.txt", "hydzd"),
                       ("cjkvi-hydzd-borrowed.txt", "hydzd-borrowed"),
                       ("cjkvi-dypytz-variants.txt", "dypytz"),
                       ("cjkvi-cjkvi-simplified.txt", "cjkvi-simplified")):
        if (t := text(fname)) is not None:
            rows, forms, stats[tag] = I.cjkvi_variants(t, tag)
            edges += rows
            tables["forms"] += forms
            used_src.add(tag)

    if (t := text("yitizi-index.js")) is not None:
        rows, stats["yitizi"] = I.yitizi(t)
        edges += rows
        used_src.add("yitizi")

    dt, rt = text("charcomp-dt.jsonl"), text("charcomp-rt.jsonl")
    if dt is not None and rt is not None:
        rows, stats["charcomp:rt"] = I.charcomp_rt(dt.splitlines(), rt.splitlines())
        edges += rows
        used_src.add("charcomp:rt")
    vt: dict[str, str] = {}
    if (t := text("charcomp-vt.json")) is not None:
        vt = {k: v for k, v in json.loads(t).items() if v and v != k}
        stats["charcomp:vt"] = {"folds": len(vt)}
        used_src.add("charcomp:vt")

    if (src / ZI_FILE).exists():
        docs = [json.loads(x) for x in (src / ZI_FILE).read_text(encoding="utf-8").splitlines() if x]
        rows, forms, stats["zi"] = I.zi_cache(docs)
        edges += rows
        tables["forms"] += forms
        used_src.update({"zi"} | {r[4] for r in rows})

    if (src / ZIBIAO_FILE).exists():
        docs = [json.loads(x) for x in (src / ZIBIAO_FILE).read_text(encoding="utf-8").splitlines() if x]
        zid_of = None
        if builder >= ZID_KEYED_SINCE:
            zid_of = {}
            if (p := cfg / "zid" / "xref" / "zbpua.tsv").exists():
                for ln in p.read_text(encoding="utf-8").splitlines()[1:]:
                    z, code, _s = ln.split("\t")
                    zid_of[code] = int(z)
        rows, forms, stats["local:zibiao"] = I.zibiao_rows(docs, zid_of)
        edges += rows
        tables["forms"] += forms
        used_src.add(I.ZIBIAO_TAG)
        if ZIBIAO_IDS_SINCE <= builder < ZID_KEYED_SINCE:
            zibiao_ids, stats["local:zibiao"]["ids"] = I.zibiao_ids(docs)

    if (p := cfg / "variants" / "local_edges.json").exists():
        rows, stats["local:keben"] = I.local_edges(json.loads(p.read_text(encoding="utf-8")))
        edges += rows
        used_src.update(r[4] for r in rows)
    if (p := cfg / "variants" / "never_group.json").exists():
        rows, stats["local:never"] = I.never_group(json.loads(p.read_text(encoding="utf-8")))
        edges += rows
        used_src.add("local:never")
    used_src.update(S.NEAR_FILES)

    if (t := text("yibai-ids_lv1.txt")) is not None:
        tables["ids"] = sorted(set(I.ids_yibai(t, "yibai:lv1")))
        used_src.add("yibai:lv1")
    tables["ids"] = sorted(set(tables["ids"]) | set(zibiao_ids))

    tables["comps"] = _comps(tables["ids"], vt)
    tables["edges"] = _dedupe_edges(edges)
    tables["forms"] = _dedupe_forms(tables["forms"])
    tables["charsrc"] = sorted(set(tables["charsrc"]))
    tables["sources"] = [(k, v["name"], v["url"], v["license"], v["tier"], v.get("note", ""))
                         for k, v in S.SOURCES.items() if k in used_src]
    stats["missing"] = missing
    return tables, stats


def _sort_key(row: tuple) -> tuple:
    return tuple((0, v, "") if isinstance(v, (int, float)) else (1, 0, v) for v in row)


def write_tsv(rows: list[tuple], cols: tuple[str, ...], p: Path) -> dict:
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=_sort_key)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            assert len(r) == len(cols), (p.name, r)
            f.write("\t".join(_cell(v) for v in r) + "\n")
    return {"rows": len(rows), "sha256": sha256_file(p), "bytes": p.stat().st_size}


def content_sha(files: dict[str, dict]) -> str:
    h = hashlib.sha256()
    for key in sorted(files):
        h.update(f"{key}\t{files[key]['sha256']}\n".encode())
    return h.hexdigest()[:12]


def build(src: Path, cfg: Path, out: Path, *, release: str = "", prev: str = "",
          builder: int = BUILDER_VERSION) -> dict:
    """构建一个版本到 `out/`（先清空）；返回清单（也写在 `out/manifest.json`）。

    `release`：发布号（`2026.12.1` 这种，人看的；机器认的仍是内容指纹 `version`）；`prev`：上一版的版本号。
    `builder=2` 按旧清单格式出（没有 `inputs`／`release`／`prev` 三段），只为逐字节重建旧版。

    清单 `files` 的键：包内文件是 `core/edges.tsv` 这种相对路径；形近对表的键是来源名（`near:v1`），
    `path` 指向仓里的那张表。每个文件都有 sha256——本机灌库、对外发布都按它认。"""
    src, cfg, out = Path(src), Path(cfg), Path(out)
    tables, stats = collect(src, cfg, builder)
    if out.exists():
        shutil.rmtree(out)
    files: dict[str, dict] = {}
    for pack, names in S.PACKS.items():
        for t in names:
            if t == "near" or builder < S.SINCE_BUILDER.get(t, 0):
                continue
            rel = f"{pack}/{t}.tsv"
            files[rel] = {"pack": pack, "table": t, **write_tsv(tables[t], S.TABLES[t], out / rel)}
    for tag, path in S.NEAR_FILES.items():
        p = cfg.parent / path            # NEAR_FILES 的路径相对仓根，cfg 是仓根下的 config/
        if p.exists():
            n = sum(1 for x in p.read_text(encoding="utf-8").splitlines()
                    if x and not x.startswith(("#", "a\t")))
            files[tag] = {"pack": "core", "table": "near", "path": path, "rows": n,
                          "sha256": sha256_file(p), "bytes": p.stat().st_size}
            stats[tag] = {"pairs": n}
    sha = content_sha(files)
    raw = {p.name: {"sha256": sha256_file(p), "bytes": p.stat().st_size}
           for p in sorted(src.iterdir())
           if (p.name in S.SRC_FILES and (p.name != AGE_FILE or builder >= PROP_AGE_SINCE))
           or p.name in (ZI_FILE, ZIBIAO_FILE)
           or (builder >= S.SINCE_BUILDER["charsrc"] and p.name == ZIBIAO_CODES_FILE)} \
        if src.exists() else {}
    manifest = {
        "version": f"hanzi-{sha}",
        "content_sha": sha,
        "builder": builder,
        "unihan_version": stats.get("unihan_version", ""),
        "files": files,
        "raw": raw,
        "stats": stats,
        "edges_by_src_rel": dict(sorted(Counter(f"{r[4]}|{r[2]}" for r in tables["edges"]).items())),
    }
    if builder >= 3:
        manifest["inputs"] = {rel: {"sha256": hashlib.sha256((cfg / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()}
                              for rel in CFG_INPUTS if (cfg / rel).exists()}
        manifest["release"] = release
        manifest["prev"] = prev
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True)
                                       + "\n", encoding="utf-8")
    return manifest


def publish(out: Path, repo: Path, blob_dir: Path | None = None) -> dict:
    """把 `build()` 的产出放到位：核心包 tsv → `config/hanzi/core/`，清单 → `config/hanzi/manifest.json`
    与 `config/hanzi/versions/<版本>.json`；部件包 tsv 按 sha 放进本机 blob 缓存（上传 R2 另做）。"""
    from .pack import blob_cache_path
    out, repo = Path(out), Path(repo)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    dest = repo / HANZI_CFG
    core = dest / "core"
    if core.exists():
        shutil.rmtree(core)
    core.mkdir(parents=True)
    for rel, f in m["files"].items():
        if "path" in f:
            continue
        if f["pack"] == "core":
            shutil.copyfile(out / rel, dest / rel)
        bp = blob_cache_path(f["sha256"], blob_dir)
        if not bp.exists():
            bp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out / rel, bp)
    (dest / "versions").mkdir(exist_ok=True)
    shutil.copyfile(out / "manifest.json", dest / "manifest.json")
    shutil.copyfile(out / "manifest.json", dest / "versions" / f"{m['version']}.json")
    for rel in CFG_INPUTS:                               # 这一版用的小表留快照
        p = repo / "config" / rel
        if p.exists():
            q = dest / INPUTS_DIR / m["version"] / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
    return m


def frozen_inputs(version: str, repo: Path) -> Path | None:
    """某版构建时用的小表快照目录（`config/hanzi/inputs/<版本>/`）；没留快照的版本返回 None。"""
    p = Path(repo) / HANZI_CFG / INPUTS_DIR / version
    return p if p.is_dir() else None


def pending_edges(repo: Path) -> dict[str, list[tuple]]:
    """仓里的小表比当前版库多了、少了哪些边（只看小表出的那两类来源）。

    小表改了不等于库变了：库要重新构建、出新版才带上。这个函数给出「还没进库」的清单。"""
    repo = Path(repo)
    cfg = repo / "config"
    want: list[tuple] = []
    if (p := cfg / "variants" / "local_edges.json").exists():
        want += I.local_edges(json.loads(p.read_text(encoding="utf-8")))[0]
    if (p := cfg / "variants" / "never_group.json").exists():
        want += I.never_group(json.loads(p.read_text(encoding="utf-8")))[0]
    want_set = {tuple(str(v) for v in r) for r in _dedupe_edges(want)}
    have_set = set()
    with open(repo / HANZI_CFG / "core" / "edges.tsv", encoding="utf-8") as f:
        for line in f:
            col = tuple(line.rstrip("\n").split("\t"))
            if col[4].startswith("local:") and col[4] not in S.LOCAL_DATA:
                have_set.add(col)
    key = lambda r: r[:6]                               # noqa: E731
    have_k, want_k = {key(r) for r in have_set}, {key(r) for r in want_set}
    return {"add": sorted(r for r in want_set if key(r) not in have_k),
            "drop": sorted(r for r in have_set if key(r) not in want_k)}
